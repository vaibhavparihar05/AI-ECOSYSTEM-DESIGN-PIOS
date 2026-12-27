"""Weekly review — a read-only summary of one Monday-Sunday week.

Honestly labelled: this is rule-based aggregation over timestamps
actually recorded in the store (``created_at`` on notes/tasks/
approvals, ``completed_at`` on tasks, ``decided_at`` on approvals),
plus the planner's published priority scoring for next week's
priorities. It is not an LLM, and it invents nothing:

- There is no event log and no search-query log in this slice, so
  "highlights" are derived from the week's records (busiest day,
  top tags, completion vs creation, overdue carried, pending
  approvals) — search behaviour is never claimed or reconstructed.
- Done tasks / decided approvals with no recorded completion or
  decision date (legacy rows, older imports) are counted separately
  as unknown-date and excluded from the week's counts, never
  guessed into a week or stamped with today.
- It is a snapshot of current records: a task completed then
  reopened has its ``completed_at`` cleared and does not count as
  completed; deleted rows leave no trace to count.
- Activity/streak counts use the date part of the stored (UTC)
  timestamps, only up to the reference date.

Nothing here creates, moves, decides, or executes anything.
"""
from __future__ import annotations

from collections import Counter
from datetime import date as _date
from datetime import datetime, timedelta

from .planner import OPEN_STATUSES, approval_summary, score_task

DEFAULT_PRIORITY_LIMIT = 5
MAX_PRIORITY_LIMIT = 20
# Item lists are capped for payload sanity; summary counts are
# always the true totals and lists_truncated says when a cap hit.
MAX_LIST_ITEMS = 50


def _timestamp_date(raw) -> _date | None:
    """Date part of a stored ISO timestamp, or None if absent/bad."""
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return _date.fromisoformat(str(raw)[:10])
        except ValueError:
            return None


def _due_date(task: dict) -> _date | None:
    raw = task.get("due_date")
    if not raw:
        return None
    try:
        return _date.fromisoformat(str(raw))
    except ValueError:
        return None


def _in_week(day: _date | None, start: _date, end: _date) -> bool:
    return day is not None and start <= day <= end


def _streaks(event_days: set[_date], reference: _date) -> tuple[int, int]:
    """(current, longest) consecutive active-day runs up to reference.

    Current means the run ending exactly on the reference date —
    0 when that day has no recorded event, never rounded up from
    yesterday.
    """
    days = sorted(d for d in event_days if d <= reference)
    if not days:
        return 0, 0
    longest = run = 1
    for prev, cur in zip(days, days[1:]):
        run = run + 1 if cur == prev + timedelta(days=1) else 1
        longest = max(longest, run)
    if days[-1] != reference:
        return 0, longest
    current = 1
    day = reference
    while day - timedelta(days=1) in event_days:
        current += 1
        day -= timedelta(days=1)
    return current, longest


