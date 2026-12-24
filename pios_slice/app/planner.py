"""Rule-based planner — honestly labelled, NOT an LLM.

Given a goal, it proposes concrete next actions using keyword rules plus
context from the user's own notes/tasks (via search). Every proposal is
stored as a PENDING approval; the planner never executes anything.
Roadmap: swap/augment with an LLM planner behind the same interface,
still gated by human approval.
"""
from __future__ import annotations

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
