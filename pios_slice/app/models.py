"""Request/response schemas for the PIOS slice API."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class TaskStatus(str, Enum):
    todo = "todo"
    doing = "doing"
    done = "done"
    dropped = "dropped"


class Recurrence(str, Enum):
    """How a task repeats. Completing an open recurring task spawns
    the next occurrence one interval after its due date (see
    app/recurrence.py); "none" is an ordinary one-off task."""

    none = "none"
    daily = "daily"
    weekly = "weekly"
    monthly = "monthly"


def _require_due_for_recurrence(recurrence, due_date):
    if recurrence is not Recurrence.none and due_date is None:
        raise ValueError(
            "recurring tasks need a due_date to advance from")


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


class NoteUpdate(BaseModel):
    """Partial update; omitted fields keep their current values.
    An empty patch is a 422 at the route, not a silent no-op."""

    title: Optional[str] = Field(default=None, min_length=1,
                                 max_length=200)
    body: Optional[str] = Field(default=None, max_length=20000)
    tags: Optional[list[str]] = Field(default=None, max_length=20)

    @field_validator("title")
    @classmethod
    def _clean_note_title(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _clean_title(value)

    @field_validator("tags")
    @classmethod
    def _clean_note_tags(cls, value: Optional[list[str]]):
        if value is None:
            return None
        cleaned = [tag.strip()[:50] for tag in value if tag.strip()]
        return list(dict.fromkeys(cleaned))


class NoteOut(BaseModel):
    id: int
    title: str
    body: str
    tags: list[str]
    created_at: str
    # Set on the first PATCH edit; null means never edited through
    # the API (or a legacy/imported row with no recorded edit) --
    # never backfilled with an invented timestamp.
    updated_at: Optional[str] = None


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
    recurrence: Recurrence = Recurrence.none

    _title = field_validator("title")(_clean_title)
    _tags = field_validator("tags")(_clean_tags)

    @model_validator(mode="after")
    def _recurrence_needs_due_date(self):
        _require_due_for_recurrence(self.recurrence, self.due_date)
        return self


class TaskUpdate(BaseModel):
    """Partial update; omitted fields keep their current values.
    ``due_date`` may be set to null to clear it; every other field
    must be a real value when present (explicit null is a 422 at
    the route). An empty patch is also a 422, not a silent no-op.
    The merged result must still satisfy recurrence-needs-due-date.
    """

    title: Optional[str] = Field(default=None, min_length=1,
                                 max_length=200)
    detail: Optional[str] = Field(default=None, max_length=5000)
    status: Optional[TaskStatus] = None
    due_date: Optional[date] = None
    tags: Optional[list[str]] = Field(default=None, max_length=20)
    recurrence: Optional[Recurrence] = None

    @field_validator("title")
    @classmethod
    def _clean_task_title(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _clean_title(value)

    @field_validator("tags")
    @classmethod
    def _clean_task_tags(cls, value: Optional[list[str]]):
        return None if value is None else _clean_tags(value)


class TaskOut(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: Optional[str]
    tags: list[str] = Field(default_factory=list)
    recurrence: Recurrence = Recurrence.none
    created_at: str
    # When the task entered 'done' (null while open/dropped, and null
    # for legacy/imported done tasks whose completion date is unknown
    # — never backfilled with an invented date).
    completed_at: Optional[str] = None
    # Set on the first PATCH edit; null means never edited through
    # the API (or a legacy/imported row with no recorded edit) --
    # never backfilled with an invented timestamp.
    updated_at: Optional[str] = None


class TaskUpdateOut(TaskOut):
    """PATCH /tasks/{id} result. When completing an open recurring
    task spawns its next occurrence, it is returned here (otherwise
    null — including re-marking an already-done task done, which
    never spawns twice)."""

    next_occurrence: Optional[TaskOut] = None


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
    decided_at: Optional[str] = None  # null while pending / unknown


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
    recurrence: Recurrence = Recurrence.none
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


# -- reminders -----------------------------------------------------------


class ReminderItem(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: str
    tags: list[str]
    recurrence: Recurrence = Recurrence.none
    days_until: int  # negative when overdue
    urgency: str  # overdue | due_today | due_soon | upcoming
    when: str  # plain-language label, e.g. "overdue by 2 days"


class ReminderSummary(BaseModel):
    total: int
    overdue: int
    due_today: int
    due_soon: int
    upcoming: int


class RemindersResponse(BaseModel):
    date: str
    within_days: int
    reminders: list[ReminderItem]
    summary: ReminderSummary
    note: str


# -- export / import -----------------------------------------------------
# Portability format: a plain JSON snapshot of the local store so the
# user can back up or move their memory between machines. Ids in an
# export are informational only; import always assigns fresh ids
# (remap) and never overwrites existing rows.
#
# Schema v2 (current export) covers the whole store: notes, tasks,
# approvals, habits (including archived, with nested check-ins),
# journal entries, goals (with nested key results and task/habit
# links), and focus sessions. Schema v1 exports (notes/tasks/
# approvals only, written by older builds) still import with exactly
# their original behaviour; a v1 payload carrying v2 kinds is a 422
# rather than silently importing or dropping them.

EXPORT_SCHEMA_VERSION = 2
SUPPORTED_IMPORT_SCHEMA_VERSIONS = (1, 2)
MAX_IMPORT_ITEMS = 5000


def _clean_created_at(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    # Raises ValueError (-> 422) on anything that is not ISO-8601.
    datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value


class ExportNote(BaseModel):
    id: int
    title: str
    body: str
    tags: list[str]
    created_at: str
    updated_at: Optional[str] = None


class ExportTask(BaseModel):
    id: int
    title: str
    detail: str
    status: TaskStatus
    due_date: Optional[str]
    tags: list[str]
    recurrence: Recurrence = Recurrence.none
    created_at: str
    completed_at: Optional[str] = None
    updated_at: Optional[str] = None


class ExportApproval(BaseModel):
    id: int
    goal: str
    action: str
    rationale: str
    status: str  # pending | approved | rejected
    created_at: str
    decided_at: Optional[str] = None


class ExportCheckin(BaseModel):
    id: int
    habit_id: int
    checkin_date: str
    note: str
    created_at: str


class ExportHabit(BaseModel):
    id: int
    name: str
    description: str
    target_per_week: int
    archived: bool
    created_at: str
    archived_at: Optional[str] = None
    checkins: list[ExportCheckin] = Field(default_factory=list)


class ExportJournalEntry(BaseModel):
    id: int
    entry_date: str
    mood: Optional[int] = None
    energy: Optional[int] = None
    gratitude: list[str] = Field(default_factory=list)
    wins: list[str] = Field(default_factory=list)
    tomorrow_focus: str = ""
    created_at: str
    updated_at: str


class ExportKeyResult(BaseModel):
    id: int
    goal_id: int
    title: str
    unit: str
    start_value: float
    current_value: float
    target_value: float
    weight: float
    created_at: str
    updated_at: str


class ExportGoalLink(BaseModel):
    id: int
    goal_id: int
    kind: str  # task | habit
    ref_id: int  # id in this export; remapped on import
    created_at: str


class ExportGoal(BaseModel):
    id: int
    title: str
    description: str
    quarter: str
    status: str  # active | completed | abandoned
    created_at: str
    completed_at: Optional[str] = None
    key_results: list[ExportKeyResult] = Field(default_factory=list)
    links: list[ExportGoalLink] = Field(default_factory=list)


class ExportFocusSession(BaseModel):
    id: int
    task_id: Optional[int] = None  # id in this export; remapped
    label: str
    planned_minutes: int
    status: str  # running | completed | abandoned
    started_at: str
    ended_at: Optional[str] = None
    elapsed_seconds: Optional[int] = None
    counted_minutes: Optional[float] = None


class ExportPayload(BaseModel):
    schema_version: int = EXPORT_SCHEMA_VERSION
    exported_at: str
    notes: list[ExportNote]
    tasks: list[ExportTask]
    approvals: list[ExportApproval]
    habits: list[ExportHabit] = Field(default_factory=list)
    journal_entries: list[ExportJournalEntry] = Field(
        default_factory=list)
    goals: list[ExportGoal] = Field(default_factory=list)
    focus_sessions: list[ExportFocusSession] = Field(
        default_factory=list)


class ImportNote(BaseModel):
    id: Optional[int] = None  # ignored on import; fresh id assigned
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    _title = field_validator("title")(_clean_title)
    _tags = field_validator("tags")(_clean_tags)
    _created = field_validator("created_at")(_clean_created_at)
    _updated = field_validator("updated_at")(_clean_created_at)


class ImportTask(BaseModel):
    id: Optional[int] = None  # ignored on import; fresh id assigned
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=5000)
    status: TaskStatus = TaskStatus.todo
    due_date: Optional[date] = None
    tags: list[str] = Field(default_factory=list, max_length=20)
    # Older exports have no recurrence field; they import as "none".
    recurrence: Recurrence = Recurrence.none
    created_at: Optional[str] = None
    # Older exports have no completed_at; a done task then imports
    # with completion date unknown (null), not the import date.
    completed_at: Optional[str] = None
    # Older exports have no updated_at; it imports as null (edit
    # time unknown), never stamped with the import date.
    updated_at: Optional[str] = None

    _title = field_validator("title")(_clean_title)
    _tags = field_validator("tags")(_clean_tags)
    _created = field_validator("created_at")(_clean_created_at)
    _completed = field_validator("completed_at")(_clean_created_at)
    _updated = field_validator("updated_at")(_clean_created_at)

    @model_validator(mode="after")
    def _recurrence_needs_due_date(self):
        _require_due_for_recurrence(self.recurrence, self.due_date)
        return self


class ImportApproval(BaseModel):
    id: Optional[int] = None  # ignored on import; fresh id assigned
    goal: str = Field(min_length=1, max_length=500)
    action: str = Field(min_length=1, max_length=2000)
    rationale: str = Field(default="", max_length=2000)
    # Only "pending" approvals are imported (as pending). Decided ones
    # are reported as skipped: importing them would either fabricate a
    # human decision on this machine or resurrect a rejected proposal.
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: Optional[str] = None
    decided_at: Optional[str] = None

    _goal = field_validator("goal")(_clean_title)
    _action = field_validator("action")(_clean_title)
    _created = field_validator("created_at")(_clean_created_at)
    _decided = field_validator("decided_at")(_clean_created_at)


def _clean_import_lines(lines: list[str]) -> list[str]:
    cleaned = [line.strip()[:200] for line in lines if line.strip()]
    return list(dict.fromkeys(cleaned))


def _clean_import_quarter(value: str) -> str:
    value = value.strip().upper()
    from .goals import parse_quarter
    if parse_quarter(value) is None:
        raise ValueError("quarter must look like 2027-Q1")
    return value


class ImportCheckin(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    habit_id: Optional[int] = None  # informational; parent decides
    checkin_date: date
    note: str = Field(default="", max_length=500)
    created_at: Optional[str] = None

    _created = field_validator("created_at")(_clean_created_at)


class ImportHabit(BaseModel):
    id: Optional[int] = None  # referenced by goal links; remapped
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    target_per_week: int = Field(default=7, ge=1, le=7)
    archived: bool = False
    created_at: Optional[str] = None
    archived_at: Optional[str] = None
    checkins: list[ImportCheckin] = Field(
        default_factory=list, max_length=MAX_IMPORT_ITEMS)

    _name = field_validator("name")(_clean_title)
    _created = field_validator("created_at")(_clean_created_at)
    _archived_at = field_validator("archived_at")(_clean_created_at)


class ImportJournalEntry(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    entry_date: date
    mood: Optional[int] = Field(default=None, ge=1, le=5)
    energy: Optional[int] = Field(default=None, ge=1, le=5)
    gratitude: list[str] = Field(default_factory=list, max_length=10)
    wins: list[str] = Field(default_factory=list, max_length=10)
    tomorrow_focus: str = Field(default="", max_length=500)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    _gratitude = field_validator("gratitude")(_clean_import_lines)
    _wins = field_validator("wins")(_clean_import_lines)
    _created = field_validator("created_at")(_clean_created_at)
    _updated = field_validator("updated_at")(_clean_created_at)

    @field_validator("tomorrow_focus")
    @classmethod
    def _clean_focus(cls, value: str) -> str:
        return value.strip()


class ImportKeyResult(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    goal_id: Optional[int] = None  # informational; parent decides
    title: str = Field(min_length=1, max_length=200)
    unit: str = Field(default="", max_length=50)
    start_value: float = 0
    current_value: float = 0
    target_value: float
    weight: float = Field(default=1.0, gt=0, le=100)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    _title = field_validator("title")(_clean_title)
    _created = field_validator("created_at")(_clean_created_at)
    _updated = field_validator("updated_at")(_clean_created_at)

    @model_validator(mode="after")
    def _target_differs_from_start(self):
        if self.target_value == self.start_value:
            raise ValueError(
                "target_value must differ from start_value, "
                "otherwise progress is undefined")
        return self


class ImportGoalLink(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    goal_id: Optional[int] = None  # informational; parent decides
    kind: Literal["task", "habit"]
    # Id of a task/habit *in this payload*; remapped to the imported
    # or duplicate-matched existing row. Unresolvable links are
    # skipped and reported, never pointed at a coincidental local id.
    ref_id: int = Field(ge=1)
    created_at: Optional[str] = None

    _created = field_validator("created_at")(_clean_created_at)


class ImportGoal(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    quarter: str
    status: Literal["active", "completed", "abandoned"] = "active"
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    key_results: list[ImportKeyResult] = Field(
        default_factory=list, max_length=MAX_IMPORT_ITEMS)
    links: list[ImportGoalLink] = Field(
        default_factory=list, max_length=MAX_IMPORT_ITEMS)

    _title = field_validator("title")(_clean_title)
    _quarter = field_validator("quarter")(_clean_import_quarter)
    _created = field_validator("created_at")(_clean_created_at)
    _completed = field_validator("completed_at")(_clean_created_at)


class ImportFocusSession(BaseModel):
    id: Optional[int] = None  # ignored; fresh id assigned
    task_id: Optional[int] = Field(default=None, ge=1)
    label: str = Field(default="Focus session", max_length=200)
    planned_minutes: int = Field(ge=1, le=180)
    status: Literal["running", "completed", "abandoned"]
    started_at: str
    ended_at: Optional[str] = None
    elapsed_seconds: Optional[int] = Field(default=None, ge=0)
    counted_minutes: Optional[float] = Field(default=None, ge=0)

    _started = field_validator("started_at")(_clean_created_at)
    _ended = field_validator("ended_at")(_clean_created_at)

    @field_validator("label")
    @classmethod
    def _clean_label(cls, value: str) -> str:
        return value.strip() or "Focus session"

    @field_validator("started_at")
    @classmethod
    def _started_required(cls, value: Optional[str]) -> str:
        if not value:
            raise ValueError("started_at must not be blank")
        return value

    @model_validator(mode="after")
    def _ended_not_before_started(self):
        if self.ended_at:
            started = datetime.fromisoformat(
                self.started_at.replace("Z", "+00:00"))
            ended = datetime.fromisoformat(
                self.ended_at.replace("Z", "+00:00"))
            # Compare only when both carry (or both lack) an offset;
            # mixed forms are left as recorded rather than guessed.
            if (started.tzinfo is None) == (ended.tzinfo is None) \
                    and ended < started:
                raise ValueError("ended_at is before started_at")
        return self


class ImportPayload(BaseModel):
    schema_version: int
    exported_at: Optional[str] = None
    notes: list[ImportNote] = Field(default_factory=list,
                                     max_length=MAX_IMPORT_ITEMS)
    tasks: list[ImportTask] = Field(default_factory=list,
                                     max_length=MAX_IMPORT_ITEMS)
    approvals: list[ImportApproval] = Field(default_factory=list,
                                             max_length=MAX_IMPORT_ITEMS)
    habits: list[ImportHabit] = Field(default_factory=list,
                                       max_length=MAX_IMPORT_ITEMS)
    journal_entries: list[ImportJournalEntry] = Field(
        default_factory=list, max_length=MAX_IMPORT_ITEMS)
    goals: list[ImportGoal] = Field(default_factory=list,
                                     max_length=MAX_IMPORT_ITEMS)
    focus_sessions: list[ImportFocusSession] = Field(
        default_factory=list, max_length=MAX_IMPORT_ITEMS)

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value not in SUPPORTED_IMPORT_SCHEMA_VERSIONS:
            raise ValueError(
                f"unsupported schema_version {value}; "
                f"this build reads versions "
                f"{' and '.join(map(str, SUPPORTED_IMPORT_SCHEMA_VERSIONS))}")
        return value

    @model_validator(mode="after")
    def _v1_carries_no_v2_kinds(self):
        if self.schema_version == 1 and (
                self.habits or self.journal_entries or self.goals
                or self.focus_sessions):
            raise ValueError(
                "schema_version 1 backups contain only notes, tasks "
                "and approvals; habits/journal_entries/goals/"
                "focus_sessions require schema_version 2")
        return self


class ImportCounts(BaseModel):
    received: int
    imported: int
    skipped_duplicates: int
    skipped_non_pending: int = 0  # approvals only
    skipped_unresolvable: int = 0  # goal links only


def _zero_counts() -> ImportCounts:
    return ImportCounts(received=0, imported=0, skipped_duplicates=0)


class ImportConflict(BaseModel):
    kind: str  # note | task | approval | habit | habit_checkin |
    # journal_entry | goal | key_result | goal_link | focus_session
    title: str
    reason: str  # duplicate | non_pending_approval |
    # already_linked | unresolvable_goal_link


class ImportResult(BaseModel):
    dry_run: bool
    schema_version: int
    notes: ImportCounts
    tasks: ImportCounts
    approvals: ImportCounts
    # Added in schema v2; v1 imports report these as all-zero.
    habits: ImportCounts = Field(default_factory=_zero_counts)
    habit_checkins: ImportCounts = Field(default_factory=_zero_counts)
    journal_entries: ImportCounts = Field(default_factory=_zero_counts)
    goals: ImportCounts = Field(default_factory=_zero_counts)
    key_results: ImportCounts = Field(default_factory=_zero_counts)
    goal_links: ImportCounts = Field(default_factory=_zero_counts)
    focus_sessions: ImportCounts = Field(default_factory=_zero_counts)
    conflicts: list[ImportConflict]
    conflicts_truncated: bool = False
    note: str


# -- weekly review -------------------------------------------------------
# GET /review/weekly is a read-only, rule-based summary of one
# Monday-Sunday week, derived only from timestamps actually recorded
# in the store (created_at / completed_at / decided_at). There is no
# event log and no search-query log, so highlights are derived from
# the week's records and planner scoring — never invented activity.


class ReviewCreatedNote(BaseModel):
    id: int
    title: str
    tags: list[str]
    created_at: str


class ReviewCreatedTask(BaseModel):
    id: int
    title: str
    status: TaskStatus
    due_date: Optional[str]
    tags: list[str]
    recurrence: Recurrence = Recurrence.none
    created_at: str


class ReviewCreatedApproval(BaseModel):
    id: int
    goal: str
    action: str
    status: str
    created_at: str


class ReviewCreated(BaseModel):
    notes: list[ReviewCreatedNote]
    tasks: list[ReviewCreatedTask]
    approvals: list[ReviewCreatedApproval]


class ReviewCompletedTask(BaseModel):
    id: int
    title: str
    due_date: Optional[str]
    tags: list[str]
    recurrence: Recurrence = Recurrence.none
    created_at: str
    completed_at: str


class ReviewOverdueTask(BaseModel):
    id: int
    title: str
    status: TaskStatus
    due_date: str
    tags: list[str]
    recurrence: Recurrence = Recurrence.none
    days_overdue: int  # as of the review reference date


class ReviewApprovalDecision(BaseModel):
    id: int
    goal: str
    action: str
    status: str  # approved | rejected
    created_at: str
    decided_at: str


class ReviewApprovalDecisions(BaseModel):
    approved: list[ReviewApprovalDecision]
    rejected: list[ReviewApprovalDecision]
    pending_total: int
    oldest_pending_at: Optional[str]


class ReviewTopTag(BaseModel):
    tag: str
    count: int


class ReviewDayActivity(BaseModel):
    date: str
    weekday: str
    notes_created: int
    tasks_created: int
    tasks_completed: int
    approvals_created: int
    approvals_decided: int
    total: int


class ReviewActivity(BaseModel):
    days: list[ReviewDayActivity]
    active_days: int
    total_events: int
    # Consecutive days with at least one recorded event, ending on
    # the reference date (0 if that day itself has no event) and the
    # longest such run up to the reference date. Counted only from
    # stored timestamps — no check-ins are fabricated.
    current_streak_days: int
    longest_streak_days: int


class ReviewNextWeek(BaseModel):
    week_start: str
    week_end: str
    priorities: list[RankedTask]


class ReviewSummary(BaseModel):
    completed: int
    notes_created: int
    tasks_created: int
    approvals_created: int
    approvals_approved: int
    approvals_rejected: int
    overdue_carried: int
    open_tasks: int
    pending_approvals: int
    # Done/decided rows with no recorded completion/decision date
    # (legacy or older imports): excluded from the week counts
    # rather than guessed into a week.
    completed_unknown_date: int
    decided_unknown_date: int


class WeeklyReviewResponse(BaseModel):
    date: str  # reference date the week was resolved from
    week_start: str  # Monday
    week_end: str  # Sunday
    summary: ReviewSummary
    completed_tasks: list[ReviewCompletedTask]
    created: ReviewCreated
    overdue_carried: list[ReviewOverdueTask]
    approval_decisions: ReviewApprovalDecisions
    highlights: list[str]
    top_tags: list[ReviewTopTag]
    activity: ReviewActivity
    next_week: ReviewNextWeek
    lists_truncated: bool = False
    note: str


# -- knowledge graph -----------------------------------------------------
# GET /graph is a derived, read-only view over existing notes/tasks/
# tags (see app/graph.py): tagged, shared-tag, similarity (same
# hybrid lexical + local LSA scoring as search), and exact-title
# mention edges. Nothing is stored for the graph itself.


class GraphNode(BaseModel):
    id: str  # "note:{id}" | "task:{id}" | "tag:{lowercased tag}"
    kind: str  # note | task | tag
    ref_id: Optional[int]  # note/task id; null for tag nodes
    label: str
    tags: list[str]
    status: Optional[str]  # task status; null for notes/tags
    degree: int  # edges touching this node


class GraphEdge(BaseModel):
    source: str
    target: str
    type: str  # tagged | shared_tag | similar | mentions
    weight: float  # shared-tag count, similarity score, or 1
    label: str
    # Similarity breakdown; null on non-similar edges.
    score: Optional[float] = None
    word_score: Optional[float] = None
    char_score: Optional[float] = None
    embedding_score: Optional[float] = None


class GraphSummary(BaseModel):
    notes: int
    tasks: int
    tags: int
    nodes: int
    edges: int
    tagged_edges: int
    shared_tag_edges: int
    similar_edges: int
    mention_edges: int
    isolated_nodes: int
    total_items: int  # notes+tasks before any limit truncation


class GraphResponse(BaseModel):
    threshold: float
    limit: int
    truncated: bool
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    summary: GraphSummary
    note: str


# -- focus sessions ------------------------------------------------------
# Pomodoro-style focus records (see app/focus.py). The server only
# records the user's start/complete/abandon actions — no background
# timer, no auto-completion, no notification. Counted minutes are
# actual elapsed time capped at the planned minutes.


class FocusStart(BaseModel):
    task_id: Optional[int] = Field(default=None, gt=0)
    label: Optional[str] = Field(default=None, max_length=200)
    minutes: int = Field(default=25, ge=1, le=180)

    @field_validator("label")
    @classmethod
    def _clean_label(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip() or None


class FocusSessionOut(BaseModel):
    id: int
    task_id: Optional[int]
    label: str
    planned_minutes: int
    status: str  # running | completed | abandoned
    started_at: str
    ended_at: Optional[str] = None
    # Real elapsed seconds (so-far while running); counted minutes
    # are final only once ended (null while running), capped at
    # planned. remaining_seconds/overdue describe a running timer
    # as of the response; overdue never auto-ends the session.
    elapsed_seconds: Optional[int] = None
    counted_minutes: Optional[float] = None
    remaining_seconds: Optional[int] = None
    overdue: bool = False


class FocusPeriodStats(BaseModel):
    sessions_started: int
    completed: int
    abandoned: int
    running: int
    ended: int
    # completed / ended; null when nothing has ended in the period.
    completion_rate: Optional[float]
    focus_minutes: float  # counted minutes from completed sessions
    partial_minutes: float  # counted minutes from abandoned sessions
    total_recorded_minutes: float
    planned_minutes_started: int


class FocusStatsResponse(BaseModel):
    date: str
    week_start: str  # Monday
    week_end: str  # Sunday
    today: FocusPeriodStats
    week: FocusPeriodStats
    running: Optional[FocusSessionOut]
    note: str


# -- habits --------------------------------------------------------------
# Daily check-ins + streaks (see app/habits.py). One check-in per
# habit per calendar date; a missed day breaks the day streak, the
# only grace is today-not-yet-checked / current-week-in-progress.


class HabitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    # 7 = daily; lower targets suit e.g. gym 3x/week. Week streaks
    # and weekly completion are measured against this target.
    target_per_week: int = Field(default=7, ge=1, le=7)

    _name = field_validator("name")(_clean_title)


class HabitUpdate(BaseModel):
    """Partial update; omitted fields keep their current values.
    archived=true is the soft stop (history kept, check-ins
    refused); DELETE is the hard delete."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    target_per_week: Optional[int] = Field(default=None, ge=1, le=7)
    archived: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_title(value)


