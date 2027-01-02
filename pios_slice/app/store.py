"""SQLite storage layer (stdlib only, zero external services).

The database path comes from the PIOS_DB_PATH environment variable and
defaults to a local file, so personal data stays on the user's machine.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo',
    due_date TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    recurrence TEXT NOT NULL DEFAULT 'none',
    created_at TEXT NOT NULL,
    completed_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal TEXT NOT NULL,
    action TEXT NOT NULL,
    rationale TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS habits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    target_per_week INTEGER NOT NULL DEFAULT 7,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE TABLE IF NOT EXISTS habit_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id INTEGER NOT NULL,
    checkin_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(habit_id, checkin_date)
);
CREATE TABLE IF NOT EXISTS journal_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date TEXT NOT NULL UNIQUE,
    mood INTEGER,
    energy INTEGER,
    gratitude TEXT NOT NULL DEFAULT '[]',
    wins TEXT NOT NULL DEFAULT '[]',
    tomorrow_focus TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    quarter TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS key_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    start_value REAL NOT NULL DEFAULT 0,
    current_value REAL NOT NULL DEFAULT 0,
    target_value REAL NOT NULL,
    weight REAL NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goal_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(goal_id, kind, ref_id)
);
CREATE TABLE IF NOT EXISTS focus_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    label TEXT NOT NULL DEFAULT 'Focus session',
    planned_minutes INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    started_at TEXT NOT NULL,
    ended_at TEXT,
    elapsed_seconds INTEGER,
    counted_minutes REAL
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
        # Migrations for databases created before task tags /
        # recurrence / completion timestamps existed: add the columns
        # in place, existing rows keep working (tags '[]', recurrence
        # 'none', completed_at/decided_at NULL = date unknown, never
        # backfilled with an invented timestamp).
        columns = {row[1] for row in
                   self._conn.execute("PRAGMA table_info(tasks)")}
        if "tags" not in columns:
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'")
        if "recurrence" not in columns:
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN recurrence "
                "TEXT NOT NULL DEFAULT 'none'")
        if "completed_at" not in columns:
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN completed_at TEXT")
        if "updated_at" not in columns:
            # NULL = never edited through the API / unknown; the
            # edit time of a legacy task is never invented.
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN updated_at TEXT")
        note_columns = {row[1] for row in
                        self._conn.execute("PRAGMA table_info(notes)")}
        if "updated_at" not in note_columns:
            # NULL = never edited through the API / unknown; the
            # edit time of a legacy note is never invented.
            self._conn.execute(
                "ALTER TABLE notes ADD COLUMN updated_at TEXT")
        approval_columns = {row[1] for row in
                            self._conn.execute(
                                "PRAGMA table_info(approvals)")}
        if "decided_at" not in approval_columns:
            self._conn.execute(
                "ALTER TABLE approvals ADD COLUMN decided_at TEXT")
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

    def update_note(self, note_id: int, title: str | None = None,
                    body: str | None = None,
                    tags: list[str] | None = None) -> dict | None:
        """Partial edit: only the fields passed change. created_at
        is preserved; updated_at records this edit (UTC). Returns
        None when the note does not exist."""
        existing = self.get_note(note_id)
        if existing is None:
            return None
        self._conn.execute(
            "UPDATE notes SET title=?, body=?, tags=?, updated_at=? "
            "WHERE id=?",
            (existing["title"] if title is None else title,
             existing["body"] if body is None else body,
             json.dumps(existing["tags"] if tags is None else tags),
             _now(), note_id),
        )
        self._conn.commit()
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
        self._conn.commit()
        return cur.rowcount > 0

    @staticmethod
    def _note(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "body": row["body"],
            "tags": json.loads(row["tags"]), "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # -- tasks ---------------------------------------------------------
    def add_task(self, title: str, detail: str, status: str,
                 due_date: str | None, tags: list[str] | None = None,
                 created_at: str | None = None,
                 recurrence: str = "none",
                 completed_at: str | None = None) -> dict:
        created = created_at or _now()
        # A task created already-done was completed no later than its
        # creation record; imported tasks may carry their real
        # completed_at. Open/dropped tasks never carry one.
        if status != "done":
            completed_at = None
        elif completed_at is None:
            completed_at = created
        cur = self._conn.execute(
            "INSERT INTO tasks(title, detail, status, due_date, tags, "
            "recurrence, created_at, completed_at) VALUES (?,?,?,?,?,?,?,?)",
            (title, detail, status, due_date, json.dumps(tags or []),
             recurrence or "none", created, completed_at),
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
        task["recurrence"] = task.get("recurrence") or "none"
        task.setdefault("updated_at", None)
        return task

    def set_task_status(self, task_id: int, status: str,
                        completed_at: str | None = None) -> dict | None:
        """Move a task through its pipeline (status-only PATCH)."""
        return self.update_task(task_id, {"status": status},
                                completed_at=completed_at)

    def update_task(self, task_id: int, fields: dict,
                    completed_at: str | None = None) -> dict | None:
        """Partial edit: only the fields in ``fields`` change.

        ``created_at`` is preserved; ``updated_at`` records this
        edit (UTC). Completing an *open* (todo/doing) recurring
        task spawns its next occurrence — a fresh todo with the
        edited title/detail/tags/recurrence, due one interval
        after the edited due date (month-end clamped, see
        app/recurrence.py) — in the same transaction, returned as
        ``next_occurrence``. Marking an already-done or dropped
        task done spawns nothing, so a repeated PATCH can never
        duplicate occurrences. Raises ValueError, writing nothing,
        if the merged task would recur without a due date.
        Returns None when the task does not exist.
        """
        from .recurrence import next_due_date

        before = self.get_task(task_id)
        if before is None:
            return None
        merged = {**before, **fields}
        if (merged.get("recurrence") not in (None, "none")
                and not merged.get("due_date")):
            raise ValueError(
                "recurring tasks need a due_date to advance from")
        status = merged["status"]
        spawned_id = None
        # completed_at records when the task entered 'done'. It is
        # preserved on a repeated done PATCH (the completion date does
        # not move) and cleared if the task leaves done, so the weekly
        # review only ever counts a currently-done task in the week it
        # was actually completed.
        if status == "done":
            new_completed_at = (before.get("completed_at")
                                if before["status"] == "done"
                                else completed_at or _now())
        else:
            new_completed_at = None
        try:
            self._conn.execute(
                "UPDATE tasks SET title=?, detail=?, status=?, "
                "due_date=?, tags=?, recurrence=?, completed_at=?, "
                "updated_at=? WHERE id=?",
                (merged["title"], merged["detail"], status,
                 merged.get("due_date"), json.dumps(merged["tags"]),
                 merged.get("recurrence") or "none",
                 new_completed_at, _now(), task_id))
            if (status == "done"
                    and before["status"] in ("todo", "doing")
                    and merged.get("recurrence") not in (None, "none")):
                base = None
                if merged.get("due_date"):
                    try:
                        base = date.fromisoformat(str(merged["due_date"]))
                    except ValueError:
                        base = None
                # Recurring tasks require a due date at the API layer;
                # fall back to today for any legacy row without one.
                nxt = next_due_date(base or date.today(),
                                    before["recurrence"])
                if nxt is not None:
                    cur = self._conn.execute(
                        "INSERT INTO tasks(title, detail, status, due_date, "
                        "tags, recurrence, created_at, completed_at) "
                        "VALUES (?,?, 'todo', ?,?,?,?,NULL)",
                        (merged["title"], merged["detail"],
                         nxt.isoformat(), json.dumps(merged["tags"]),
                         merged["recurrence"], _now()),
                    )
                    spawned_id = cur.lastrowid
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        task = self.get_task(task_id)
        task["next_occurrence"] = (self.get_task(spawned_id)
                                   if spawned_id else None)
        return task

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

    def decide_approval(self, approval_id: int, decision: str,
                        decided_at: str | None = None) -> dict | None:
        """Mark pending approval approved/rejected, recording when.
        Never executes anything."""
        cur = self._conn.execute(
            "UPDATE approvals SET status=?, decided_at=? "
            "WHERE id=? AND status='pending'",
            (decision, decided_at or _now(), approval_id),
        )
        self._conn.commit()
        if cur.rowcount:
            return self.get_approval(approval_id)
        return None  # missing or already decided

    # -- focus sessions --------------------------------------------------
    # Pomodoro-style records (see app/focus.py for counting rules).
    # The server never ends a session by itself: a row is 'running'
    # from the user's start action until their complete/abandon
    # action, however long that takes. task_id is a plain reference
    # (no foreign key) and label snapshots the task title, so
    # deleting a task later does not erase focus history.
    def start_focus(self, task_id: int | None, label: str,
                    planned_minutes: int,
                    started_at: str | None = None) -> dict | None:
        """Start a session, or None if one is already running.

        One focus at a time: a second start while a session is
        running is refused (the API layer turns this into a 409)
        rather than silently abandoning or overlapping sessions.
        """
        if self.running_focus() is not None:
            return None
        cur = self._conn.execute(
            "INSERT INTO focus_sessions(task_id, label, planned_minutes, "
            "status, started_at) VALUES (?,?,?,'running',?)",
            (task_id, label, planned_minutes, started_at or _now()),
        )
        self._conn.commit()
        return self.get_focus(cur.lastrowid)

    def get_focus(self, session_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM focus_sessions WHERE id=?",
            (session_id,)).fetchone()
        return dict(row) if row else None

    def running_focus(self) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM focus_sessions WHERE status='running' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def list_focus_sessions(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM focus_sessions ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def end_focus(self, session_id: int, outcome: str,
                  ended_at: str | None = None) -> dict | None:
        """Close a running session as completed/abandoned.

        Records the real elapsed time and the counted minutes
        (actual, capped at planned — see app/focus.py). Returns
        None when the session is missing or already ended, so a
        repeated complete/abandon can never rewrite history.
        Completing a focus session does not change the linked
        task's status; that stays the user's separate decision.
        """
        from .focus import counted_minutes, elapsed_seconds

        session = self.get_focus(session_id)
        if session is None or session["status"] != "running":
            return None
        ended = ended_at or _now()
        elapsed = elapsed_seconds(session["started_at"], ended)
        cur = self._conn.execute(
            "UPDATE focus_sessions SET status=?, ended_at=?, "
            "elapsed_seconds=?, counted_minutes=? "
            "WHERE id=? AND status='running'",
            (outcome, ended, elapsed,
             counted_minutes(session["planned_minutes"], elapsed),
             session_id),
        )
        self._conn.commit()
        return self.get_focus(session_id) if cur.rowcount else None

    # -- habits ----------------------------------------------------------
    # Habits + daily check-ins (see app/habits.py for streak rules).
    # One check-in per habit per calendar date (UNIQUE constraint);
    # a duplicate check-in is refused, never double-counted.
    # Archiving is the soft stop (history kept, check-ins refused);
    # deleting a habit hard-deletes its check-ins with it.
    def add_habit(self, name: str, description: str = "",
                  target_per_week: int = 7,
                  created_at: str | None = None) -> dict:
        cur = self._conn.execute(
            "INSERT INTO habits(name, description, target_per_week, "
            "archived, created_at) VALUES (?,?,?,0,?)",
            (name, description, target_per_week, created_at or _now()),
        )
        self._conn.commit()
        return self.get_habit(cur.lastrowid)

    def get_habit(self, habit_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM habits WHERE id=?", (habit_id,)).fetchone()
        return self._habit(row) if row else None

    def list_habits(self, include_archived: bool = False) -> list[dict]:
        if include_archived:
            rows = self._conn.execute(
                "SELECT * FROM habits ORDER BY archived, id DESC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM habits WHERE archived=0 "
                "ORDER BY id DESC").fetchall()
        return [self._habit(r) for r in rows]

    @staticmethod
    def _habit(row: sqlite3.Row) -> dict:
        habit = dict(row)
        habit["archived"] = bool(habit.get("archived"))
        return habit

    def update_habit(self, habit_id: int, *,
                     name: str | None = None,
                     description: str | None = None,
                     target_per_week: int | None = None,
                     archived: bool | None = None) -> dict | None:
        habit = self.get_habit(habit_id)
        if habit is None:
            return None
        new_archived = habit["archived"] if archived is None else archived
        # archived_at records the latest archive action; unarchiving
        # clears it. Re-archiving keeps the original timestamp.
        if new_archived and not habit["archived"]:
            archived_at = _now()
        elif new_archived:
            archived_at = habit.get("archived_at")
        else:
            archived_at = None
        self._conn.execute(
            "UPDATE habits SET name=?, description=?, "
            "target_per_week=?, archived=?, archived_at=? WHERE id=?",
            (habit["name"] if name is None else name,
             habit["description"] if description is None else description,
             (habit["target_per_week"] if target_per_week is None
              else target_per_week),
             1 if new_archived else 0, archived_at, habit_id),
        )
        self._conn.commit()
        return self.get_habit(habit_id)

    def delete_habit(self, habit_id: int) -> bool:
        """Hard-delete a habit and all its check-ins (one transaction)."""
        if self.get_habit(habit_id) is None:
            return False
        try:
            self._conn.execute(
                "DELETE FROM habit_checkins WHERE habit_id=?", (habit_id,))
            self._conn.execute(
                "DELETE FROM habits WHERE id=?", (habit_id,))
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return True

    def add_checkin(self, habit_id: int, checkin_date: str,
                    note: str = "",
                    created_at: str | None = None) -> dict | None:
        """Record a check-in, or None if that date is already checked.

        The UNIQUE(habit_id, checkin_date) constraint is the guard;
        the API layer turns None into a 409 so a double-tap can
        never inflate a streak.
        """
        try:
            cur = self._conn.execute(
                "INSERT INTO habit_checkins(habit_id, checkin_date, "
                "note, created_at) VALUES (?,?,?,?)",
                (habit_id, checkin_date, note, created_at or _now()),
            )
            self._conn.commit()
        except sqlite3.IntegrityError:
            self._conn.rollback()
            return None
        return self.get_checkin(cur.lastrowid)

    def get_checkin(self, checkin_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM habit_checkins WHERE id=?",
            (checkin_id,)).fetchone()
        return dict(row) if row else None

    def list_checkins(self, habit_id: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM habit_checkins WHERE habit_id=? "
            "ORDER BY checkin_date DESC", (habit_id,)).fetchall()
        return [dict(r) for r in rows]

    def checkin_dates_by_habit(self) -> dict[int, list[date]]:
        """All check-in dates grouped by habit id (for streak stats)."""
        grouped: dict[int, list[date]] = {}
        for row in self._conn.execute(
                "SELECT habit_id, checkin_date FROM habit_checkins "
                "ORDER BY checkin_date"):
            try:
                day = date.fromisoformat(row["checkin_date"])
            except (TypeError, ValueError):
                continue  # never let a malformed legacy row crash stats
            grouped.setdefault(row["habit_id"], []).append(day)
        return grouped

    def delete_checkin(self, habit_id: int, checkin_date: str) -> bool:
        """Undo a check-in (the user correcting a mistaken tap)."""
        cur = self._conn.execute(
            "DELETE FROM habit_checkins WHERE habit_id=? "
            "AND checkin_date=?", (habit_id, checkin_date))
        self._conn.commit()
        return cur.rowcount > 0

    # -- journal ---------------------------------------------------------
    # Daily journal entries (see app/journal.py). One entry per
    # calendar date (UNIQUE entry_date); saving the same date again
    # updates that entry in place, preserving id and created_at —
    # a journal is edited during the day, not duplicated. Mood /
    # energy are nullable self-reports; nothing is inferred.
    def upsert_journal_entry(self, entry_date: str,
                             mood: int | None = None,
                             energy: int | None = None,
                             gratitude: list[str] | None = None,
                             wins: list[str] | None = None,
                             tomorrow_focus: str = "",
                             created_at: str | None = None) -> dict:
        now = created_at or _now()
        self._conn.execute(
            "INSERT INTO journal_entries(entry_date, mood, energy, "
            "gratitude, wins, tomorrow_focus, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(entry_date) DO UPDATE SET mood=excluded.mood, "
            "energy=excluded.energy, gratitude=excluded.gratitude, "
            "wins=excluded.wins, "
            "tomorrow_focus=excluded.tomorrow_focus, "
            "updated_at=excluded.updated_at",
            (entry_date, mood, energy, json.dumps(gratitude or []),
             json.dumps(wins or []), tomorrow_focus, now, now),
        )
        self._conn.commit()
        return self.get_journal_entry(entry_date)

    def get_journal_entry(self, entry_date: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM journal_entries WHERE entry_date=?",
            (entry_date,)).fetchone()
        return self._journal_entry(row) if row else None

    def list_journal_entries(self, limit: int | None = 30) -> list[dict]:
        """Most recent entries first; ``limit=None`` returns all of
        them (export needs the whole journal, not the recent page)."""
        if limit is None:
            rows = self._conn.execute(
                "SELECT * FROM journal_entries "
                "ORDER BY entry_date DESC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM journal_entries ORDER BY entry_date DESC "
                "LIMIT ?", (limit,)).fetchall()
        return [self._journal_entry(r) for r in rows]

    def delete_journal_entry(self, entry_date: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM journal_entries WHERE entry_date=?",
            (entry_date,))
        self._conn.commit()
        return cur.rowcount > 0

    @staticmethod
    def _journal_entry(row: sqlite3.Row) -> dict:
        entry = dict(row)
        for field in ("gratitude", "wins"):
            try:
                entry[field] = json.loads(entry.get(field) or "[]")
            except (TypeError, ValueError):
                entry[field] = []
        return entry


    # -- goals / OKRs ----------------------------------------------------
    # Quarterly goals with key results (see app/goals.py). Links to
    # tasks/habits are plain references (no foreign keys, same
    # pattern as focus task_id): deleting a task/habit leaves the
    # link row, which the API layer filters out of views rather
    # than crashing or inventing a title. Deleting a goal removes
    # its key results and links with it.
    def add_goal(self, title: str, description: str, quarter: str,
                 created_at: str | None = None) -> dict:
        cur = self._conn.execute(
            "INSERT INTO goals(title, description, quarter, status, "
            "created_at) VALUES (?,?,?,'active',?)",
            (title, description, quarter, created_at or _now()))
        self._conn.commit()
        return self.get_goal(cur.lastrowid)

    def get_goal(self, goal_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
        return dict(row) if row else None

    def list_goals(self, quarter: str | None = None,
                   status: str | None = None) -> list[dict]:
        query, params = "SELECT * FROM goals WHERE 1=1", []
        if quarter:
            query += " AND quarter=?"; params.append(quarter)
        if status:
            query += " AND status=?"; params.append(status)
        rows = self._conn.execute(
            query + " ORDER BY quarter DESC, id DESC", params).fetchall()
        return [dict(r) for r in rows]

    def update_goal(self, goal_id: int, *, title=None, description=None,
                    quarter=None, status=None) -> dict | None:
        goal = self.get_goal(goal_id)
        if goal is None:
            return None
        new_status = goal["status"] if status is None else status
        # completed_at records entering 'completed' (preserved on a
        # repeat), and clears when the goal leaves that status, so
        # it never claims a completion date for an active goal.
        if new_status == "completed":
            completed_at = (goal.get("completed_at")
                            if goal["status"] == "completed" else _now())
        else:
            completed_at = None
        self._conn.execute(
            "UPDATE goals SET title=?, description=?, quarter=?, "
            "status=?, completed_at=? WHERE id=?",
            (goal["title"] if title is None else title,
             goal["description"] if description is None else description,
             goal["quarter"] if quarter is None else quarter,
             new_status, completed_at, goal_id))
        self._conn.commit()
        return self.get_goal(goal_id)

    def delete_goal(self, goal_id: int) -> bool:
        if self.get_goal(goal_id) is None:
            return False
        try:
            self._conn.execute(
                "DELETE FROM key_results WHERE goal_id=?", (goal_id,))
            self._conn.execute(
                "DELETE FROM goal_links WHERE goal_id=?", (goal_id,))
            self._conn.execute("DELETE FROM goals WHERE id=?", (goal_id,))
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return True

    def add_key_result(self, goal_id: int, title: str, unit: str,
                       start_value: float, current_value: float,
                       target_value: float, weight: float = 1.0) -> dict:
        now = _now()
        cur = self._conn.execute(
            "INSERT INTO key_results(goal_id, title, unit, start_value, "
            "current_value, target_value, weight, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (goal_id, title, unit, start_value, current_value,
             target_value, weight, now, now))
        self._conn.commit()
        return self.get_key_result(cur.lastrowid)

    def get_key_result(self, kr_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM key_results WHERE id=?", (kr_id,)).fetchone()
        return dict(row) if row else None

    def list_key_results(self, goal_id: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM key_results WHERE goal_id=? ORDER BY id",
            (goal_id,)).fetchall()
        return [dict(r) for r in rows]

    def update_key_result(self, kr_id: int, *, title=None, unit=None,
                          start_value=None, current_value=None,
                          target_value=None, weight=None) -> dict | None:
        kr = self.get_key_result(kr_id)
        if kr is None:
            return None
        self._conn.execute(
            "UPDATE key_results SET title=?, unit=?, start_value=?, "
            "current_value=?, target_value=?, weight=?, updated_at=? "
            "WHERE id=?",
            (kr["title"] if title is None else title,
             kr["unit"] if unit is None else unit,
             kr["start_value"] if start_value is None else start_value,
             kr["current_value"] if current_value is None else current_value,
             kr["target_value"] if target_value is None else target_value,
             kr["weight"] if weight is None else weight,
             _now(), kr_id))
        self._conn.commit()
        return self.get_key_result(kr_id)

    def delete_key_result(self, kr_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM key_results WHERE id=?", (kr_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def add_goal_link(self, goal_id: int, kind: str,
                      ref_id: int) -> dict | None:
        """Link a task/habit, or None if already linked (UNIQUE)."""
        try:
            cur = self._conn.execute(
                "INSERT INTO goal_links(goal_id, kind, ref_id, "
                "created_at) VALUES (?,?,?,?)",
                (goal_id, kind, ref_id, _now()))
            self._conn.commit()
        except sqlite3.IntegrityError:
            self._conn.rollback()
            return None
        row = self._conn.execute(
            "SELECT * FROM goal_links WHERE id=?",
            (cur.lastrowid,)).fetchone()
        return dict(row)

    def list_goal_links(self, goal_id: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM goal_links WHERE goal_id=? ORDER BY id",
            (goal_id,)).fetchall()
        return [dict(r) for r in rows]

    def delete_goal_link(self, goal_id: int, kind: str,
                         ref_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM goal_links WHERE goal_id=? AND kind=? "
            "AND ref_id=?", (goal_id, kind, ref_id))
        self._conn.commit()
        return cur.rowcount > 0

    # -- bulk import -----------------------------------------------------
    def import_batch(self, notes: list[dict], tasks: list[dict],
                     approvals: list[dict],
                     habits: list[dict] | None = None,
                     journal_entries: list[dict] | None = None,
                     goals: list[dict] | None = None,
                     focus_sessions: list[dict] | None = None) -> None:
        """Insert imported rows in one transaction (all or nothing).

        Rows arrive pre-validated and de-duplicated (see
        app/portability.py); fresh ids are assigned here, existing rows
        are never overwritten or deleted, and approvals land as
        'pending' only. Habits/goals in the plan may carry an
        ``existing_id`` (a duplicate matched to a row already here):
        the row itself is not re-inserted, but its new check-ins /
        key results / links are. Goal-link and focus task references
        arrive as tokens — ``(kind, "existing", id)`` or
        ``(kind, "new", plan_index)`` — resolved here to the fresh
        ids assigned in this same transaction.
        """
        habits = habits or []
        journal_entries = journal_entries or []
        goals = goals or []
        focus_sessions = focus_sessions or []
        try:
            self._conn.executemany(
                "INSERT INTO notes(title, body, tags, created_at, "
                "updated_at) VALUES (?,?,?,?,?)",
                [(n["title"], n["body"], json.dumps(n["tags"]),
                  n["created_at"] or _now(),
                  n.get("updated_at")) for n in notes],
            )
            new_task_ids: list[int] = []
            for t in tasks:
                cur = self._conn.execute(
                    "INSERT INTO tasks(title, detail, status, due_date, "
                    "tags, recurrence, created_at, completed_at, "
                    "updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (t["title"], t["detail"], t["status"], t["due_date"],
                     json.dumps(t["tags"]),
                     t.get("recurrence") or "none",
                     t["created_at"] or _now(),
                     # Only a done task may carry a completion date;
                     # an older export without one stays unknown
                     # (NULL), never stamped with the import date.
                     t.get("completed_at")
                     if t["status"] == "done" else None,
                     t.get("updated_at")),
                )
                new_task_ids.append(cur.lastrowid)
            self._conn.executemany(
                "INSERT INTO approvals(goal, action, rationale, status, "
                "created_at) VALUES (?,?,?,'pending',?)",
                [(a["goal"], a["action"], a["rationale"],
                  a["created_at"] or _now()) for a in approvals],
            )
            new_habit_ids: list[int] = []
            for h in habits:
                if h.get("existing_id") is not None:
                    habit_id = h["existing_id"]
                else:
                    cur = self._conn.execute(
                        "INSERT INTO habits(name, description, "
                        "target_per_week, archived, created_at, "
                        "archived_at) VALUES (?,?,?,?,?,?)",
                        (h["name"], h["description"],
                         h["target_per_week"],
                         1 if h["archived"] else 0,
                         h["created_at"] or _now(),
                         # archived_at only ever describes an
                         # archived habit; unknown stays NULL.
                         h.get("archived_at") if h["archived"] else None),
                    )
                    habit_id = cur.lastrowid
                new_habit_ids.append(habit_id)
                self._conn.executemany(
                    "INSERT INTO habit_checkins(habit_id, "
                    "checkin_date, note, created_at) VALUES (?,?,?,?)",
                    [(habit_id, c["checkin_date"], c["note"],
                      c["created_at"] or _now())
                     for c in h.get("checkins", [])],
                )
            self._conn.executemany(
                "INSERT INTO journal_entries(entry_date, mood, energy, "
                "gratitude, wins, tomorrow_focus, created_at, "
                "updated_at) VALUES (?,?,?,?,?,?,?,?)",
                [(e["entry_date"], e["mood"], e["energy"],
                  json.dumps(e["gratitude"]), json.dumps(e["wins"]),
                  e["tomorrow_focus"],
                  e["created_at"] or _now(),
                  e.get("updated_at") or e["created_at"] or _now())
                 for e in journal_entries],
            )

            def resolve(token) -> int:
                _kind, where, value = token
                if where == "existing":
                    return value
                return (new_task_ids if _kind == "task"
                        else new_habit_ids)[value]

            for g in goals:
                if g.get("existing_id") is not None:
                    goal_id = g["existing_id"]
                else:
                    cur = self._conn.execute(
                        "INSERT INTO goals(title, description, quarter, "
                        "status, created_at, completed_at) "
                        "VALUES (?,?,?,?,?,?)",
                        (g["title"], g["description"], g["quarter"],
                         g["status"], g["created_at"] or _now(),
                         g.get("completed_at")
                         if g["status"] == "completed" else None),
                    )
                    goal_id = cur.lastrowid
                self._conn.executemany(
                    "INSERT INTO key_results(goal_id, title, unit, "
                    "start_value, current_value, target_value, weight, "
                    "created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    [(goal_id, k["title"], k["unit"], k["start_value"],
                      k["current_value"], k["target_value"],
                      k["weight"], k["created_at"] or _now(),
                      k.get("updated_at") or k["created_at"] or _now())
                     for k in g.get("key_results", [])],
                )
                self._conn.executemany(
                    "INSERT INTO goal_links(goal_id, kind, ref_id, "
                    "created_at) VALUES (?,?,?,?)",
                    [(goal_id, link["kind"], resolve(link["ref_token"]),
                      link["created_at"] or _now())
                     for link in g.get("links", [])],
                )
            self._conn.executemany(
                "INSERT INTO focus_sessions(task_id, label, "
                "planned_minutes, status, started_at, ended_at, "
                "elapsed_seconds, counted_minutes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                [((resolve(f["task_token"])
                   if f.get("task_token") else None),
                  f["label"], f["planned_minutes"], f["status"],
                  f["started_at"], f.get("ended_at"),
                  f.get("elapsed_seconds"), f.get("counted_minutes"))
                 for f in focus_sessions],
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
