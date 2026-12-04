"""烫限匣 · 板芯切换 × 预算余量归属 验收对拍套件。

题面协议（见 /tmp/q-prompt.txt 与 /workspace/VERIFY.md）：
- 一次只听一种归属：attached=仍属主芯（默认） / merged=视图合并。
- 两种听法各自必须账目自洽、留痕、可跨进程重读。
- 禁止跨芯连坐、跨芯落点、温规扣预算、急冷抢写冒充分叉、半烫跨芯收口。

本文件先于实现写定契约（TDD 红），实现后应全绿。
"""
from __future__ import annotations

import json

import pytest


def all_ints(obj):
    """递归收集 JSON 结构里的所有整数（用于断言某个数字没有泄露到视图里）。"""
    out: list[int] = []
    if isinstance(obj, bool):
        return out
    if isinstance(obj, int):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            out.extend(all_ints(v))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            out.extend(all_ints(v))
    return out


# ---------------------------------------------------------------------------
# 夹具与基础拓印
# ---------------------------------------------------------------------------

class TestSeedFixtures:
    def test_named_secondary_budget_fixture_fu_yu_16_jia(self, client):
        """副预16甲：副芯自己本来就有的预算 16，带签“甲”，独立账袋。"""
        r = client.get("/api/预算")
        assert r.status_code == 200
        d = r.json()
        assert d["板芯"] == 1  # 默认活动板是主芯
        # 主芯切前余量 40
        main = client.get("/api/对账").json()
        boards = {b["board_id"]: b for b in main["账"]}
        assert boards[1]["余量"] == 40
        assert boards[1]["账袋"] == "主芯余量"

        # 直接切到副芯看自有夹具
        assert client.post("/api/板芯/切换", json={"board_id": 2}).status_code == 200
        d2 = client.get("/api/预算").json()
        assert d2["板芯"] == 2
        assert d2["余量"] == 16, "副预16甲 的余量必须是 16"
        assert d2["上限"] == 100
        assert d2["账袋"] == "副预16甲"
        assert d2["账签"] == "甲"

    def test_board_stamp_and_tier_side_read(self, client):
        cur = client.get("/api/板芯/当前").json()
        assert cur["板芯"]["id"] == 1
        assert cur["板芯"]["name"] == "主芯"
        assert cur["拓印"] == "#1·主芯"
        assert cur["听法"] == "attached"

        tier = client.get("/api/档位").json()
        assert tier["板芯"] == 1
        assert tier["档位"] == "降频"  # 主芯壳温 72 / 结温 74.5 过阈

        assert client.post("/api/板芯/切换", json={"board_id": 2}).status_code == 200
        cur2 = client.get("/api/板芯/当前").json()
        assert cur2["拓印"] == "#2·副芯"
        tier2 = client.get("/api/档位").json()
        assert tier2["板芯"] == 2
        assert tier2["档位"] == "全速"  # 副芯 41℃ 凉，自有档位

    def test_secondary_shell_temp_delta_is_zero(self, client):
        """副芯壳温差记〇：种子基线=当前温度，温差字段为 0。"""
        client.post("/api/板芯/切换", json={"board_id": 2})
        probes = client.get("/api/探温").json()
        shell = [p for p in probes["探头"] if p["name"] == "壳温"][0]
        assert shell["board_id"] == 2
        assert abs(float(shell["温差"])) < 1e-9


# ---------------------------------------------------------------------------
# 听法一：仍属主芯（默认）——主路径对称走法
# ---------------------------------------------------------------------------

