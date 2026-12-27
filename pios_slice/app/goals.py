"""Goals / OKRs: quarterly objectives with measurable key results.

A goal belongs to a calendar quarter (``YYYY-Qn``) and carries key
results (KRs): a start value, a current value the user updates, a
target value, a unit, and a weight. KR progress is the fraction of
the start-to-target distance covered::

    (current - start) / (target - start)

which works for decreasing metrics too (start 80, target 70,
current 75 is 50%). Reported progress is capped at 0-100% so
overshoot or backsliding past the start cannot distort the goal
average; the raw values stay visible beside it. Goal progress is
the weight-weighted average of its KRs, and is ``null`` — never a
fabricated 0% — when the goal has no key results yet.

Tasks and habits can be linked to a goal as supporting evidence.
Their state (tasks done/total, habit check-ins this week vs
target) is reported beside the goal but deliberately does NOT
feed the progress percentage: finishing linked tasks is not the
same as moving the metric, and blending the two would invent
precision. The user moves KR current values; PIOS only does the
arithmetic. Reaching 100% does not auto-complete a goal either —
marking it completed/abandoned stays a human decision, recorded
with a timestamp.

Quarterly view: goals for one quarter with a summary (counts by
status, average progress over active goals that have KRs — null
when none do, key results at/above target). Time elapsed in the
quarter is reported as context next to average progress, labelled
as a calendar fact, not a judgement: progress behind elapsed time
is information, not a verdict, and nothing here nags or notifies.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$")

STATUSES = ("active", "completed", "abandoned")

NOTE = (
    "Goal progress is the weighted average of key-result "
    "progress, where each key result is (current - start) / "
    "(target - start), capped at 0-100%. A goal with no key "
    "results reports progress as null, not 0%. Linked tasks and "
    "habits are supporting evidence shown beside the goal; they "
    "do not change the percentage — only updating a key "
    "result's current value does. Reaching 100% does not "
    "auto-complete a goal. Quarter time elapsed is a calendar "
    "fact for context, not a judgement, and no reminder is sent."
)


def quarter_of(day: date) -> str:
    return f"{day.year}-Q{(day.month - 1) // 3 + 1}"


def parse_quarter(value: str) -> tuple[date, date] | None:
    """(first day, last day) of a 'YYYY-Qn' quarter, or None."""
    match = QUARTER_RE.match(value or "")
    if not match:
        return None
    year, quarter = int(match.group(1)), int(match.group(2))
    first_month = (quarter - 1) * 3 + 1
    start = date(year, first_month, 1)
    if quarter == 4:
        end = date(year, 12, 31)
    else:
        end = date(year, first_month + 3, 1).fromordinal(
            date(year, first_month + 3, 1).toordinal() - 1)
    return start, end


def kr_progress(kr: dict) -> float:
    """Capped 0-100 progress percent for one key result."""
    start = float(kr["start_value"])
    target = float(kr["target_value"])
    current = float(kr["current_value"])
    if target == start:  # guarded at the API layer; never divide by 0
        return 100.0 if current == target else 0.0
    raw = (current - start) / (target - start) * 100.0
    return round(min(100.0, max(0.0, raw)), 1)


def kr_view(kr: dict) -> dict:
    view = dict(kr)
    view["progress_percent"] = kr_progress(kr)
    view["target_reached"] = view["progress_percent"] >= 100.0
    return view


def goal_progress(krs: list[dict]) -> float | None:
    """Weighted average KR progress, or None with no KRs."""
    if not krs:
        return None
    total_weight = sum(float(k.get("weight") or 1) for k in krs)
    if total_weight <= 0:
        return None
    weighted = sum(kr_progress(k) * float(k.get("weight") or 1)
                   for k in krs)
    return round(weighted / total_weight, 1)


def goal_view(goal: dict, krs: list[dict],
              linked_tasks: list[dict],
              linked_habits: list[dict]) -> dict:
    """API view: goal + KRs + progress + linked evidence.

    ``linked_habits`` entries are pre-built summaries
    ({id, name, archived, this_week_checkins, target_per_week})
    so this module stays free of habit-streak logic.
    """
    kr_views = [kr_view(k) for k in krs]
    tasks_done = sum(1 for t in linked_tasks if t["status"] == "done")
    view = dict(goal)
    view.update({
        "key_results": kr_views,
        "progress_percent": goal_progress(krs),
        "key_results_total": len(kr_views),
        "key_results_reached": sum(
            1 for k in kr_views if k["target_reached"]),
        "linked_tasks": [
            {"id": t["id"], "title": t["title"], "status": t["status"],
             "due_date": t.get("due_date")} for t in linked_tasks],
        "linked_tasks_done": tasks_done,
        "linked_tasks_total": len(linked_tasks),
        "linked_habits": linked_habits,
    })
    return view


def quarter_view(quarter: str, views: list[dict],
                 reference: date | None = None) -> dict:
    """Quarterly roll-up over goal views for one quarter."""
    reference = reference or datetime.now(timezone.utc).date()
    bounds = parse_quarter(quarter)
    start, end = bounds if bounds else (reference, reference)
    total_days = (end - start).days + 1
    if reference < start:
        elapsed_days, state = 0, "upcoming"
    elif reference > end:
        elapsed_days, state = total_days, "ended"
    else:
        elapsed_days, state = (reference - start).days + 1, "current"
    active = [v for v in views if v["status"] == "active"]
    scored = [v["progress_percent"] for v in active
              if v["progress_percent"] is not None]
    return {
        "quarter": quarter,
        "quarter_start": start.isoformat(),
        "quarter_end": end.isoformat(),
        "state": state,
        "days_total": total_days,
        "days_elapsed": elapsed_days,
        "days_remaining": total_days - elapsed_days,
        "time_elapsed_percent": round(elapsed_days / total_days * 100, 1),
        "goals": views,
        "summary": {
            "total_goals": len(views),
            "active": len(active),
            "completed": sum(1 for v in views
                             if v["status"] == "completed"),
            "abandoned": sum(1 for v in views
                             if v["status"] == "abandoned"),
            "active_without_key_results": sum(
                1 for v in active if v["progress_percent"] is None),
            "average_active_progress_percent": (
                round(sum(scored) / len(scored), 1) if scored else None),
            "key_results_total": sum(v["key_results_total"]
                                     for v in views),
            "key_results_reached": sum(v["key_results_reached"]
                                       for v in views),
        },
        "note": NOTE,
    }