def weekly_review(notes: list[dict], tasks: list[dict],
                  approvals: list[dict],
                  reference: _date | None = None,
                  limit: int = DEFAULT_PRIORITY_LIMIT) -> dict:
    """Summarise the Monday-Sunday week containing ``reference``.

    ``limit`` caps next week's ranked priorities. Read-only and
    deterministic for a given store + reference date.
    """
    reference = reference or _date.today()
    week_start = reference - timedelta(days=reference.weekday())
    week_end = week_start + timedelta(days=6)
    next_start = week_end + timedelta(days=1)
    next_end = next_start + timedelta(days=6)

    def created_in_week(rows):
        return [r for r in rows
                if _in_week(_timestamp_date(r.get("created_at")),
                            week_start, week_end)]

    notes_created = sorted(created_in_week(notes),
                           key=lambda n: (n["created_at"], n["id"]))
    tasks_created = sorted(created_in_week(tasks),
                           key=lambda t: (t["created_at"], t["id"]))
    approvals_created = sorted(created_in_week(approvals),
                               key=lambda a: (a["created_at"], a["id"]))

    completed = sorted(
        (t for t in tasks
         if t.get("status") == "done"
         and _in_week(_timestamp_date(t.get("completed_at")),
                      week_start, week_end)),
        key=lambda t: (t["completed_at"], t["id"]))
    completed_unknown = sum(
        1 for t in tasks
        if t.get("status") == "done"
        and _timestamp_date(t.get("completed_at")) is None)

    # Carried into the week already overdue and still open now.
    overdue_carried = []
    for task in tasks:
        due = _due_date(task)
        if (task.get("status") in OPEN_STATUSES and due is not None
                and due < week_start):
            overdue_carried.append((due, task))
    overdue_carried.sort(key=lambda pair: (pair[0], pair[1]["id"]))

    def decided_in_week(status):
        return sorted(
            (a for a in approvals
             if a.get("status") == status
             and _in_week(_timestamp_date(a.get("decided_at")),
                          week_start, week_end)),
            key=lambda a: (a["decided_at"], a["id"]))

    approved = decided_in_week("approved")
    rejected = decided_in_week("rejected")
    decided_unknown = sum(
        1 for a in approvals
        if a.get("status") in ("approved", "rejected")
        and _timestamp_date(a.get("decided_at")) is None)
    queue = approval_summary(approvals)

    # -- activity per day + streaks, from recorded timestamps only --
    counters = {week_start + timedelta(days=i): Counter()
                for i in range(7)}
    event_days: set[_date] = set()

    def record(raw, field):
        day = _timestamp_date(raw)
        if day is None:
            return
        event_days.add(day)
        if day in counters:
            counters[day][field] += 1

    for note in notes:
        record(note.get("created_at"), "notes_created")
    for task in tasks:
        record(task.get("created_at"), "tasks_created")
        if task.get("status") == "done":
            record(task.get("completed_at"), "tasks_completed")
    for approval in approvals:
        record(approval.get("created_at"), "approvals_created")
        if approval.get("status") in ("approved", "rejected"):
            record(approval.get("decided_at"), "approvals_decided")

    fields = ("notes_created", "tasks_created", "tasks_completed",
              "approvals_created", "approvals_decided")
    days = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        counts = {f: counters[day][f] for f in fields}
        days.append({"date": day.isoformat(),
                     "weekday": day.strftime("%a"),
                     **counts, "total": sum(counts.values())})
    current_streak, longest_streak = _streaks(event_days, reference)

    # -- top tags across the week's created notes/tasks + completions --
    tag_counts: Counter = Counter()
    for row in notes_created + tasks_created + completed:
        seen = {str(t).strip().lower().lstrip("#")
                for t in row.get("tags") or [] if str(t).strip()}
        tag_counts.update(seen)
    top_tags = [{"tag": tag, "count": count}
                for tag, count in sorted(
                    tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]

    # -- next week priorities: planner scoring as of next Monday,
    #    for open tasks due by next Sunday (or undated) --
    priorities = []
    for task in tasks:
        if task.get("status") not in OPEN_STATUSES:
            continue
        due = _due_date(task)
        if due is not None and due > next_end:
            continue
        priorities.append({
            "id": task["id"], "title": task["title"],
            "detail": task.get("detail", ""), "status": task["status"],
            "due_date": task.get("due_date"),
            "tags": list(task.get("tags") or []),
            "recurrence": task.get("recurrence") or "none",
            **score_task(task, next_start),
        })
    priorities.sort(key=lambda t: (-t["priority_score"],
                                   t["due_date"] or "9999-12-31",
                                   t["id"]))
    priorities = priorities[:limit]

    # -- highlights: plain rules over the numbers above --
    highlights: list[str] = []
    if completed:
        highlights.append(
            f"Completed {len(completed)} task"
            f"{'s' if len(completed) != 1 else ''} this week"
            + (f", most recently '{completed[-1]['title']}'."
               if completed else "."))
    created_total = len(notes_created) + len(tasks_created)
    if created_total:
        highlights.append(
            f"Captured {len(notes_created)} note"
            f"{'s' if len(notes_created) != 1 else ''} and "
            f"{len(tasks_created)} task"
            f"{'s' if len(tasks_created) != 1 else ''} into memory.")
    if approved or rejected:
        highlights.append(
            f"Approval decisions: {len(approved)} approved, "
            f"{len(rejected)} rejected.")
    if top_tags:
        highlights.append(
            f"Top tag this week: '{top_tags[0]['tag']}' "
            f"({top_tags[0]['count']} item"
            f"{'s' if top_tags[0]['count'] != 1 else ''}).")
    busiest = max(days, key=lambda d: d["total"])
    if busiest["total"]:
        highlights.append(
            f"Busiest day: {busiest['weekday']} {busiest['date']} "
            f"({busiest['total']} recorded event"
            f"{'s' if busiest['total'] != 1 else ''}).")
    if overdue_carried:
        highlights.append(
            f"{len(overdue_carried)} overdue task"
            f"{'s were' if len(overdue_carried) != 1 else ' was'} "
            "carried into the week and "
            f"{'are' if len(overdue_carried) != 1 else 'is'} still open.")
    if queue["pending"]:
        highlights.append(
            f"{queue['pending']} proposal"
            f"{'s are' if queue['pending'] != 1 else ' is'} still "
            "waiting for your approval decision.")
    if priorities:
        highlights.append(
            f"Next week's top priority: '{priorities[0]['title']}' "
            f"(score {priorities[0]['priority_score']}).")
    if not highlights:
        highlights.append(
            "No recorded activity this week yet — add a note or task "
            "and it will show up here.")

    lists = [notes_created, tasks_created, approvals_created,
             completed, overdue_carried, approved, rejected]
    truncated = any(len(rows) > MAX_LIST_ITEMS for rows in lists)
    cap = MAX_LIST_ITEMS

    return {
        "date": reference.isoformat(),
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "summary": {
            "completed": len(completed),
            "notes_created": len(notes_created),
            "tasks_created": len(tasks_created),
            "approvals_created": len(approvals_created),
            "approvals_approved": len(approved),
            "approvals_rejected": len(rejected),
            "overdue_carried": len(overdue_carried),
            "open_tasks": sum(1 for t in tasks
                              if t.get("status") in OPEN_STATUSES),
            "pending_approvals": queue["pending"],
            "completed_unknown_date": completed_unknown,
            "decided_unknown_date": decided_unknown,
        },
        "completed_tasks": [{
            "id": t["id"], "title": t["title"],
            "due_date": t.get("due_date"),
            "tags": list(t.get("tags") or []),
            "recurrence": t.get("recurrence") or "none",
            "created_at": t["created_at"],
            "completed_at": t["completed_at"],
        } for t in completed[:cap]],
        "created": {
            "notes": [{"id": n["id"], "title": n["title"],
                       "tags": list(n.get("tags") or []),
                       "created_at": n["created_at"]}
                      for n in notes_created[:cap]],
            "tasks": [{"id": t["id"], "title": t["title"],
                       "status": t["status"],
                       "due_date": t.get("due_date"),
                       "tags": list(t.get("tags") or []),
                       "recurrence": t.get("recurrence") or "none",
                       "created_at": t["created_at"]}
                      for t in tasks_created[:cap]],
            "approvals": [{"id": a["id"], "goal": a["goal"],
                           "action": a["action"], "status": a["status"],
                           "created_at": a["created_at"]}
                          for a in approvals_created[:cap]],
        },
        "overdue_carried": [{
            "id": t["id"], "title": t["title"], "status": t["status"],
            "due_date": due.isoformat(),
            "tags": list(t.get("tags") or []),
            "recurrence": t.get("recurrence") or "none",
            "days_overdue": max((reference - due).days, 0),
        } for due, t in overdue_carried[:cap]],
        "approval_decisions": {
            "approved": [{
                "id": a["id"], "goal": a["goal"], "action": a["action"],
                "status": a["status"], "created_at": a["created_at"],
                "decided_at": a["decided_at"],
            } for a in approved[:cap]],
            "rejected": [{
                "id": a["id"], "goal": a["goal"], "action": a["action"],
                "status": a["status"], "created_at": a["created_at"],
                "decided_at": a["decided_at"],
            } for a in rejected[:cap]],
            "pending_total": queue["pending"],
            "oldest_pending_at": queue["oldest_pending_at"],
        },
        "highlights": highlights,
        "top_tags": top_tags,
        "activity": {
            "days": days,
            "active_days": sum(1 for d in days if d["total"]),
            "total_events": sum(d["total"] for d in days),
            "current_streak_days": current_streak,
            "longest_streak_days": longest_streak,
        },
        "next_week": {
            "week_start": next_start.isoformat(),
            "week_end": next_end.isoformat(),
            "priorities": priorities,
        },
        "lists_truncated": truncated,
        "note": "Rule-based weekly review from recorded timestamps "
                "only (created/completed/decided), not an LLM. No "
                "search history is logged, so highlights are derived "
                "from the week's records and planner scoring. "
                "Read-only: nothing was created, moved, decided, or "
                "executed.",
    }
