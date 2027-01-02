"""Export / import of the local PIOS store as one JSON snapshot.

Local-first portability: back up your memory or move it to another
machine. Format v2 is ``{schema_version, exported_at, notes, tasks,
approvals, habits, journal_entries, goals, focus_sessions}``
(schemas in app/models.py): habits carry nested check-ins (archived
habits included), goals carry nested key results and task/habit
links, and the journal export is the whole journal. Schema v1
exports (notes/tasks/approvals only) still import unchanged.

Import rules, deliberately conservative:
- Payload is fully validated before anything is written (422 on a
  bad schema version or malformed item); the write itself is one
  transaction, so an import is all-or-nothing.
- Existing rows are never overwritten or deleted. Imported rows get
  fresh ids (export ids only identify rows *within* the payload, so
  goal links and focus task references can be remapped).
- Duplicates are skipped, not merged, against both the existing
  store and earlier items in the same payload: notes/tasks on
  (title, created_at), approvals on (goal, action, created_at),
  habits on (name, created_at), goals on (title, quarter,
  created_at), focus sessions on (started_at, label,
  planned_minutes). When an item has no created_at, its content
  fields stand in for the timestamp in the key. Journal entries
  de-dupe on entry_date alone — an existing date is never
  overwritten, even by different content.
- Children of a duplicate parent can still land where they are
  genuinely new: check-ins attach to the matched existing habit
  only for dates not already checked in, and key results / goal
  links are added to a matched existing goal only when not already
  present. Nothing already there is changed.
- Goal links resolve only through task/habit rows carried in the
  same payload (imported fresh, or matched to an existing duplicate).
  A link whose target is not in the payload — e.g. it pointed at a
  since-deleted task when exported — is skipped and reported as
  unresolvable, never pointed at a coincidental local id. Focus
  sessions whose task cannot be resolved import with task_id null;
  the label snapshot is preserved.
- A focus session exported while ``running`` imports as
  ``abandoned``, never as running: it is not live on this machine,
  and importing it as running would block new sessions and fake
  live state. ended_at/elapsed/counted stay exactly as exported
  (usually null — unknown, never invented).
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
    habits = []
    for habit in sorted(store.list_habits(include_archived=True),
                        key=lambda h: h["id"]):
        habits.append({
            **habit,
            "checkins": list(reversed(store.list_checkins(habit["id"]))),
        })
    goals = []
    for goal in sorted(store.list_goals(), key=lambda g: g["id"]):
        goals.append({
            **goal,
            "key_results": store.list_key_results(goal["id"]),
            "links": store.list_goal_links(goal["id"]),
        })
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notes": list(reversed(store.list_notes())),
        "tasks": list(reversed(store.list_tasks())),
        "approvals": list(reversed(store.list_approvals())),
        "habits": habits,
        # The whole journal, oldest first — not the recent-entries
        # page the journal list endpoint serves.
        "journal_entries": list(
            reversed(store.list_journal_entries(limit=None))),
        "goals": goals,
        "focus_sessions": list(reversed(store.list_focus_sessions())),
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


def _habit_key(name: str, description: str, target_per_week: int,
               created_at: str | None) -> tuple:
    return (_norm(name), created_at or ("content", description,
                                        target_per_week))


def _goal_key(title: str, quarter: str, description: str, status: str,
              created_at: str | None) -> tuple:
    return (_norm(title), quarter,
            created_at or ("content", description, status))


def _key_result_key(title: str, unit: str, start: float, current: float,
                    target: float, weight: float) -> tuple:
    return (_norm(title), unit, start, current, target, weight)


def _focus_key(started_at: str, label: str,
               planned_minutes: int) -> tuple:
    return (started_at, _norm(label), planned_minutes)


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
                      "tags": item.tags, "created_at": item.created_at,
                      "updated_at": item.updated_at})

    # Task/habit reference tokens let goal links and focus sessions
    # point at a payload row whether it imports fresh ("new", plan
    # index) or matches an existing row ("existing", local id).
    existing_tasks = {
        _task_key(t["title"], t["detail"], t["due_date"],
                  t["created_at"]): t["id"]
        for t in store.list_tasks()}
    seen_task_keys: dict[tuple, tuple] = {}
    task_tokens: dict[int, tuple] = {}
    tasks: list[dict] = []
    for item in payload.tasks:
        due = item.due_date.isoformat() if item.due_date else None
        key = _task_key(item.title, item.detail, due, item.created_at)
        if key in seen_task_keys:
            token = seen_task_keys[key]
            conflict("task", item.title, "duplicate")
        elif key in existing_tasks:
            token = ("task", "existing", existing_tasks[key])
            seen_task_keys[key] = token
            conflict("task", item.title, "duplicate")
        else:
            token = ("task", "new", len(tasks))
            seen_task_keys[key] = token
            tasks.append({"title": item.title, "detail": item.detail,
                          "status": item.status.value, "due_date": due,
                          "tags": item.tags,
                          "recurrence": item.recurrence.value,
                          "created_at": item.created_at,
                          "completed_at": item.completed_at,
                          "updated_at": item.updated_at})
        if item.id is not None:
            task_tokens.setdefault(item.id, token)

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

    existing_habits = {
        _habit_key(h["name"], h["description"], h["target_per_week"],
                   h["created_at"]): h
        for h in store.list_habits(include_archived=True)}
    habit_plan_by_key: dict[tuple, dict] = {}
    habit_tokens: dict[int, tuple] = {}
    habits: list[dict] = []
    checkins_received = 0
    checkins_imported = 0
    for item in payload.habits:
        key = _habit_key(item.name, item.description,
                         item.target_per_week, item.created_at)
        plan = habit_plan_by_key.get(key)
        if plan is not None:
            conflict("habit", item.name, "duplicate")
        elif key in existing_habits:
            existing = existing_habits[key]
            plan = {
                "existing_id": existing["id"], "name": item.name,
                "description": item.description,
                "target_per_week": item.target_per_week,
                "archived": item.archived,
                "created_at": item.created_at,
                "archived_at": item.archived_at,
                "checkins": [], "_index": len(habits),
                "_seen_dates": {c["checkin_date"] for c in
                                store.list_checkins(existing["id"])},
            }
            habit_plan_by_key[key] = plan
            habits.append(plan)
            conflict("habit", item.name, "duplicate")
        else:
            plan = {
                "existing_id": None, "name": item.name,
                "description": item.description,
                "target_per_week": item.target_per_week,
                "archived": item.archived,
                "created_at": item.created_at,
                "archived_at": item.archived_at,
                "checkins": [], "_index": len(habits),
                "_seen_dates": set(),
            }
            habit_plan_by_key[key] = plan
            habits.append(plan)
        if item.id is not None:
            token = (("habit", "existing", plan["existing_id"])
                     if plan["existing_id"] is not None
                     else ("habit", "new", plan["_index"]))
            habit_tokens.setdefault(item.id, token)
        for checkin in item.checkins:
            checkins_received += 1
            day = checkin.checkin_date.isoformat()
            if day in plan["_seen_dates"]:
                conflict("habit_checkin", f"{item.name} {day}",
                         "duplicate")
                continue
            plan["_seen_dates"].add(day)
            plan["checkins"].append({
                "checkin_date": day, "note": checkin.note,
                "created_at": checkin.created_at})
            checkins_imported += 1
    for plan in habits:
        plan.pop("_seen_dates", None)
        plan.pop("_index", None)

    seen_journal_dates = {e["entry_date"] for e in
                          store.list_journal_entries(limit=None)}
    journal_entries: list[dict] = []
    for item in payload.journal_entries:
        day = item.entry_date.isoformat()
        if day in seen_journal_dates:
            # One entry per date: the existing entry wins, always.
            conflict("journal_entry", day, "duplicate")
            continue
        seen_journal_dates.add(day)
        journal_entries.append({
            "entry_date": day, "mood": item.mood,
            "energy": item.energy, "gratitude": item.gratitude,
            "wins": item.wins, "tomorrow_focus": item.tomorrow_focus,
            "created_at": item.created_at,
            "updated_at": item.updated_at})

    existing_goals = {
        _goal_key(g["title"], g["quarter"], g["description"],
                  g["status"], g["created_at"]): g
        for g in store.list_goals()}
    goal_plan_by_key: dict[tuple, dict] = {}
    goals: list[dict] = []
    key_results_received = 0
    key_results_imported = 0
    links_received = 0
    links_imported = 0
    links_unresolvable = 0
    for item in payload.goals:
        key = _goal_key(item.title, item.quarter, item.description,
                        item.status, item.created_at)
        plan = goal_plan_by_key.get(key)
        if plan is not None:
            conflict("goal", item.title, "duplicate")
        elif key in existing_goals:
            existing = existing_goals[key]
            plan = {
                "existing_id": existing["id"], "title": item.title,
                "description": item.description,
                "quarter": item.quarter, "status": item.status,
                "created_at": item.created_at,
                "completed_at": item.completed_at,
                "key_results": [], "links": [],
                "_seen_krs": {
                    _key_result_key(k["title"], k["unit"],
                                    k["start_value"], k["current_value"],
                                    k["target_value"], k["weight"])
                    for k in store.list_key_results(existing["id"])},
                "_seen_links": {
                    (link["kind"], ("existing", link["ref_id"]))
                    for link in store.list_goal_links(existing["id"])},
            }
            goal_plan_by_key[key] = plan
            goals.append(plan)
            conflict("goal", item.title, "duplicate")
        else:
            plan = {
                "existing_id": None, "title": item.title,
                "description": item.description,
                "quarter": item.quarter, "status": item.status,
                "created_at": item.created_at,
                "completed_at": item.completed_at,
                "key_results": [], "links": [],
                "_seen_krs": set(), "_seen_links": set(),
            }
            goal_plan_by_key[key] = plan
            goals.append(plan)
        for kr in item.key_results:
            key_results_received += 1
            kr_key = _key_result_key(kr.title, kr.unit, kr.start_value,
                                     kr.current_value, kr.target_value,
                                     kr.weight)
            if kr_key in plan["_seen_krs"]:
                conflict("key_result", kr.title, "duplicate")
                continue
            plan["_seen_krs"].add(kr_key)
            plan["key_results"].append({
                "title": kr.title, "unit": kr.unit,
                "start_value": kr.start_value,
                "current_value": kr.current_value,
                "target_value": kr.target_value, "weight": kr.weight,
                "created_at": kr.created_at,
                "updated_at": kr.updated_at})
            key_results_imported += 1
        for link in item.links:
            links_received += 1
            token = (task_tokens.get(link.ref_id)
                     if link.kind == "task"
                     else habit_tokens.get(link.ref_id))
            if token is None:
                links_unresolvable += 1
                conflict("goal_link",
                         f"{item.title} -> {link.kind} {link.ref_id}",
                         "unresolvable_goal_link")
                continue
            # An existing link to the matched existing row counts as
            # already linked, whatever token form resolved to it.
            link_key = (link.kind,
                        ("existing", token[2])
                        if token[1] == "existing" else token)
            if link_key in plan["_seen_links"]:
                conflict("goal_link",
                         f"{item.title} -> {link.kind} {link.ref_id}",
                         "already_linked")
                continue
            plan["_seen_links"].add(link_key)
            plan["links"].append({
                "kind": link.kind, "ref_token": token,
                "created_at": link.created_at})
            links_imported += 1
    for plan in goals:
        plan.pop("_seen_krs", None)
        plan.pop("_seen_links", None)

    seen_focus = {_focus_key(f["started_at"], f["label"],
                             f["planned_minutes"])
                  for f in store.list_focus_sessions()}
    focus_sessions: list[dict] = []
    for item in payload.focus_sessions:
        key = _focus_key(item.started_at, item.label,
                         item.planned_minutes)
        if key in seen_focus:
            conflict("focus_session", item.label, "duplicate")
            continue
        seen_focus.add(key)
        focus_sessions.append({
            "task_token": (task_tokens.get(item.task_id)
                           if item.task_id is not None else None),
            "label": item.label,
            "planned_minutes": item.planned_minutes,
            # Never import as running (see module docstring).
            "status": ("abandoned" if item.status == "running"
                       else item.status),
            "started_at": item.started_at,
            "ended_at": item.ended_at,
            "elapsed_seconds": item.elapsed_seconds,
            "counted_minutes": item.counted_minutes})

    return {
        "notes": notes, "tasks": tasks, "approvals": approvals,
        "habits": habits, "journal_entries": journal_entries,
        "goals": goals, "focus_sessions": focus_sessions,
        "conflicts": conflicts,
        "skipped_non_pending": skipped_non_pending,
        "checkins_received": checkins_received,
        "checkins_imported": checkins_imported,
        "key_results_received": key_results_received,
        "key_results_imported": key_results_imported,
        "links_received": links_received,
        "links_imported": links_imported,
        "links_unresolvable": links_unresolvable,
    }


def run_import(store: Store, payload: ImportPayload,
               dry_run: bool = False) -> dict:
    """Preview (dry_run) or apply an import; same report either way."""
    plan = plan_import(store, payload)
    if not dry_run:
        store.import_batch(plan["notes"], plan["tasks"],
                           plan["approvals"], plan["habits"],
                           plan["journal_entries"], plan["goals"],
                           plan["focus_sessions"])

    def counts(received: int, imported: int,
               skipped_non_pending: int = 0,
               skipped_unresolvable: int = 0) -> dict:
        return {
            "received": received,
            "imported": imported,
            "skipped_duplicates": (received - imported
                                   - skipped_non_pending
                                   - skipped_unresolvable),
            "skipped_non_pending": skipped_non_pending,
            "skipped_unresolvable": skipped_unresolvable,
        }

    conflicts = plan["conflicts"]
    return {
        "dry_run": dry_run,
        "schema_version": payload.schema_version,
        "notes": counts(len(payload.notes), len(plan["notes"])),
        "tasks": counts(len(payload.tasks), len(plan["tasks"])),
        "approvals": counts(len(payload.approvals), len(plan["approvals"]),
                            plan["skipped_non_pending"]),
        "habits": counts(
            len(payload.habits),
            sum(1 for h in plan["habits"] if h["existing_id"] is None)),
        "habit_checkins": counts(plan["checkins_received"],
                                 plan["checkins_imported"]),
        "journal_entries": counts(len(payload.journal_entries),
                                  len(plan["journal_entries"])),
        "goals": counts(
            len(payload.goals),
            sum(1 for g in plan["goals"] if g["existing_id"] is None)),
        "key_results": counts(plan["key_results_received"],
                              plan["key_results_imported"]),
        "goal_links": counts(plan["links_received"],
                             plan["links_imported"],
                             skipped_unresolvable=plan["links_unresolvable"]),
        "focus_sessions": counts(len(payload.focus_sessions),
                                 len(plan["focus_sessions"])),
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
