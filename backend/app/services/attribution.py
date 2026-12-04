"""板芯切换 × 预算归属 的唯一账房。

两种听法，一次只生效一种（持久化在 app_setting，切换轮次不会自行翻听）：

- attached（仍属主芯，默认）：每芯余量永远记在本芯 budget 行。切板只翻 active
  拓印，不动任何点数。切到副芯时副芯预算视图只含副芯本袋数字；切回主芯原样可核。
- merged（视图合并）：切走时把“被切走板”的全部余量全额并入目标板可核总和，
  源板清零并写 budget_transfer + 双向变动流水 + 烫迹旁证；切回时同样按当前听法
  合并，绝不假装原数还在且对面无痕迹。

所有切换动作与点数移动在同一个 sqlite 事务内完成；中途异常由 db() 上下文回滚，
保证“半截切换失败，两芯预算同回切前”。
"""
from __future__ import annotations

import sqlite3

from app.services.common import now, row_dict
from app.services import thermal as th

MODE_ATTACHED = "attached"
MODE_MERGED = "merged"

MODE_NAMES: dict[str, str] = {
    MODE_ATTACHED: "仍属主芯",
    MODE_MERGED: "视图合并",
}

MODE_DESCRIPTIONS: dict[str, str] = {
    MODE_ATTACHED: (
        "各芯余量始终归属本芯账袋；切板只换当前板芯拓印，不移动点数。"
        "副芯预算页只核副芯自有账袋，不含主芯余量数字；切回主芯可见切前原余量。"
    ),
    MODE_MERGED: (
        "切走时被切板余量全额并入当前板芯预算可核总和，源板清零并留转记；"
        "副芯侧有合并痕迹、主芯侧有清零转记；切回不假装原余量原样还在。"
    ),
}

MODE_OPTIONS = [
    {"值": MODE_ATTACHED, "名": MODE_NAMES[MODE_ATTACHED], "说明": MODE_DESCRIPTIONS[MODE_ATTACHED]},
    {"值": MODE_MERGED, "名": MODE_NAMES[MODE_MERGED], "说明": MODE_DESCRIPTIONS[MODE_MERGED]},
]


class BoardNotFound(LookupError):
    pass


class IntentStateError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 拓印与策略
# ---------------------------------------------------------------------------

def stamp_text(board_id: int | None, name: str | None = None) -> str:
    if board_id is None:
        return "无板芯"
    return f"#{board_id}·{name or '板芯'}"


def board_stamp(conn: sqlite3.Connection, board_id: int | None) -> str:
    if board_id is None:
        return "无板芯"
    row = conn.execute("SELECT name FROM boards WHERE id=?", (board_id,)).fetchone()
    return stamp_text(board_id, row["name"] if row else None)


def get_mode(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT value FROM app_setting WHERE key='attribution_mode'"
    ).fetchone()
    if row and row["value"] in MODE_NAMES:
        return row["value"]
    return MODE_ATTACHED


def set_mode(conn: sqlite3.Connection, mode: str) -> str:
    if mode not in MODE_NAMES:
        raise ValueError(f"未知归属听法: {mode}")
    conn.execute(
        "INSERT INTO app_setting(key, value, at) VALUES('attribution_mode', ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, at=excluded.at",
        (mode, now()),
    )
    return mode


def policy_view(conn: sqlite3.Connection) -> dict:
    mode = get_mode(conn)
    return {
        "听法": mode,
        "听法名": MODE_NAMES[mode],
        "说明": MODE_DESCRIPTIONS[mode],
        "可选": MODE_OPTIONS,
    }


def current_board(conn: sqlite3.Connection) -> dict:
    bid = th.active_board_id(conn)
    row = conn.execute("SELECT * FROM boards WHERE id=?", (bid,)).fetchone()
    return row_dict(row)


def current_stamp(conn: sqlite3.Connection) -> str:
    return board_stamp(conn, th.active_board_id(conn))


# ---------------------------------------------------------------------------
# 预算变动账
# ---------------------------------------------------------------------------

