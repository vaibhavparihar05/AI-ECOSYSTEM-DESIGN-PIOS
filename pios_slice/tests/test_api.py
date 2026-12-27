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


def test_hybrid_search_partial_and_morphological_matches(client):
    # Pure word TF-IDF would miss both queries below: neither "springboot"
    # nor "applying" appears as a token in the stored text.
    client.post("/notes", json={"title": "Java interview prep",
                                "body": "Spring Boot JWT security questions"})
    client.post("/tasks", json={"title": "Apply to backend roles",
                                "detail": "Pune first, tailor resume"})
    client.post("/notes", json={"title": "Cooking", "body": "rice and dal recipe"})

    hits = client.get("/search", params={"q": "springboot"}).json()
    assert hits and hits[0]["title"] == "Java interview prep"
    assert hits[0]["word_score"] == 0
    assert hits[0]["char_score"] > 0
    assert hits[0]["score"] > 0

    hits = client.get("/search", params={"q": "applying"}).json()
    assert hits and hits[0]["title"] == "Apply to backend roles"
    assert hits[0]["word_score"] == 0
    assert hits[0]["char_score"] > 0


def test_hybrid_search_ranking_and_empty_query():
    from app.search import rank

    docs = [
        {"kind": "note", "id": 1, "title": "Java interview prep",
         "text": "Spring Boot JWT security questions"},
        {"kind": "note", "id": 2, "title": "Cooking",
         "text": "rice and dal recipe"},
        {"kind": "task", "id": 3, "title": "Revise Spring Boot",
         "text": "security filter chain"},
    ]
    # Exact matches still rank first, with an additive score breakdown.
    hits = rank("spring boot security", docs)
    assert hits[0]["title"] in {"Java interview prep", "Revise Spring Boot"}
    assert all(h["word_score"] > 0 and h["char_score"] > 0 for h in hits)
    assert all(abs(h["score"] - (0.65 * h["word_score"]
                                  + 0.35 * h["char_score"])) < 0.001
               for h in hits)
    # Empty / whitespace / stopword-only queries return nothing.
    assert rank("", docs) == []
    assert rank("   ", docs) == []
    assert rank("the and of", docs) == []
    assert rank("spring boot", []) == []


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


def test_ui_route_serves_demo_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    for marker in ("PIOS slice v0.1", "in progress", "Add a note",
                   "Add a task", "Search your memory",
                   "Plan next actions", "Pending approvals"):
        assert marker in r.text
    # Local-first: no external assets/CDN references.
    assert "http://" not in r.text and "https://" not in r.text


def test_seed_demo_creates_expected_counts(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "seed_demo",
        Path(__file__).resolve().parent.parent / "scripts" / "seed_demo.py")
    seed_demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_demo)

    store = Store(str(tmp_path / "seed.db"))
    result = seed_demo.seed(store)
    assert result == {"seeded": True, "notes": 5, "tasks": 5}
    assert len(store.list_notes()) == 5
    assert len(store.list_tasks()) == 5
    assert all(n["title"].startswith("Demo:") for n in store.list_notes())
    # Re-running without force does not duplicate demo data.
    again = seed_demo.seed(store)
    assert again["seeded"] is False
    assert len(store.list_notes()) == 5


def test_validation_and_not_found(client):
    assert client.post("/notes", json={"title": "   "}).status_code == 422
    assert client.post("/tasks", json={"title": "x", "due_date": "29-12-2026"}).status_code == 422
    assert client.post("/plan", json={"goal": "  ab "}).status_code == 422
    assert client.get("/search", params={"q": "   "}).status_code == 422
    assert client.delete("/notes/9999").status_code == 404
    assert client.patch("/tasks/9999", json={"status": "done"}).status_code == 404
    assert client.get("/approvals", params={"status": "bogus"}).status_code == 422
    assert client.post("/approvals/9999/approve").status_code == 404


