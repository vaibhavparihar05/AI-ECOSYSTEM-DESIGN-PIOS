# PIOS Slice — Instructions

How to run, test, and update this slice. PIOS is **in progress**; this is
the first demoable slice (personal memory + task assistant), not the full
Personal Intelligence Operating System.

## Run

Docker (one command, from `pios_slice/`):

```bash
docker compose up --build
```

Local:

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Data stays local in SQLite (`PIOS_DB_PATH` env var, see `.env.example`).
No external APIs, no email/calendar/GitHub connected. Do not expose this
demo to the internet — it has no auth by design (single-user local demo).

## Test

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```

CI runs the same tests on GitHub Actions for every push touching
`pios_slice/**`.

## Update rules (every commit)

1. **Authentic only:** real, tested increments. No empty/fake commits, no
   fabricated features, metrics, or deployment claims.
2. **Changelog every update:** add an entry to `CHANGELOG.md` in the same
   commit (or the immediately following docs commit) with date, commit
   link/hash, what changed, why, tests/CI result, and next step.
3. **Honest status:** PIOS and this slice stay labelled *in progress*
   until a feature is built, tested, and verified. Roadmap items are
   labelled roadmap.
4. **Privacy gates first:** no connector (email, calendar, GitHub, …) is
   added without explicit consent controls, data-deletion paths, and a
   README privacy update in the same change.
5. **Approval-gated actions:** the planner proposes; a human approves.
   Execution features must keep that gate. The daily plan
   (`GET /plan/today`) is read-only ranking/warnings — it must never
   create, move, or execute tasks, and its tag weights stay published
   in `app/planner.py` so ranking remains auditable.
6. **Conventional commits:** `feat(pios): …`, `fix(pios): …`,
   `docs(pios): …`, `ci: …`. Merge only when checks pass.
7. **Recurrence stays human-driven:** completing an open recurring
   task spawns exactly one next occurrence (one interval after the
   previous due date, month-end clamped); no background scheduler,
   no notification sending, and `/reminders` stays a read-only list
   until a consent-gated notification channel exists. Re-completing
   a done/dropped task must never spawn duplicates.
8. **Portability stays conservative:** export is a plain local JSON
   snapshot of the whole store (schema v2: notes, tasks, approvals,
   habits incl. archived + check-ins, journal, goals + key
   results/links, focus sessions; schema v1 backups still import).
   Import must keep validating before writing, never overwrite
   existing rows (a journal date conflict never overwrites),
   skip/report duplicates, import pending approvals only (as
   pending), resolve goal links / focus task references only
   through rows carried in the same payload (unresolvable links
   skipped/reported, never pointed at a coincidental local id),
   import a running focus session as abandoned (never live state),
   and keep `dry_run` preview writing nothing.
9. **Weekly review stays honest and read-only:** `GET /review/weekly`
   aggregates only recorded timestamps (`created_at`,
   `completed_at`, `decided_at`) plus published planner scoring.
   Never backfill completion/decision dates for legacy or imported
   rows (unknown stays unknown and is reported separately), never
   log or reconstruct search history for highlights, and never let
   the review create, move, decide, or execute anything.
10. **Knowledge graph stays derived and honest:** `GET /graph`
    derives nodes/edges from existing notes/tasks/tags only —
    never store graph state, never let it create/move/execute
    anything. Similarity must keep reusing search's published
    hybrid lexical + local LSA scoring (labelled not transformer
    embeddings), mentions stay exact-title matching (no invented
    entity links), ubiquitous tags must not hairball shared-tag
    edges, and item-limit truncation must be reported, not silent.
11. **Focus sessions stay user-driven and honestly counted:**
    `POST /focus/start|complete|abandon` only record the user's
    actions — no background timer/scheduler/notification, never
    auto-complete an overdue session, one running session at a
    time, already-ended sessions cannot be re-ended. Counted
    minutes stay actual elapsed capped at planned, abandoned
    partial minutes stay reported separately, completion rate
    stays `null` when nothing has ended, and focus actions must
    not change the linked task's status.
12. **Habit streaks stay strict and check-in-only:** one check-in
    per habit per calendar date (duplicate = 409, never
    double-counted), a missed day breaks the day streak — no
    skip/freeze days may be added silently. The only grace is
    today-not-yet-checked (flagged at risk) and the current week
    not breaking a week streak before it ends. Nothing may be
    inferred from tasks/focus sessions, no reminder/notification
    without a consent-gated channel, archived habits refuse
    check-ins, and weekly completion stays capped at 100%.
13. **Journal stays self-reported and descriptive:** one entry
    per calendar date (re-saving updates it), mood/energy 1–5 and
    always allowed blank — never infer mood from tasks, focus, or
    text, and never force a number. Trend averages exclude
    missing days (never mood 0); correlations with recorded
    focus minutes / habit check-ins stay Pearson-r descriptive
    only, withheld (`null` + reason) below 5 paired journalled
    days or without variation, and must always carry the
    not-causation / recorded-in-PIOS-only / not-medical-advice
    caveat. No diagnosis, recommendation, or notification may be
    built on journal data without a separate explicit decision.
14. **Goal progress stays metric-only and human-decided:** goal
    progress is the weighted average of key-result progress
    ((current-start)/(target-start), capped 0-100%, decreasing
    metrics supported), `null` when a goal has no key results —
    never a fabricated 0%. Linked tasks/habits are evidence shown
    beside the goal and must never feed the percentage; only the
    user updating a key result's current value moves it. 100%
    must never auto-complete a goal, quarter time-elapsed stays
    labelled context (not a judgement), and no goal
    reminder/notification without a consent-gated channel.
15. **README stays current:** if behaviour, endpoints, or run steps change,
   update `README.md` in the same commit.
16. **Note/task edits stay honest:** `PATCH /notes/{id}` and
   `PATCH /tasks/{id}` are partial edits (omitted fields kept,
   empty patch 422, `created_at` never rewritten; a task's
   `due_date` may be cleared with `null` only when the merged
   task does not recur). `updated_at` records only real API
   edits — it stays `null` for never-edited, legacy, and
   older-import notes/tasks, and is never backfilled. No
   edit-history claim may be made: only the latest edit time
   exists.

## Roadmap order

Demo UI → embeddings search → local-LLM planner → safe execution →
gated connectors → merge slice learnings back into the full PIOS design.
See `SLICE_PLAN.md` for detail.
