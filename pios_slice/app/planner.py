"""Rule-based planner — honestly labelled, NOT an LLM.

Given a goal, it proposes concrete next actions using keyword rules plus
context from the user's own notes/tasks (via search). Every proposal is
stored as a PENDING approval; the planner never executes anything.
Roadmap: swap/augment with an LLM planner behind the same interface,
still gated by human approval.
"""
from __future__ import annotations

from datetime import date as _date

from .search import rank

_RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("job", "apply", "application", "interview", "resume", "career"),
     "Draft a tailored application checklist for this goal",
     "Job goals benefit from a per-application checklist before submitting."),
    (("learn", "study", "course", "prepare", "exam"),
     "Create a 7-day study plan with one topic per day",
     "Breaking learning into daily topics makes progress trackable."),
    (("build", "project", "ship", "develop", "code"),
     "Define the smallest demoable slice and its acceptance tests",
     "Shipping a thin slice first proves the idea before scope grows."),
    (("email", "message", "follow up", "follow-up", "contact"),
     "Draft the follow-up message for human review before sending",
     "Outbound messages always need human approval in PIOS."),
]


def propose(goal: str, notes: list[dict], tasks: list[dict]) -> list[dict]:
    """Return [{action, rationale}] proposals; caller persists as approvals."""
    proposals: list[dict] = []
    lowered = goal.lower()
    for keywords, action, rationale in _RULES:
        if any(k in lowered for k in keywords):
            proposals.append({"action": action, "rationale": rationale})

    docs = (
        [{"kind": "note", "id": n["id"], "title": n["title"], "text": n["body"]} for n in notes]
        + [{"kind": "task", "id": t["id"], "title": t["title"], "text": t["detail"]} for t in tasks]
    )
    related = rank(goal, docs)[:3]
    for hit in related:
        proposals.append({
            "action": f"Review related {hit['kind']} #{hit['id']}: {hit['title']}",
            "rationale": f"Matched your goal in memory search (score {hit['score']}).",
        })

    if not proposals:
        proposals.append({
            "action": "Break this goal into one concrete next task with a due date",
            "rationale": "No rule matched; a single dated next step is the safe default.",
        })
    proposals.append({
        "action": "Schedule a 25-minute focus block to start the first approved action",
        "rationale": "A small time-boxed start beats waiting for a perfect plan.",
    })
    return proposals


# -- daily plan: transparent priority scoring (rule-based, not an LLM) --
#
# Every open task gets an explainable score from three visible parts:
# due-date proximity, status, and tag weights. The daily plan only
# *ranks and warns* — it never creates, moves, or executes anything.

# Tag weights are deliberately small, fixed, and published here so the
# ranking is auditable. Unknown tags add a token weight; total capped.
TAG_WEIGHTS: dict[str, int] = {
    "urgent": 30,
    "deadline": 25,
    "important": 20,
    "interview": 18,
    "career": 15,
    "job": 15,
    "exam": 15,
    "health": 10,
    "finance": 10,
    "learning": 8,
}
UNKNOWN_TAG_WEIGHT = 3
TAG_SCORE_CAP = 30
STATUS_SCORES = {"doing": 20, "todo": 10}
OPEN_STATUSES = frozenset(STATUS_SCORES)
DEFAULT_CAPACITY = 5  # tasks due/overdue per day before overload warning
WIP_LIMIT = 3         # tasks "doing" at once before a focus warning


def _due_score(days_until: int | None) -> tuple[int, str, str]:
    """(score, bucket, reason) for a due date relative to today."""
    if days_until is None:
        return 8, "no_date", "no due date set"
    if days_until < 0:
        overdue = -days_until
        return (60 + min(overdue * 2, 20), "overdue",
                f"overdue by {overdue} day{'s' if overdue != 1 else ''}")
    if days_until == 0:
        return 55, "due_today", "due today"
    if days_until == 1:
        return 45, "upcoming", "due tomorrow"
    if days_until <= 3:
        return 35, "upcoming", f"due in {days_until} days"
    if days_until <= 7:
        return 25, "upcoming", f"due in {days_until} days"
    if days_until <= 14:
        return 12, "upcoming", f"due in {days_until} days"
    return 5, "upcoming", f"due in {days_until} days"


