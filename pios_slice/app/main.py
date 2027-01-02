"""PIOS killer slice API — personal memory + task assistant.

Status: in progress. Local-first demo slice of the PIOS vision:
notes/tasks memory, hybrid lexical + local LSA-embedding search,
rule-based planner whose proposals
wait for human approval, recurring tasks + reminders, weekly
review, knowledge graph over notes/tasks/tags, Pomodoro-style
focus sessions, habit tracking with check-ins/streaks,
daily journal with mood/energy trend, quarterly goals/OKRs
with key-result progress, JSON
export/import for backup/portability. No
external calls, no connectors, no execution, no notifications
sent, no background timers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from . import (focus, goals, graph, habits, journal, planner,
               portability,
               recurrence, review)
from .models import (
    ApprovalOut, CheckinCreate, CheckinOut, DailyPlanResponse,
    ExportPayload, FocusSessionOut,
    FocusStart, FocusStatsResponse, GoalCreate, GoalLinkCreate,
    GoalLinkOut, GoalOut, GoalStatus, GoalUpdate, GraphResponse,
    HabitCreate,
    HabitOut, HabitUpdate, HabitsResponse,
    ImportPayload,
    ImportResult, JournalEntryCreate, JournalEntryOut,
    JournalTrendResponse, KeyResultCreate, KeyResultOut,
    KeyResultUpdate, NoteCreate, NoteOut, NoteUpdate, PlanRequest,
    PlanResponse,
    QuarterResponse,
    RemindersResponse, SearchHit, TaskCreate, TaskOut, TaskStatus,
    WeeklyReviewResponse,
    TaskUpdate, TaskUpdateOut,
)
from .search import rank
from .store import Store


def create_app(store: Store | None = None) -> FastAPI:
    app = FastAPI(
        title="PIOS Slice — Personal Memory + Task Assistant",
        version="0.1.0",
        description="In-progress demo slice of PIOS. Local-first; proposals "
                    "require human approval; nothing is executed automatically.",
    )
    app.state.store = store or Store()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    def db() -> Store:
        return app.state.store

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        """Minimal single-page demo UI (vanilla JS, no external assets)."""
        return FileResponse(Path(__file__).parent / "static" / "index.html",
                            media_type="text/html")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "pios-slice", "version": "0.1.0"}

    # -- notes ---------------------------------------------------------
    @app.post("/notes", response_model=NoteOut, status_code=201)
    def create_note(payload: NoteCreate) -> dict:
        return db().add_note(payload.title, payload.body, payload.tags)

    @app.get("/notes", response_model=list[NoteOut])
    def list_notes() -> list[dict]:
        return db().list_notes()

    @app.patch("/notes/{note_id}", response_model=NoteOut)
    def update_note(note_id: int, payload: NoteUpdate) -> dict:
        """Edit a note in place (partial: omitted fields keep their
        values). created_at is preserved; updated_at records the
        edit. An empty patch changes nothing, so it is a 422."""
        fields = payload.model_dump(exclude_unset=True)
        if not fields:
            raise HTTPException(
                422, "provide at least one of title, body, tags")
        note = db().update_note(note_id, **fields)
        if note is None:
            raise HTTPException(404, "note not found")
        return note

    @app.delete("/notes/{note_id}", status_code=204)
    def delete_note(note_id: int) -> None:
        if not db().delete_note(note_id):
            raise HTTPException(404, "note not found")

    # -- tasks ---------------------------------------------------------
    @app.post("/tasks", response_model=TaskOut, status_code=201)
    def create_task(payload: TaskCreate) -> dict:
        return db().add_task(payload.title, payload.detail,
                             payload.status.value,
                             payload.due_date.isoformat() if payload.due_date else None,
                             payload.tags,
                             recurrence=payload.recurrence.value)

    @app.get("/tasks", response_model=list[TaskOut])
    def list_tasks(status: TaskStatus | None = None) -> list[dict]:
        return db().list_tasks(status.value if status else None)

    @app.patch("/tasks/{task_id}", response_model=TaskUpdateOut)
    def update_task(task_id: int, payload: TaskUpdate) -> dict:
        """Edit a task in place and/or move its status (partial:
        omitted fields keep their values; due_date may be null to
        clear it). created_at is preserved; updated_at records
        the edit. Completing an open recurring task spawns its
        next occurrence, returned as next_occurrence. An empty
        patch, an explicit null for any field but due_date, or a
        merged recurrence without a due date is a 422."""
        fields = payload.model_dump(exclude_unset=True)
        if not fields:
            raise HTTPException(
                422, "provide at least one of title, detail, status, "
                     "due_date, tags, recurrence")
        for name, value in fields.items():
            if value is None and name != "due_date":
                raise HTTPException(422, f"{name} must not be null")
        if "status" in fields:
            fields["status"] = fields["status"].value
        if "recurrence" in fields:
            fields["recurrence"] = fields["recurrence"].value
        if fields.get("due_date") is not None:
            fields["due_date"] = fields["due_date"].isoformat()
        try:
            task = db().update_task(task_id, fields)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if task is None:
            raise HTTPException(404, "task not found")
        return task

    @app.get("/reminders", response_model=RemindersResponse)
    def list_reminders(
        within_days: int = Query(
            default=recurrence.DEFAULT_WITHIN_DAYS,
            ge=0, le=recurrence.MAX_WITHIN_DAYS),
        reminder_date: date | None = Query(default=None, alias="date"),
    ) -> dict:
        """Overdue + soon-due open tasks, most urgent first.

        Read-only: lists only, sends no notification."""
        return recurrence.reminders(db().list_tasks(),
                                    today=reminder_date,
                                    within_days=within_days)

    @app.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int) -> None:
        if not db().delete_task(task_id):
            raise HTTPException(404, "task not found")

    # -- search --------------------------------------------------------
    @app.get("/search", response_model=list[SearchHit])
    def search(q: str = Query(min_length=1),
               limit: int = Query(default=10, ge=1, le=50)) -> list[dict]:
        if not q.strip():
            raise HTTPException(422, "q must not be blank")
        docs = (
            [{"kind": "note", "id": n["id"], "title": n["title"],
              "text": n["body"] + " " + " ".join(n["tags"])} for n in db().list_notes()]
            + [{"kind": "task", "id": t["id"], "title": t["title"],
                "text": t["detail"] + " " + " ".join(t["tags"])}
               for t in db().list_tasks()]
        )
        return rank(q, docs)[:limit]

    # -- planner + approvals -------------------------------------------
    @app.get("/plan/today", response_model=DailyPlanResponse)
    def plan_today(
        plan_date: date | None = Query(default=None, alias="date"),
        capacity: int = Query(default=planner.DEFAULT_CAPACITY, ge=1, le=20),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> dict:
        """Ranked open tasks for the day. Read-only; executes nothing."""
        return planner.daily_plan(db().list_tasks(), db().list_approvals(),
                                  today=plan_date, capacity=capacity,
                                  limit=limit)

    @app.post("/plan", response_model=PlanResponse, status_code=201)
    def plan(payload: PlanRequest) -> dict:
        proposals = planner.propose(payload.goal, db().list_notes(), db().list_tasks())
        saved = [db().add_approval(payload.goal, p["action"], p["rationale"])
                 for p in proposals]
        return {"goal": payload.goal, "proposals": saved}

    @app.get("/approvals", response_model=list[ApprovalOut])
    def list_approvals(status: str | None = None) -> list[dict]:
        if status is not None and status not in {"pending", "approved", "rejected"}:
            raise HTTPException(422, "status must be pending, approved or rejected")
        return db().list_approvals(status)

    def _decide(approval_id: int, decision: str) -> dict:
        if db().get_approval(approval_id) is None:
            raise HTTPException(404, "approval not found")
        decided = db().decide_approval(approval_id, decision)
        if decided is None:
            raise HTTPException(409, "approval already decided")
        return decided

    @app.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
    def approve(approval_id: int) -> dict:
        # Approval only records the human decision. Execution is roadmap.
        return _decide(approval_id, "approved")

    @app.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
    def reject(approval_id: int) -> dict:
        return _decide(approval_id, "rejected")

    @app.get("/review/weekly", response_model=WeeklyReviewResponse)
    def review_weekly(
        review_date: date | None = Query(default=None, alias="date"),
        limit: int = Query(default=review.DEFAULT_PRIORITY_LIMIT,
                           ge=1, le=review.MAX_PRIORITY_LIMIT),
    ) -> dict:
        """Monday-Sunday review of the week containing ?date=.

        Completed/created/overdue-carried/approval decisions,
        derived highlights, per-day activity + streaks, and next
        week's planner-ranked priorities. Read-only, rule-based,
        from recorded timestamps only."""
        return review.weekly_review(db().list_notes(), db().list_tasks(),
                                    db().list_approvals(),
                                    reference=review_date, limit=limit)

    # -- knowledge graph -------------------------------------------------
    @app.get("/graph", response_model=GraphResponse)
    def knowledge_graph(
        threshold: float = Query(default=graph.DEFAULT_THRESHOLD,
                                 ge=0.0, le=1.0),
        limit: int = Query(default=graph.DEFAULT_LIMIT,
                           ge=1, le=graph.MAX_LIMIT),
    ) -> dict:
        """Derived graph over notes/tasks/tags. Read-only.

        Edges: tagged, shared_tag, similar (pairwise hybrid lexical
        + local LSA similarity at or above ?threshold=), and
        mentions (exact-title phrase or [[wikilink]]). ?limit= caps
        items to the most recent ones; truncation is reported."""
        return graph.build_graph(db().list_notes(), db().list_tasks(),
                                 threshold=threshold, limit=limit)

    # -- focus sessions --------------------------------------------------
    @app.post("/focus/start", response_model=FocusSessionOut,
              status_code=201)
    def focus_start(payload: FocusStart) -> dict:
        """Start a Pomodoro-style focus session (default 25 minutes).

        Optionally linked to an open task; the label snapshots the
        task title. One session at a time — starting while one is
        running is a 409, never a silent overlap/abandon. Starting
        does not change the task's status."""
        label = payload.label
        if payload.task_id is not None:
            task = db().get_task(payload.task_id)
            if task is None:
                raise HTTPException(404, "task not found")
            if task["status"] in ("done", "dropped"):
                raise HTTPException(
                    422, "cannot focus on a done or dropped task")
            label = label or task["title"]
        session = db().start_focus(payload.task_id,
                                   label or "Focus session",
                                   payload.minutes)
        if session is None:
            running = db().running_focus()
            raise HTTPException(
                409, "a focus session is already running"
                + (f" (id {running['id']})" if running else "")
                + "; complete or abandon it first")
        return focus.session_view(session)

    @app.get("/focus/current", response_model=FocusSessionOut | None)
    def focus_current() -> dict | None:
        """The running session (with elapsed/remaining as of now),
        or null. Read-only; an overdue session is reported, never
        auto-completed."""
        running = db().running_focus()
        return focus.session_view(running) if running else None

    def _end_focus(session_id: int, outcome: str) -> dict:
        if db().get_focus(session_id) is None:
            raise HTTPException(404, "focus session not found")
        ended = db().end_focus(session_id, outcome)
        if ended is None:
            raise HTTPException(409, "focus session already ended")
        return focus.session_view(ended)

    @app.post("/focus/{session_id}/complete",
              response_model=FocusSessionOut)
    def focus_complete(session_id: int) -> dict:
        """Record completion. Counted minutes are actual elapsed
        time capped at planned; the linked task is not marked done
        (that stays a separate user decision)."""
        return _end_focus(session_id, "completed")

    @app.post("/focus/{session_id}/abandon",
              response_model=FocusSessionOut)
    def focus_abandon(session_id: int) -> dict:
        """Record abandonment. Partial minutes are kept and reported
        separately in stats, not hidden and not counted as a
        completion."""
        return _end_focus(session_id, "abandoned")

    @app.get("/focus/stats", response_model=FocusStatsResponse)
    def focus_stats(
        stats_date: date | None = Query(default=None, alias="date"),
    ) -> dict:
        """Today + Monday-Sunday week focus stats by start date:
        sessions, completions, completion rate, focus/partial
        minutes. Read-only, from recorded sessions only."""
        return focus.focus_stats(db().list_focus_sessions(),
                                 reference=stats_date)


    # -- habits ----------------------------------------------------------
    def _habit_view(habit: dict, reference: date | None) -> dict:
        dates = db().checkin_dates_by_habit().get(habit["id"], [])
        return habits.habit_view(habit, dates, reference=reference)

    @app.post("/habits", response_model=HabitOut, status_code=201)
    def create_habit(payload: HabitCreate) -> dict:
        """Create a habit (target_per_week 1-7, default 7 = daily)."""
        habit = db().add_habit(payload.name, payload.description,
                               payload.target_per_week)
        return _habit_view(habit, None)

    @app.get("/habits", response_model=HabitsResponse)
    def list_habits(
        habits_date: date | None = Query(default=None, alias="date"),
        include_archived: bool = Query(default=False),
    ) -> dict:
        """Habits with streak/weekly stats as of ?date= (default
        today UTC), plus a summary over active habits. Archived
        habits are excluded unless ?include_archived=true."""
        reference = habits_date or datetime.now(timezone.utc).date()
        grouped = db().checkin_dates_by_habit()
        views = [habits.habit_view(h, grouped.get(h["id"], []),
                                   reference=reference)
                 for h in db().list_habits(include_archived)]
        return {"date": reference.isoformat(), "habits": views,
                "summary": habits.habits_summary(views),
                "note": habits.NOTE}

    @app.get("/habits/{habit_id}", response_model=HabitOut)
    def get_habit(habit_id: int,
                  habits_date: date | None = Query(default=None,
                                                   alias="date")) -> dict:
        habit = db().get_habit(habit_id)
        if habit is None:
            raise HTTPException(404, "habit not found")
        return _habit_view(habit, habits_date)

    @app.patch("/habits/{habit_id}", response_model=HabitOut)
    def update_habit(habit_id: int, payload: HabitUpdate) -> dict:
        """Rename/retarget a habit, or archive/unarchive it.
        Archiving keeps history and refuses new check-ins;
        deleting (DELETE) removes the habit and its check-ins."""
        habit = db().update_habit(
            habit_id, name=payload.name,
            description=payload.description,
            target_per_week=payload.target_per_week,
            archived=payload.archived)
        if habit is None:
            raise HTTPException(404, "habit not found")
        return _habit_view(habit, None)

    @app.delete("/habits/{habit_id}", status_code=204)
    def delete_habit(habit_id: int) -> None:
        if not db().delete_habit(habit_id):
            raise HTTPException(404, "habit not found")

    @app.post("/habits/{habit_id}/checkins",
              response_model=CheckinOut, status_code=201)
    def create_checkin(habit_id: int, payload: CheckinCreate) -> dict:
        """Check in for a calendar date (default today UTC; the UI
        sends its local date). Backfilling the past is allowed —
        the user is the source of truth — but more than one day in
        the future is a 422 (one day covers timezones ahead of
        UTC). One check-in per habit per date: a duplicate is a
        409, never double-counted. Archived habits refuse
        check-ins with a 409."""
        habit = db().get_habit(habit_id)
        if habit is None:
            raise HTTPException(404, "habit not found")
        if habit["archived"]:
            raise HTTPException(409, "habit is archived; unarchive "
                                     "it before checking in")
        today = datetime.now(timezone.utc).date()
        checkin_date = payload.checkin_date or today
        if checkin_date > today + timedelta(days=1):
            raise HTTPException(422, "check-in date is in the future")
        checkin = db().add_checkin(habit_id, checkin_date.isoformat(),
                                   payload.note.strip())
        if checkin is None:
            raise HTTPException(409, "already checked in for "
                                     f"{checkin_date.isoformat()}")
        return checkin

    @app.get("/habits/{habit_id}/checkins",
             response_model=list[CheckinOut])
    def list_checkins(habit_id: int) -> list[dict]:
        if db().get_habit(habit_id) is None:
            raise HTTPException(404, "habit not found")
        return db().list_checkins(habit_id)

    @app.delete("/habits/{habit_id}/checkins/{checkin_date}",
                status_code=204)
    def delete_checkin(habit_id: int, checkin_date: date) -> None:
        """Undo a check-in (correcting a mistaken tap)."""
        if db().get_habit(habit_id) is None:
            raise HTTPException(404, "habit not found")
        if not db().delete_checkin(habit_id, checkin_date.isoformat()):
            raise HTTPException(404, "check-in not found")

    # -- journal ---------------------------------------------------------
    @app.post("/journal", response_model=JournalEntryOut, status_code=201)
    def save_journal_entry(payload: JournalEntryCreate) -> dict:
        """Save the journal entry for a calendar date (default
        today UTC; the UI sends its local date). One entry per
        date: saving the same date again updates it in place.
        Mood/energy are self-reported 1-5 and may be blank.
        Backfilling the past is allowed; more than one day in the
        future is a 422 (one day covers timezones ahead of UTC)."""
        today = datetime.now(timezone.utc).date()
        entry_date = payload.entry_date or today
        if entry_date > today + timedelta(days=1):
            raise HTTPException(422, "journal date is in the future")
        return db().upsert_journal_entry(
            entry_date.isoformat(), mood=payload.mood,
            energy=payload.energy, gratitude=payload.gratitude,
            wins=payload.wins, tomorrow_focus=payload.tomorrow_focus)

    @app.get("/journal", response_model=list[JournalEntryOut])
    def list_journal_entries(
        limit: int = Query(default=30, ge=1, le=365),
    ) -> list[dict]:
        """Most recent journal entries first."""
        return db().list_journal_entries(limit)

    # Defined before /journal/{entry_date} so "trend" is not parsed
    # as a date.
    @app.get("/journal/trend", response_model=JournalTrendResponse)
    def journal_trend(
        trend_date: date | None = Query(default=None, alias="date"),
        weeks: int = Query(default=journal.DEFAULT_WEEKS, ge=1,
                           le=journal.MAX_WEEKS),
    ) -> dict:
        """Weekly mood/energy averages plus descriptive Pearson
        correlations with recorded focus minutes and habit
        check-ins over journalled days. Correlation is not
        causation; r is withheld below the minimum sample or
        without variation. Read-only."""
        return journal.journal_trend(
            db().list_journal_entries(limit=10000),
            db().list_focus_sessions(),
            db().checkin_dates_by_habit(),
            reference=trend_date, weeks=weeks)

    @app.get("/journal/{entry_date}", response_model=JournalEntryOut)
    def get_journal_entry(entry_date: date) -> dict:
        entry = db().get_journal_entry(entry_date.isoformat())
        if entry is None:
            raise HTTPException(404, "journal entry not found")
        return entry

    @app.delete("/journal/{entry_date}", status_code=204)
    def delete_journal_entry(entry_date: date) -> None:
        if not db().delete_journal_entry(entry_date.isoformat()):
            raise HTTPException(404, "journal entry not found")


    # -- goals / OKRs ----------------------------------------------------
    def _goal_view(goal: dict, reference: date | None = None) -> dict:
        links = db().list_goal_links(goal["id"])
        linked_tasks, linked_habits = [], []
        grouped = db().checkin_dates_by_habit()
        reference = reference or datetime.now(timezone.utc).date()
        week_start = reference - timedelta(days=reference.weekday())
        for link in links:
            if link["kind"] == "task":
                task = db().get_task(link["ref_id"])
                if task is not None:  # deleted tasks drop out of view
                    linked_tasks.append(task)
            elif link["kind"] == "habit":
                habit = db().get_habit(link["ref_id"])
                if habit is not None:
                    dates = grouped.get(habit["id"], [])
                    linked_habits.append({
                        "id": habit["id"], "name": habit["name"],
                        "archived": habit["archived"],
                        "this_week_checkins": sum(
                            1 for d in dates
                            if week_start <= d <= reference),
                        "target_per_week": habit["target_per_week"],
                    })
        return goals.goal_view(goal, db().list_key_results(goal["id"]),
                               linked_tasks, linked_habits)

    def _require_goal(goal_id: int) -> dict:
        goal = db().get_goal(goal_id)
        if goal is None:
            raise HTTPException(404, "goal not found")
        return goal

    @app.post("/goals", response_model=GoalOut, status_code=201)
    def create_goal(payload: GoalCreate) -> dict:
        """Create a quarterly goal (quarter defaults to the current
        calendar quarter). Progress starts null until key results
        are added — never a fabricated 0%."""
        quarter = payload.quarter or goals.quarter_of(
            datetime.now(timezone.utc).date())
        goal = db().add_goal(payload.title, payload.description, quarter)
        return _goal_view(goal)

    @app.get("/goals", response_model=list[GoalOut])
    def list_goals(quarter: str | None = None,
                   status: GoalStatus | None = None) -> list[dict]:
        if quarter is not None and goals.parse_quarter(
                quarter.strip().upper()) is None:
            raise HTTPException(422, "quarter must look like 2027-Q1")
        return [_goal_view(g) for g in db().list_goals(
            quarter.strip().upper() if quarter else None,
            status.value if status else None)]

    # Defined before /goals/{goal_id} so "quarter" is not an id.
    @app.get("/goals/quarter", response_model=QuarterResponse)
    def goals_quarter(
        quarter: str | None = None,
        quarter_date: date | None = Query(default=None, alias="date"),
    ) -> dict:
        """Quarterly view: that quarter's goals with progress, a
        status/progress summary, and calendar time elapsed as
        context. ?quarter=2027-Q1, or ?date= to resolve the
        quarter containing a date (default today). Read-only."""
        reference = quarter_date or datetime.now(timezone.utc).date()
        resolved = (quarter.strip().upper() if quarter
                    else goals.quarter_of(reference))
        if goals.parse_quarter(resolved) is None:
            raise HTTPException(422, "quarter must look like 2027-Q1")
        views = [_goal_view(g, reference)
                 for g in db().list_goals(quarter=resolved)]
        return goals.quarter_view(resolved, views, reference=reference)

    @app.get("/goals/{goal_id}", response_model=GoalOut)
    def get_goal(goal_id: int) -> dict:
        return _goal_view(_require_goal(goal_id))

    @app.patch("/goals/{goal_id}", response_model=GoalOut)
    def update_goal(goal_id: int, payload: GoalUpdate) -> dict:
        """Rename/move quarter/change status. Completing records
        completed_at; reopening clears it. 100% progress never
        auto-completes — status is a human decision."""
        _require_goal(goal_id)
        goal = db().update_goal(
            goal_id, title=payload.title,
            description=payload.description, quarter=payload.quarter,
            status=payload.status.value if payload.status else None)
        return _goal_view(goal)

    @app.delete("/goals/{goal_id}", status_code=204)
    def delete_goal(goal_id: int) -> None:
        if not db().delete_goal(goal_id):
            raise HTTPException(404, "goal not found")

    @app.post("/goals/{goal_id}/key-results",
              response_model=KeyResultOut, status_code=201)
    def create_key_result(goal_id: int,
                          payload: KeyResultCreate) -> dict:
        _require_goal(goal_id)
        kr = db().add_key_result(
            goal_id, payload.title, payload.unit, payload.start_value,
            payload.current_value, payload.target_value, payload.weight)
        return goals.kr_view(kr)

    @app.patch("/goals/{goal_id}/key-results/{kr_id}",
               response_model=KeyResultOut)
    def update_key_result(goal_id: int, kr_id: int,
                          payload: KeyResultUpdate) -> dict:
        """Update a key result — typically current_value as the
        metric moves. The merged start/target must still differ."""
        _require_goal(goal_id)
        kr = db().get_key_result(kr_id)
        if kr is None or kr["goal_id"] != goal_id:
            raise HTTPException(404, "key result not found")
        start = (kr["start_value"] if payload.start_value is None
                 else payload.start_value)
        target = (kr["target_value"] if payload.target_value is None
                  else payload.target_value)
        if target == start:
            raise HTTPException(
                422, "target_value must differ from start_value")
        updated = db().update_key_result(
            kr_id, title=payload.title, unit=payload.unit,
            start_value=payload.start_value,
            current_value=payload.current_value,
            target_value=payload.target_value, weight=payload.weight)
        return goals.kr_view(updated)

    @app.delete("/goals/{goal_id}/key-results/{kr_id}",
                status_code=204)
    def delete_key_result(goal_id: int, kr_id: int) -> None:
        _require_goal(goal_id)
        kr = db().get_key_result(kr_id)
        if kr is None or kr["goal_id"] != goal_id:
            raise HTTPException(404, "key result not found")
        db().delete_key_result(kr_id)

    @app.post("/goals/{goal_id}/links", response_model=GoalLinkOut,
              status_code=201)
    def create_goal_link(goal_id: int,
                         payload: GoalLinkCreate) -> dict:
        """Link a task or habit as supporting evidence. Links are
        shown beside the goal and never change its progress %.
        Duplicate link is a 409; missing task/habit is a 404."""
        _require_goal(goal_id)
        exists = (db().get_task(payload.ref_id) if payload.kind == "task"
                  else db().get_habit(payload.ref_id))
        if exists is None:
            raise HTTPException(404, f"{payload.kind} not found")
        link = db().add_goal_link(goal_id, payload.kind, payload.ref_id)
        if link is None:
            raise HTTPException(409, "already linked to this goal")
        return link

    @app.delete("/goals/{goal_id}/links/{kind}/{ref_id}",
                status_code=204)
    def delete_goal_link(goal_id: int, kind: str, ref_id: int) -> None:
        _require_goal(goal_id)
        if kind not in ("task", "habit"):
            raise HTTPException(422, "kind must be task or habit")
        if not db().delete_goal_link(goal_id, kind, ref_id):
            raise HTTPException(404, "link not found")

    # -- export / import -------------------------------------------------
    @app.get("/export", response_model=ExportPayload)
    def export_data() -> JSONResponse:
        """Download the whole local store as one JSON snapshot."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return JSONResponse(
            portability.build_export(db()),
            headers={"Content-Disposition":
                     f'attachment; filename="pios-export-{stamp}.json"'},
        )

    @app.post("/import", response_model=ImportResult)
    def import_data(payload: ImportPayload,
                    dry_run: bool = Query(default=False)) -> dict:
        """Import an export snapshot (schema v2, or a v1 backup).
        Never overwrites existing rows; duplicates are skipped, only
        pending approvals import (as pending), a running focus
        session imports as abandoned, and ?dry_run=true previews
        counts/conflicts while writing nothing. Bad schema
        versions/items are 422."""
        return portability.run_import(db(), payload, dry_run=dry_run)

    return app


app = create_app()
