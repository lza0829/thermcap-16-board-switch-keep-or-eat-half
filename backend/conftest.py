"""Pytest 配置：把应用数据库指向每个测试独立的临时文件。

注意：必须在导入 app.main 之前设置 THERMCAP_DB，因为 config 在导入期读取它。
每个测试再通过 monkeypatch 把 app.db.DB_PATH 指到自己的临时库，
并调用 seed_if_empty() 重建夹具，保证用例之间完全隔离。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

_SESSION_DB_DIR = Path(tempfile.mkdtemp(prefix="tc-pytest-session-"))
os.environ.setdefault("THERMCAP_DB", str(_SESSION_DB_DIR / "session-seed.db"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.db as dbmod  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "thermcap-test.db"
    monkeypatch.setattr(dbmod, "DB_PATH", db_path)
    # app.db.connect() 读取的是 app.db 模块内的 DB_PATH 全局名
    seed_if_empty()
    with TestClient(app) as c:
        c.db_path = db_path  # type: ignore[attr-defined]
        yield c


@pytest.fixture()
def raw_conn(client):
    """返回一个直接读同一 SQLite 文件的连接（模拟进程重开后的外部读取）。"""
    import sqlite3

    conn = sqlite3.connect(client.db_path)  # type: ignore[attr-defined]
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def all_ints(obj):
    """递归收集 JSON 结构里的所有整数（用于断言某个数字没有泄露到视图里）。"""
    out: list[int] = []
    if isinstance(obj, bool):
        return out
    if isinstance(obj, int):
        out.append(obj)
    elif isinstance(obj, float):
        pass
    elif isinstance(obj, dict):
        for v in obj.values():
            out.extend(all_ints(v))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            out.extend(all_ints(v))
    return out
