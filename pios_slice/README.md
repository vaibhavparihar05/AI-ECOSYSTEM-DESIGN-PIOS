# PIOS Slice — Personal Memory + Task Assistant

> **Status: in progress.** This is the first demoable "killer slice" of
> [PIOS (Personal Intelligence Operating System)](../README.md) — not the
> full OS, and not a finished product. It proves one loop end to end:
> remember → search → plan → human approves.

Instead of building the whole operating system first, this slice is the
smallest version that is actually useful: a local-first memory of notes
and tasks, search over that memory, and a planner that proposes next
actions which **wait for explicit human approval**. Nothing is executed
automatically, ever.

## What it does

- **Memory:** create/list/delete notes (with tags) and tasks
  (`todo → doing → done / dropped`, optional due date).
- **Search:** `GET /search?q=...` ranks notes + tasks with pure-Python
  TF-IDF/cosine similarity. No API keys, no network calls. The ranking
  interface is small on purpose so real embeddings (sentence-transformers
  or ChromaDB, as in the PIOS v0.2 prototype) can replace it later.
- **Planner:** `POST /plan` with a goal returns proposed next actions.
  It is **rule-based, honestly labelled — not an LLM**. It combines
  keyword rules with related items found in your own memory.
- **Human approval gate:** every proposal is stored as `pending`.
  `approve`/`reject` only records the human decision; execution of
  approved actions is roadmap, not built.
- **Local-first storage:** SQLite via the Python standard library.
  Zero external services; your data stays in one local file.

## What it does not do (yet)

- No email/calendar/GitHub connectors — see Privacy below.
- No LLM planning, no embeddings, no UI. All roadmap, see below.
- No auth/multi-user: it is a single-user local demo. Do not expose it
  to the internet as-is.

## Architecture

```mermaid
flowchart LR
    U[You] -->|notes / tasks| API[FastAPI app]
    API --> DB[(SQLite<br/>local file)]
    API --> S[TF-IDF search]
    API --> P[Rule-based planner]
    P -->|proposals| A{Approval queue<br/>pending}
    A -->|approve / reject| U
    A -.->|execution: roadmap| X[Not built]
```

Layering: `app/main.py` (routes) → `app/store.py` (SQLite),
`app/search.py` (ranking), `app/planner.py` (proposals),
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

## API

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness check |
| POST / GET | `/notes` | Create / list notes |
| DELETE | `/notes/{id}` | Delete a note (privacy control) |
| POST / GET | `/tasks` | Create / list tasks (`?status=` filter) |
| PATCH | `/tasks/{id}` | Move task through its status pipeline |
| DELETE | `/tasks/{id}` | Delete a task |
| GET | `/search?q=&limit=` | Ranked search over notes + tasks |
| POST | `/plan` | Propose next actions for a goal (all pending) |
| GET | `/approvals?status=` | List proposals by decision state |
| POST | `/approvals/{id}/approve` | Record human approval (no execution) |
| POST | `/approvals/{id}/reject` | Record human rejection |

```bash
curl -X POST localhost:8000/notes -H 'content-type: application/json' \
  -d '{"title":"Job hunt","body":"Backend roles in Pune, Spring Boot focus","tags":["career"]}'
curl -X POST localhost:8000/tasks -H 'content-type: application/json' \
  -d '{"title":"Apply to backend roles","due_date":"2026-12-29"}'
curl 'localhost:8000/search?q=spring+boot+roles'
curl -X POST localhost:8000/plan -H 'content-type: application/json' \
  -d '{"goal":"Apply for backend job roles"}'
curl -X POST localhost:8000/approvals/1/approve
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Covers note/task CRUD and delete, status pipeline + filtering, search
ranking, planner creating pending-only proposals (and no auto-created
tasks), and the approve/reject flow including double-decision conflicts.

## Privacy

- Data lives in a local SQLite file (`PIOS_DB_PATH`); nothing leaves
  the machine and there are no external calls by default.
- Delete endpoints exist for notes and tasks; deleting the DB file
  removes everything.
- **Email, calendar and GitHub are NOT connected.** Before any
  connector is added, PIOS requires explicit consent gates: per-source
  opt-in, read-only first, scoped permissions, visible audit log of
  what was read/proposed, and the same human-approval gate before any
  action is taken on connected data.

## Roadmap

1. Embeddings-backed search behind the existing `rank()` interface.
2. Optional LLM planner (local Ollama first) behind the same approval gate.
3. Streamlit/React UI over this API; demo GIF in this README.
4. Execution of approved actions, one safe action type at a time,
   with audit log and undo where possible.
5. Connectors (GitHub → calendar → email) only after the consent
   gates above are implemented and tested.

## Author

Vaibhav Parihar — [GitHub](https://github.com/vaibhavparihar05) ·
[LinkedIn](https://www.linkedin.com/in/vaibhav-parihar-83b3b7217)

Part of PIOS, designed in public and labelled in progress throughout.
See [`SLICE_PLAN.md`](SLICE_PLAN.md) for how this slice fits the roadmap.
