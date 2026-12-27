"""Seed clearly-labelled DEMO data for a 2-minute PIOS slice walkthrough.

Usage (from the pios_slice folder):
    python scripts/seed_demo.py            # uses PIOS_DB_PATH or pios_slice.db
    python scripts/seed_demo.py --force    # seed even if data already exists

All content below is fictional demo data for trying search/planning;
it is not the user's real memory. Delete the DB file to remove it.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.store import Store  # noqa: E402

DEMO_NOTES = [
    ("Demo: job hunt focus",
     "Backend roles in Pune first. Spring Boot and Python are the core "
     "stack to lead with; keep applications tailored per job description.",
     ["demo", "career"]),
    ("Demo: Spring Boot interview prep",
     "Revise JWT auth with BCrypt, security filter chain, JPA "
     "relationships, and REST API design questions.",
     ["demo", "java", "interview"]),
    ("Demo: Python strengths",
     "Python file hashing and threat detection experience; comfortable "
     "with FastAPI, SQLite and writing pytest suites.",
     ["demo", "python"]),
    ("Demo: portfolio projects",
     "Job tracker API proves Spring Boot, E-Shop v2 proves secure PHP, "
     "PIOS slice proves Python and agent approval design.",
     ["demo", "portfolio"]),
    ("Demo: weekly learning plan",
     "Two DSA problems a day, one system design topic a week, SQL "
     "queries practice before interviews.",
     ["demo", "learning"]),
]

# (title, detail, status, due in N days from seeding, tags, recurrence)
# — relative due dates keep the daily-plan/reminders demo meaningful
# whenever it is seeded; one weekly task demos recurrence.
DEMO_TASKS = [
    ("Demo: apply to backend roles",
     "Shortlist Pune Spring Boot roles and tailor the resume per JD.",
     "doing", 0, ["demo", "career"], "none"),
    ("Demo: revise Spring Boot security",
     "JWT filter chain and BCrypt notes before the next interview.",
     "todo", 1, ["demo", "interview"], "none"),
    ("Demo: practise SQL queries",
     "Joins, group by, window functions with example tables.",
     "todo", 3, ["demo", "learning"], "weekly"),
    ("Demo: update portfolio README",
     "Link the PIOS slice demo and keep status labels honest.",
     "todo", None, ["demo"], "none"),
    ("Demo: mock interview",
     "Explain the job tracker API architecture out loud in five minutes.",
     "done", None, ["demo"], "none"),
]


# (name, description, target/week, check-in offsets in days before
# seeding) — relative offsets keep streaks meaningful whenever it
# is seeded: DSA checked the last 4 days ending yesterday (streak
# alive, today at risk), walk 3x/week style with gaps.
DEMO_HABITS = [
    ("Demo: DSA practice", "Two problems a day, interview prep.",
     5, [1, 2, 3, 4, 6, 7, 8, 9, 11]),
    ("Demo: morning walk", "30 minutes before work.",
     3, [1, 3, 6, 8, 10, 13]),
]


# (offset days before seeding, mood, energy, gratitude, wins,
# tomorrow focus) — a labelled fictional week so the journal trend
# card has something descriptive to show; today is left blank for
# the user to write their own entry.
DEMO_JOURNAL = [
    (1, 4, 4, ["Demo: family call"], ["Demo: finished SQL revision"],
     "Demo: apply to two backend roles"),
    (2, 3, 3, ["Demo: morning walk"], ["Demo: two DSA problems"],
     "Demo: revise Spring Boot security"),
    (3, 4, 5, ["Demo: good sleep"], ["Demo: mock interview done"],
     "Demo: portfolio README update"),
    (4, 2, 2, ["Demo: chai with a friend"], ["Demo: rested properly"],
     "Demo: light revision only"),
    (5, 3, 4, ["Demo: helpful mentor message"],
     ["Demo: applied to three roles"], "Demo: DSA practice"),
    (6, 5, 4, ["Demo: project demo worked"],
     ["Demo: shipped a feature"], "Demo: keep the streak going"),
    (8, 3, 3, ["Demo: quiet morning"], ["Demo: notes organised"],
     "Demo: plan the week"),
]


def seed(store: Store, force: bool = False) -> dict:
    """Insert demo notes/tasks/habits/journal/goal. Skips if data exists
    unless force=True."""
    existing_notes = len(store.list_notes())
    existing_tasks = len(store.list_tasks())
    if (existing_notes or existing_tasks) and not force:
        return {"seeded": False, "notes": existing_notes,
                "tasks": existing_tasks}
    for title, body, tags in DEMO_NOTES:
        store.add_note(title, body, tags)
    task_ids = {}
    for title, detail, status, due_in_days, tags, recurrence in DEMO_TASKS:
        due_date = (None if due_in_days is None else
                    (date.today() + timedelta(days=due_in_days)).isoformat())
        task_ids[title] = store.add_task(
            title, detail, status, due_date, tags,
            recurrence=recurrence)["id"]
    habit_ids = {}
    for name, description, target, offsets in DEMO_HABITS:
        habit = store.add_habit(name, description, target)
        habit_ids[name] = habit["id"]
        for offset in offsets:
            day = date.today() - timedelta(days=offset)
            store.add_checkin(habit["id"], day.isoformat(),
                              note="demo check-in")
    for offset, mood, energy, gratitude, wins, focus in DEMO_JOURNAL:
        day = date.today() - timedelta(days=offset)
        store.upsert_journal_entry(
            day.isoformat(), mood=mood, energy=energy,
            gratitude=gratitude, wins=wins, tomorrow_focus=focus)
    # One labelled demo OKR for the current quarter: two key
    # results at partial progress, linked to a demo task + habit
    # as evidence (links do not move the percentage).
    from app.goals import quarter_of
    goal = store.add_goal(
        "Demo: land a backend role",
        "Fictional demo objective for the quarterly view.",
        quarter_of(date.today()))
    store.add_key_result(goal["id"], "Demo: tailored applications sent",
                         "applications", 0, 18, 40, weight=2)
    store.add_key_result(goal["id"], "Demo: mock interviews completed",
                         "mocks", 0, 3, 10, weight=1)
    store.add_goal_link(goal["id"], "task",
                        task_ids["Demo: apply to backend roles"])
    store.add_goal_link(goal["id"], "habit",
                        habit_ids["Demo: DSA practice"])
    return {"seeded": True, "notes": len(DEMO_NOTES),
            "tasks": len(DEMO_TASKS), "habits": len(DEMO_HABITS),
            "journal": len(DEMO_JOURNAL), "goals": 1}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true",
                        help="seed even if the database already has data")
    args = parser.parse_args()
    store = Store()
    result = seed(store, force=args.force)
    if result["seeded"]:
        print(f"Seeded demo data into {store.db_path}: "
              f"{result['notes']} notes, {result['tasks']} tasks, "
              f"{result['habits']} habits, "
              f"{result['journal']} journal entries, "
              f"{result['goals']} goal.")
    else:
        print(f"Database {store.db_path} already has "
              f"{result['notes']} notes and {result['tasks']} tasks; "
              "skipping (use --force to add demo data anyway).")


if __name__ == "__main__":
    main()
