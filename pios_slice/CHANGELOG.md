# PIOS Changelog

Every PIOS update/commit is recorded here: date, commit, what changed, why,
tests/CI result, and next step. Status: **in progress** — this log only
claims what was actually built and verified.

## 2027-01-02 — Tasks can be edited in place

- **Commit:** recorded after push.
- **What:** `PATCH /tasks/{id}` is now a partial edit of title,
  detail, status, due_date, tags, and/or recurrence (omitted
  fields keep their values; `due_date: null` clears the date;
  explicit null for any other field, an empty patch, or a blank
  title is a 422; unknown id is a 404; tags are cleaned/deduped
  exactly as on create). The merged task must still satisfy
  recurrence-needs-a-due-date, so clearing the due date of a
  recurring task is rejected with nothing written. Tasks gained
  an `updated_at` column, set on the first edit and shown in the
  API, the demo UI ("edited <date>" plus an Edit task button),
  and export/import. `created_at` is always preserved, and
  editing + completing a recurring task in one PATCH spawns the
  next occurrence with the edited fields.
- **Why:** notes became editable on 31 Dec but tasks were still
  status-only, so fixing a task title, moving a due date, or
  changing recurrence meant deleting and recreating it — losing
  its creation date and breaking goal links, focus history, and
  the weekly review timeline that reference it.
- **Honest label:** `updated_at` is `null` until a task is edited
  through the API. Legacy databases gain the column in place
  with existing rows left `null`, and older exports without the
  field import as `null` — an unknown edit time is reported as
  unknown, never backfilled. There is no edit history/versioning;
  only the latest edit time is recorded. PIOS remains **in
  progress**.
- **Tests/CI:** 85 pytest tests passed locally (81 existing + 4
  new: partial edit preserving omitted fields/`created_at` with
  `updated_at` set, due-date clearing, edited detail searchable
  and UI marker; empty/blank/null patch and recurrence-guard
  422s plus unknown-id 404 leaving the task untouched;
  edit-and-complete spawning the edited next occurrence;
  `updated_at` surviving export→import, older exports importing
  as null, and a pre-`updated_at` database gaining the column
  without backfill). CI result recorded after push.
- **Next step:** profile/portfolio numbers refresh (PIOS 85
  tests; Guardian v0.13.0/35 checks/117 tests), then the next
  PIOS slice item from the roadmap.

## 2026-12-31 — Notes can be edited in place

- **Commit:** recorded after push.
- **What:** `PATCH /notes/{id}` partially edits a note's title,
  body, and/or tags (omitted fields keep their values; an empty
  patch or a blank title is a 422; unknown id is a 404; tags are
  cleaned/deduped exactly as on create). Notes gained an
  `updated_at` column, set on the first edit and shown in the API,
  the demo UI ("edited <date>" plus an Edit note button), and
  export/import. `created_at` is always preserved.
- **Why:** notes were create/list/delete only, so fixing a typo or
  extending a note meant deleting and recreating it — losing its
  original creation date and breaking the memory timeline the
  weekly review and graph derive from.
- **Honest label:** `updated_at` is `null` until a note is edited
  through the API. Legacy databases gain the column in place with
  existing rows left `null`, and older exports without the field
  import as `null` — an unknown edit time is reported as unknown,
  never backfilled. There is no edit history/versioning; only the
  latest edit time is recorded. PIOS remains **in progress**.
- **Tests/CI:** 81 pytest tests passed locally (77 existing + 4
  new: partial edit preserving omitted fields/`created_at` with
  `updated_at` set and the edited body searchable; empty/blank
  patch 422 and unknown id 404 leaving the note untouched;
  `updated_at` surviving export→import while a v1 export without
  it imports as null; a pre-`updated_at` database gaining the
  column without backfill). CI result recorded after push.
- **Next step:** profile/portfolio numbers refresh (PIOS 81 tests;
  Guardian v0.11.0/32 checks/102 tests), then the next PIOS slice
  item from the roadmap.

## 2026-12-29 — Export/import schema v2: whole-store backup

- **Commit:** recorded after push.
- **What:** `GET /export` now writes `schema_version: 2` covering
  the whole store — notes, tasks, approvals, habits (including
  archived, with nested check-ins and `archived_at`), journal
  entries (all of them via a new `limit=None` store path, not the
  30-entry recent page), goals (nested key results and task/habit
  links), and focus sessions. `POST /import` accepts v2 and still
  accepts schema v1 backups (notes/tasks/approvals) with their
  original behaviour; a v1 payload carrying v2 kinds is a 422.
  Import stays conservative: validate before writing, one
  transaction, fresh ids, never overwrite/delete existing rows,
  duplicates skipped and reported (habits by name + `created_at`,
  goals by title + quarter + `created_at`, journal by
  `entry_date` alone, focus by started-at + label + planned
  minutes, content fallbacks when `created_at` is absent), only
  pending approvals import as pending, and `dry_run` writes
  nothing with the same counts. New children of a duplicate
  parent still land where genuinely new (check-ins for unchecked
  dates on the matched habit; key results/links not already on
  the matched goal). Goal links resolve only through task/habit
  rows in the same payload and are skipped/reported when
  unresolvable or already linked; focus `task_id` remaps the same
  way or becomes null with the label snapshot kept. The import
  result gained per-kind counts for habits, check-ins, journal
  entries, goals, key results, goal links, and focus sessions
  (existing fields unchanged; v1 imports report them as zero).
  Demo UI export hint and import summary now name all kinds.
