"""Habit tracking: daily check-ins, streaks, weekly completion.

A habit is something the user wants to do regularly, with a
``target_per_week`` (1-7; 7 means daily). The only evidence is a
check-in row per day the user says they did it — one per habit per
calendar date, enforced by a UNIQUE constraint. Nothing is inferred
from tasks, focus sessions, or anything else, and there is no
scheduler or notification: PIOS records check-ins, it does not
remind or nag.

Streak rules, deliberately strict so a streak means something:
- ``current_streak_days`` counts consecutive checked days ending
  today. The one grace: if today is not checked *yet*, the streak
  through yesterday still counts (today is still in progress) and
  is flagged ``streak_at_risk``. A fully missed day breaks the
  streak — there are no skip/freeze days, because inventing them
  would inflate the number.
- ``longest_streak_days`` is the longest run of consecutive
  checked days ever recorded (as of the reference date).
- Because not every habit is daily, there are also week streaks:
  ``current_streak_weeks`` counts consecutive Monday-Sunday weeks
  meeting ``target_per_week``, with the same in-progress grace —
  the current week only has to have met the target already to
  extend the streak; if it has not yet, the streak through last
  week stands. ``longest_streak_weeks`` likewise.
- ``weekly_completion_rate`` is this week's check-ins divided by
  the target, capped at 1.0 (checking in more often than the
  target is reported in the count, not as >100%). Last week's
  rate is reported uncapped-count/capped-rate the same way, and
  ``last_28_days`` compares check-ins with 4x the weekly target.

Dates are calendar dates the user checks in for (the demo UI sends
its local date). Backfilling a past day is allowed — the user is
the source of truth for their own habits — but a date more than
one day in the future (UTC) is rejected at the API layer; the
one-day allowance covers timezones ahead of UTC. Stats are always
"as of" a reference date: check-ins after it never count.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

DEFAULT_TARGET_PER_WEEK = 7
MIN_TARGET_PER_WEEK = 1
MAX_TARGET_PER_WEEK = 7

NOTE = (
    "Habits count only days you check in — nothing is inferred "
    "from tasks or focus sessions, and no reminder is sent. A "
    "missed day breaks the day streak (no skip/freeze days); the "
    "only grace is that today, not yet checked, does not break a "
    "streak through yesterday (flagged at risk), and the current "
    "week does not break a week streak before it ends. Weekly "
    "completion is check-ins divided by your target, capped at "
    "100%."
)


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _current_day_streak(days: set[date], reference: date) -> int:
    # Today checked: streak ends today. Today pending (grace):
    # streak ends yesterday. Either way count consecutive days
    # backwards from that anchor; a gap stops the count.
    anchor = reference if reference in days else reference - timedelta(days=1)
    streak = 0
    while anchor in days:
        streak += 1
        anchor -= timedelta(days=1)
    return streak


def _longest_day_streak(days: set[date]) -> int:
    longest = run = 0
    previous: date | None = None
    for day in sorted(days):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        longest = max(longest, run)
        previous = day
    return longest


def _week_counts(days: set[date]) -> dict[date, int]:
    counts: dict[date, int] = {}
    for day in days:
        start = _week_start(day)
        counts[start] = counts.get(start, 0) + 1
    return counts


def _current_week_streak(counts: dict[date, int], target: int,
                         reference: date) -> int:
    # Current week met already: it extends the streak. Not yet met
    # (grace): streak is counted through last week.
    start = _week_start(reference)
    if counts.get(start, 0) < target:
        start -= timedelta(days=7)
    streak = 0
    while counts.get(start, 0) >= target:
        streak += 1
        start -= timedelta(days=7)
    return streak


def _longest_week_streak(counts: dict[date, int], target: int) -> int:
    longest = run = 0
    previous: date | None = None
    for start in sorted(counts):
        if counts[start] >= target:
            run = (run + 1 if previous is not None
                   and start - previous == timedelta(days=7) else 1)
            longest = max(longest, run)
            previous = start
        else:
            run = 0
            previous = None
    return longest


def _week_view(counts: dict[date, int], target: int,
               week_start: date) -> dict:
    count = counts.get(week_start, 0)
    return {
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "checkins": count,
        "target": target,
        "completion_rate": round(min(1.0, count / target), 3) if target else None,
        "target_met": count >= target,
    }


def habit_view(habit: dict, checkin_dates: list[date],
               reference: date | None = None) -> dict:
    """API view of a habit with streak/weekly stats as of a date.

    Check-ins after the reference date are excluded from every
    stat, so ``?date=`` gives an honest as-of snapshot.
    """
    reference = reference or datetime.now(timezone.utc).date()
    target = int(habit.get("target_per_week") or DEFAULT_TARGET_PER_WEEK)
    days = {d for d in checkin_dates if d <= reference}
    counts = _week_counts(days)
    checked_today = reference in days
    current_streak = _current_day_streak(days, reference)
    window_start = reference - timedelta(days=27)
    last_28 = sum(1 for d in days if d >= window_start)
    expected_28 = target * 4
    view = dict(habit)
    view.update({
        "checked_today": checked_today,
        "current_streak_days": current_streak,
        # Grace state: streak alive through yesterday, today still
        # unchecked. False when checked today or no streak to lose.
        "streak_at_risk": bool(current_streak and not checked_today),
        "longest_streak_days": _longest_day_streak(days),
        "current_streak_weeks": _current_week_streak(counts, target, reference),
        "longest_streak_weeks": _longest_week_streak(counts, target),
        "this_week": _week_view(counts, target, _week_start(reference)),
        "last_week": _week_view(
            counts, target, _week_start(reference) - timedelta(days=7)),
        "last_7_days": [
            {"date": (reference - timedelta(days=offset)).isoformat(),
             "checked": (reference - timedelta(days=offset)) in days}
            for offset in range(6, -1, -1)
        ],
        "last_28_days": {
            "checkins": last_28,
            "expected": expected_28,
            "completion_rate": round(min(1.0, last_28 / expected_28), 3),
        },
        "total_checkins": len(days),
        "last_checkin_date": max(days).isoformat() if days else None,
    })
    return view


def habits_summary(views: list[dict]) -> dict:
    """Roll-up over habit views (archived habits excluded by caller
    unless explicitly included). Rates are null, not fabricated,
    when there is nothing to average."""
    active = [v for v in views if not v.get("archived")]
    rates = [v["this_week"]["completion_rate"] for v in active]
    return {
        "active_habits": len(active),
        "checked_today": sum(1 for v in active if v["checked_today"]),
        "streaks_at_risk": sum(1 for v in active if v["streak_at_risk"]),
        "weekly_targets_met": sum(
            1 for v in active if v["this_week"]["target_met"]),
        "average_weekly_completion_rate": (
            round(sum(rates) / len(rates), 3) if rates else None),
        "longest_current_streak_days": max(
            (v["current_streak_days"] for v in active), default=0),
    }
