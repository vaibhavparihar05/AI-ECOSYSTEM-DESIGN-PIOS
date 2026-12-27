"""Pomodoro-style focus sessions: honest server-side records.

The server only records what the user actually did: a session row is
created when they press start, and closed when they press complete
or abandon. There is no background timer, scheduler, or
notification — when the planned minutes run out, nothing happens on
the server until the user acts (the demo UI counts down in the
browser and then waits for the user's decision).

Counting rules, deliberately conservative so stats cannot inflate:
- ``elapsed_seconds`` is the real wall-clock time between the
  recorded start and end timestamps.
- ``counted_minutes`` is elapsed time capped at the planned
  minutes: finishing early counts only the time actually spent,
  and leaving a finished timer running for hours does not count
  more than planned.
- Completed sessions contribute counted minutes as focus minutes;
  abandoned sessions contribute theirs separately as partial
  minutes. Both are reported, never merged silently.
- A session belongs to the day/week it *started* in (stored UTC
  timestamp dates, same convention as the weekly review), even if
  it ends after midnight.
- Completion rate is completed / (completed + abandoned) over
  sessions started in the period; running sessions are excluded
  from the denominator, and the rate is null when nothing has
  ended yet rather than a fabricated 0% or 100%.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

DEFAULT_MINUTES = 25
MIN_MINUTES = 1
MAX_MINUTES = 180

NOTE = (
    "Focus sessions are recorded only from your start/complete/"
    "abandon actions; there is no background timer or notification, "
    "and a session left running is never auto-completed. Counted "
    "minutes are actual elapsed time capped at the planned minutes. "
    "Sessions count toward the day/week they started (UTC dates)."
)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def elapsed_seconds(started_at: str, ended_at: str) -> int:
    """Real seconds between two recorded timestamps (>= 0)."""
    start, end = parse_ts(started_at), parse_ts(ended_at)
    if start is None or end is None:
        return 0
    return max(0, int((end - start).total_seconds()))


def counted_minutes(planned_minutes: int, elapsed: int) -> float:
    """Minutes that count toward stats: actual, capped at planned."""
    return round(min(elapsed / 60, float(planned_minutes)), 2)


def session_view(session: dict, now: datetime | None = None) -> dict:
    """API view of a stored session.

    For a running session, elapsed/remaining are computed as of
    ``now`` (read-time only; nothing is written) and counted
    minutes stay null until the user ends it. ``overdue`` means the
    planned time has passed but the user has not ended the session
    yet — the server never ends it for them.
    """
    view = dict(session)
    if session["status"] == "running":
        now = now or datetime.now(timezone.utc)
        start = parse_ts(session["started_at"])
        elapsed = (max(0, int((now - start).total_seconds()))
                   if start else 0)
        planned_seconds = int(session["planned_minutes"]) * 60
        view["elapsed_seconds"] = elapsed
        view["counted_minutes"] = None
        view["remaining_seconds"] = max(0, planned_seconds - elapsed)
        view["overdue"] = elapsed > planned_seconds
    else:
        view["remaining_seconds"] = 0
        view["overdue"] = False
    return view


def _period_stats(sessions: list[dict]) -> dict:
    completed = [s for s in sessions if s["status"] == "completed"]
    abandoned = [s for s in sessions if s["status"] == "abandoned"]
    running = [s for s in sessions if s["status"] == "running"]
    ended = len(completed) + len(abandoned)
    focus_minutes = round(
        sum(s.get("counted_minutes") or 0 for s in completed), 2)
    partial_minutes = round(
        sum(s.get("counted_minutes") or 0 for s in abandoned), 2)
    return {
        "sessions_started": len(sessions),
        "completed": len(completed),
        "abandoned": len(abandoned),
        "running": len(running),
        "ended": ended,
        "completion_rate": (round(len(completed) / ended, 3)
                            if ended else None),
        "focus_minutes": focus_minutes,
        "partial_minutes": partial_minutes,
        "total_recorded_minutes": round(focus_minutes + partial_minutes, 2),
        "planned_minutes_started": sum(
            int(s["planned_minutes"]) for s in sessions),
    }


def focus_stats(sessions: list[dict],
                reference: date | None = None) -> dict:
    """Today + Monday-Sunday week stats by session start date."""
    reference = reference or datetime.now(timezone.utc).date()
    week_start = reference - timedelta(days=reference.weekday())
    week_end = week_start + timedelta(days=6)

    def started_on(session: dict) -> date | None:
        parsed = parse_ts(session.get("started_at"))
        return parsed.date() if parsed else None

    today = [s for s in sessions if started_on(s) == reference]
    week = [s for s in sessions
            if (d := started_on(s)) is not None
            and week_start <= d <= week_end]
    running = next((s for s in sessions if s["status"] == "running"),
                   None)
    return {
        "date": reference.isoformat(),
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "today": _period_stats(today),
        "week": _period_stats(week),
        "running": session_view(running) if running else None,
        "note": NOTE,
    }