class CheckinCreate(BaseModel):
    # Calendar date being checked in for; defaults to today (UTC)
    # at the route. The demo UI sends its local date. Backfilling
    # the past is allowed; >1 day in the future is a 422 there.
    checkin_date: Optional[date] = None
    note: str = Field(default="", max_length=500)


class CheckinOut(BaseModel):
    id: int
    habit_id: int
    checkin_date: str
    note: str
    created_at: str


class HabitWeekStats(BaseModel):
    week_start: str  # Monday
    week_end: str  # Sunday
    checkins: int
    target: int
    # checkins / target, capped at 1.0 (extra check-ins show in
    # the count, never as >100%).
    completion_rate: float
    target_met: bool


class HabitDayCheck(BaseModel):
    date: str
    checked: bool


class HabitLast28(BaseModel):
    checkins: int
    expected: int  # 4 x target_per_week
    completion_rate: float  # capped at 1.0


class HabitOut(BaseModel):
    id: int
    name: str
    description: str
    target_per_week: int
    archived: bool
    created_at: str
    archived_at: Optional[str] = None
    # Stats as of the reference date (?date=, default today UTC);
    # check-ins after it never count.
    checked_today: bool
    current_streak_days: int
    # Streak alive through yesterday but today unchecked (the one
    # grace); a fully missed day breaks the streak.
    streak_at_risk: bool
    longest_streak_days: int
    current_streak_weeks: int
    longest_streak_weeks: int
    this_week: HabitWeekStats
    last_week: HabitWeekStats
    last_7_days: list[HabitDayCheck]
    last_28_days: HabitLast28
    total_checkins: int
    last_checkin_date: Optional[str] = None