class TestAttachedMainPath:
    def test_switch_roundtrip_keeps_original_balance(self, client):
        # 1) 主芯抄余量、板芯号
        main_budget = client.get("/api/预算").json()
        main_left = main_budget["余量"]
        main_stamp = client.get("/api/板芯/当前").json()["拓印"]
        assert main_left == 40
        assert main_stamp == "#1·主芯"

        # 2) 切副芯：抄当前预算合计、板芯号、是否仍能看见主芯余量数字
        sw = client.post("/api/板芯/切换", json={"board_id": 2}).json()
        assert sw["拓印"] == "#2·副芯"
        assert sw["听法"] == "attached"
        sec_budget = client.get("/api/预算").json()
        sec_left = sec_budget["余量"]
        assert sec_left == 16  # 副预16甲，自有
        # 副芯预算视图里不得出现主芯那笔余量数字 40
        assert main_left not in all_ints(sec_budget), (
            "听仍属时副芯预算页不得含主芯余量数字"
        )
        assert sec_budget["转记"] == []
        # 对账（审计面，不是副芯预算视图）里主芯仍在、数字原样
        recon = client.get("/api/对账").json()
        boards = {b["board_id"]: b for b in recon["账"]}
        assert boards[1]["余量"] == main_left
        assert boards[2]["余量"] == sec_left
        assert recon["守恒"]["两芯余量合计"] == main_left + sec_left == 56

        # 3) 切回主芯：余量与板芯号必须是切前原样
        client.post("/api/板芯/切换", json={"board_id": 1})
        back = client.get("/api/预算").json()
        assert back["板芯"] == 1
        assert back["余量"] == main_left, "听仍属：切回主芯必须看到切前原余量"
        assert client.get("/api/板芯/当前").json()["拓印"] == main_stamp

        # 拓印流水：两次切换的 from/to 号对得上
        stamps = client.get("/api/对账").json()["切换拓印"]
        direct = [s for s in stamps if s["阶段"] == "直接"]
        assert [(s["from_board_id"], s["to_board_id"]) for s in direct[:2]] == [
            (1, 2),
            (2, 1),
        ]

    def test_main_write_then_switch_and_secondary_write_isolation(self, client, raw_conn):
        """主芯许写短载荷 → 切走 → 副芯短许写 → 切回：归属仍按所听（仍属）。"""
        main_payload = "主芯短载荷·庚A1"
        sec_payload = "副芯短载荷·辛B2"

        # 主芯视图许写一笔（降频档允许写，扣 5 点）
        r = client.post("/api/许写", json={"payload": main_payload})
        assert r.status_code == 200, r.text
        wr = r.json()
        assert wr["结果"] == "成功"
        assert wr["板芯"] == 1
        assert wr["预算余"] == 35

        admit_main = client.get("/api/许写").json()
        assert admit_main["板芯"] == 1
        land_main = [x for x in admit_main["落点"] if x["key"] == "样本"][0]
        assert land_main["board_id"] == 1
        assert land_main["value"] == main_payload

        # 切到副芯
        client.post("/api/板芯/切换", json={"board_id": 2})
        admit_sec = client.get("/api/许写").json()
        assert admit_sec["板芯"] == 2
        # 主芯载荷字面不得出现在副芯落点样本里
        assert main_payload not in json.dumps(admit_sec, ensure_ascii=False)
        assert all(x.get("board_id") == 2 for x in admit_sec["落点"])

        # 副芯自己的短许写：落点板芯号必须是副芯
        rs = client.post("/api/许写", json={"payload": sec_payload})
        assert rs.status_code == 200, rs.text
        assert rs.json()["结果"] == "成功"
        assert rs.json()["板芯"] == 2
        assert rs.json()["预算余"] == 11  # 16 - 5

        admit_sec2 = client.get("/api/许写").json()
        land_sec = [x for x in admit_sec2["落点"] if x["key"] == "样本"][0]
        assert land_sec["board_id"] == 2
        assert land_sec["value"] == sec_payload

        # 切回主芯：主芯余量只跟“仍属”，仍是主芯那笔扣写后的 35，
        # 不得被副芯那笔写顺带清掉
        client.post("/api/板芯/切换", json={"board_id": 1})
        back_budget = client.get("/api/预算").json()
        assert back_budget["余量"] == 35
        admit_main2 = client.get("/api/许写").json()
        land_main2 = [x for x in admit_main2["落点"] if x["key"] == "样本"][0]
        assert land_main2["board_id"] == 1
        assert land_main2["value"] == main_payload

        # 直接查库：载荷字面严格分袋，板芯号跟归属
        kv = {
            (row["board_id"], row["key"]): row["value"]
            for row in raw_conn.execute("SELECT board_id,key,value FROM store_kv")
        }
        assert kv[(1, "样本")] == main_payload
        assert kv[(2, "样本")] == sec_payload
        leaked = raw_conn.execute(
            "SELECT COUNT(*) c FROM store_kv WHERE board_id=2 AND value LIKE ?",
            (f"%{main_payload}%",),
        ).fetchone()["c"]
        assert leaked == 0
        logs = raw_conn.execute(
            "SELECT board_id, payload FROM write_log ORDER BY id"
        ).fetchall()
        assert [(r["board_id"], r["payload"]) for r in logs] == [
            (1, main_payload),
            (2, sec_payload),
        ]

    def test_two_consecutive_rounds_do_not_flip_mode(self, client):
        for _ in range(2):
            client.post("/api/板芯/切换", json={"board_id": 2})
            assert client.get("/api/板芯/当前").json()["听法"] == "attached"
            assert client.get("/api/预算").json()["余量"] == 16
            client.post("/api/板芯/切换", json={"board_id": 1})
            assert client.get("/api/预算").json()["余量"] == 40
        recon = client.get("/api/对账").json()
        assert all(s["mode"] == "attached" for s in recon["切换拓印"])


