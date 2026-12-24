# PIOS slice screenshots

Real captures of the demo UI (`app/static/index.html`) served by the
FastAPI app with seeded demo data (`scripts/seed_demo.py`, 5 fictional
notes + 5 tasks, all labelled "Demo:"). Captured 2026-12-24 with
headless Chrome against a local run — no mockups, no stock images.
PIOS is in progress; these show slice v0.1 as it actually looks.

| File | Shows |
|------|-------|
| `01-ui-overview.png` | Full demo page: add note/task, search, plan, your memory (seeded notes/tasks), pending approvals empty state |
| `02-search-results.png` | Searching `spring boot roles` — ranked hits with kind, score and snippet |
| `03-plan-approvals.png` | Planning `Apply for backend job roles` — proposals waiting in Pending approvals with Approve/Reject; nothing executed |

## Regenerate

```bash
cd pios_slice
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
PIOS_DB_PATH=/tmp/pios-demo.db python scripts/seed_demo.py
PIOS_DB_PATH=/tmp/pios-demo.db uvicorn app.main:app --port 8123
```

Then open <http://localhost:8123/>, search `spring boot roles`, plan
`Apply for backend job roles`, and capture the page (browser screenshot
or headless Chrome via Puppeteer). Replace the PNGs keeping the same
filenames, and note the capture date here and in `../../CHANGELOG.md`.
