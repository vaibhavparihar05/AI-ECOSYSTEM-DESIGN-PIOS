# PIOS Slice — Personal Memory + Task Assistant

[![CI](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/workflows/ci.yml/badge.svg)](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/workflows/ci.yml)

**In 30 seconds:** a local-first FastAPI demo that remembers your notes
and tasks, searches them, and proposes next actions that wait for your
approval. Run it: `docker compose up --build` → <http://localhost:8000/>.
Demo: seed + search + plan in [2 minutes](#2-minute-demo).
Tests: `pytest -q` (also in CI, badge above).

![PIOS slice demo UI with seeded memory](docs/screenshots/01-ui-overview.png)

*Real capture of slice v0.1 with seeded demo data. More:
[search results](docs/screenshots/02-search-results.png) ·
[plan approvals](docs/screenshots/03-plan-approvals.png) ·
[how these were captured](docs/screenshots/README.md).*

> **Status: in progress.** This is the first demoable "killer slice" of
> [PIOS (Personal Intelligence Operating System)](../README.md) — not the
> full OS, and not a finished product. It proves one loop end to end:
> remember → search → plan → human approves.

Instead of building the whole operating system first, this slice is the
smallest version that is actually useful: a local-first memory of notes
and tasks, search over that memory, and a planner that proposes next
actions which **wait for explicit human approval**. Nothing is executed
automatically, ever.

## Why this exists / what it proves

PIOS is Vaibhav's long-term Personal Intelligence Operating System,
built in public. Instead of starting with the full multi-service vision,
this slice proves the core loop — remember → search → plan → human
approves — as small, tested, runnable software: layered FastAPI,
SQLite storage, ranking search, an approval gate, Docker, pytest and
CI. It is deliberately honest about its limits (rule-based planner,
hybrid lexical + local LSA-embedding search, no connectors yet) and
documents every update in
[`CHANGELOG.md`](CHANGELOG.md).

## What it does

- **Memory:** create/list/edit/delete notes and tasks (both with
  tags; tasks run `todo → doing → done / dropped`, optional due
  date, optional recurrence — see below). Edits are partial
  (`PATCH /notes/{id}` and `PATCH /tasks/{id}`: omitted fields
  keep their values, an empty patch is a 422; a task's `due_date`
  may be set to `null` to clear it, and the merged task must
  still satisfy recurrence-needs-a-due-date), preserve
  `created_at`, and record `updated_at`; a note or task never
  edited through the API shows `updated_at: null` — the edit time
  is never invented, including for legacy databases and older
  imports. Editing and completing a recurring task in one PATCH
  spawns the next occurrence with the edited fields.
- **Search:** `GET /search?q=...` ranks notes + tasks with pure-Python
  **hybrid lexical search plus local LSA embeddings**. The lexical part
  is word TF-IDF/cosine (65%) plus character 3-5-gram TF-IDF/cosine
  (35%), so partial/morphological matches rank too — `springboot`
  finds "Spring Boot", `applying` finds "apply". On top of that, a
  truncated SVD of the TF-IDF matrix (latent semantic analysis, pure
  standard library, learned from your own corpus at query time) adds an
  embedding cosine: final score = 70% lexical + 30% embedding, so
  terms that co-occur in your notes can match without sharing a token
  (e.g. "automobile" finding a note that only says "car"). Each hit
  includes the combined `score` plus a `word_score` / `char_score` /
  `embedding_score` breakdown. No API keys, no downloads, no network
  calls. Honest label: these are **local LSA embeddings, not
  transformer embeddings** — there is no pretrained model, so the
  latent space only knows synonyms your own corpus demonstrates, and
  below 4 documents it falls back to lexical ranking alone. A
  transformer model (sentence-transformers or ChromaDB, as in the PIOS
  v0.2 prototype) remains roadmap, behind the same small `rank()`
  interface.
- **Planner:** `POST /plan` with a goal returns proposed next actions.
  It is **rule-based, honestly labelled — not an LLM**. It combines
  keyword rules with related items found in your own memory.
- **Daily plan:** `GET /plan/today` ranks open tasks with a transparent
  priority score — due-date proximity (overdue highest) + status
  (`doing` > `todo`) + published tag weights (e.g. `urgent` +30,
  `career` +15, capped at +30) — each with its score breakdown and
  plain-language reasons. It warns on overdue tasks, overload
  (overdue + due-today above a configurable daily `capacity`, default
  5), and too many tasks in progress at once, and summarises the
  approval queue (pending/approved/rejected, oldest pending). It is
  read-only: nothing is created, moved, or executed. Optional
  `?date=YYYY-MM-DD`, `?capacity=`, `?limit=` parameters.
- **Recurring tasks + reminders:** a task may repeat `daily` /
  `weekly` / `monthly` (recurrence requires a due date). Marking an
  open recurring task `done` creates exactly one next occurrence — a
  fresh `todo` with the same title/detail/tags, due one interval
  after the *previous due date* so the cadence does not drift;
  monthly advancement clamps to month-end (31 Jan → 28 Feb, 29 in a
  leap year). The spawned task is returned as `next_occurrence` on
  the `PATCH /tasks/{id}` response; re-marking a done task, or
  completing a dropped one, spawns nothing. `GET /reminders`
  (`?within_days=7` default, 0–90; optional `?date=`) lists overdue
  and soon-due open tasks most-urgent-first with urgency buckets
  (`overdue` / `due_today` / `due_soon` / `upcoming`), `days_until`,
  and plain-language labels. Honest limits: there is no background
  scheduler and **no notification is sent** — reminders are a list
  you (or the UI) check; email/push is roadmap behind consent gates.
  Completing a task very late can make the next occurrence already
  due/overdue; it surfaces in reminders rather than being skipped.
- **Weekly review:** `GET /review/weekly` summarises the
  Monday–Sunday week containing `?date=` (default today;
  `?limit=` caps next week's priorities, default 5): tasks
  completed this week, notes/tasks/approvals created, overdue tasks
  carried into the week and still open, approval decisions
  (approved/rejected, pending queue), plain-language highlights,
  top tags, per-day activity with active-day streaks, and next
  week's priorities ranked by the same published planner scoring
  (as of next Monday, open tasks due by next Sunday or undated).
  To make this honest, tasks now record `completed_at` when they
  enter `done` (preserved on a repeated done PATCH, cleared on
  reopen) and approvals record `decided_at`; both survive
  export/import. Honest limits: it is **rule-based aggregation, not
  an LLM**, derived only from recorded timestamps — there is no
  event log and **no search history is logged**, so highlights come
  from the week's records and planner scoring, never reconstructed
  search behaviour. Done/decided rows with no recorded date (legacy
  databases, older imports) are counted separately as
  unknown-date and excluded from the week rather than guessed into
  it. It is a snapshot of current records (a completed-then-
  reopened task does not count; deleted rows leave no trace), and
  activity days use the date part of the stored UTC timestamps.
  Read-only: nothing is created, moved, decided, or executed.
- **Knowledge graph:** `GET /graph` derives a read-only graph over
  existing memory — note, task, and tag nodes (tag identity is
  case-insensitive) with four edge types: `tagged` (item → tag),
  `shared_tag` (items sharing tags, weighted by count; a tag on
  over 60% of items still gets its tag node but creates no
  shared-tag edges, so a ubiquitous tag cannot hairball the
  graph), `similar` (pairwise similarity using the exact hybrid
  lexical + local LSA-embedding recipe search uses, at or above
  `?threshold=`, default 0.25, with word/char/embedding breakdown),
  and `mentions` (one item's text mentions another's title, as a
  plain phrase or `[[wikilink]]`; titles under 4 characters never
  match). Nodes carry degree counts; the summary reports counts
  per kind/edge type and isolated nodes. `?limit=` (default 100,
  max 500) caps items to the most recently created, with
  `truncated` reported rather than silently dropping items —
  pairwise similarity is O(n²), fine at personal scale. Honest
  limits: it is a derived view, nothing is stored for it;
  similarity is local LSA/lexical, **not transformer embeddings**,
  so edges only reflect vocabulary your corpus demonstrates;
  mentions are exact-title matching, not entity recognition —
  paraphrases do not link. The demo UI draws it as a deterministic
  SVG graph (same memory, same layout; no external assets) with a
  legend, threshold selector, and click/keyboard node inspection
  that highlights neighbours and lists connections.
- **Focus sessions:** Pomodoro-style timer records.
  `POST /focus/start` (`task_id` optional — must be an open task,
  its title snapshots as the label; `label` optional; `minutes`
  default 25, 1–180) starts a session; `POST /focus/{id}/complete`
  and `POST /focus/{id}/abandon` close it; `GET /focus/current`
  returns the running session with elapsed/remaining as of now (or
  `null`); `GET /focus/stats` (`?date=` optional) reports today and
  the Monday–Sunday week: sessions started/completed/abandoned/
  running, completion rate (completed ÷ ended, `null` when nothing
  has ended — never a fabricated 0%), focus minutes, partial
  (abandoned) minutes reported separately, and planned minutes.
  One session at a time: starting while one runs is a 409, and
  ending an already-ended session is a 409, so history cannot be
  rewritten. Counting is deliberately conservative: counted minutes
  are actual elapsed time **capped at the planned minutes** —
  finishing early counts only time spent, and leaving a finished
  timer running for hours counts no more than planned. Sessions
  belong to the day/week they *started* (UTC dates, same convention
  as the weekly review). Honest limits: there is **no background
  timer, scheduler, or notification** — the demo UI counts down in
  the browser from the server-recorded start time, and when time
  runs out nothing happens until you press complete or abandon
  (never auto-completed). Starting/completing a session does not
  change the linked task's status. Focus sessions are part of
  export/import (schema v2, below); a session exported while
  running imports as abandoned, never as live state.
- **Habits:** daily check-ins with honest streaks. A habit has a
  `target_per_week` (1–7, default 7 = daily); `POST /habits`,
  `GET /habits` (`?date=` for as-of stats, `?include_archived=`),
  `GET/PATCH/DELETE /habits/{id}` (PATCH renames/retargets or
  archives — archive keeps history and refuses check-ins, DELETE
  hard-deletes habit + check-ins), `POST /habits/{id}/checkins`
  (one per habit per calendar date — a duplicate is a 409, never
  double-counted; backfilling the past is allowed, more than one
  day in the future is a 422), `GET /habits/{id}/checkins`, and
  `DELETE /habits/{id}/checkins/{date}` to undo a mistaken tap.
  Each habit reports `checked_today`, current/longest day streaks,
  current/longest week streaks (consecutive Monday–Sunday weeks
  meeting the target), this/last week's check-ins vs target with
  completion rate capped at 100%, last-7-days dots data, last-28-
  days completion vs 4× target, and totals; the list adds a
  summary (active, checked today, streaks at risk, weekly targets
  met, average weekly completion — `null` when no active habits).
  Streak rules are strict: **a missed day breaks the day streak —
  no skip/freeze days**. The only grace is that today not yet
  checked does not break a streak through yesterday (flagged
  `streak_at_risk`), and the current week does not break a week
  streak before it ends. Honest limits: only days you check in
  count — nothing is inferred from tasks or focus sessions, and
  **no reminder/notification is sent**; check-in dates are
  calendar dates you supply (the UI sends its local date); habits
  (including archived, with their check-ins) are part of
  export/import (schema v2, below).
- **Daily journal:** one entry per calendar date with
  self-reported **mood and energy (1–5, either may be left blank —
  forcing a number would fabricate one)**, gratitude and wins
  lists, and tomorrow's focus. `POST /journal` saves a date
  (default today; backfilling allowed, more than one day in the
  future is a 422) and re-saving the same date updates that entry
  in place; `GET /journal` lists recent entries,
  `GET/DELETE /journal/{date}` reads/removes one.
  `GET /journal/trend` (`?date=` as-of, `?weeks=` 1–12, default 4)
  reports Monday–Sunday weekly entry counts and average
  mood/energy over journalled days only (a missing day is
  excluded, never counted as mood 0), recorded focus minutes and
  habit check-ins per week, grouped averages (mood on
  recorded-focus days vs none, habit-check-in days vs none), and
  **Pearson correlations** between mood/energy and same-day
  recorded focus minutes / habit check-ins. Correlations need at
  least 5 journalled days and variation on both sides, otherwise
  `r` is `null` with the reason stated. Honest limits: this is
  **descriptive only — correlation is not causation**, focus and
  habits only count what was recorded in PIOS (a day with no
  recorded focus pairs as 0 recorded minutes, not a claim about
  the whole day), mood is self-reported, sleep/work/health are
  not in the data, and it is **not a diagnosis or medical
  advice**. Nothing about mood is ever inferred from tasks or
  text. Journal entries are part of export/import (schema v2,
  below) — the whole journal, not just the recent-entries page.
- **Goals / OKRs:** quarterly objectives with measurable key
  results. A goal belongs to a calendar quarter (`2027-Q1`;
  `POST /goals`, `GET /goals?quarter=&status=`,
  `GET/PATCH/DELETE /goals/{id}` — completing records
  `completed_at`, reopening clears it, deleting removes its key
  results and links). Each key result
  (`POST /goals/{id}/key-results`, `PATCH/DELETE
  /goals/{id}/key-results/{kr_id}`) has start/current/target
  values, a unit, and a weight; progress is
  `(current - start) / (target - start)` capped at 0–100%, which
  also works for decreasing metrics (80→70 kg at 75 is 50%), and
  `target == start` is a 422 because progress would be undefined.
  Goal progress is the **weighted average** of its key results,
  and `null` — never a fabricated 0% — when it has none.
  `POST /goals/{id}/links` links a task or habit as supporting
  evidence (duplicate 409, missing task/habit 404;
  `DELETE /goals/{id}/links/{kind}/{ref_id}` unlinks): linked
  tasks done/total and linked habits' this-week check-ins show
  beside the goal but **do not change the percentage** — finishing
  linked tasks is not the same as moving the metric, and only
  updating a key result's current value moves it. Reaching 100%
  does not auto-complete a goal; status stays a human decision.
  `GET /goals/quarter?quarter=&date=` is the quarterly view: that
  quarter's goals with progress bars data, counts by status,
  average progress over active goals that have key results
  (`null` when none do), key results at target, and calendar time
  elapsed in the quarter as context — labelled a calendar fact,
  not a judgement, and **no reminder/notification is sent**.
  Goals, with their key results and task/habit links, are part of
  export/import (schema v2, below).
- **Human approval gate:** every proposal is stored as `pending`.
  `approve`/`reject` only records the human decision; execution of
  approved actions is roadmap, not built.
- **Export / import:** `GET /export` downloads the whole store —
  notes, tasks, approvals, habits (including archived, with nested
  check-ins), journal entries (all of them, not just the recent
  page), goals (with nested key results and task/habit links), and
  focus sessions — as one schema-versioned JSON snapshot
  (`schema_version: 2`, `exported_at`) for backup or moving
  machines. `POST /import` also accepts schema v1 backups
  (notes/tasks/approvals only, from older builds) with their
  original behaviour. It validates the snapshot first (bad version
  or malformed items → 422, nothing written), then inserts in one
  transaction with fresh ids. It **never overwrites existing
  rows**: duplicates — same title + `created_at` for notes/tasks,
  goal + action + `created_at` for approvals, name + `created_at`
  for habits, title + quarter + `created_at` for goals,
  started-at + label + planned minutes for focus sessions, and
  `entry_date` alone for journal entries (an existing date is
  never overwritten), including duplicates inside the payload —
  are skipped and reported as conflicts. Genuinely new children of
  a duplicate parent still land: check-ins attach to the matched
  habit only for dates not already checked in, and key results /
  links are added to a matched goal only when not already present.
  Goal links resolve only through task/habit rows carried in the
  same payload (imported fresh or matched to an existing
  duplicate); a link whose target is not in the payload is skipped
  and reported as unresolvable rather than pointed at a
  coincidental local id, and a focus session whose task cannot be
  resolved imports with `task_id: null` and its label snapshot
  kept. A focus session exported while **running imports as
  abandoned**, never as running — it is not live on the new
  machine, and its ended/elapsed/counted fields stay exactly as
  exported (usually null, never invented). Only **pending**
  approvals import, and they import as pending; decided
  (approved/rejected) approvals are skipped and reported, because
  importing a decision would fabricate a human decision on the new
  machine and reviving a rejected proposal would undo one. The
  result reports received/imported/skipped counts per kind
  (including check-ins, key results, and goal links).
  `POST /import?dry_run=true` returns the exact counts/conflicts
  while writing nothing, so you can preview first (the demo UI does
  preview → import).
- **Demo UI:** `GET /` serves a single-page vanilla-JS interface
  (add note/task, your-memory list, search with scores, plan,
  approve/reject, reminders, focus timer with browser countdown,
  weekly review, knowledge graph, habits with check-in/streaks,
  daily journal with mood/energy trend, quarterly goals with
  key-result progress bars and inline current-value updates,
  mark-done with
  next-occurrence feedback, export download + import preview/apply)
  with no
  external assets — everything stays local.

## Why this exists / what it proves

PIOS is Vaibhav's long-term Personal Intelligence Operating System,
built in public. Instead of starting with the full multi-service vision,
this slice proves the core loop — remember → search → plan → human
approves — as small, tested, runnable software: layered FastAPI,
SQLite storage, ranking search, an approval gate, Docker, pytest and
CI. It is deliberately honest about its limits (rule-based planner,
hybrid lexical + local LSA-embedding search, no connectors yet) and
documents every update in
[`CHANGELOG.md`](CHANGELOG.md).

## What it does not do (yet)

- No email/calendar/GitHub connectors — see Privacy below.
- No LLM planning, no transformer embeddings (search embeddings are
  local LSA only). Roadmap, see below. The UI is a
  minimal demo page, not a polished product frontend.
- No auth/multi-user: it is a single-user local demo. Do not expose it
  to the internet as-is.

## Architecture

```mermaid
flowchart LR
    U[You] -->|notes / tasks| API[FastAPI app]
    API --> DB[(SQLite<br/>local file)]
    API --> S[Hybrid lexical + local LSA search]
    API --> P[Rule-based planner]
    P -->|proposals| A{Approval queue<br/>pending}
    A -->|approve / reject| U
    A -.->|execution: roadmap| X[Not built]
```

Layering: `app/main.py` (routes) → `app/store.py` (SQLite),
`app/search.py` (ranking), `app/planner.py` (proposals),
`app/recurrence.py` (recurring-task date arithmetic + reminders),
`app/review.py` (weekly review aggregation),
`app/graph.py` (knowledge-graph derivation),
`app/focus.py` (focus-session counting rules + stats),
`app/habits.py` (habit streak/weekly-completion rules),
`app/journal.py` (journal trend/correlation rules),
`app/goals.py` (goal/key-result progress + quarterly view rules),
`app/portability.py` (export/import),
`app/models.py` (schemas).

## Quick start

Docker (one command):

```bash
cd pios_slice
docker compose up --build
# API docs: http://localhost:8000/docs
```

Local Python 3.11+:

```bash
cd pios_slice
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Configuration is via environment variables only — see `.env.example`.
No secrets are required; the slice makes no external calls.

## 2-minute demo

```bash
cd pios_slice
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/seed_demo.py   # clearly-labelled fictional demo data
uvicorn app.main:app --reload
```

Then open <http://localhost:8000/> and:

1. **Search** `spring boot` — seeded notes/tasks come back ranked
   with scores.
2. **Check Today's plan, Reminders, Focus session, Habits, Daily
   journal, Goals this quarter, Weekly review and the Knowledge graph** — the seeded
   DSA habit has a streak at risk today; check in to extend it.
   The seeded demo goal shows weighted key-result progress
   (40%) with a linked task and habit as evidence; update a key
   result's current value and watch the percentage move. The
   seeded journal week (labelled demo entries, today left
   blank) shows the mood/energy trend card; write today's entry
   to see it update. Start a 1-minute
   focus session on a
   seeded task to see the browser countdown and today/week stats,
   seeded tasks ranked with priority scores
   and reasons, overdue/soon-due listed by urgency, and seeded
   notes/tasks/tags drawn as a clickable SVG graph (try the
   similarity threshold selector). One seeded task repeats weekly;
   mark it done in Your memory to see the next occurrence appear.
   Then **plan** the goal
   `Apply for backend job roles` — proposals appear under Pending
   approvals, matched against the seeded memory.
3. **Approve or reject** a proposal. Only your decision is recorded;
   nothing is executed (execution is roadmap).
4. Add your own note/task and search again to see memory update.

`seed_demo.py` skips seeding if the database already has data
(`--force` overrides). Delete the SQLite file to remove demo data.
With Docker, seed inside the running container instead:
`docker compose exec pios-slice python scripts/seed_demo.py`.

Screenshots of exactly this flow are in
[`docs/screenshots/`](docs/screenshots/README.md) — real captures from
a seeded local run, regenerated as the UI changes.

## API

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Single-page demo UI |
| GET | `/health` | Liveness check |
| POST / GET | `/notes` | Create / list notes |
| PATCH | `/notes/{id}` | Partially edit a note (title/body/tags; empty patch 422, `created_at` preserved, `updated_at` recorded) |
| DELETE | `/notes/{id}` | Delete a note (privacy control) |
| POST / GET | `/tasks` | Create / list tasks (`?status=` filter) |
| PATCH | `/tasks/{id}` | Partially edit a task (title/detail/status/due_date/tags/recurrence; empty patch or recurrence without due date 422, `created_at` preserved, `updated_at` recorded); completing an open recurring task spawns `next_occurrence` |
| GET | `/reminders?within_days=&date=` | Overdue + soon-due open tasks by urgency (read-only, no notification sent) |
| DELETE | `/tasks/{id}` | Delete a task |
| GET | `/search?q=&limit=` | Ranked search over notes + tasks |
| POST | `/plan` | Propose next actions for a goal (all pending) |
| GET | `/plan/today?date=&capacity=&limit=` | Ranked daily plan + overload warnings + approval summary (read-only) |
| GET | `/review/weekly?date=&limit=` | Monday–Sunday review: completed/created/overdue-carried/decisions, highlights, activity streaks, next-week priorities (read-only) |
| GET | `/graph?threshold=&limit=` | Knowledge graph over notes/tasks/tags: tagged, shared-tag, similarity, mention edges (derived, read-only) |
| POST | `/focus/start` | Start a focus session (`task_id`/`label` optional, `minutes` default 25); 409 if one is already running |
| GET | `/focus/current` | Running focus session with elapsed/remaining, or `null` (never auto-completed) |
| POST | `/focus/{id}/complete` | Record completion; counted minutes = actual elapsed capped at planned |
| POST | `/focus/{id}/abandon` | Record abandonment; partial minutes kept and reported separately |
| GET | `/focus/stats?date=` | Today + Monday–Sunday week focus stats: sessions, completion rate, focus/partial minutes |
| POST / GET | `/habits?date=&include_archived=` | Create / list habits with streak + weekly stats as of a date, plus summary |
| GET / PATCH / DELETE | `/habits/{id}` | One habit / rename, retarget, archive-unarchive / hard-delete with check-ins |
| POST / GET | `/habits/{id}/checkins` | Check in for a date (duplicate 409, future 422, archived 409) / list check-ins |
| DELETE | `/habits/{id}/checkins/{date}` | Undo a check-in |
| POST / GET | `/journal?limit=` | Save a day's entry (one per date, re-save updates; mood/energy 1–5 or blank) / list recent entries |
| GET | `/journal/trend?date=&weeks=` | Weekly mood/energy averages + descriptive correlations with recorded focus minutes and habit check-ins (r withheld below 5 paired days; not causation) |
| GET / DELETE | `/journal/{date}` | One day's entry / delete it |
| POST / GET | `/goals?quarter=&status=` | Create (quarter defaults to current) / list goals with key-result progress (null with no KRs) |
| GET | `/goals/quarter?quarter=&date=` | Quarterly view: goals, status/progress summary, quarter time elapsed as context (read-only) |
| GET / PATCH / DELETE | `/goals/{id}` | One goal / rename, move quarter, complete-abandon-reopen / delete with KRs + links |
| POST | `/goals/{id}/key-results` | Add a key result (start/current/target/unit/weight; target == start is 422) |
| PATCH / DELETE | `/goals/{id}/key-results/{kr_id}` | Update a key result (typically current_value) / delete it |
| POST | `/goals/{id}/links` | Link a task/habit as evidence (duplicate 409; never changes progress %) |
| DELETE | `/goals/{id}/links/{kind}/{ref_id}` | Unlink a task/habit |
| GET | `/approvals?status=` | List proposals by decision state |
| POST | `/approvals/{id}/approve` | Record human approval (no execution) |
| POST | `/approvals/{id}/reject` | Record human rejection |
| GET | `/export` | Download whole store as JSON snapshot (schema v2: notes, tasks, approvals, habits + check-ins, journal, goals + key results/links, focus sessions) |
| POST | `/import?dry_run=` | Import a schema v2 (or v1) snapshot; never overwrites, duplicates skipped, pending approvals only, running focus imports as abandoned; `dry_run=true` previews |

```bash
curl -X POST localhost:8000/notes -H 'content-type: application/json' \
  -d '{"title":"Job hunt","body":"Backend roles in Pune, Spring Boot focus","tags":["career"]}'
curl -X POST localhost:8000/tasks -H 'content-type: application/json' \
  -d '{"title":"Apply to backend roles","due_date":"2026-12-29"}'
curl -X POST localhost:8000/tasks -H 'content-type: application/json' \
  -d '{"title":"Practise SQL","due_date":"2026-12-30","recurrence":"weekly"}'
curl 'localhost:8000/reminders?within_days=7'
curl 'localhost:8000/search?q=spring+boot+roles'
curl 'localhost:8000/plan/today'
curl 'localhost:8000/review/weekly'
curl 'localhost:8000/graph?threshold=0.25'
curl -X POST localhost:8000/focus/start -H 'content-type: application/json' \
  -d '{"minutes":25,"label":"Revise Spring Boot security"}'
curl localhost:8000/focus/current
curl -X POST localhost:8000/focus/1/complete
curl localhost:8000/focus/stats
curl -X POST localhost:8000/habits -H 'content-type: application/json' \
  -d '{"name":"DSA practice","target_per_week":5}'
curl -X POST localhost:8000/habits/1/checkins -H 'content-type: application/json' -d '{}'
curl localhost:8000/habits
curl -X POST localhost:8000/journal -H 'content-type: application/json' \
  -d '{"mood":4,"energy":3,"gratitude":["family call"],"wins":["finished SQL revision"],"tomorrow_focus":"Apply to two backend roles"}'
curl 'localhost:8000/journal/trend?weeks=4'
curl -X POST localhost:8000/goals -H 'content-type: application/json' \
  -d '{"title":"Land a backend role","quarter":"2027-Q1"}'
curl -X POST localhost:8000/goals/1/key-results -H 'content-type: application/json' \
  -d '{"title":"Tailored applications sent","unit":"applications","current_value":18,"target_value":40,"weight":2}'
curl -X PATCH localhost:8000/goals/1/key-results/1 -H 'content-type: application/json' \
  -d '{"current_value":22}'
curl 'localhost:8000/goals/quarter?quarter=2027-Q1'
curl -X POST localhost:8000/plan -H 'content-type: application/json' \
  -d '{"goal":"Apply for backend job roles"}'
curl -X POST localhost:8000/approvals/1/approve
curl -OJ localhost:8000/export
curl -X POST 'localhost:8000/import?dry_run=true' -H 'content-type: application/json' \
  --data-binary @pios-export-20261227-120000.json
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

85 tests. Covers note/task CRUD and delete (including partial note
and task edits: omitted fields kept, `created_at` preserved,
`updated_at` null until first edit, empty/blank/null patch 422,
edited body/detail searchable, task due-date clearing with the
recurrence guard, edit-and-complete spawning the edited occurrence,
`updated_at` surviving export/import, legacy databases gaining the
columns without backfill), status pipeline + filtering,
goals/OKRs (CRUD with null progress before key results,
weighted/capped KR progress incl. decreasing metrics and
overshoot, target==start 422, 100% not auto-completing, task/habit
links as evidence that never moves the percentage, quarterly view
summary/time-elapsed/date resolution/empty-quarter null average,
pre-goals database gaining the tables, UI markers),
journal (save/upsert-same-date/validation/future-422/delete,
weekly mood/energy averages with missing days excluded,
correlations with recorded focus minutes and habit check-ins,
r withheld below 5 paired days and without variation, grouped
averages, empty trend, pre-journal database gaining the table,
UI markers),
habits (CRUD + validation, check-in/duplicate-409/future-422/undo,
today-grace streak at risk vs broken after a missed day, longest
streaks, weekly completion capped at 100% with week-streak
in-progress grace, as-of `?date=` excluding later check-ins,
archive refusing check-ins while keeping history, empty summary
with null average rate, pre-habit database gaining both tables,
UI markers),
focus sessions (start/complete/abandon lifecycle, one-running 409,
double-end 409, minutes/task validation, counted minutes as actual
elapsed capped at planned, today/week stats with completion rate
and partial minutes from seeded timestamps, empty stats with null
rate, pre-focus database gaining the table in place, UI timer
markers), knowledge graph (note/task/tag nodes, case-insensitive tag
identity, tagged/shared-tag edges incl. ubiquitous-tag hairball
guard, similarity threshold + score-breakdown arithmetic,
phrase/wikilink mention links with short-title and self-mention
guards, empty/isolated graph, most-recent limit truncation,
pairwise-similarity units),
weekly review with seeded dates (completed/created/approval-decision
counts, overdue carried, next-week planner priorities, highlights/
top tags, per-day activity and streaks, empty store, limit bounds),
completed_at/decided_at lifecycle (set on done/decision, preserved
on repeated done, cleared on reopen), pre-timestamp database
migration with unknown dates never backfilled, and completed_at
surviving export→import (older exports importing as unknown),
recurrence date arithmetic (daily/weekly/monthly, month-end and
leap-year clamping), spawn-on-complete (chaining, no double-spawn,
dropped/non-recurring spawn nothing, recurrence-without-due-date
422), reminders ordering/urgency/window bounds, pre-recurrence
database migration, recurrence surviving export→import (and older
exports without the field importing as `none`), search
ranking (hybrid lexical, LSA synonym matching from co-occurrence,
score-breakdown arithmetic, small-corpus fallback), daily-plan scoring
order/breakdown/reasons, overload + WIP warnings, empty plan and
approval-queue summary, export shape/download header, export→import
round-trip into a fresh store (pending approvals only), schema v2
export/import covering habits (archived included) + check-ins,
journal (whole journal beyond the list limit, date conflicts never
overwriting), goals + key results + task/habit links (unresolvable
links skipped/reported, children attaching to duplicate parents),
and focus sessions (completed history, running importing as
abandoned), v1 backups still importing, re-import as all-duplicates
with no growth, dry-run writing nothing for every kind, import
de-duplication with no overwrite of existing rows, invalid-payload
422s (schema version, malformed items incl. new-kind validators,
non-JSON),
planner creating pending-only proposals (and no auto-created
tasks), the approve/reject flow including double-decision conflicts,
the demo UI route, demo seeding counts/idempotence, input validation
(blank titles, bad due dates, blank search), 404s, and security
headers.

## Privacy

- Data lives in a local SQLite file (`PIOS_DB_PATH`); nothing leaves
  the machine and there are no external calls by default.
- Delete endpoints exist for notes and tasks; deleting the DB file
  removes everything.
- An export file contains your whole memory in plain JSON — treat it
  like the database file and store it somewhere private. Import only
  files you trust; there is no auth on this local demo.
- **Email, calendar and GitHub are NOT connected.** Before any
  connector is added, PIOS requires explicit consent gates: per-source
  opt-in, read-only first, scoped permissions, visible audit log of
  what was read/proposed, and the same human-approval gate before any
  action is taken on connected data.

## Roadmap

1. Transformer embeddings behind the existing `rank()` interface
   (current search is hybrid lexical + local LSA embeddings learned
   from the user's own corpus; a pretrained model would know synonyms
   the corpus has never shown it).
2. Optional LLM planner (local Ollama first) behind the same approval gate.
3. Richer UI over this API (current page is a minimal demo) and a
   short demo GIF; screenshots already live in `docs/screenshots/`.
4. Execution of approved actions, one safe action type at a time,
   with audit log and undo where possible.
5. Connectors (GitHub → calendar → email) only after the consent
   gates above are implemented and tested.

## Author

Vaibhav Parihar — [GitHub](https://github.com/vaibhavparihar05) ·
[LinkedIn](https://www.linkedin.com/in/vaibhav-parihar-83b3b7217)

Part of PIOS, designed in public and labelled in progress throughout.
See [`SLICE_PLAN.md`](SLICE_PLAN.md) for how this slice fits the roadmap.