def add_movement(
    conn: sqlite3.Connection,
    board_id: int,
    kind: str,
    delta: int,
    balance_after: int,
    ref: str = "",
) -> None:
    conn.execute(
        "INSERT INTO budget_movement(board_id, kind, delta, balance_after, ref, at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (board_id, kind, int(delta), int(balance_after), ref, now()),
    )


def open_budget(
    conn: sqlite3.Connection,
    board_id: int,
    left: int,
    cap: int,
    bag_key: str,
    bag_label: str = "",
) -> None:
    """种子开账：budget 行 + 一笔“种子”变动，保证账袋与流水对得上。"""
    conn.execute(
        "INSERT INTO budget(board_id, points_left, points_cap, bag_key, bag_label) "
        "VALUES (?, ?, ?, ?, ?)",
        (board_id, int(left), int(cap), bag_key, bag_label),
    )
    add_movement(conn, board_id, "种子", int(left), int(left), f"开账 {bag_key}")


def spend_budget(
    conn: sqlite3.Connection,
    board_id: int,
    cost: int,
    kind: str = "许写扣点",
    ref: str = "",
) -> int:
    """扣点并记流水；调用方已完成档位/余额校验。返回扣后余量。"""
    left, _cap = th.get_budget(conn, board_id)
    new_left = int(left) - int(cost)
    conn.execute(
        "UPDATE budget SET points_left=? WHERE board_id=?", (new_left, board_id)
    )
    add_movement(conn, board_id, kind, -int(cost), new_left, ref)
    return new_left


def reset_budget(conn: sqlite3.Connection, board_id: int) -> int:
    row = conn.execute(
        "SELECT points_cap FROM budget WHERE board_id=?", (board_id,)
    ).fetchone()
    cap = int(row["points_cap"]) if row else 0
    left, _ = th.get_budget(conn, board_id)
    conn.execute(
        "UPDATE budget SET points_left=? WHERE board_id=?", (cap, board_id)
    )
    add_movement(conn, board_id, "预算重置", cap - int(left), cap, "重置回上限")
    return cap


def transfer_view(conn: sqlite3.Connection, row: sqlite3.Row | dict) -> dict:
    t = row_dict(row) if isinstance(row, sqlite3.Row) else dict(row)
    t["from拓印"] = board_stamp(conn, t.get("from_board_id"))
    t["to拓印"] = board_stamp(conn, t.get("to_board_id"))
    return t


def _merge_transfer(
    conn: sqlite3.Connection,
    from_id: int,
    to_id: int,
    amount: int,
    mode: str,
    switch_id: int | None = None,
) -> dict | None:
    """把 from 板当前全部余量并入 to 板；源清零，写不可变转记与双向流水。"""
    from_left, _ = th.get_budget(conn, from_id)
    to_left, _ = th.get_budget(conn, to_id)
    amount = max(0, min(int(amount), int(from_left)))
    if amount <= 0:
        return None
    conn.execute("UPDATE budget SET points_left=0 WHERE board_id=?", (from_id,))
    conn.execute(
        "UPDATE budget SET points_left=? WHERE board_id=?",
        (int(to_left) + amount, to_id),
    )
    cur = conn.execute(
        "INSERT INTO budget_transfer(from_board_id, to_board_id, amount, mode, switch_id, at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (from_id, to_id, amount, mode, switch_id, now()),
    )
    tid = int(cur.lastrowid)
    add_movement(
        conn, from_id, "合并转出", -amount, 0,
        f"转记#{tid}→{board_stamp(conn, to_id)}",
    )
    add_movement(
        conn, to_id, "合并转入", amount, int(to_left) + amount,
        f"转记#{tid}←{board_stamp(conn, from_id)}",
    )
    row = conn.execute("SELECT * FROM budget_transfer WHERE id=?", (tid,)).fetchone()
    return transfer_view(conn, row)


# ---------------------------------------------------------------------------
# 切板芯：直接切换 / 半截意向（预备→确认 / 中止）
# ---------------------------------------------------------------------------

