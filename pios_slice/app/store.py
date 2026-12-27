"""SQLite storage layer (stdlib only, zero external services).

The database path comes from the PIOS_DB_PATH environment variable and
defaults to a local file, so personal data stays on the user's machine.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo',
    due_date TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal TEXT NOT NULL,
    action TEXT NOT NULL,
    rationale TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.environ.get("PIOS_DB_PATH", "pios_slice.db")
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        # Migration for databases created before task tags existed.
        columns = {row[1] for row in
                   self._conn.execute("PRAGMA table_info(tasks)")}
        if "tags" not in columns:
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'")
        self._conn.commit()

    # -- notes ---------------------------------------------------------
    def add_note(self, title: str, body: str, tags: list[str],
                 created_at: str | None = None) -> dict:
        cur = self._conn.execute(
            "INSERT INTO notes(title, body, tags, created_at) VALUES (?,?,?,?)",
            (title, body, json.dumps(tags), created_at or _now()),
        )
        self._conn.commit()
        return self.get_note(cur.lastrowid)

    def get_note(self, note_id: int) -> dict | None:
        row = self._conn.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        return self._note(row) if row else None

    def list_notes(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()
        return [self._note(r) for r in rows]

    def delete_note(self, note_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
        self._conn.commit()
        return cur.rowcount > 0

    @staticmethod
    def _note(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "body": row["body"],
            "tags": json.loads(row["tags"]), "created_at": row["created_at"],
        }

    # -- tasks ---------------------------------------------------------
    def add_task(self, title: str, detail: str, status: str,
                 due_date: str | None, tags: list[str] | None = None,
                 created_at: str | None = None) -> dict:
        cur = self._conn.execute(
            "INSERT INTO tasks(title, detail, status, due_date, tags, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (title, detail, status, due_date, json.dumps(tags or []),
             created_at or _now()),
        )
        self._conn.commit()
        return self.get_task(cur.lastrowid)

    def get_task(self, task_id: int) -> dict | None:
        row = self._conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._task(row) if row else None

    def list_tasks(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE status=? ORDER BY id DESC", (status,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
        return [self._task(r) for r in rows]

    @staticmethod
    def _task(row: sqlite3.Row) -> dict:
        task = dict(row)
        try:
            task["tags"] = json.loads(task.get("tags") or "[]")
        except (TypeError, ValueError):
            task["tags"] = []
        return task

    def set_task_status(self, task_id: int, status: str) -> dict | None:
        cur = self._conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
        self._conn.commit()
        return self.get_task(task_id) if cur.rowcount else None

    def delete_task(self, task_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # -- approvals -----------------------------------------------------
    def add_approval(self, goal: str, action: str, rationale: str,
                     created_at: str | None = None) -> dict:
        cur = self._conn.execute(
            "INSERT INTO approvals(goal, action, rationale, status, created_at) "
            "VALUES (?,?,?,'pending',?)",
            (goal, action, rationale, created_at or _now()),
        )
        self._conn.commit()
        return self.get_approval(cur.lastrowid)

    def get_approval(self, approval_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM approvals WHERE id=?", (approval_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_approvals(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status=? ORDER BY id DESC", (status,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM approvals ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def decide_approval(self, approval_id: int, decision: str) -> dict | None:
        """Mark pending approval approved/rejected. Never executes anything."""
        cur = self._conn.execute(
            "UPDATE approvals SET status=? WHERE id=? AND status='pending'",
            (decision, approval_id),
        )
        self._conn.commit()
        if cur.rowcount:
            return self.get_approval(approval_id)
        return None  # missing or already decided

    # -- bulk import -----------------------------------------------------
    def import_batch(self, notes: list[dict], tasks: list[dict],
                     approvals: list[dict]) -> None:
        """Insert imported rows in one transaction (all or nothing).

        Rows arrive pre-validated and de-duplicated (see
        app/portability.py); fresh ids are assigned here, existing rows
        are never touched, and approvals land as 'pending' only.
        """
        try:
            self._conn.executemany(
                "INSERT INTO notes(title, body, tags, created_at) "
                "VALUES (?,?,?,?)",
                [(n["title"], n["body"], json.dumps(n["tags"]),
                  n["created_at"] or _now()) for n in notes],
            )
            self._conn.executemany(
                "INSERT INTO tasks(title, detail, status, due_date, tags, "
                "created_at) VALUES (?,?,?,?,?,?)",
                [(t["title"], t["detail"], t["status"], t["due_date"],
                  json.dumps(t["tags"]), t["created_at"] or _now())
                 for t in tasks],
            )
            self._conn.executemany(
                "INSERT INTO approvals(goal, action, rationale, status, "
                "created_at) VALUES (?,?,?,'pending',?)",
                [(a["goal"], a["action"], a["rationale"],
                  a["created_at"] or _now()) for a in approvals],
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