def score_task(task: dict, today: _date | None = None) -> dict:
    """Explainable priority score for one task.

    Returns the total plus its due/status/tag breakdown and plain-
    language reasons. Closed tasks (done/dropped) score 0.
    """
    today = today or _date.today()
    status = task.get("status", "todo")
    if status not in OPEN_STATUSES:
        return {"priority_score": 0, "bucket": "closed",
                "score_breakdown": {"due": 0, "status": 0, "tags": 0},
                "reasons": [f"closed ({status}) — not planned"]}

    due_raw = task.get("due_date")
    days_until = None
    if due_raw:
        try:
            days_until = (_date.fromisoformat(str(due_raw)) - today).days
        except ValueError:
            days_until = None  # unparseable stored date: treat as undated
    due_score, bucket, due_reason = _due_score(days_until)
    reasons = [due_reason]

    status_score = STATUS_SCORES[status]
    reasons.append("already in progress" if status == "doing" else "not started yet")

    tag_score = 0
    for tag in task.get("tags") or []:
        key = str(tag).strip().lower().lstrip("#")
        if not key:
            continue
        weight = TAG_WEIGHTS.get(key, UNKNOWN_TAG_WEIGHT)
        tag_score += weight
        reasons.append(f"tag '{key}' (+{weight})")
    if tag_score > TAG_SCORE_CAP:
        tag_score = TAG_SCORE_CAP
        reasons.append(f"tag score capped at {TAG_SCORE_CAP}")

    return {
        "priority_score": due_score + status_score + tag_score,
        "bucket": bucket,
        "score_breakdown": {"due": due_score, "status": status_score,
                            "tags": tag_score},
        "reasons": reasons,
    }


def approval_summary(approvals: list[dict]) -> dict:
    """Counts by decision state, plus the oldest pending proposal."""
    counts = {"pending": 0, "approved": 0, "rejected": 0}
    oldest_pending = None
    for approval in approvals:
        status = approval.get("status", "pending")
        if status in counts:
            counts[status] += 1
        if status == "pending":
            created = approval.get("created_at") or ""
            if oldest_pending is None or created < oldest_pending:
                oldest_pending = created
    return {**counts, "total": len(approvals),
            "oldest_pending_at": oldest_pending}


def daily_plan(tasks: list[dict], approvals: list[dict],
               today: _date | None = None,
               capacity: int = DEFAULT_CAPACITY,
               limit: int = 10) -> dict:
    """Ranked open tasks for today, with conflict/overload warnings.

    Read-only: nothing is created, moved, or executed. Ranking is
    deterministic — score desc, then earliest due date, then id.
    """
    today = today or _date.today()
    ranked = []
    for task in tasks:
        if task.get("status", "todo") not in OPEN_STATUSES:
            continue
        scored = score_task(task, today)
        ranked.append({
            "id": task["id"], "title": task["title"],
            "detail": task.get("detail", ""), "status": task["status"],
            "due_date": task.get("due_date"),
            "tags": list(task.get("tags") or []),
            "recurrence": task.get("recurrence") or "none",
            **scored,
        })
    ranked.sort(key=lambda t: (-t["priority_score"],
                               t["due_date"] or "9999-12-31", t["id"]))

    overdue = sum(1 for t in ranked if t["bucket"] == "overdue")
    due_today = sum(1 for t in ranked if t["bucket"] == "due_today")
    doing = sum(1 for t in ranked if t["status"] == "doing")
    warnings: list[dict] = []
    if overdue:
        warnings.append({
            "type": "overdue",
            "message": f"{overdue} task{'s are' if overdue != 1 else ' is'} "
                       "overdue — clear or reschedule before adding more.",
        })
    if overdue + due_today > capacity:
        warnings.append({
            "type": "overload",
            "message": f"{overdue + due_today} tasks are overdue or due today, "
                       f"above the daily capacity of {capacity}. "
                       "Defer the lowest-ranked ones or raise capacity.",
        })
    if doing > WIP_LIMIT:
        warnings.append({
            "type": "wip",
            "message": f"{doing} tasks are in progress at once (focus limit "
                       f"{WIP_LIMIT}) — finishing beats starting.",
        })

    return {
        "date": today.isoformat(),
        "capacity": capacity,
        "ranked": ranked[:limit],
        "warnings": warnings,
        "summary": {
            "open": len(ranked), "overdue": overdue,
            "due_today": due_today, "doing": doing,
            "no_date": sum(1 for t in ranked if t["bucket"] == "no_date"),
        },
        "approvals": approval_summary(approvals),
        "note": "Rule-based ranking (due date + status + tag weights), "
                "not an LLM. Read-only: nothing was created, moved, or "
                "executed; proposals still wait for human approval.",
    }
