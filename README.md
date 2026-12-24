# PIOS — Personal Intelligence Operating System

An AI-powered personal operating system (not a chatbot) designed to compound growth across career, learning, research, knowledge management, job applications, résumé optimisation, skill development, and goal planning.

> **Status:** In progress — v0.2 working local prototype, actively developed. Not a finished product. The design thesis and long-term vision documents live in this repository root; the runnable code is in [`_PIOS Project/`](_PIOS%20Project/).

## Architecture

| Service | Stack | Port |
|---------|-------|------|
| API | FastAPI, LangGraph agents, SQLAlchemy, Alembic | `8000` |
| Frontend | Streamlit dashboard | `8501` |
| Database | PostgreSQL 16 | `5432` |
| Semantic memory | ChromaDB (persisted in a Docker volume) | — |

- **LLM provider is configurable** via environment variables: local Ollama or OpenRouter.
- **Auth:** JWT (HS256) with bcrypt password hashing.
- **Document ingestion:** PDF/DOCX parsing (pypdf, python-docx) feeding a RAG pipeline with LangChain text splitters.

## Quick start (local)

Prerequisites: Docker Desktop (or Docker Engine + Compose). Python 3.12+ only if you want to run services outside Docker.

```bash
git clone https://github.com/vaibhavparihar05/AI-ECOSYSTEM-DESIGN-PIOS.git
cd AI-ECOSYSTEM-DESIGN-PIOS/"_PIOS Project"
cp .env.example .env   # then edit .env with your own values
docker compose up --build
```

Then open the Streamlit UI at http://localhost:8501 (API docs at http://localhost:8000/docs).

## Repository structure

```
.
├── _PIOS Project/
│   ├── backend/          # FastAPI app: agents/, api/, db/, rag/, security/
│   ├── frontend/         # Streamlit dashboard (app.py)
│   ├── docker/           # Dockerfiles for backend and frontend
│   └── docker-compose.yml
├── AI CIVILISATION PROJECT - lifetime  vision.md
├── PIOS_Project_Instructions.md
└── Personal intelligence operating System - Thesis and Report  Detailed .pdf
```

## Configuration

All secrets and environment-specific values are read from environment variables — see [`_PIOS Project/.env.example`](_PIOS%20Project/.env.example). Never commit a real `.env` file or API keys.

## Author

Vaibhav Parihar — [GitHub](https://github.com/vaibhavparihar05) · [LinkedIn](https://www.linkedin.com/in/vaibhavparihar-83b3b7217)
