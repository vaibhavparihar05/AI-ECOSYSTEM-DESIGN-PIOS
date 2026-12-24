"""Request/response schemas for the PIOS slice API."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    todo = "todo"
    doing = "doing"
    done = "done"
    dropped = "dropped"


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list)


class NoteOut(BaseModel):
    id: int
    title: str
    body: str
    tags: list[str]
    created_at: str


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=5000)
    status: TaskStatus = TaskStatus.todo
    due_date: Optional[str] = Field(default=None, description="ISO date, e.g. 2026-12-29")


class TaskUpdate(BaseModel):
    status: TaskStatus


class TaskOut(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: Optional[str]
    created_at: str


class SearchHit(BaseModel):
    kind: str  # "note" | "task"
    id: int
    title: str
    snippet: str
    score: float


class PlanRequest(BaseModel):
    goal: str = Field(min_length=3, max_length=500)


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
