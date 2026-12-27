"""Daily journal: mood/energy, gratitude, wins, tomorrow's focus.

One entry per calendar date (the date the user says the entry is
for; the demo UI sends its local date). Re-saving the same date
updates that entry in place — a journal is edited during the day,
not duplicated. Mood and energy are self-reported 1-5 scales
(1 = very low, 5 = very high); either may be left blank, because
forcing a number would fabricate one. Gratitude and wins are short
lists the user writes; tomorrow_focus is one line for the next day.
Nothing is inferred: PIOS never guesses mood from tasks, focus
sessions, or text.

The trend view (``GET /journal/trend``) is descriptive only:
- Weekly buckets (Monday-Sunday) report entry counts and average
  mood/energy over the days actually journalled. A missing day is
  excluded, never counted as mood 0.
- Correlations are Pearson r between daily mood (and energy) and
  what PIOS recorded that same day: completed focus minutes and
  habit check-in count. They are computed only over days with a
  journal entry, need at least ``MIN_PAIRED_DAYS`` such days and
  variation on both sides, and are otherwise null with the reason
  stated — a correlation from three days is noise, not insight.
- Correlation is not causation, and both sides are incomplete:
  focus/habits only count what was recorded in PIOS, mood is
  self-reported, and sleep, work, health and everything else are
  not in the data. The grouped averages (mood on focus days vs
  no-recorded-focus days, habit-check-in days vs none) carry the
  same caveat. This is a mirror for reflection, not a diagnosis
  or a recommendation engine.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

MIN_SCALE = 1
MAX_SCALE = 5
DEFAULT_WEEKS = 4
MAX_WEEKS = 12
# Below this many journalled days a Pearson r is not reported at
# all; the counts and averages still are.
MIN_PAIRED_DAYS = 5

NOTE = (
    "Journal mood/energy are self-reported 1-5 and may be left "
    "blank; missing days are excluded from averages, never "
    "counted as 0. Trend correlations (Pearson r) compare mood/"
    "energy with focus minutes and habit check-ins recorded in "
    "PIOS on the same days, over journalled days only, and need "
    f"at least {MIN_PAIRED_DAYS} such days. They are descriptive "
    "only — correlation is not causation, focus/habits outside "
    "PIOS are invisible here, and this is not a diagnosis or "
    "medical advice."
)


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def pearson(xs: list[float], ys: list[float]) -> float | None:
    """Pearson correlation, or None when it is not meaningful:
    fewer than MIN_PAIRED_DAYS pairs, or no variation on a side
    (e.g. mood 3 every day — r would be a division by zero dressed
    up as a number)."""
    if len(xs) != len(ys) or len(xs) < MIN_PAIRED_DAYS:
        return None
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if var_x == 0 or var_y == 0:
        return None
    return round(cov / math.sqrt(var_x * var_y), 3)


def _correlation(pairs: list[tuple[float, float]], x_label: str,
                 y_label: str) -> dict:
    """One descriptive correlation with its sample size and, when
    r is withheld, the plain reason why."""
    r = pearson([p[0] for p in pairs], [p[1] for p in pairs])
    if r is not None:
        reason = None
    elif len(pairs) < MIN_PAIRED_DAYS:
        reason = (f"only {len(pairs)} journalled day(s) with "
                  f"{x_label} recorded; need at least "
                  f"{MIN_PAIRED_DAYS} before a correlation means "
                  "anything")
    else:
        reason = (f"no variation in {x_label} or {y_label} over "
                  "these days, so a correlation is undefined")
    return {"r": r, "paired_days": len(pairs), "reason": reason}


def _group_average(pairs: list[tuple[bool, float]]) -> dict:
    """Average of the value on flagged days vs unflagged days,
    with counts so a 1-day 'group' cannot pose as a pattern."""
    yes = [v for flag, v in pairs if flag]
    no = [v for flag, v in pairs if not flag]
    return {
        "days_with": len(yes),
        "average_with": _average(yes),
        "days_without": len(no),
        "average_without": _average(no),
    }


def journal_trend(entries: list[dict], focus_sessions: list[dict],
                  checkin_dates_by_habit: dict[int, list[date]],
                  reference: date | None = None,
                  weeks: int = DEFAULT_WEEKS) -> dict:
    """Weekly mood/energy trend + descriptive correlations.

    ``entries`` are journal rows (entry_date ISO string, mood /
    energy nullable); focus minutes are counted minutes from
    *completed* sessions by start date (the focus.py convention;
    abandoned partial minutes are not silently merged in); habit
    check-ins are counted per calendar date across all habits.
    Only entries on/before the reference date count, so ``?date=``
    is an honest as-of snapshot.
    """
    reference = reference or datetime.now(timezone.utc).date()
    weeks = max(1, min(weeks, MAX_WEEKS))
    current_week_start = _week_start(reference)
    window_start = current_week_start - timedelta(days=7 * (weeks - 1))

    by_date: dict[date, dict] = {}
    for entry in entries:
        try:
            day = date.fromisoformat(str(entry["entry_date"]))
        except (KeyError, TypeError, ValueError):
            continue  # never let a malformed legacy row crash stats
        if window_start <= day <= reference:
            by_date[day] = entry

    focus_by_date: dict[date, float] = {}
    for session in focus_sessions:
        if session.get("status") != "completed":
            continue
        try:
            day = datetime.fromisoformat(
                str(session["started_at"]).replace("Z", "+00:00")).date()
        except (KeyError, TypeError, ValueError):
            continue
        if window_start <= day <= reference:
            focus_by_date[day] = round(
                focus_by_date.get(day, 0.0)
                + float(session.get("counted_minutes") or 0), 2)

    checkins_by_date: dict[date, int] = {}
    for days in checkin_dates_by_habit.values():
        for day in days:
            if window_start <= day <= reference:
                checkins_by_date[day] = checkins_by_date.get(day, 0) + 1

    weekly = []
    for offset in range(weeks - 1, -1, -1):
        start = current_week_start - timedelta(days=7 * offset)
        end = start + timedelta(days=6)
        week_entries = [by_date[d] for d in sorted(by_date)
                        if start <= d <= end]
        moods = [e["mood"] for e in week_entries if e.get("mood")]
        energies = [e["energy"] for e in week_entries if e.get("energy")]
        weekly.append({
            "week_start": start.isoformat(),
            "week_end": end.isoformat(),
            "entries": len(week_entries),
            "average_mood": _average(moods),
            "average_energy": _average(energies),
            "focus_minutes": round(sum(
                m for d, m in focus_by_date.items()
                if start <= d <= end), 2),
            "habit_checkins": sum(
                c for d, c in checkins_by_date.items()
                if start <= d <= end),
        })

    # Paired days: journalled days only. A day with no recorded
    # focus/check-ins pairs as 0 recorded minutes/check-ins — that
    # is what PIOS saw, stated in the note, not a claim about the
    # user's whole day.
    mood_focus, mood_habits, energy_focus, energy_habits = [], [], [], []
    mood_by_focus_day, mood_by_habit_day = [], []
    for day in sorted(by_date):
        entry = by_date[day]
        focus_minutes = focus_by_date.get(day, 0.0)
        checkins = checkins_by_date.get(day, 0)
        if entry.get("mood"):
            mood_focus.append((float(entry["mood"]), focus_minutes))
            mood_habits.append((float(entry["mood"]), float(checkins)))
            mood_by_focus_day.append((focus_minutes > 0,
                                      float(entry["mood"])))
            mood_by_habit_day.append((checkins > 0,
                                      float(entry["mood"])))
        if entry.get("energy"):
            energy_focus.append((float(entry["energy"]), focus_minutes))
            energy_habits.append((float(entry["energy"]),
                                  float(checkins)))

    all_moods = [e["mood"] for e in by_date.values() if e.get("mood")]
    all_energies = [e["energy"] for e in by_date.values()
                    if e.get("energy")]
    return {
        "date": reference.isoformat(),
        "weeks": weeks,
        "window_start": window_start.isoformat(),
        "window_end": reference.isoformat(),
        "entries_in_window": len(by_date),
        "average_mood": _average(all_moods),
        "average_energy": _average(all_energies),
        "weekly": weekly,
        "correlations": {
            "mood_vs_focus_minutes": _correlation(
                mood_focus, "mood", "recorded focus minutes"),
            "mood_vs_habit_checkins": _correlation(
                mood_habits, "mood", "habit check-ins"),
            "energy_vs_focus_minutes": _correlation(
                energy_focus, "energy", "recorded focus minutes"),
            "energy_vs_habit_checkins": _correlation(
                energy_habits, "energy", "habit check-ins"),
        },
        "grouped_averages": {
            "mood_on_focus_days": _group_average(mood_by_focus_day),
            "mood_on_habit_checkin_days": _group_average(
                mood_by_habit_day),
        },
        "note": NOTE,
    }