class HabitsSummary(BaseModel):
    active_habits: int
    checked_today: int
    streaks_at_risk: int
    weekly_targets_met: int
    # Mean of active habits' this-week rates; null when there are
    # no active habits, never a fabricated 0%.
    average_weekly_completion_rate: Optional[float]
    longest_current_streak_days: int


class HabitsResponse(BaseModel):
    date: str  # reference date the stats are as of
    habits: list[HabitOut]
    summary: HabitsSummary
    note: str


# -- journal -------------------------------------------------------------
# Daily journal entries (see app/journal.py). One entry per calendar
# date; re-saving a date updates it. Mood/energy are self-reported
# 1-5 and may be left blank — forcing a number would fabricate one.


def _clean_lines(lines: list[str]) -> list[str]:
    cleaned = [line.strip()[:200] for line in lines if line.strip()]
    return list(dict.fromkeys(cleaned))


class JournalEntryCreate(BaseModel):
    # Calendar date the entry is for; defaults to today (UTC) at
    # the route. The demo UI sends its local date. Backfilling the
    # past is allowed; >1 day in the future is a 422 there.
    entry_date: Optional[date] = None
    mood: Optional[int] = Field(default=None, ge=1, le=5)
    energy: Optional[int] = Field(default=None, ge=1, le=5)
    gratitude: list[str] = Field(default_factory=list, max_length=10)
    wins: list[str] = Field(default_factory=list, max_length=10)
    tomorrow_focus: str = Field(default="", max_length=500)

    _gratitude = field_validator("gratitude")(_clean_lines)
    _wins = field_validator("wins")(_clean_lines)

    @field_validator("tomorrow_focus")
    @classmethod
    def _clean_focus(cls, value: str) -> str:
        return value.strip()