- **Why:** Habits, journal, goals, and focus sessions had become
  real recorded history, but a backup silently omitted them — a
  restore would have lost streaks, entries, OKRs, and focus
  history while looking complete.
- **Honest label:** a focus session exported while **running
  imports as abandoned**, never as running — it is not live on
  the new machine, importing it as running would block new
  sessions and fake live state, and its ended/elapsed/counted
  fields stay exactly as exported (usually null, never
  invented). A journal date that already exists is **never
  overwritten**, even by different content. PIOS remains **in
  progress**; this closes the export/import roadmap item, not
  the slice.
- **Tests/CI:** 77 pytest tests passed locally (67 existing, with
  export-shape/count assertions updated for schema v2, + 10 new:
  v2 round-trip into a fresh store incl. archived habit +
  check-ins, journal, goal + key result + links to imported
  task/habit, completed focus; re-import all-duplicates with no
  growth; v1 payload still imports and v1-with-v2-kinds 422s;
  dry-run writes nothing for the new kinds and previews the
  applied counts; journal date conflict never overwrites;
  running focus imports as abandoned and does not block a new
  session; unresolvable goal links skipped/reported; check-ins/
  key results/links attaching to duplicate parents, then
  already-linked on re-import; whole journal exported beyond
  the 30-entry list limit; invalid new-kind items 422 with
  nothing written). CI recorded after push. Screenshots not
  regenerated (no UI layout change; only the export hint text
  and import summary wording changed).
- **Next:** Transformer embeddings behind `rank()`; demo GIF;
  live-demo hosting decision.

## 2026-12-27 — Goals / OKRs: quarterly objectives, key-result progress

- **Commit:** recorded after push.
- **What:** New `goals`, `key_results`, and `goal_links` tables
  (created in place on older databases) and endpoints in new
  `app/goals.py` + routes: `POST /goals` (quarter `YYYY-Qn`,
  default current quarter), `GET /goals?quarter=&status=`,
  `GET/PATCH/DELETE /goals/{id}` (completing records
  `completed_at`, reopening clears it; delete removes key
  results and links), `POST /goals/{id}/key-results` and
  `PATCH/DELETE /goals/{id}/key-results/{kr_id}` (start/current/
  target values, unit, weight), `POST /goals/{id}/links` +
  `DELETE /goals/{id}/links/{kind}/{ref_id}` linking tasks and
  habits as evidence, and `GET /goals/quarter?quarter=&date=`
  quarterly view (goals with progress, counts by status, average
  active progress, key results at target, quarter start/end,
  days elapsed/remaining, time-elapsed percent). Key-result
  progress is `(current - start) / (target - start)` capped at
  0–100% (decreasing metrics work: 80→70 at 75 is 50%;
  overshoot/backsliding cap instead of distorting the average);
  goal progress is the weight-weighted average. Demo UI gained a
  Goals this quarter card: quarter summary line, progress bars,
  key-result rows with inline current-value update, add-goal and
  add-key-result forms. Demo seed now adds one labelled goal for
  the current quarter (two key results, 40% weighted progress,
  linked demo task + habit).
- **Why:** Tasks, habits, focus, and journal record days and
  weeks; nothing recorded the quarter-level objective they serve
  or whether its measurable results are moving. OKRs close the
  loop from daily plan to quarterly outcome.
- **Honest label:** a goal with no key results reports progress
  **`null`, never a fabricated 0%**, and the quarterly average
  covers only active goals that have key results (null when none
  do). **Linked tasks/habits never change the percentage** —
  finishing linked tasks is not moving the metric; only the user
  updating a key result's current value does, and linked
  evidence (tasks done/total, habit check-ins this week) is
  shown beside the goal instead. Reaching 100% does **not**
  auto-complete a goal; status is a human decision with a
  recorded timestamp. Quarter time elapsed is a calendar fact
  for context, explicitly not a judgement, and **no
  reminder/notification is sent**. `target == start` is a 422
  (progress undefined). Goals are not yet in export/import —
  roadmap, stated in README.
- **Tests/CI:** 67 pytest tests passed locally (61 existing + 6
  new: goal CRUD/null-progress/quarter validation/complete-
  reopen timestamps/delete, weighted + capped KR progress with
  overshoot and target==start 422s, decreasing-metric progress
  with backsliding capped at 0, task/habit links as evidence
  that does not move progress incl. duplicate-409/missing-404/
  unlink, quarterly view summary/time-elapsed/date-resolution/
  empty-quarter null average + UI markers, pre-goals database
  gaining the tables; seed-count test updated for 1 goal). Seed
  smoke-tested (5 notes / 5 tasks / 2 habits / 7 journal
  entries / 1 goal at 40.0% weighted progress with task+habit
  links read back). JS syntax checked with `node --check`; zero
  external assets preserved. CI recorded after push. Screenshots
  not regenerated (new UI card); fold into the next screenshot
  refresh.
