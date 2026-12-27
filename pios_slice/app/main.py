"""PIOS killer slice API — personal memory + task assistant.

Status: in progress. Local-first demo slice of the PIOS vision:
notes/tasks memory, hybrid lexical + local LSA-embedding search,
rule-based planner whose proposals
wait for human approval, recurring tasks + reminders, weekly
review, knowledge graph over notes/tasks/tags, JSON
export/import for backup/portability. No external calls, no
connectors, no execution, no notifications sent.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from . import graph, planner, portability, recurrence, review
from .models import (
    ApprovalOut, DailyPlanResponse, ExportPayload, GraphResponse,
    ImportPayload,
    ImportResult, NoteCreate, NoteOut, PlanRequest, PlanResponse,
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
        """Move a task's status. Completing an open recurring task
        spawns its next occurrence, returned as next_occurrence."""
        task = db().set_task_status(task_id, payload.status.value)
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
        """Import an export snapshot. Never overwrites existing rows;
        duplicates are skipped, only pending approvals import (as
        pending), and ?dry_run=true previews counts/conflicts while
        writing nothing. Bad schema versions/items are 422."""
        return portability.run_import(db(), payload, dry_run=dry_run)

    return app


app = create_app()
