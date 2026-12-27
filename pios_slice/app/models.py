"""Request/response schemas for the PIOS slice API."""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class TaskStatus(str, Enum):
    todo = "todo"
    doing = "doing"
    done = "done"
    dropped = "dropped"


def _clean_title(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("title must not be blank")
    return value


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=20)

    _title = field_validator("title")(_clean_title)

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, tags: list[str]) -> list[str]:
        cleaned = [tag.strip()[:50] for tag in tags if tag.strip()]
        return list(dict.fromkeys(cleaned))


class NoteOut(BaseModel):
    id: int
    title: str
    body: str
    tags: list[str]
    created_at: str


def _clean_tags(tags: list[str]) -> list[str]:
    cleaned = [tag.strip()[:50] for tag in tags if tag.strip()]
    return list(dict.fromkeys(cleaned))


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=5000)
    status: TaskStatus = TaskStatus.todo
    due_date: Optional[date] = Field(default=None, description="ISO date, e.g. 2026-12-29")
    # Tags feed the planner's published tag weights (see app/planner.py).
    tags: list[str] = Field(default_factory=list, max_length=20)

    _title = field_validator("title")(_clean_title)
    _tags = field_validator("tags")(_clean_tags)


class TaskUpdate(BaseModel):
    status: TaskStatus


class TaskOut(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: Optional[str]
    tags: list[str] = Field(default_factory=list)
    created_at: str


class SearchHit(BaseModel):
    kind: str  # "note" | "task"
    id: int
    title: str
    snippet: str
    score: float
    # Additive search breakdown (word TF-IDF + character n-grams +
    # local LSA embedding cosine; embedding is 0 on a tiny corpus).
    word_score: float = 0.0
    char_score: float = 0.0
    embedding_score: float = 0.0


class PlanRequest(BaseModel):
    goal: str = Field(min_length=3, max_length=500)

    @field_validator("goal")
    @classmethod
    def _clean_goal(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("goal must be at least 3 characters")
        return value


class ApprovalOut(BaseModel):
    id: int
    goal: str
    action: str
    rationale: str
    status: str  # pending | approved | rejected
    created_at: str


class PlanResponse(BaseModel):
    goal: str
    proposals: list[ApprovalOut]
    note: str = (
        "Proposals only. Nothing has been executed; each action waits for "
        "explicit human approval, and execution itself is roadmap, not built."
    )


class ScoreBreakdown(BaseModel):
    due: int
    status: int
    tags: int


class RankedTask(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: Optional[str]
    tags: list[str]
    priority_score: int
    bucket: str  # overdue | due_today | upcoming | no_date
    score_breakdown: ScoreBreakdown
    reasons: list[str]


class PlanWarning(BaseModel):
    type: str  # overdue | overload | wip
    message: str


class DailyPlanSummary(BaseModel):
    open: int
    overdue: int
    due_today: int
    doing: int
    no_date: int


class ApprovalSummary(BaseModel):
    pending: int
    approved: int
    rejected: int
    total: int
    oldest_pending_at: Optional[str]


class DailyPlanResponse(BaseModel):
    date: str
    capacity: int
    ranked: list[RankedTask]
    warnings: list[PlanWarning]
    summary: DailyPlanSummary
    approvals: ApprovalSummary
    note: str
