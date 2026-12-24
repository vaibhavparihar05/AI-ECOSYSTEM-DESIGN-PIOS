# PIOS Slice Plan — from vision to demoable loop

> Status: in progress. Written 24 Dec 2026 when PIOS was unparked with
> one instruction: do not build the full OS first — build one killer
> slice, prove it, then grow.

## Honest audit of the repo before this slice (24 Dec 2026)

What existed in `AI-ECOSYSTEM-DESIGN-PIOS`:

- **Vision/design docs (strong):** thesis/report PDF, lifetime-vision
  document, project instructions — the "why" of PIOS is well documented.
- **v0.2 prototype code:** `_PIOS Project/` with a FastAPI backend
  (`agents/`, `api/`, `db/`, `rag/`, `security/`), Streamlit frontend,
  PostgreSQL + ChromaDB via Docker Compose, JWT auth, document
  ingestion/RAG. Labelled in the README as a working local prototype.
- **Gaps a recruiter would notice:** heavy stack to run (4 services)
  before seeing any value; no tests or CI visible at repo top level;
  the core loop (remember → search → plan → approve) is spread across
  many subsystems, so there is no single 2-minute demo.

Conclusion: the vision is ahead of the demo. The fix is a thin,
runnable, tested slice — not more architecture.

## The killer slice (this folder, `pios_slice/`)

Personal memory + task/job assistant, local-first:

1. Add notes and tasks (memory).
2. Search memory with TF-IDF ranking — no keys, offline.
3. Ask for a plan for a goal; planner proposes next actions using
   rules + your own related memory.
4. Every proposal waits in an approval queue. Human approves/rejects.
   Nothing executes automatically.

Deliberate constraints: SQLite stdlib storage, zero external services,
rule-based planner labelled as such, delete endpoints, no connectors.
Boring on purpose — it runs anywhere in one command and every claim in
the README is testable.

### Done in slice v0.1

- [x] Notes/tasks CRUD + status pipeline + delete
- [x] TF-IDF search over notes + tasks, ranked with scores
- [x] Rule-based planner → pending approvals only
- [x] Approve/reject flow with conflict on double decision
- [x] pytest suite (API, search ranking, planner, approvals)
- [x] Dockerfile + compose one-command run, `.env.example`
- [x] README with architecture diagram, API table, privacy section

## Next slices (in order, each demoable)

1. **See it:** small UI (Streamlit first — already in the prototype)
   over this API + demo GIF. A recruiter should get it in 10 seconds.
2. **Smarter memory:** embeddings search behind the existing `rank()`
   interface; keep TF-IDF as the offline fallback. Compare honestly.
3. **Smarter planner:** optional local LLM (Ollama) planner behind the
   same approval gate; rule-based stays as fallback. No cloud keys by
   default.
4. **Safe execution:** execute *approved* actions of one type at a
   time (first: create a task from an approved proposal), with audit
   log. Outbound messages stay draft-only until much later.
5. **Connectors with consent gates:** GitHub (read-only) → calendar →
   email, each behind per-source opt-in, scoped permissions, visible
   audit log, and the approval gate. Privacy controls ship *before*
   the connector, not after.
6. **Merge back:** fold proven slice pieces into the v0.2 prototype
   (or retire prototype parts the slice replaces) so the repo tells
   one story instead of two.

## Non-goals for now

- Multi-user/auth hardening, hosting, mobile app.
- Autonomous execution of anything external.
- Claiming "AI agent" capabilities the code does not have — planner
  stays labelled rule-based until an LLM actually runs behind it.

## How this fits the PIOS vision

PIOS compounds growth across career, learning and knowledge. The slice
is that idea at minimum size: memory that can be searched, plans that
respect human approval, privacy before connectivity. Each next slice
adds one capability without breaking the loop — designed in public,
in progress, honest about what is built vs roadmap.
