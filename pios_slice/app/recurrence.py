"""Recurring tasks + reminders — plain date arithmetic, no scheduler.

Recurrence is deliberately simple and honest: a task may repeat
``daily`` / ``weekly`` / ``monthly`` (or ``none``). Nothing runs in
the background and no notification is sent. When a human marks an
open recurring task ``done``, exactly one next occurrence is created
as a fresh ``todo`` due one interval after the *previous due date*
(not the completion date), so the cadence does not drift when a task
is finished early or late. Monthly advancement clamps to the end of
shorter months (31 Jan -> 28/29 Feb). If a task is completed very
late, the next occurrence may already be due or overdue — it then
shows up in reminders instead of being silently skipped.

``GET /reminders`` is the read side: open tasks that are overdue or
due within a window, most urgent first. It only lists; it never
creates, moves, or executes anything, and it sends no email/push —
notification channels are roadmap behind the usual consent gates.
"""
from __future__ import annotations

import calendar
from datetime import date as _date
from datetime import timedelta

RECURRENCES = ("none", "daily", "weekly", "monthly")
OPEN_STATUSES = frozenset({"todo", "doing"})
DEFAULT_WITHIN_DAYS = 7
MAX_WITHIN_DAYS = 90
# Days-until at or below this (but after today) counts as "due_soon".
DUE_SOON_DAYS = 2


def next_due_date(due: _date, recurrence: str) -> _date | None:
    """One interval after ``due``; ``None`` for non-recurring tasks.

    Monthly clamps to the target month's last day, so 31 Jan advances
    to 28 Feb (29 in a leap year) and 31 Oct to 30 Nov. Note the
    clamp is not sticky: the occurrence after 28 Feb is 28 Mar, not
    31 Mar — the stored due date is the only state kept.
    """
    if recurrence == "daily":
        return due + timedelta(days=1)
    if recurrence == "weekly":
        return due + timedelta(days=7)
    if recurrence == "monthly":
        year = due.year + (1 if due.month == 12 else 0)
        month = 1 if due.month == 12 else due.month + 1
        day = min(due.day, calendar.monthrange(year, month)[1])
        return _date(year, month, day)
    return None  # "none" (and anything unknown, defensively)


def urgency_for(days_until: int) -> str:
    """Reminder urgency bucket for a signed days-until-due value."""
    if days_until < 0:
        return "overdue"
    if days_until == 0:
        return "due_today"
    if days_until <= DUE_SOON_DAYS:
        return "due_soon"
    return "upcoming"


def _when_label(days_until: int) -> str:
    if days_until < 0:
        n = -days_until
        return f"overdue by {n} day{'s' if n != 1 else ''}"
    if days_until == 0:
        return "due today"
    if days_until == 1:
        return "due tomorrow"
    return f"due in {days_until} days"


def reminders(tasks: list[dict], today: _date | None = None,
              within_days: int = DEFAULT_WITHIN_DAYS) -> dict:
    """Overdue + soon-due open tasks, most urgent first. Read-only.

    Includes every overdue open task however old, plus open tasks due
    within ``within_days`` (inclusive). Closed (done/dropped) and
    undated tasks never appear. Ordering is deterministic: earliest
    due date first, then ``doing`` before ``todo`` at the same date,
    then id.
    """
    today = today or _date.today()
    horizon = today + timedelta(days=within_days)
    items: list[dict] = []
    for task in tasks:
        if task.get("status", "todo") not in OPEN_STATUSES:
            continue
        due_raw = task.get("due_date")
        if not due_raw:
            continue
        try:
            due = _date.fromisoformat(str(due_raw))
        except ValueError:
            continue  # unparseable stored date: cannot remind on it
        if due > horizon:
            continue
        days_until = (due - today).days
        items.append({
            "id": task["id"], "title": task["title"],
            "detail": task.get("detail", ""), "status": task["status"],
            "due_date": due.isoformat(),
            "tags": list(task.get("tags") or []),
            "recurrence": task.get("recurrence") or "none",
            "days_until": days_until,
            "urgency": urgency_for(days_until),
            "when": _when_label(days_until),
        })
    items.sort(key=lambda t: (t["due_date"],
                              0 if t["status"] == "doing" else 1,
                              t["id"]))
    summary = {"total": len(items), "overdue": 0, "due_today": 0,
               "due_soon": 0, "upcoming": 0}
    for item in items:
        summary[item["urgency"]] += 1
    return {
        "date": today.isoformat(),
        "within_days": within_days,
        "reminders": items,
        "summary": summary,
        "note": "Read-only list of overdue and soon-due open tasks. "
                "No notification was sent; email/push reminders are "
                "roadmap behind consent gates.",
    }