def test_health_and_security_headers(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"


def _synonym_corpus():
    raw = [
        ("Car service", "car engine oil change garage mechanic"),
        ("Automobile service", "automobile engine oil change garage mechanic"),
        ("Car road trip", "car drive road fuel highway journey"),
        ("Automobile road trip", "automobile drive road fuel highway journey"),
        ("Car insurance", "car insurance policy premium vehicle cover"),
        ("Automobile insurance", "automobile insurance policy premium vehicle cover"),
        ("Cooking", "rice dal recipe kitchen spices cooking"),
        ("Java prep", "spring boot java interview security"),
        ("Groceries", "milk bread eggs market shopping list"),
        ("Music", "guitar practice chords songs rhythm"),
        ("Fitness", "running morning exercise health strength"),
        ("Travel train", "train ticket station journey platform"),
    ]
    return [{"kind": "note", "id": i + 1, "title": t, "text": x}
            for i, (t, x) in enumerate(raw)]


def test_lsa_embeddings_match_synonyms_from_cooccurrence():
    from app.search import rank

    hits = rank("automobile", _synonym_corpus())
    titles = [h["title"] for h in hits]
    # Exact-token documents rank first...
    assert titles[0].startswith("Automobile")
    # ...but "Car service" shares no token with the query and still ranks,
    # purely from LSA co-occurrence (car/automobile in shared contexts).
    car_service = next(h for h in hits if h["title"] == "Car service")
    assert car_service["word_score"] == 0
    assert car_service["embedding_score"] > 0.2
    assert car_service["score"] > 0
    # Unrelated topics do not surface.
    assert "Cooking" not in titles
    assert "Java prep" not in titles
    # Breakdown arithmetic: 0.70 * (0.65*word + 0.35*char) + 0.30*embedding.
    for h in hits:
        expected = (0.70 * (0.65 * h["word_score"] + 0.35 * h["char_score"])
                    + 0.30 * h["embedding_score"])
        assert abs(h["score"] - expected) < 0.001


def test_lsa_fallback_on_small_and_empty_corpus():
    from app.search import rank

    docs = [
        {"kind": "note", "id": 1, "title": "Java interview prep",
         "text": "Spring Boot JWT security questions"},
        {"kind": "note", "id": 2, "title": "Cooking",
         "text": "rice and dal recipe"},
        {"kind": "task", "id": 3, "title": "Revise Spring Boot",
         "text": "security filter chain"},
    ]
    # Below 4 documents LSA stays off: lexical score alone, no crash.
    hits = rank("spring boot security", docs)
    assert hits
    assert all(h["embedding_score"] == 0 for h in hits)
    assert all(abs(h["score"] - (0.65 * h["word_score"]
                                  + 0.35 * h["char_score"])) < 0.001
               for h in hits)
    # Degenerate corpora / unseen query terms fall back cleanly.
    assert rank("spring", docs[:1])[0]["embedding_score"] == 0
    assert rank("spring", []) == []
    assert rank("zzzzqqqq", _synonym_corpus()) == []
    assert rank("", _synonym_corpus()) == []


def test_search_api_exposes_embedding_breakdown(client):
    for doc in _synonym_corpus():
        client.post("/notes", json={"title": doc["title"], "body": doc["text"]})
    hits = client.get("/search", params={"q": "automobile"}).json()
    assert hits
    assert all("embedding_score" in h for h in hits)
    assert any(h["title"] == "Car service" and h["word_score"] == 0
               and h["embedding_score"] > 0.2 for h in hits)


def test_daily_plan_scoring_order_and_reasons(client):
    # Fixed plan date keeps the ranking deterministic.
    client.post("/tasks", json={"title": "Far future", "due_date": "2027-01-20"})
    client.post("/tasks", json={"title": "Due today plain",
                                "due_date": "2026-12-27"})
    client.post("/tasks", json={"title": "Overdue urgent doing",
                                "status": "doing", "due_date": "2026-12-25",
                                "tags": ["urgent", "career"]})
    client.post("/tasks", json={"title": "No date tagged",
                                "tags": ["important"]})
    client.post("/tasks", json={"title": "Already done", "status": "done",
                                "due_date": "2026-12-20", "tags": ["urgent"]})

    plan = client.get("/plan/today", params={"date": "2026-12-27"}).json()
    titles = [t["title"] for t in plan["ranked"]]
    # Overdue+doing+tags first, then due-today; closed tasks excluded.
    assert titles[0] == "Overdue urgent doing"
    assert titles[1] == "Due today plain"
    assert "Already done" not in titles
    assert plan["ranked"][0]["bucket"] == "overdue"
    assert plan["ranked"][1]["bucket"] == "due_today"
    # Breakdown arithmetic + human reasons on every ranked task.
    for t in plan["ranked"]:
        b = t["score_breakdown"]
        assert t["priority_score"] == b["due"] + b["status"] + b["tags"]
        assert t["reasons"]
    assert any("overdue by 2 days" in r for r in plan["ranked"][0]["reasons"])
    assert any("urgent" in r for r in plan["ranked"][0]["reasons"])
    # Tag weight beats a far-future date: tagged undated > far future.
    assert titles.index("No date tagged") < titles.index("Far future")
    assert plan["summary"] == {"open": 4, "overdue": 1, "due_today": 1,
                                "doing": 1, "no_date": 1}
    # Honest labelling + read-only: planning created nothing.
    assert "not an LLM" in plan["note"]
    assert len(client.get("/tasks").json()) == 5
    assert client.get("/approvals").json() == []


def test_daily_plan_overload_and_wip_warnings(client):
    for i in range(4):
        client.post("/tasks", json={"title": f"Overdue {i}",
                                    "due_date": "2026-12-26"})
    for i in range(3):
        client.post("/tasks", json={"title": f"Today {i}", "status": "doing",
                                    "due_date": "2026-12-27"})
    client.post("/tasks", json={"title": "Extra doing", "status": "doing"})

    plan = client.get("/plan/today",
                      params={"date": "2026-12-27", "capacity": 5}).json()
    types = {w["type"] for w in plan["warnings"]}
    assert types == {"overdue", "overload", "wip"}
    overload = next(w for w in plan["warnings"] if w["type"] == "overload")
    assert "7 tasks" in overload["message"] and "capacity of 5" in overload["message"]
    # Raising capacity above the load removes only the overload warning.
    plan = client.get("/plan/today",
                      params={"date": "2026-12-27", "capacity": 10}).json()
    assert {w["type"] for w in plan["warnings"]} == {"overdue", "wip"}
    # Limit trims the ranked list, not the summary counts.
    plan = client.get("/plan/today",
                      params={"date": "2026-12-27", "limit": 3}).json()
    assert len(plan["ranked"]) == 3 and plan["summary"]["open"] == 8
    assert client.get("/plan/today", params={"capacity": 0}).status_code == 422


def test_daily_plan_empty_and_approval_summary(client):
    plan = client.get("/plan/today", params={"date": "2026-12-27"}).json()
    assert plan["ranked"] == [] and plan["warnings"] == []
    assert plan["summary"]["open"] == 0
    assert plan["approvals"] == {"pending": 0, "approved": 0, "rejected": 0,
                                  "total": 0, "oldest_pending_at": None}

    proposals = client.post(
        "/plan", json={"goal": "Learn, build a project and apply for a job"}
    ).json()["proposals"]
    assert len(proposals) > 2
    client.post(f"/approvals/{proposals[0]['id']}/approve")
    client.post(f"/approvals/{proposals[1]['id']}/reject")
    plan = client.get("/plan/today", params={"date": "2026-12-27"}).json()
    summary = plan["approvals"]
    assert summary["approved"] == 1 and summary["rejected"] == 1
    assert summary["pending"] == len(proposals) - 2
    assert summary["total"] == len(proposals)
    assert summary["oldest_pending_at"] is not None


def test_task_tags_roundtrip_and_score_units():
    from datetime import date

    from app.planner import score_task

    today = date(2026, 12, 27)
    # Tag cap: urgent(30)+important(20) is capped at 30.
    scored = score_task({"status": "todo", "due_date": None,
                         "tags": ["Urgent", "#important", ""]}, today)
    assert scored["score_breakdown"]["tags"] == 30
    assert any("capped" in r for r in scored["reasons"])
    # Closed tasks score zero; unknown tags get the token weight.
    assert score_task({"status": "done", "due_date": "2026-12-01",
                       "tags": ["urgent"]}, today)["priority_score"] == 0
    assert score_task({"status": "todo", "due_date": None,
                       "tags": ["misc"]}, today)["score_breakdown"]["tags"] == 3
    # Doing beats todo at the same due date.
    doing = score_task({"status": "doing", "due_date": "2026-12-28"}, today)
    todo = score_task({"status": "todo", "due_date": "2026-12-28"}, today)
    assert doing["priority_score"] > todo["priority_score"]
