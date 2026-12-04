from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def migrate(conn: sqlite3.Connection) -> None:
    """对旧快照库做 additive 迁移：只加表/列，不删不改旧账。"""
    budget_cols = _table_columns(conn, "budget")
    if "bag_key" not in budget_cols:
        conn.execute("ALTER TABLE budget ADD COLUMN bag_key TEXT NOT NULL DEFAULT '主袋'")
    if "bag_label" not in budget_cols:
        conn.execute("ALTER TABLE budget ADD COLUMN bag_label TEXT NOT NULL DEFAULT ''")

    probe_cols = _table_columns(conn, "probes")
    if "baseline_celsius" not in probe_cols:
        conn.execute("ALTER TABLE probes ADD COLUMN baseline_celsius REAL NOT NULL DEFAULT 0")
        # 旧库没有基线：以当前温度为基线，温差从 0 起记（副芯壳温差因此记〇）
        conn.execute("UPDATE probes SET baseline_celsius = celsius WHERE baseline_celsius = 0")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        '''
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active TEXT NOT NULL DEFAULT '否'
        );
        CREATE TABLE IF NOT EXISTS probes (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          name TEXT NOT NULL,
          celsius REAL NOT NULL,
          baseline_celsius REAL NOT NULL DEFAULT 0,
          alive TEXT NOT NULL DEFAULT '是',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tier_state (
          board_id INTEGER PRIMARY KEY,
          tier TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS budget (
          board_id INTEGER PRIMARY KEY,
          points_left INTEGER NOT NULL,
          points_cap INTEGER NOT NULL,
          bag_key TEXT NOT NULL DEFAULT '主袋',
          bag_label TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS cool_state (
          board_id INTEGER PRIMARY KEY,
          remain_sec INTEGER NOT NULL,
          forced TEXT NOT NULL DEFAULT '否',
          fan TEXT NOT NULL DEFAULT '怠速'
        );
        CREATE TABLE IF NOT EXISTS rules (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          up_celsius REAL NOT NULL,
          down_celsius REAL NOT NULL,
          cool_seconds INTEGER NOT NULL,
          write_cost INTEGER NOT NULL,
          frozen TEXT NOT NULL DEFAULT '否'
        );
        CREATE TABLE IF NOT EXISTS write_log (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          result TEXT NOT NULL,
          tier_seen TEXT NOT NULL,
          budget_after INTEGER,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS load_log (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          delta_c REAL NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inflight (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          state TEXT NOT NULL,
          tier_at_start TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          detail TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verify_proj (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS store_kv (
          board_id INTEGER NOT NULL,
          key TEXT NOT NULL,
          value TEXT NOT NULL,
          PRIMARY KEY(board_id, key)
        );
        -- 全局设置：预算归属听法（一次只听一种，切换轮次不得翻听）
        CREATE TABLE IF NOT EXISTS app_setting (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL,
          at TEXT NOT NULL
        );
        -- 预算变动流水（对拍账）：种子/扣点/重置/合并转出转入 逐笔留痕
        CREATE TABLE IF NOT EXISTS budget_movement (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          delta INTEGER NOT NULL,
          balance_after INTEGER NOT NULL,
          ref TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        -- 视图合并听法下的跨芯转记（不可变）
        CREATE TABLE IF NOT EXISTS budget_transfer (
          id INTEGER PRIMARY KEY,
          from_board_id INTEGER NOT NULL,
          to_board_id INTEGER NOT NULL,
          amount INTEGER NOT NULL,
          mode TEXT NOT NULL,
          switch_id INTEGER,
          at TEXT NOT NULL
        );
        -- 切板芯拓印与半截切换意向：预备未确认 / 直接 / 已确认 / 已中止
        CREATE TABLE IF NOT EXISTS board_switch (
          id INTEGER PRIMARY KEY,
          from_board_id INTEGER,
          to_board_id INTEGER NOT NULL,
          phase TEXT NOT NULL,
          mode TEXT NOT NULL,
          from_left INTEGER,
          to_left_before INTEGER,
          to_left_after INTEGER,
          transfer_id INTEGER,
          note TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL,
          confirmed_at TEXT
        );
        '''
    )
    migrate(conn)
