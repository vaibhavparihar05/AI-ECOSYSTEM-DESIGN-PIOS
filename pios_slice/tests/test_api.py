"""API tests for the PIOS slice (temp SQLite DB, no external services)."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import Store


@pytest.fixture()
def client(tmp_path):
    app = create_app(Store(str(tmp_path / "test.db")))
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_note_crud_and_delete(client):
    r = client.post("/notes", json={"title": "Spring Boot notes",
                                    "body": "JWT auth with BCrypt",
                                    "tags": ["java"]})
    assert r.status_code == 201
    note = r.json()
    assert note["tags"] == ["java"]

    assert len(client.get("/notes").json()) == 1
    assert client.delete(f"/notes/{note['id']}").status_code == 204
    assert client.get("/notes").json() == []
    assert client.delete(f"/notes/{note['id']}").status_code == 404


def test_task_pipeline_and_filter(client):
    r = client.post("/tasks", json={"title": "Apply to backend roles",
                                    "detail": "Pune first", "due_date": "2026-12-29"})
    assert r.status_code == 201
    task = r.json()
    assert task["status"] == "todo"

    r = client.patch(f"/tasks/{task['id']}", json={"status": "doing"})
    assert r.json()["status"] == "doing"
    assert len(client.get("/tasks", params={"status": "doing"}).json()) == 1
    assert client.get("/tasks", params={"status": "done"}).json() == []

    assert client.patch("/tasks/9999", json={"status": "done"}).status_code == 404
    assert client.delete(f"/tasks/{task['id']}").status_code == 204


def test_search_ranks_relevant_first(client):
    client.post("/notes", json={"title": "Cooking", "body": "rice and dal recipe"})
    client.post("/notes", json={"title": "Java interview prep",
                                "body": "Spring Boot JWT security questions"})
    client.post("/tasks", json={"title": "Revise Spring Boot",
                                "detail": "security filter chain"})
    hits = client.get("/search", params={"q": "spring boot security"}).json()
    assert hits, "expected search hits"
    assert hits[0]["title"] in {"Java interview prep", "Revise Spring Boot"}
    assert all(h["score"] > 0 for h in hits)
    assert client.get("/search", params={"q": "zzzzqqqq"}).json() == []


def test_plan_creates_pending_approvals_only(client):
    client.post("/notes", json={"title": "Job hunt", "body": "backend roles in Pune"})
    r = client.post("/plan", json={"goal": "Apply for backend job roles"})
    assert r.status_code == 201
    proposals = r.json()["proposals"]
    assert proposals
    assert all(p["status"] == "pending" for p in proposals)
    # Nothing executed: no tasks were auto-created by planning.
    assert client.get("/tasks").json() == []
    pending = client.get("/approvals", params={"status": "pending"}).json()
    assert len(pending) == len(proposals)


def test_approve_reject_flow(client):
    proposals = client.post("/plan", json={"goal": "Learn Docker basics"}).json()["proposals"]
    first, second = proposals[0], proposals[1]

    r = client.post(f"/approvals/{first['id']}/approve")
    assert r.json()["status"] == "approved"
    # Double decision is a conflict, approval never executes anything.
    assert client.post(f"/approvals/{first['id']}/approve").status_code == 409

    r = client.post(f"/approvals/{second['id']}/reject")
    assert r.json()["status"] == "rejected"
    assert client.post("/approvals/9999/approve").status_code == 404