- **Next:** Goals + journal + habits + focus sessions in
  export/import; transformer embeddings behind `rank()`; demo
  GIF; live-demo hosting decision.

## 2026-12-27 — Daily journal: mood/energy, gratitude, wins, trend

- **Commit:** recorded after push.
- **What:** New `journal_entries` table (created in place on
  older databases; UNIQUE entry_date — one entry per calendar
  date, re-saving updates it in place preserving id/created_at)
  and endpoints in new `app/journal.py` + routes: `POST /journal`
  (date default today, backfill allowed, >1 day future is 422;
  mood/energy self-reported 1–5, either may be blank; gratitude
  and wins lists trimmed/deduped, tomorrow_focus one line),
  `GET /journal` (recent first), `GET/DELETE /journal/{date}`,
  and `GET /journal/trend` (`?date=` as-of, `?weeks=` 1–12
  default 4): Monday–Sunday weekly entry counts and average
  mood/energy over journalled days only, recorded focus minutes
  (completed sessions, counted minutes) and habit check-ins per
  week, grouped averages (mood on recorded-focus days vs none,
  habit-check-in days vs none, with day counts), and Pearson
  correlations of mood/energy against same-day recorded focus
  minutes and habit check-ins. Demo UI gained a Daily journal
  card: date/mood/energy/gratitude/wins/tomorrow-focus form
  (prefilled from the selected date's entry), recent entries
  list, and a trend line with weekly average and correlations.
  Demo seed now adds 7 labelled journal entries over the past
  week (today left blank for the user).
- **Why:** Tasks, focus, and habits record what was done; nothing
  recorded how the day felt or what to carry into tomorrow. A
  one-minute journal closes that loop and lets the weekly review
  sit next to mood/energy context instead of only output counts.
- **Honest label:** mood/energy are **self-reported and may be
  blank** — never inferred from tasks, focus, or text, and a
  missing day is excluded from averages, never counted as mood
  0. Correlations are **descriptive only: correlation is not
  causation**. They pair journalled days with what PIOS recorded
  that day (no recorded focus = 0 recorded minutes, not a claim
  about the whole day), need at least 5 paired days and
  variation on both sides or `r` is `null` with the reason
  stated, and carry the not-a-diagnosis / not-medical-advice
  caveat in the API note, README, and UI. Journal entries are
  not yet in export/import — roadmap, stated in README.
- **Tests/CI:** 61 pytest tests passed locally (56 existing + 5
  new: CRUD/upsert-same-date/validation/future-422/delete,
  weekly averages with empty-week nulls + focus/habit weekly
  totals + correlations/grouped averages on a seeded week,
  correlation withheld below 5 paired days and without mood
  variation while energy correlation reports, empty trend + UI
  markers, pre-journal database gaining the table; seed-count
  test updated for 7 journal entries). Seed smoke-tested (5
  notes / 5 tasks / 2 habits / 7 journal entries; trend average
  mood and mood-vs-habit-checkins r read back). JS syntax
  checked with `node --check`; zero external assets preserved.
  CI recorded after push. Screenshots not regenerated (new UI
  card); fold into the next screenshot refresh.
- **Next:** Journal + habits + focus sessions in export/import;
  transformer embeddings behind `rank()`; demo GIF; live-demo
  hosting decision.

## 2026-12-27 — Habit tracking: check-ins, streaks, weekly completion

- **Commit:** recorded after push.
- **What:** New `habits` + `habit_checkins` tables (created in
  place on older databases; UNIQUE habit+date so a check-in can
  never double-count) and endpoints in new `app/habits.py` +
  routes: `POST /habits` (`target_per_week` 1–7, default 7 =
  daily), `GET /habits` (`?date=` as-of stats,
  `?include_archived=`) with a summary (active, checked today,
  streaks at risk, weekly targets met, average weekly completion
  — `null` when no active habits), `GET/PATCH/DELETE
  /habits/{id}` (archive keeps history and refuses check-ins;
  delete hard-deletes habit + check-ins),
  `POST/GET /habits/{id}/checkins` and
  `DELETE /habits/{id}/checkins/{date}` (undo). Each habit
  reports checked-today, current/longest day streaks,
  current/longest week streaks (Monday–Sunday weeks meeting the
  target), this/last week check-ins vs target with completion
  capped at 100%, last-7-days, last-28-days vs 4× target, and
  totals. Demo UI gained a Habits card: add-habit form with
  target selector, per-habit streak/weekly line, last-7-days
  dots, weekly progress bar, check-in/undo-today and archive
  buttons, summary line; the UI sends its local date. Demo seed
  now adds 2 labelled habits with relative check-in offsets
  (DSA streak at risk today, morning walk 3/week).
- **Why:** Tasks and focus sessions cover one-off work and
  sitting down to do it; nothing covered the repeated daily
  behaviours (DSA practice, walks, revision) that actually
  compound. Streaks + a weekly target make consistency visible
  without gamifying it into fiction.
- **Honest label:** only days the user checks in count — nothing
  is inferred from tasks or focus sessions, and **no
  reminder/notification is sent**. Streaks are strict: **a
  missed day breaks the day streak, no skip/freeze days**; the
  only grace is today-not-yet-checked (streak through yesterday
  stands, flagged `streak_at_risk`) and the current week not
  breaking a week streak before it ends. Backfilling past days
  is allowed (the user is the source of truth for their habits);
  more than one day in the future is a 422 (one day covers
  timezones ahead of UTC). Weekly completion caps at 100% —
  extra check-ins show in the count, not as >100%. Habits are
  not yet in export/import — roadmap, stated in README.
- **Tests/CI:** 56 pytest tests passed locally (50 existing + 6
  new: CRUD/check-in/duplicate-409/future-422/undo/validation,
  today-grace streak at risk vs broken after a missed day +
  longest streak + last-7-days, weekly completion/week-streak
  grace/cap + last-28-days + as-of date excluding later
  check-ins, archive refusing check-ins with history kept +
  summary, empty summary null average + UI markers, pre-habit
  database gaining both tables). Seed smoke-tested (5 notes /
  5 tasks / 2 habits, DSA streak 4 at risk). JS syntax checked
  with `node --check`; zero external assets preserved. CI
  recorded after push. Screenshots not regenerated (new UI
  card); fold into the next screenshot refresh.
- **Next:** Habits + focus sessions in export/import;
  transformer embeddings behind `rank()`; demo GIF; live-demo
  hosting decision.

## 2026-12-27 — Focus sessions: Pomodoro-style timer records and stats

- **Commit:** recorded after push.
- **What:** New `focus_sessions` table (created in place on older
  databases; task reference is a plain id plus a label snapshot, so
  deleting a task does not erase focus history) and endpoints in
  new `app/focus.py` + routes: `POST /focus/start` (`task_id`
  optional, must be an open task — done/dropped is 422, missing is
  404; `label` optional, defaults to the task title or "Focus
  session"; `minutes` default 25, 1–180), `GET /focus/current`
  (running session with elapsed/remaining/overdue as of now, or
  `null`), `POST /focus/{id}/complete`,
  `POST /focus/{id}/abandon`, and `GET /focus/stats` (`?date=`
  optional) reporting today and the Monday–Sunday week: sessions
  started/completed/abandoned/running, completion rate
  (completed ÷ ended, `null` when nothing has ended), focus
  minutes, partial minutes, total recorded, planned minutes.
  One session at a time (second start = 409) and ending an
  already-ended session = 409, so history cannot be rewritten.
  Demo UI gained a Focus session card: open-task selector, label,
  minutes, browser countdown with progress bar derived from the
  server-recorded start time (survives reload via
  `/focus/current`), complete/abandon buttons, and a today/week
  stats line.
- **Why:** The planner and daily plan decide *what* to do next;
  nothing helped actually sit down and do it, or showed whether
  planned focus time is happening. A timer tied to real tasks,
  with honest stats, closes that loop.
- **Honest label:** the server only records the user's
  start/complete/abandon actions — **no background timer,
  scheduler, or notification**, and a session whose planned time
  has passed is reported `overdue`, never auto-completed; the
  countdown is client-side only. Counted minutes are actual
  elapsed time **capped at planned** (early finish counts only
  time spent; a forgotten timer counts no more than planned),
  abandoned partial minutes are reported separately, sessions
  bucket by start date (UTC), and starting/completing a session
  does not change the linked task's status. Focus sessions are
  not yet in export/import — roadmap, stated in README.
- **Tests/CI:** 50 pytest tests passed locally (44 existing + 6
  new: lifecycle with task-label snapshot and near-zero counted
  minutes on immediate completion, abandon partial + double-end
  409s + 404s, one-running 409 + minutes/task validation + blank
  label fallback, today/week stats from seeded timestamps
  including the planned cap, early-finish counting, previous-week
  exclusion and running excluded from the rate denominator, empty
  stats with null completion rate + UI markers, pre-focus database
  gaining the table with rows intact). JS syntax checked with
  `node --check`; zero external assets preserved. CI recorded
  after push. Screenshots not regenerated (new UI card); fold into
  the next screenshot refresh.
- **Next:** Focus sessions in export/import; transformer
  embeddings behind `rank()`; demo GIF; live-demo hosting
  decision.

## 2026-12-27 — Knowledge graph over notes, tasks, and tags

- **Commit:** recorded after push.
- **What:** New `GET /graph` (`?threshold=` default 0.25, 0–1;
  `?limit=` default 100, max 500) deriving a graph from existing
  memory in new `app/graph.py`: note/task/tag nodes (tag identity
  case-insensitive, first-seen spelling as label, degree counts)
  and four edge types — `tagged` (item → tag), `shared_tag`
  (items sharing tags, weighted/labelled by the shared tags; a
  tag on over 60% of items in a corpus of 5+ keeps its tag node
  but creates no shared-tag edges, so the demo seed's `demo` tag
  cannot hairball the graph), `similar` (pairwise similarity at
  or above the threshold, with word/char/embedding breakdown),
  and `mentions` (directed exact-title links, plain phrase or
  `[[wikilink]]`, titles under 4 characters never match, no
  self-mentions). Summary counts per node/edge type, isolated
  nodes, and `truncated` when the limit keeps only the most
  recently created items. Similarity reuses search's exact
  scoring recipe via new `pairwise_similarities()` in
  `app/search.py` (LSA factorisation factored out of
  `_lsa_cosines`, behaviour unchanged). Demo UI gained a
  Knowledge graph card: deterministic force-ish SVG layout (same
  memory, same drawing; zero external assets), legend, threshold
  selector, click/keyboard node inspection highlighting
  neighbours and listing connections, refreshing after
  note/task/import changes.
- **Why:** Search finds items and the planner ranks tasks, but
  nothing showed how memory connects. A graph makes clusters,
  hubs, and orphans visible — and gives mentions/tags a payoff
  beyond filtering.
- **Honest label:** a **derived, read-only view** — nothing is
  stored for the graph and nothing is created/moved/executed.
  Similarity is the same hybrid lexical + **local LSA-embedding**
  signal as search, **not transformer embeddings**; edges only
  reflect vocabulary the user's own corpus demonstrates.
  Mentions are exact-title matching, not entity recognition —
  paraphrases/pronouns do not link. Pairwise similarity is
  O(n²), hence the reported item cap.
- **Tests/CI:** 44 pytest tests passed locally (37 existing + 7
  new: nodes/tagged/shared-tag edges + case-insensitive tag
  identity + degree/determinism/read-only, similarity threshold
  gating + breakdown arithmetic + out-of-range 422s, phrase and
  wikilink mentions with short-title/self guards, empty and
  isolated graph + UI markers/zero external assets,
  most-recent limit truncation, pairwise-similarity units,
  ubiquitous-tag hairball guard). Seeded smoke test: 17 nodes /
  35 edges (3 shared-tag, 13 similar). CI recorded after push.
  Screenshots not regenerated (new UI card); fold into the next
  screenshot refresh.
- **Next:** Transformer embeddings behind `rank()`; demo GIF;
  live-demo hosting decision.

## 2026-12-27 — Weekly review: completed, created, carried, decisions, streaks, next week

- **Commit:** recorded after push.
- **What:** New `GET /review/weekly` (`?date=` resolves to the
  Monday–Sunday week containing it, default today; `?limit=` caps
  next week's priorities, default 5, max 20) returning: tasks
  completed this week, notes/tasks/approvals created, overdue tasks
  carried into the week and still open (with days overdue as of the
  reference date), approval decisions (approved/rejected lists,
  pending total + oldest pending), plain-language highlights, top
  tags across the week's created/completed items, per-day activity
  counts with active days and current/longest active-day streaks,
  and next week's priorities ranked by the planner's published
  scoring as of next Monday (open tasks due by next Sunday or
  undated; far-future tasks excluded). Item lists are capped at 50
  with `lists_truncated`; summary counts are always true totals.
  Aggregation logic in new `app/review.py`; schemas in
  `app/models.py`. To support it honestly, tasks gained
  `completed_at` (set when entering `done`, preserved on a repeated
  done PATCH, cleared on reopen; a task created already-done
  records its creation time) and approvals gained `decided_at` —
  schema columns plus in-place migration for existing databases,
  exposed in task/approval API output, and preserved through
  export/import. Demo UI gained a Weekly review card (summary,
  highlights, next-week priorities, activity/streak/top-tag line)
  that refreshes after note/task/approval/import changes.
- **Why:** The daily plan looks forward and reminders look at what
  is slipping, but nothing looked back: a weekly review is the
  reflection loop that makes the memory/planner data worth keeping,
  and next-week priorities close the loop into planning again.
- **Honest label:** **rule-based aggregation, not an LLM**, derived
  only from recorded timestamps (`created_at` / `completed_at` /
  `decided_at`) and published planner scoring. There is no event
  log and **no search history is logged**, so highlights are
  derived from the week's records — search behaviour is never
  claimed or reconstructed. Done/decided rows with no recorded
  date (legacy databases, older imports without the fields) are
  counted separately as unknown-date and excluded from the week,
  never backfilled or guessed. It is a snapshot of current records:
  a completed-then-reopened task does not count as completed and
  deleted rows leave no trace. Activity days use the date part of
  the stored UTC timestamps; the current streak ends exactly on
  the reference date (0 if that day has no recorded event).
  Read-only: nothing is created, moved, decided, or executed.
- **Tests/CI:** 37 pytest tests passed locally (31 existing + 6 new:
  weekly counts for completed/created/approval decisions with
  seeded dates, overdue-carried + next-week priorities/highlights/
  top tags + limit bounds, per-day activity and streak arithmetic,
  empty store + UI card, completed_at/decided_at lifecycle,
  pre-timestamp DB migration with unknown dates reported not
  guessed, and completed_at export→import round-trip incl. older
  exports importing as unknown). CI recorded after push.
- **Next:** Transformer embeddings behind `rank()`; demo GIF;
  live-demo hosting decision.

## 2026-12-27 — Recurring tasks + reminders

- **Commit:** recorded after push.
- **What:** Tasks gained a `recurrence` field (`none` / `daily` /
  `weekly` / `monthly`; schema column + in-place migration for
  existing databases, API, daily-plan output, export/import — older
  exports without the field import as `none`). Recurring tasks
  require a due date (422 otherwise). Completing an open
  (todo/doing) recurring task spawns exactly one next occurrence in
  the same transaction: a fresh `todo` copying title/detail/tags/
  recurrence, due one interval after the *previous due date* so
  cadence does not drift, with monthly month-end clamping
  (31 Jan → 28 Feb, 29 in a leap year; clamp is not sticky). The
  spawned task returns as `next_occurrence` on `PATCH /tasks/{id}`;
  re-marking a done task or completing a dropped/non-recurring one
  spawns nothing. New `GET /reminders` (`?within_days=` default 7,
  0–90, optional `?date=`) lists overdue + soon-due open tasks
  most-urgent-first (earliest due, then doing before todo, then id)
  with urgency buckets (`overdue` / `due_today` / `due_soon` /
  `upcoming`), `days_until`, plain-language labels, and summary
  counts. Date logic in new `app/recurrence.py`. Demo UI: recurrence
  select on the task form, Reminders card, recurrence chips, and a
  Mark-done button on open tasks that reports the next occurrence.
  Demo seed's SQL task now repeats weekly.
- **Why:** Real personal tasks repeat (practice, reviews, bills) and
  a task list alone does not surface what is about to slip. Both
  work offline with plain date arithmetic — no scheduler, no keys.
- **Honest label:** there is **no background scheduler and no
  notification is sent** — reminders are a read-only list; email/
  push channels remain roadmap behind consent gates. Completing a
  task very late can make the next occurrence already due/overdue;
  it appears in reminders instead of being silently skipped.
  Recurrence intervals are fixed (no custom RRULEs/end dates yet).
- **Tests/CI:** 31 pytest tests passed locally (25 existing + 6 new:
  date arithmetic incl. month-end/leap clamping, spawn-on-complete
  with chaining and no double-spawn, spawn only from open +
  validation 422s, reminders ordering/urgency/window bounds, empty
  reminders + UI controls, pre-recurrence DB migration and
  recurrence export→import round-trip). CI recorded after push.
- **Next:** Transformer embeddings behind `rank()`; demo GIF;
  live-demo hosting decision.

## 2026-12-27 — Export/import: JSON snapshot, dry-run preview, no-overwrite import

- **Commit:** recorded after push.
- **What:** `GET /export` downloads the whole local store (notes,
  tasks, approvals, oldest first) as one JSON snapshot with
  `schema_version: 1` and `exported_at`, served as a file download.
  `POST /import` takes that snapshot back: full schema validation
  first (unsupported version or malformed items → 422, nothing
  written), then a single-transaction insert with fresh ids (export
  ids are informational only). Existing rows are never overwritten
  or deleted; duplicates — title + `created_at` for notes/tasks,
  goal + action + `created_at` for approvals, including duplicates
  within the payload — are skipped and returned as conflicts with
  per-kind received/imported/skipped counts. Only pending approvals
  import, as pending; decided approvals are skipped and reported.
  `?dry_run=true` computes the identical report and writes nothing.
  Demo UI gained an "Export / import your data" card: download
  export, choose a file, preview import, then import. Logic in new
  `app/portability.py`; schemas in `app/models.py`; one-transaction
  `Store.import_batch`.
- **Why:** Local-first only works if the user owns their data —
  backup and moving machines must not mean copying a SQLite file by
  hand or trusting a cloud sync.
- **Honest label:** plain unencrypted JSON (README warns to store it
  privately); no auth, as with the rest of this single-user local
  demo. Decided approvals deliberately do not transfer: importing a
  decision would fabricate a human decision on the new machine, and
  reviving a rejected proposal as pending would undo one.
- **Tests/CI:** 25 pytest tests passed locally (19 existing + 6 new:
  export shape/download header, round-trip into a fresh store with
  pending-only approvals, dry-run writing nothing, de-duplication
  with no overwrite and idempotent re-import, invalid-payload 422s
  including non-JSON, UI export/import controls). CI recorded after
  push.
- **Next:** Transformer embeddings behind `rank()`; demo GIF;
  live-demo hosting decision.

## 2026-12-27 — Daily plan: priority scoring, overload warnings, approval summary

- **Commit:** recorded after push.
- **What:** `GET /plan/today` ranks open tasks with a transparent,
  explainable priority score — due-date proximity (overdue 60+,
  due today 55, tomorrow 45, decaying with distance, undated 8) +
  status (`doing` 20, `todo` 10) + published tag weights in
  `app/planner.py` (`urgent` 30, `deadline` 25, `important` 20,
  `interview` 18, `career`/`job`/`exam` 15, capped at 30). Every
  ranked task carries its bucket, score breakdown, and plain-language
  reasons. Conflict detection warns on overdue tasks, overload
  (overdue + due-today above `capacity`, default 5), and WIP
  (more than 3 tasks `doing` at once). Response includes open-task
  summary counts and an approval-queue summary (pending/approved/
  rejected/total, oldest pending). Tasks gained real tags (schema +
  migration for existing databases, API, search text, UI input);
  demo seed tasks now carry tags and relative due dates so Today's
  plan demos meaningfully whenever seeded. Demo UI gained a
  "Today's plan" card. `?date=`/`?capacity=`/`?limit=` parameters.
- **Why:** A task list does not answer "what first today?". An
  auditable rule-based ranking does — offline, ₹0, no keys — and
  surfaces overload before the day does.
- **Honest label:** rule-based scoring with fixed published weights,
  **not an LLM** and not learned from behaviour. Read-only: the daily
  plan creates, moves, and executes nothing; proposals still wait for
  human approval, and execution remains roadmap.
- **Tests/CI:** 19 pytest tests passed locally (15 existing + daily-plan
  scoring order/breakdown/reasons, overload/WIP warnings with capacity
  and limit behaviour, empty plan + approval summary, tag-cap/closed/
  status score units). Existing-database tag migration verified
  manually against a pre-tags SQLite file. CI recorded after push.
- **Next:** Transformer embeddings behind `rank()`; demo GIF; live-demo
  hosting decision.

## 2026-12-27 — Local LSA embeddings blended into search

- **Commit:** recorded after push.
- **What:** `app/search.py` now blends a local embedding signal into the
  hybrid lexical ranker behind the same `rank()` interface. The word
  TF-IDF matrix is factorised with a truncated SVD (pure standard
  library: power iteration with deflation on the document Gram matrix,
  ~n/3 latent dimensions, capped at 16), documents and the folded-in
  query are compared by latent cosine, and the final score is
  70% hybrid lexical + 30% embedding. Hits carry an additive
  `embedding_score` breakdown field (API + UI updated). Embedding-only
  hits must clear a 0.20 latent-similarity bar; corpora below 4
  documents (or queries with no in-vocabulary term) fall back to
  lexical ranking alone. README relabelled honestly throughout.
- **Why:** Exact/partial-token search cannot connect synonyms.
  Co-occurrence in the user's own notes can: "automobile" now ranks a
  note that only says "car" once both appear in shared contexts —
  offline, ₹0, no keys, no downloads, Docker image unchanged (no new
  dependencies).
- **Honest label:** these are **local LSA embeddings, not transformer
  embeddings**. No pretrained model; the latent space only knows
  synonyms the corpus itself demonstrates. Transformer embeddings
  remain roadmap.
- **Tests/CI:** 15 pytest tests passed locally (12 existing + LSA
  synonym matching from co-occurrence with breakdown arithmetic,
  small/empty-corpus lexical fallback, API embedding breakdown).
  CI result recorded after push.
- **Next:** Transformer embeddings behind `rank()`; demo GIF; live-demo
  hosting decision.

## 2026-12-25 — Hybrid lexical search (word + character n-grams)

- **Commit:** [`3d4de5e`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/3d4de5ef3a34a9a073063a77774a99cc9278f060)
- **What:** `app/search.py` upgraded from word-only TF-IDF to a hybrid
  lexical ranker: word TF-IDF/cosine (65%) + character 3-5-gram
  TF-IDF/cosine over the joined token stream (35%), so partial and
  morphological matches rank — "springboot" finds "Spring Boot",
  "applying" finds "apply". Hits now carry additive `word_score` /
  `char_score` breakdown fields (API shape otherwise unchanged; UI shows
  the breakdown). Char-only hits must clear a small threshold so shared
  suffixes alone do not surface unrelated documents. README search
  description updated honestly: hybrid lexical, true embeddings still
  roadmap behind the same `rank()` interface.
- **Why:** Exact-token search missed natural query variants; hybrid
  lexical ranking fixes that offline, with no external embeddings API.
- **Tests/CI:** 12 pytest tests passed locally (10 existing + hybrid
  partial/morphological matches via API + ranking/breakdown/empty-query
  unit tests). GitHub CI run
  [51736333826](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/runs/51736333826)
  **success**; CodeQL run
  [51736333611](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/runs/51736333611)
  **success**.
- **Next:** Embeddings search behind `rank()`; demo GIF; live-demo
  hosting decision.

## 2026-12-24 — UI richness: polished product-feel demo

- **Commits:** [`aed30ac`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/aed30ac70a3d29c9229e6e6b4dfe4205166c39a5)
  (rich UI), [`2788fc4`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/2788fc4bf106fe554c8a68a8affd393d4cab8316)
  (refreshed screenshots)
- **What:** `app/static/index.html` redesigned (still vanilla JS/CSS, zero
  external assets): gradient hero with PIOS wordmark, in-progress status
  pill and Remember → Search → Plan → Human approves flow; live stat
  cards (notes, tasks by status, pending approvals) computed from the
  real API; card layout with soft shadows, gradient icon tiles and
  buttons, colour-coded status/tag/kind chips, relevance score bars on
  search results, SVG empty states, micro-interactions with
  reduced-motion support, dark/light aware, footer doc links.
  Screenshots in `docs/screenshots/` regenerated from the seeded app.
- **Why:** Vaibhav asked for a more appealing, richer UI so the demo
  feels like a product, not a form page.
- **Tests/CI:** 10 pytest tests passed locally; screenshots captured with
  headless Chrome against a seeded local run (search + plan driven) and
  visually checked. GitHub CI run
  [51635376466](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/runs/51635376466)
  **success**.
- **Next:** Embeddings search; demo GIF; live-demo hosting decision.

## 2026-12-24 — Polish: screenshots + recruiter weak-point fixes

- **Commits:** [`811922e`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/811922eedf81dd00697632284345aac2284cf124)
  (weak-point sweep), [`fa4370c`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/fa4370c9ec55e649615b358db8c50c872e3b3da6)
  (screenshots)
- **What:** New `docs/screenshots/` with three **real** captures of the
  seeded demo UI (overview, search results, plan approvals) plus a
  README explaining/regenerating them; main README now opens with CI
  badge, 30-second summary, screenshot and a "Why this exists / what
  it proves" section, screenshot TODO removed. UI: your-memory list
  (notes/tasks with empty states), focus-visible styles, better muted
  contrast (light/dark), aria-live results, 44px buttons, meta
  description + inline favicon, API error details surfaced. API:
  blank-title/goal/search validation, ISO due-date validation, tag
  cleanup/limits, security headers. Docker: `.dockerignore` +
  healthcheck; `.env.example` clarified.
- **Why:** Remove every recruiter-visible weak point that was safely
  fixable: no screenshot, no badge, slow first screen, empty-looking
  UI, weak validation, missing accessibility basics.
- **Tests/CI:** 10 pytest tests passed locally (8 existing + validation/
  404s + health/security headers); screenshots captured with headless
  Chrome against a seeded local run and visually checked. GitHub CI run
  [51624777200](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/runs/51624777200)
  **success**.
- **Next:** Embeddings search; demo GIF; live-demo hosting decision.

## 2026-12-24 — Increment #2: demo UI + seed + docs discipline

- **Commits:** docs [`5d3ab49`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/5d3ab492a85d74826529e532713da2750c41863b)
  (this changelog + `INSTRUCTIONS.md`);
  [`5d7f543`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/5d7f543a3ab49af485bfe928f1e1593590cf3c98)
  (demo UI + seed script);
  [`99565c7`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/99565c7bba111a7b68b59e23091491fa24d55f2e)
  (root README links the slice)
- **What:** Single-page demo UI at `GET /` (vanilla JS, zero external
  assets; add note/task, scored search, plan, approve/reject pending
  proposals), `scripts/seed_demo.py` (5 demo notes + 5 demo tasks,
  idempotent), README 2-minute demo walkthrough, Dockerfile copies
  `scripts/`. `CHANGELOG.md` + `INSTRUCTIONS.md` added: every PIOS update
  is recorded here with commit, what/why, tests/CI, next step.
- **Why:** Make the slice demoable in 2 minutes and keep every future
  update authentic and traceable.
- **Tests/CI:** 8 pytest tests passed locally (6 existing + UI route +
  seed); live smoke test: seed inserted 5/5, re-run skipped, UI 200,
  search returned ranked hits.
- **Next:** Embeddings search is the next roadmap slice.

## 2026-12-24 — Killer slice v0.1 + CI

- **Commits:**
  [`efe3abb`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/efe3abba593b2c750324b38a701031c513a74623)
  (slice), [`041e31f`](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/commit/041e31fdb76eb51a73fa2c79af9e19208835aa6e)
  (CI workflow)
- **What:** New `pios_slice/` — FastAPI personal memory + task assistant:
  notes/tasks CRUD with delete controls, TF-IDF search over memory,
  rule-based planner that only creates **pending approvals** (zero
  execution), SQLite local-first storage, Dockerfile + Compose,
  `.env.example`, README with architecture/privacy/roadmap, `SLICE_PLAN.md`.
- **Why:** Repo audit showed strong vision docs and a multi-service
  prototype, but no tests/CI and no 2-minute demo. Thin tested slice first,
  full OS later.
- **Tests/CI:** 6 pytest tests passed locally; live uvicorn smoke test done;
  GitHub CI run
  [51621275660](https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS/actions/runs/51621275660)
  **success**. Docker image not yet built — first `docker compose up` is
  that check.
- **Next:** Demo UI at `GET /`, seed demo script, extra tests, README demo
  walkthrough (increment #2, by 2026-12-25 midnight IST).

## Earlier (pre-slice)

- Vision/thesis docs and `_PIOS Project/` prototype (FastAPI, Streamlit,
  PostgreSQL, ChromaDB) — in progress, not a finished product.
- README status labelled in progress; `CONTRIBUTING.md` added 2026-12-24.
