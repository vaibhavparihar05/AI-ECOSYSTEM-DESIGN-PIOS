# PIOS Changelog

Every PIOS update/commit is recorded here: date, commit, what changed, why,
tests/CI result, and next step. Status: **in progress** — this log only
claims what was actually built and verified.

## 2026-12-24 — Increment #2: demo UI + seed + docs discipline

- **Commits:** docs `5d3ab49` (this changelog + `INSTRUCTIONS.md`);
  increment #2 commit recorded in the following entry once pushed.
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
  search returned ranked hits. CI result recorded after push.
- **Next:** Verify CI green; root README links the slice; embeddings
  search is the next roadmap slice.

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
