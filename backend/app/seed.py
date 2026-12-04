from __future__ import annotations
from app.db import db, init_schema
from app.services.common import now
from app.services import attribution as attr
from app.services.thermal import refresh_verify


def seed_if_empty() -> None:
    with db() as conn:
        init_schema(conn)
        n = conn.execute("SELECT COUNT(*) AS c FROM boards").fetchone()["c"]
        if n:
            return
        ts = now()
        conn.execute("INSERT INTO boards(id, name, active) VALUES (1, '主芯', '是')")
        conn.execute("INSERT INTO boards(id, name, active) VALUES (2, '副芯', '否')")

        # 探温 + 基线：种子温差为 0。副芯壳温 41.0，基线同为 41.0 → 壳温差记〇；
        # 后续任何加热都按 board_id 过滤，主芯热事件不会窜到副芯温差上。
        conn.execute(
            "INSERT INTO probes(board_id, name, celsius, baseline_celsius, alive, at) "
            "VALUES (1, '壳温', 72.0, 72.0, '是', ?)",
            (ts,),
        )
        conn.execute(
            "INSERT INTO probes(board_id, name, celsius, baseline_celsius, alive, at) "
            "VALUES (1, '结温', 74.5, 74.5, '是', ?)",
            (ts,),
        )
        conn.execute(
            "INSERT INTO probes(board_id, name, celsius, baseline_celsius, alive, at) "
            "VALUES (2, '壳温', 41.0, 41.0, '是', ?)",
            (ts,),
        )

        conn.execute(
            "INSERT INTO tier_state(board_id, tier, at) VALUES (1, '降频', ?)", (ts,)
        )
        conn.execute(
            "INSERT INTO tier_state(board_id, tier, at) VALUES (2, '全速', ?)", (ts,)
        )

        # 预算账袋：主芯余量 40（主袋，签“主”）；
        # 副预16甲 是副芯自己本来就有的预算 16（签“甲”），与任何合并主路径分袋，
        # 数字独立，绝不故意调成与主芯切前余量相同。
        attr.open_budget(conn, 1, 40, 100, "主芯余量", "主")
        attr.open_budget(conn, 2, 16, 100, "副预16甲", "甲")

        # 一次只听一种：默认听“仍属主芯”。
        attr.set_mode(conn, attr.MODE_ATTACHED)

        conn.execute(
            "INSERT INTO cool_state(board_id, remain_sec, forced, fan) VALUES (1, 12, '否', '怠速')"
        )
        conn.execute(
            "INSERT INTO cool_state(board_id, remain_sec, forced, fan) VALUES (2, 0, '否', '怠速')"
        )
        conn.execute(
            "INSERT INTO rules(id, up_celsius, down_celsius, cool_seconds, write_cost, frozen) "
            "VALUES (1, 70.0, 45.0, 20, 5, '否')"
        )
        conn.execute(
            "INSERT INTO events(board_id, kind, detail, at) VALUES (1, '种子', '主芯降频待命；主芯余量40在主袋', ?)",
            (ts,),
        )
        conn.execute(
            "INSERT INTO events(board_id, kind, detail, at) VALUES (2, '种子', '副预16甲：副芯自有预算16点（签甲），独立账袋', ?)",
            (ts,),
        )
        conn.execute(
            "INSERT INTO store_kv(board_id, key, value) VALUES (1, '样本', '甲')"
        )
        refresh_verify(conn, 1)
        refresh_verify(conn, 2)