def _safe_active(conn: sqlite3.Connection) -> int | None:
    try:
        return th.active_board_id(conn)
    except RuntimeError:
        return None


def _switch_result(
    conn: sqlite3.Connection,
    switch_id: int,
    *,
    to_id: int,
    mode: str,
    phase: str,
    from_id: int | None,
    from_left: int | None,
    to_left_before: int,
    transfer: dict | None,
) -> dict:
    to_row = conn.execute("SELECT * FROM boards WHERE id=?", (to_id,)).fetchone()
    to_left_after, _ = th.get_budget(conn, to_id)
    total = sum(
        int(r["points_left"])
        for r in conn.execute("SELECT points_left FROM budget").fetchall()
    )
    return {
        "切换号": switch_id,
        "阶段": phase,
        "当前": to_id,
        "板芯": row_dict(to_row),
        "拓印": board_stamp(conn, to_id),
        "听法": mode,
        "听法名": MODE_NAMES[mode],
        "快照": {
            "切前": {
                "board_id": from_id,
                "拓印": board_stamp(conn, from_id),
                "余量": from_left,
            },
            "目标切前": {
                "board_id": to_id,
                "拓印": board_stamp(conn, to_id),
                "余量": to_left_before,
            },
            "目标切后": {"board_id": to_id, "余量": to_left_after},
        },
        "转记": transfer,
        "两芯余量合计": total,
    }


def _apply_switch(
    conn: sqlite3.Connection,
    to_id: int,
    *,
    phase: str,
    intent_id: int | None = None,
    note: str = "",
) -> dict:
    target = conn.execute("SELECT id FROM boards WHERE id=?", (to_id,)).fetchone()
    if not target:
        raise BoardNotFound(f"板芯不存在: {to_id}")

    mode = get_mode(conn)
    from_id = _safe_active(conn)
    from_left = th.get_budget(conn, from_id)[0] if from_id is not None else None
    to_left_before = th.get_budget(conn, to_id)[0]
    same_board = from_id == to_id

    if intent_id is None:
        # 直接切换：先落拓印行拿到 switch_id，再在同一事务内按听法搬账
        cur = conn.execute(
            "INSERT INTO board_switch(from_board_id, to_board_id, phase, mode, "
            "from_left, to_left_before, to_left_after, transfer_id, note, at, confirmed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)",
            (
                from_id, to_id, phase, mode, from_left, to_left_before, note, now(),
                now() if phase == "直接" else None,
            ),
        )
        switch_id = int(cur.lastrowid)
    else:
        switch_id = intent_id

    transfer = None
    if not same_board and mode == MODE_MERGED and from_left:
        transfer = _merge_transfer(
            conn, from_id, to_id, int(from_left), mode, switch_id=switch_id
        )

    conn.execute(
        "UPDATE board_switch SET to_left_after=?, transfer_id=? WHERE id=?",
        (
            th.get_budget(conn, to_id)[0],
            transfer["id"] if transfer else None,
            switch_id,
        ),
    )
    if intent_id is not None:
        conn.execute(
            "UPDATE board_switch SET phase='已确认', mode=?, from_left=?, "
            "to_left_before=?, note=?, confirmed_at=? WHERE id=?",
            (mode, from_left, to_left_before, note, now(), switch_id),
        )

    # 活动板拓印翻转（与点数移动同事务；失败整体回滚）
    conn.execute("UPDATE boards SET active='否'")
    conn.execute("UPDATE boards SET active='是' WHERE id=?", (to_id,))

    from_stamp = board_stamp(conn, from_id)
    to_stamp = board_stamp(conn, to_id)
    detail = f"{from_stamp}→{to_stamp}|{MODE_NAMES[mode]}"
    if transfer:
        detail += f"|合并转记{transfer['amount']}点"
    th.add_event(conn, to_id, "切板芯", detail)
    if transfer and from_id is not None:
        th.add_event(
            conn, from_id, "切板合并转出",
            f"{transfer['amount']}点→{to_stamp}|转记#{transfer['id']}",
        )
        th.add_event(
            conn, to_id, "切板合并转入",
            f"自{from_stamp} {transfer['amount']}点|转记#{transfer['id']}",
        )
    th.refresh_verify(conn, to_id)
    if from_id is not None and from_id != to_id:
        th.refresh_verify(conn, from_id)

    return _switch_result(
        conn, switch_id, to_id=to_id, mode=mode, phase=phase,
        from_id=from_id, from_left=from_left,
        to_left_before=to_left_before, transfer=transfer,
    )