class JournalEntryOut(BaseModel):
    id: int
    entry_date: str
    mood: Optional[int] = None
    energy: Optional[int] = None
    gratitude: list[str] = Field(default_factory=list)
    wins: list[str] = Field(default_factory=list)
    tomorrow_focus: str = ""
    created_at: str
    updated_at: str


class JournalWeek(BaseModel):
    week_start: str  # Monday
    week_end: str  # Sunday
    entries: int
    # Averages over journalled days only; null when no entry that
    # week recorded the scale — missing days are never mood 0.
    average_mood: Optional[float]
    average_energy: Optional[float]
    focus_minutes: float  # completed sessions, counted minutes
    habit_checkins: int


class JournalCorrelation(BaseModel):
    # Pearson r, descriptive only. Null (with reason) below the
    # minimum paired days or when either side never varies.
    r: Optional[float]
    paired_days: int
    reason: Optional[str] = None


class JournalCorrelations(BaseModel):
    mood_vs_focus_minutes: JournalCorrelation
    mood_vs_habit_checkins: JournalCorrelation
    energy_vs_focus_minutes: JournalCorrelation
    energy_vs_habit_checkins: JournalCorrelation


class JournalGroupedAverage(BaseModel):
    days_with: int
    average_with: Optional[float]
    days_without: int
    average_without: Optional[float]