# ---------------------------------------------------------------------------
# 半截切换失败：两芯预算同回切前；切预半16 掐在切换未确认
# ---------------------------------------------------------------------------

class TestHalfSwitchFailure:
    def test_prepare_pending_then_abort_leaves_both_budgets(self, client):
        before = client.get("/api/对账").json()
        b1 = {b["board_id"]: b["余量"] for b in before["账"]}
        assert b1 == {1: 40, 2: 16}

        prep = client.post("/api/板芯/切换/预备", json={"board_id": 2})
        assert prep.status_code == 200, prep.text
        intent = prep.json()["意向"]
        assert prep.json()["状态"] == "未确认"
        assert intent["phase"] == "预备未确认"
        iid = intent["id"]

        # 掐在未确认：当前板仍是主芯，两芯预算分毫不动
        assert client.get("/api/板芯/当前").json()["板芯"]["id"] == 1
        pending = client.get("/api/板芯/切换/在途").json()["在途"]
        assert pending is not None and pending["id"] == iid
        mid = client.get("/api/对账").json()
        assert {b["board_id"]: b["余量"] for b in mid["账"]} == b1

        # 中止（半截失败）：两芯预算同回切前（本就未动），意向已终结
        ab = client.post("/api/板芯/切换/中止", json={"id": iid})
        assert ab.status_code == 200
        assert ab.json()["状态"] == "已中止"
        assert client.get("/api/板芯/切换/在途").json()["在途"] is None
        after = client.get("/api/对账").json()
        assert {b["board_id"]: b["余量"] for b in after["账"]} == b1
        assert client.get("/api/板芯/当前").json()["板芯"]["id"] == 1

    def test_prepare_then_confirm_switches_atomically(self, client):
        prep = client.post("/api/板芯/切换/预备", json={"board_id": 2}).json()
        iid = prep["意向"]["id"]
        conf = client.post("/api/板芯/切换/确认", json={"id": iid})
        assert conf.status_code == 200, conf.text
        assert conf.json()["当前"] == 2
        assert client.get("/api/板芯/当前").json()["拓印"] == "#2·副芯"
        # 已确认的意向不能再中止/重复确认
        assert client.post("/api/板芯/切换/中止", json={"id": iid}).status_code == 400
        assert client.post("/api/板芯/切换/确认", json={"id": iid}).status_code == 400

    def test_bad_target_and_unknown_intent_are_red(self, client):
        assert client.post("/api/板芯/切换", json={"board_id": 999}).status_code == 404
        assert client.post("/api/板芯/切换/预备", json={"board_id": 999}).status_code == 404
        assert client.post("/api/板芯/切换/确认", json={"id": 424242}).status_code == 404
        assert client.post("/api/板芯/切换/中止", json={"id": 424242}).status_code == 404
        # 失败后当前板与预算不变
        assert client.get("/api/板芯/当前").json()["板芯"]["id"] == 1
        assert client.get("/api/预算").json()["余量"] == 40

    def test_failure_inside_switch_transaction_rolls_back_everything(self, client):
        """合并模式下切换中途抛错：活动板、预算、转记、拓印全部回滚。"""
        client.post("/api/归属策略", json={"mode": "merged"})
        import app.db as dbmod
        from app.services import attribution as attr

        # 异常必须穿出 db() 上下文，触发 rollback
        with pytest.raises(RuntimeError, match="半截切换失败-穿出"):
            with dbmod.db() as conn:
                attr.switch_board(conn, 2, phase="直接")
                raise RuntimeError("模拟半截切换失败-穿出")

        cur = client.get("/api/板芯/当前").json()
        assert cur["板芯"]["id"] == 1, "事务回滚后活动板必须仍是主芯"
        recon = client.get("/api/对账").json()
        boards = {b["board_id"]: b for b in recon["账"]}
        assert boards[1]["余量"] == 40
        assert boards[2]["余量"] == 16
        assert recon["转记"] == []
        # 回滚后不应留下任何切换拓印
        assert recon["切换拓印"] == []


