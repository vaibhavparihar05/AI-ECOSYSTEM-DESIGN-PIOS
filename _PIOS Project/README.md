# PIOS v1.0 — Personal Intelligence Operating System

AI-powered personal operating system (NOT a chatbot) to compound:
- Career growth
- Learning management
- Research management
- Knowledge management
- Job application tracking
- Resume optimization
- Skill development
- Goal planning

## Quick start (local)

### 1) Prerequisites
- Docker Desktop
- Python 3.12+ (for local dev without Docker)

### 2) Run with Docker Compose
```bash
cd "blackboxai/_PIOS Project" 
docker compose up --build
```

Services:
- `api` (FastAPI)
- `frontend` (Streamlit)
- `db` (PostgreSQL)

### 3) Open UI
- Streamlit: http://localhost:8501

## Notes
- LLM provider is configurable via env vars.
- Chroma semantic memory is stored on disk inside the container volume.

## Repository structure
- `backend/` FastAPI + LangGraph agents
- `frontend/` Streamlit dashboard
- `docker/` Docker + compose assets
- `docs/` documentation