class JournalGroupedAverages(BaseModel):
    mood_on_focus_days: JournalGroupedAverage
    mood_on_habit_checkin_days: JournalGroupedAverage


class JournalTrendResponse(BaseModel):
    date: str  # reference date the trend is as of
    weeks: int
    window_start: str
    window_end: str
    entries_in_window: int
    average_mood: Optional[float]
    average_energy: Optional[float]
    weekly: list[JournalWeek]
    correlations: JournalCorrelations
    grouped_averages: JournalGroupedAverages
    note: str


# -- goals / OKRs --------------------------------------------------------
# Quarterly goals with key results (see app/goals.py). Progress is
# (current-start)/(target-start) capped 0-100, weighted across KRs;
# null when a goal has no KRs. Linked tasks/habits are evidence
# only and never change the percentage.


class GoalStatus(str, Enum):
    active = "active"
    completed = "completed"
    abandoned = "abandoned"


def _clean_quarter(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip().upper()
    from .goals import parse_quarter
    if parse_quarter(value) is None:
        raise ValueError("quarter must look like 2027-Q1")
    return value


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    # 'YYYY-Qn'; defaults to the current quarter at the route.
    quarter: Optional[str] = None

    _title = field_validator("title")(_clean_title)
    _quarter = field_validator("quarter")(_clean_quarter)


class GoalUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1,
                                 max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    quarter: Optional[str] = None
    status: Optional[GoalStatus] = None

    @field_validator("title")
    @classmethod
    def _clean_goal_title(cls, value):
        return None if value is None else _clean_title(value)

    _quarter = field_validator("quarter")(_clean_quarter)


class KeyResultCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    unit: str = Field(default="", max_length=50)
    start_value: float = 0
    current_value: float = 0
    target_value: float
    weight: float = Field(default=1.0, gt=0, le=100)

    _title = field_validator("title")(_clean_title)

    @model_validator(mode="after")
    def _target_differs_from_start(self):
        if self.target_value == self.start_value:
            raise ValueError(
                "target_value must differ from start_value, "
                "otherwise progress is undefined")
        return self


class KeyResultUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1,
                                 max_length=200)
    unit: Optional[str] = Field(default=None, max_length=50)
    start_value: Optional[float] = None
    current_value: Optional[float] = None
    target_value: Optional[float] = None
    weight: Optional[float] = Field(default=None, gt=0, le=100)

    @field_validator("title")
    @classmethod
    def _clean_kr_title(cls, value):
        return None if value is None else _clean_title(value)