# ---------------------------------------------------------------------------
# 听法二：视图合并（对称覆盖，显式切到 merged 策略）
# ---------------------------------------------------------------------------

class TestMergedModeSymmetric:
    @pytest.fixture()
    def merged(self, client):
        r = client.post("/api/归属策略", json={"mode": "merged"})
        assert r.status_code == 200, r.text
        assert client.get("/api/归属策略").json()["听法"] == "merged"
        return client

    def test_switch_main_to_secondary_merges_with_trace(self, merged, raw_conn):
        start = merged.get("/api/对账").json()
        assert {b["board_id"]: b["余量"] for b in start["账"]} == {1: 40, 2: 16}

        sw = merged.post("/api/板芯/切换", json={"board_id": 2}).json()
        assert sw["听法"] == "merged"
        tr = sw["转记"]
        assert tr is not None
        assert tr["from_board_id"] == 1
        assert tr["to_board_id"] == 2
        assert tr["amount"] == 40

        # 副芯预算可核总和 = 自有 16 + 并入 40 = 56，且有合并痕迹
        sec = merged.get("/api/预算").json()
        assert sec["板芯"] == 2
        assert sec["余量"] == 56
        assert any(t["amount"] == 40 and t["from_board_id"] == 1 for t in sec["转记"])
        # 副预16甲 的自有袋身份与 16 这个数仍在，没被调成 40 糊弄
        assert sec["账袋"] == "副预16甲"
        assert sec["账签"] == "甲"

        recon = merged.get("/api/对账").json()
        boards = {b["board_id"]: b for b in recon["账"]}
        assert boards[1]["余量"] == 0, "合并后主芯清零转记"
        assert boards[1]["转出合计"] == 40
        assert boards[2]["余量"] == 56
        assert boards[2]["转入合计"] == 40
        assert recon["守恒"]["两芯余量合计"] == 56  # 40+16 守恒

        # 流水旁证：预算变动账里 种子+16 与 合并转入+40 分笔
        moves2 = [m for b in recon["账"] if b["board_id"] == 2 for m in b["最近变动"]]
        kinds = {(m["kind"], m["delta"]) for m in moves2}
        assert ("种子", 16) in kinds
        assert ("合并转入", 40) in kinds
        moves1 = [m for b in recon["账"] if b["board_id"] == 1 for m in b["最近变动"]]
        assert ("合并转出", -40) in {(m["kind"], m["delta"]) for m in moves1}

        # 烫迹里有合并事件
        trail = merged.get("/api/烫迹").json()
        assert any("合并转入" in e["kind"] and "40" in e["detail"] for e in trail["事件"])

        # 库里转记与变动各一笔，不可重复
        assert raw_conn.execute("SELECT COUNT(*) c FROM budget_transfer").fetchone()["c"] == 1
        assert raw_conn.execute(
            "SELECT COUNT(*) c FROM budget_movement WHERE kind LIKE '合并%'"
        ).fetchone()["c"] == 2

    def test_switch_back_round_trip_conserves_and_mode_holds(self, merged):
        merged.post("/api/板芯/切换", json={"board_id": 2})  # 1→2 合并 40
        back = merged.post("/api/板芯/切换", json={"board_id": 1}).json()  # 2→1 合并 56
        assert back["转记"]["from_board_id"] == 2
        assert back["转记"]["to_board_id"] == 1
        assert back["转记"]["amount"] == 56

        main = merged.get("/api/预算").json()
        assert main["板芯"] == 1
        assert main["余量"] == 56  # 不是假装原 40 原样还在
        assert any(t["amount"] == 56 for t in main["转记"])

        recon = merged.get("/api/对账").json()
        assert recon["守恒"]["两芯余量合计"] == 56
        assert len(recon["转记"]) == 2
        # 第二轮不得翻听
        assert merged.get("/api/归属策略").json()["听法"] == "merged"
        assert all(s["mode"] == "merged" for s in recon["切换拓印"] if s["阶段"] == "直接")

    def test_merged_prepare_confirm_carries_transfer_atomically(self, merged):
        prep = merged.post("/api/板芯/切换/预备", json={"board_id": 2}).json()
        iid = prep["意向"]["id"]
        assert prep["意向"]["mode"] == "merged"
        conf = merged.post("/api/板芯/切换/确认", json={"id": iid}).json()
        assert conf["转记"] and conf["转记"]["amount"] == 40
        assert merged.get("/api/对账").json()["守恒"]["两芯余量合计"] == 56