def switch_board(conn: sqlite3.Connection, to_id: int, phase: str = "直接") -> dict:
    """直接切换（原子）。供路由与事务回滚测试调用。"""
    return _apply_switch(conn, to_id, phase=phase)


def prepare_switch(conn: sqlite3.Connection, to_id: int) -> dict:
    """预备一次切换：只落“未确认”意向与切前快照，不翻 active、不动预算。"""
    target = conn.execute("SELECT id, name FROM boards WHERE id=?", (to_id,)).fetchone()
    if not target:
        raise BoardNotFound(f"板芯不存在: {to_id}")
    mode = get_mode(conn)
    from_id = _safe_active(conn)
    from_left = th.get_budget(conn, from_id)[0] if from_id is not None else None
    to_left_before = th.get_budget(conn, to_id)[0]
    cur = conn.execute(
        "INSERT INTO board_switch(from_board_id, to_board_id, phase, mode, "
        "from_left, to_left_before, to_left_after, transfer_id, note, at, confirmed_at) "
        "VALUES (?, ?, '预备未确认', ?, ?, ?, NULL, NULL, '', ?, NULL)",
        (from_id, to_id, mode, from_left, to_left_before, now()),
    )
    intent_id = int(cur.lastrowid)
    row = conn.execute("SELECT * FROM board_switch WHERE id=?", (intent_id,)).fetchone()
    return {"意向": row_dict(row), "状态": "未确认"}