class KeyResultOut(BaseModel):
    id: int
    goal_id: int
    title: str
    unit: str
    start_value: float
    current_value: float
    target_value: float
    weight: float
    progress_percent: float  # capped 0-100
    target_reached: bool
    created_at: str
    updated_at: str


class GoalLinkCreate(BaseModel):
    kind: Literal["task", "habit"]
    ref_id: int = Field(ge=1)


class GoalLinkOut(BaseModel):
    id: int
    goal_id: int
    kind: str
    ref_id: int
    created_at: str


class LinkedTask(BaseModel):
    id: int
    title: str
    status: str
    due_date: Optional[str] = None


class LinkedHabit(BaseModel):
    id: int
    name: str
    archived: bool
    this_week_checkins: int
    target_per_week: int


class GoalOut(BaseModel):
    id: int
    title: str
    description: str
    quarter: str
    status: str
    created_at: str
    completed_at: Optional[str] = None
    key_results: list[KeyResultOut]
    # Weighted average of KR progress; null with no KRs, never 0.
    progress_percent: Optional[float]
    key_results_total: int
    key_results_reached: int
    linked_tasks: list[LinkedTask]
    linked_tasks_done: int
    linked_tasks_total: int
    linked_habits: list[LinkedHabit]


class GoalsSummary(BaseModel):
    total_goals: int
    active: int
    completed: int
    abandoned: int
    active_without_key_results: int
    average_active_progress_percent: Optional[float]
    key_results_total: int
    key_results_reached: int


class QuarterResponse(BaseModel):
    quarter: str
    quarter_start: str
    quarter_end: str
    state: str  # upcoming | current | ended
    days_total: int
    days_elapsed: int
    days_remaining: int
    time_elapsed_percent: float
    goals: list[GoalOut]
    summary: GoalsSummary
    note: str