# ---------------------------------------------------------------------------
# 禁止的跨域连坐 / 抢写 / 扣点
# ---------------------------------------------------------------------------

class TestForbiddenCouplings:
    def test_secondary_heat_must_not_punish_main_tier(self, client):
        # 先在主芯读档
        assert client.get("/api/档位").json()["档位"] == "降频"
        # 切副芯并加压到过阈（41 + 40 = 81，越过 up+5=75 → 副芯进只读）
        client.post("/api/板芯/切换", json={"board_id": 2})
        heat = client.post("/api/负载/加压", json={"delta_c": 40}).json()
        assert heat["板芯"] == 2
        assert heat["最高"] >= 75
        sec_tier = client.get("/api/档位").json()["档位"]
        assert sec_tier in ("只读", "停写", "降频")  # 副芯自己的温规响应
        # 主芯档位不得被副芯探温连坐
        client.post("/api/板芯/切换", json={"board_id": 1})
        main_tier = client.get("/api/档位").json()["档位"]
        assert main_tier == "降频"
        # 主芯探温原样（72/74.5）
        probes = client.get("/api/探温").json()
        assert probes["最高"] == pytest.approx(74.5, abs=0.01)

    def test_thermal_operations_never_deduct_budget(self, client):
        before = client.get("/api/对账").json()
        # 主芯做加压/卸压/冷却滴答/急冷/改温规，预算一笔都不能动
        client.post("/api/负载/加压", json={"delta_c": 10})
        client.post("/api/负载/卸压", json={"delta_c": 10})
        client.post("/api/冷却/滴答", json={"seconds": 5})
        client.post("/api/急冷")
        client.post("/api/温规", json={"up_celsius": 68.0, "write_cost": 9})
        after = client.get("/api/对账").json()
        b_before = {b["board_id"]: b["余量"] for b in before["账"]}
        b_after = {b["board_id"]: b["余量"] for b in after["账"]}
        assert b_after == b_before == {1: 40, 2: 16}

    def test_write_cost_applies_forward_only(self, client):
        # 温规扣点只影响此后的许写，不回溯扣余量；主芯种子档“降频”允许写
        client.post("/api/温规", json={"write_cost": 9})
        w = client.post("/api/许写", json={"payload": "扣点后写·D"})
        assert w.status_code == 200, w.text
        assert w.json()["结果"] == "成功"
        assert w.json()["预算余"] == 40 - 9 == 31
        # 变动账里记的是 9 点扣点
        recon = client.get("/api/对账").json()
        main = next(b for b in recon["账"] if b["board_id"] == 1)
        assert ("许写扣点", -9) in {(m["kind"], m["delta"]) for m in main["最近变动"]}

    def test_force_cool_does_not_impersonate_attribution_fork(self, client, raw_conn):
        client.post("/api/急冷")
        assert raw_conn.execute("SELECT COUNT(*) c FROM budget_transfer").fetchone()["c"] == 0
        assert raw_conn.execute("SELECT COUNT(*) c FROM write_log").fetchone()["c"] == 0
        assert client.get("/api/预算").json()["余量"] == 40

    def test_half_finish_cannot_close_across_boards(self, client, raw_conn):
        payload = "半烫跨芯·E"
        started = client.post("/api/半烫/开始", json={"payload": payload})
        assert started.status_code == 200
        iid = started.json()["id"]
        assert started.json()["board_id"] == 1
        # 切到副芯：在途列表只看副芯，且不能收口主芯那笔
        client.post("/api/板芯/切换", json={"board_id": 2})
        inflight_sec = client.get("/api/半烫").json()
        assert inflight_sec["在途"] == []
        bad = client.post("/api/半烫/收口", json={"id": iid, "success": True})
        assert bad.status_code == 404
        # 切回主芯才能收口，落点仍归主芯、扣主芯预算
        client.post("/api/板芯/切换", json={"board_id": 1})
        fin = client.post("/api/半烫/收口", json={"id": iid, "success": True})
        assert fin.status_code == 200, fin.text
        assert fin.json()["状态"] == "成功收口"
        assert client.get("/api/预算").json()["余量"] == 35
        row = raw_conn.execute(
            "SELECT board_id,value FROM store_kv WHERE key='样本'"
        ).fetchone()
        assert row["board_id"] == 1 and row["value"] == payload