def get_pending_intent(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        "SELECT * FROM board_switch WHERE phase='预备未确认' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row_dict(row) if row else None


def confirm_intent(conn: sqlite3.Connection, intent_id: int) -> dict:
    row = conn.execute("SELECT * FROM board_switch WHERE id=?", (intent_id,)).fetchone()
    if not row:
        raise BoardNotFound(f"切换意向不存在: {intent_id}")
    if row["phase"] != "预备未确认":
        raise IntentStateError(f"意向 {intent_id} 状态为 {row['phase']}，不可确认")
    return _apply_switch(conn, int(row["to_board_id"]), phase="已确认", intent_id=intent_id)


def abort_intent(conn: sqlite3.Connection, intent_id: int) -> dict:
    row = conn.execute("SELECT * FROM board_switch WHERE id=?", (intent_id,)).fetchone()
    if not row:
        raise BoardNotFound(f"切换意向不存在: {intent_id}")
    if row["phase"] != "预备未确认":
        raise IntentStateError(f"意向 {intent_id} 状态为 {row['phase']}，不可中止")
    conn.execute(
        "UPDATE board_switch SET phase='已中止', confirmed_at=? WHERE id=?",
        (now(), intent_id),
    )
    th.add_event(
        conn, int(row["to_board_id"]), "半截切换中止",
        f"意向#{intent_id}|{board_stamp(conn, row['from_board_id'])}→"
        f"{board_stamp(conn, row['to_board_id'])}|未确认即中止，两芯预算未动",
    )
    return {"状态": "已中止", "意向号": intent_id}


# ---------------------------------------------------------------------------
# 对拍账（审计面：跨芯全景，不属于任何一芯的预算视图）
# ---------------------------------------------------------------------------

def reconcile(conn: sqlite3.Connection) -> dict:
    mode = get_mode(conn)
    cur_id = _safe_active(conn)
    accounts: list[dict] = []
    total = 0
    for b in conn.execute("SELECT * FROM boards ORDER BY id").fetchall():
        bid = int(b["id"])
        left, cap = th.get_budget(conn, bid)
        total += int(left)
        brow = conn.execute(
            "SELECT bag_key, bag_label FROM budget WHERE board_id=?", (bid,)
        ).fetchone()
        tin = conn.execute(
            "SELECT COALESCE(SUM(amount),0) AS s FROM budget_transfer WHERE to_board_id=?",
            (bid,),
        ).fetchone()["s"]
        tout = conn.execute(
            "SELECT COALESCE(SUM(amount),0) AS s FROM budget_transfer WHERE from_board_id=?",
            (bid,),
        ).fetchone()["s"]
        moves = [
            row_dict(r)
            for r in conn.execute(
                "SELECT id, board_id, kind, delta, balance_after, ref, at "
                "FROM budget_movement WHERE board_id=? ORDER BY id ASC",
                (bid,),
            ).fetchall()
        ]
        accounts.append({
            "board_id": bid,
            "name": b["name"],
            "active": b["active"],
            "拓印": board_stamp(conn, bid),
            "余量": int(left),
            "上限": int(cap),
            "账袋": brow["bag_key"] if brow else "主袋",
            "账签": brow["bag_label"] if brow else "",
            "转入合计": int(tin),
            "转出合计": int(tout),
            "最近变动": moves,
        })

    transfers = [
        transfer_view(conn, r)
        for r in conn.execute("SELECT * FROM budget_transfer ORDER BY id ASC").fetchall()
    ]
    switches = []
    for r in conn.execute("SELECT * FROM board_switch ORDER BY id ASC").fetchall():
        s = row_dict(r)
        s["阶段"] = s.get("phase", "")  # 拓印视图统一用中文阶段名
        s["from拓印"] = board_stamp(conn, r["from_board_id"])
        s["to拓印"] = board_stamp(conn, r["to_board_id"])
        switches.append(s)

    return {
        "听法": mode,
        "听法名": MODE_NAMES[mode],
        "说明": MODE_DESCRIPTIONS[mode],
        "当前": {
            "board_id": cur_id,
            "拓印": board_stamp(conn, cur_id) if cur_id is not None else None,
        },
        "账": accounts,
        "转记": transfers,
        "切换拓印": switches,
        "守恒": {
            "两芯余量合计": total,
            "转记笔数": len(transfers),
            "说明": (
                "attached：切板不移动点数，两芯合计在切换前后恒定；"
                "merged：转记只在两芯间搬运，源清零目标增，合计同样守恒。"
            ),
        },
    }


def budget_view(conn: sqlite3.Connection, bid: int) -> dict:
    """单芯预算视图：严格只含当前板芯自己的账袋与流水。"""
    left, cap = th.get_budget(conn, bid)
    brow = conn.execute(
        "SELECT bag_key, bag_label FROM budget WHERE board_id=?", (bid,)
    ).fetchone()
    nrow = conn.execute("SELECT name FROM boards WHERE id=?", (bid,)).fetchone()
    mode = get_mode(conn)
    transfers = [
        transfer_view(conn, r)
        for r in conn.execute(
            "SELECT * FROM budget_transfer WHERE from_board_id=? OR to_board_id=? "
            "ORDER BY id ASC",
            (bid, bid),
        ).fetchall()
    ]
    moves = [
        row_dict(r)
        for r in conn.execute(
            "SELECT id, board_id, kind, delta, balance_after, ref, at "
            "FROM budget_movement WHERE board_id=? ORDER BY id DESC LIMIT 20",
            (bid,),
        ).fetchall()
    ]
    return {
        "板芯": bid,
        "板芯号": bid,
        "名称": nrow["name"] if nrow else "",
        "拓印": board_stamp(conn, bid),
        "余量": int(left),
        "上限": int(cap),
        "账袋": brow["bag_key"] if brow else "主袋",
        "账签": brow["bag_label"] if brow else "",
        "听法": mode,
        "听法名": MODE_NAMES[mode],
        "归属说明": MODE_DESCRIPTIONS[mode],
        "变动": list(reversed(moves)),
        "转记": transfers,
    }
