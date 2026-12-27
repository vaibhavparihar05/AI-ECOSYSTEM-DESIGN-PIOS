"""Export / import of the local PIOS store as one JSON snapshot.

Local-first portability: back up your memory or move it to another
machine. Format v1 is ``{schema_version, exported_at, notes, tasks,
approvals}`` (schemas in app/models.py).

Import rules, deliberately conservative:
- Payload is fully validated before anything is written (422 on a bad
  schema version or malformed item); the write itself is one
  transaction, so an import is all-or-nothing.
- Existing rows are never overwritten or deleted. Imported rows get
  fresh ids (export ids are informational, for eyeballing only).
- Duplicates are skipped, not merged: notes/tasks de-dupe on
  (title, created_at), approvals on (goal, action, created_at) —
  against both the existing store and earlier items in the same
  payload. When an item has no created_at, its content fields stand
  in for the timestamp in the key.
- Only pending approvals import, and they import as pending. Decided
  (approved/rejected) approvals are skipped and reported: importing a
  decision would fabricate a human decision on this machine, and
  reviving a rejected proposal as pending would undo one.
- ``dry_run`` computes the exact same counts/conflicts and writes
  nothing, so the UI can preview before committing.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .models import EXPORT_SCHEMA_VERSION, ImportPayload
from .store import Store

MAX_CONFLICTS_REPORTED = 100


def build_export(store: Store) -> dict:
    """Snapshot the whole store, oldest first for a stable round-trip."""
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notes": list(reversed(store.list_notes())),
        "tasks": list(reversed(store.list_tasks())),
        "approvals": list(reversed(store.list_approvals())),
    }


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _note_key(title: str, body: str, created_at: str | None) -> tuple:
    return (_norm(title), created_at or ("body", body))


def _task_key(title: str, detail: str, due_date: str | None,
              created_at: str | None) -> tuple:
    return (_norm(title), created_at or ("detail", detail, due_date))


def _approval_key(goal: str, action: str, created_at: str | None) -> tuple:
    return (_norm(goal), _norm(action), created_at or ("no-ts",))


def plan_import(store: Store, payload: ImportPayload) -> dict:
    """Decide what would be imported/skipped. Pure read; writes nothing."""
    conflicts: list[dict] = []

    def conflict(kind: str, title: str, reason: str) -> None:
        conflicts.append({"kind": kind, "title": title, "reason": reason})

    seen_notes = {_note_key(n["title"], n["body"], n["created_at"])
                  for n in store.list_notes()}
    notes: list[dict] = []
    for item in payload.notes:
        key = _note_key(item.title, item.body, item.created_at)
        if key in seen_notes:
            conflict("note", item.title, "duplicate")
            continue
        seen_notes.add(key)
        notes.append({"title": item.title, "body": item.body,
                      "tags": item.tags, "created_at": item.created_at})

    seen_tasks = {_task_key(t["title"], t["detail"], t["due_date"],
                            t["created_at"]) for t in store.list_tasks()}
    tasks: list[dict] = []
    for item in payload.tasks:
        due = item.due_date.isoformat() if item.due_date else None
        key = _task_key(item.title, item.detail, due, item.created_at)
        if key in seen_tasks:
            conflict("task", item.title, "duplicate")
            continue
        seen_tasks.add(key)
        tasks.append({"title": item.title, "detail": item.detail,
                      "status": item.status.value, "due_date": due,
                      "tags": item.tags,
                      "recurrence": item.recurrence.value,
                      "created_at": item.created_at,
                      "completed_at": item.completed_at})

    seen_approvals = {_approval_key(a["goal"], a["action"], a["created_at"])
                      for a in store.list_approvals()}
    approvals: list[dict] = []
    skipped_non_pending = 0
    for item in payload.approvals:
        if item.status != "pending":
            skipped_non_pending += 1
            conflict("approval", item.action, "non_pending_approval")
            continue
        key = _approval_key(item.goal, item.action, item.created_at)
        if key in seen_approvals:
            conflict("approval", item.action, "duplicate")
            continue
        seen_approvals.add(key)
        approvals.append({"goal": item.goal, "action": item.action,
                          "rationale": item.rationale,
                          "created_at": item.created_at})

    return {
        "notes": notes, "tasks": tasks, "approvals": approvals,
        "conflicts": conflicts,
        "skipped_non_pending": skipped_non_pending,
    }


def run_import(store: Store, payload: ImportPayload,
               dry_run: bool = False) -> dict:
    """Preview (dry_run) or apply an import; same report either way."""
    plan = plan_import(store, payload)
    if not dry_run:
        store.import_batch(plan["notes"], plan["tasks"], plan["approvals"])

    def counts(received: int, imported: int,
               skipped_non_pending: int = 0) -> dict:
        return {
            "received": received,
            "imported": imported,
            "skipped_duplicates": received - imported - skipped_non_pending,
            "skipped_non_pending": skipped_non_pending,
        }

    conflicts = plan["conflicts"]
    return {
        "dry_run": dry_run,
        "schema_version": payload.schema_version,
        "notes": counts(len(payload.notes), len(plan["notes"])),
        "tasks": counts(len(payload.tasks), len(plan["tasks"])),
        "approvals": counts(len(payload.approvals), len(plan["approvals"]),
                            plan["skipped_non_pending"]),
        "conflicts": conflicts[:MAX_CONFLICTS_REPORTED],
        "conflicts_truncated": len(conflicts) > MAX_CONFLICTS_REPORTED,
        "note": (
            "Dry run: nothing was written. Re-send without dry_run to "
            "apply exactly this result."
            if dry_run else
            "Import applied. Existing rows were not modified; duplicates "
            "were skipped and only pending approvals were imported, as "
            "pending."
        ),
    }
