# -*- coding: utf-8 -*-
"""打印机管理器 - 任务持久化（SQLite）"""
from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

from ..config import CONFIG

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name   TEXT    NOT NULL,
    src_path    TEXT    DEFAULT '',
    pdf_path    TEXT    DEFAULT '',
    ext         TEXT    DEFAULT '',
    size        INTEGER DEFAULT 0,
    source      TEXT    DEFAULT 'local',
    source_ip   TEXT    DEFAULT '',
    printer     TEXT    DEFAULT '',
    copies      INTEGER DEFAULT 1,
    pages       TEXT    DEFAULT '',
    status      TEXT    DEFAULT 'queued',
    progress    INTEGER DEFAULT 0,
    message     TEXT    DEFAULT '',
    total_pages INTEGER DEFAULT 0,
    created_at  REAL    DEFAULT 0,
    started_at  REAL    DEFAULT 0,
    finished_at REAL    DEFAULT 0,
    notify_url  TEXT    DEFAULT '',
    notified    INTEGER DEFAULT 0,
    agent_key   TEXT    DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);
"""

# 老库升级：缺列就补
MIGRATIONS = {
    "notify_url": "TEXT DEFAULT ''",
    "notified": "INTEGER DEFAULT 0",
    "agent_key": "TEXT DEFAULT ''",
}

COLUMNS = [
    "id", "file_name", "src_path", "pdf_path", "ext", "size", "source", "source_ip",
    "printer", "copies", "pages", "status", "progress", "message", "total_pages",
    "created_at", "started_at", "finished_at", "notify_url", "notified", "agent_key",
]


class TaskStore:
    def __init__(self, db_path: str | None = None) -> None:
        self._lock = threading.RLock()
        self._path = str(db_path or CONFIG.db_path)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()

    def _migrate(self) -> None:
        try:
            cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(tasks)")}
            for name, ddl in MIGRATIONS.items():
                if name not in cols:
                    self._conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {ddl}")
        except Exception:
            pass

    # ------------------------------------------------------------ 写
    def add(self, **fields: Any) -> int:
        fields.setdefault("created_at", time.time())
        keys = [k for k in fields if k in COLUMNS]
        sql = f"INSERT INTO tasks ({','.join(keys)}) VALUES ({','.join('?' * len(keys))})"
        with self._lock:
            cur = self._conn.execute(sql, [fields[k] for k in keys])
            self._conn.commit()
            return int(cur.lastrowid)

    def update(self, job_id: int, **fields: Any) -> None:
        keys = [k for k in fields if k in COLUMNS and k != "id"]
        if not keys:
            return
        sets = ",".join(f"{k}=?" for k in keys)
        with self._lock:
            self._conn.execute(
                f"UPDATE tasks SET {sets} WHERE id=?", [fields[k] for k in keys] + [job_id]
            )
            self._conn.commit()

    def delete(self, job_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tasks WHERE id=?", (job_id,))
            self._conn.commit()

    def clear_finished(self) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM tasks WHERE status IN ('done','failed','cancelled')"
            )
            self._conn.commit()
            return cur.rowcount

    def purge_old(self, days: int) -> int:
        if days <= 0:
            return 0
        cutoff = time.time() - days * 86400
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM tasks WHERE finished_at>0 AND finished_at<? AND "
                "status IN ('done','failed','cancelled')",
                (cutoff,),
            )
            self._conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------ 读
    def get(self, job_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tasks WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list(self, limit: int = 300, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM tasks"
        args: list[Any] = []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(1) c FROM tasks GROUP BY status"
            ).fetchall()
        return {r["status"]: r["c"] for r in rows}

    def reset_unfinished(self) -> int:
        """启动时把上次残留的中间态任务标记为失败"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='failed', message='程序退出，任务中断' "
                "WHERE status IN ('queued','converting','printing')"
            )
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