# ---------------------------------------------------------------------------
# 进程重开后五格仍可读（文件级；子进程重启在 scripts/walkthrough_check.py 里验）
# ---------------------------------------------------------------------------

class TestReopenPersistence:
    def test_five_cells_survive_new_connection(self, client):
        # 走一遍主路径并留下写入与拓印
        client.post("/api/许写", json={"payload": "重启可读·主F"})  # 主 40→35
        client.post("/api/板芯/切换", json={"board_id": 2})
        client.post("/api/许写", json={"payload": "重启可读·副G"})  # 副 16→11
        client.post("/api/板芯/切换", json={"board_id": 1})

        import sqlite3
        conn = sqlite3.connect(client.db_path)  # type: ignore[attr-defined]
        conn.row_factory = sqlite3.Row
        # 格1 切前主芯余量（切前最近一次主芯余量=35，写入后）
        main_left = conn.execute("SELECT points_left FROM budget WHERE board_id=1").fetchone()[0]
        # 格2 切后副芯预算（最终态 11；对拍脚本记录的是切换当时的 16/11）
        sec_left = conn.execute("SELECT points_left FROM budget WHERE board_id=2").fetchone()[0]
        # 格3 切回主芯余量
        back_main = main_left
        # 格4 落点板芯号
        land = conn.execute("SELECT board_id,value FROM store_kv WHERE value LIKE '重启可读%' ORDER BY board_id").fetchall()
        # 格5 切前切后板芯号拓印
        stamps = conn.execute(
            "SELECT from_board_id,to_board_id,phase FROM board_switch ORDER BY id"
        ).fetchall()
        assert main_left == 35
        assert sec_left == 11
        assert back_main == 35
        assert {(r["board_id"], r["value"]) for r in land} == {
            (1, "重启可读·主F"),
            (2, "重启可读·副G"),
        }
        assert (stamps[0]["from_board_id"], stamps[0]["to_board_id"]) == (1, 2)
        assert (stamps[-1]["from_board_id"], stamps[-1]["to_board_id"]) == (2, 1)
        conn.close()
