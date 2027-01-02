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


def test_note_partial_edit_preserves_created_at(client):
    note = client.post("/notes", json={
        "title": "Old title", "body": "first draft",
        "tags": ["career"]}).json()
    assert note["updated_at"] is None  # never edited yet

    r = client.patch(f"/notes/{note['id']}",
                     json={"body": "revised with Spring Boot detail"})
    assert r.status_code == 200
    edited = r.json()
    assert edited["body"] == "revised with Spring Boot detail"
    assert edited["title"] == "Old title"       # omitted = kept
    assert edited["tags"] == ["career"]         # omitted = kept
    assert edited["created_at"] == note["created_at"]
    assert edited["updated_at"] is not None
    assert edited["updated_at"] >= note["created_at"]

    # Tags are cleaned/deduped like on create; search sees the edit.
    r = client.patch(f"/notes/{note['id']}",
                     json={"tags": [" java ", "java", ""]})
    assert r.json()["tags"] == ["java"]
    hits = client.get("/search",
                      params={"q": "Spring Boot detail"}).json()
    assert hits and hits[0]["id"] == note["id"]


def test_note_edit_validation_and_404(client):
    note = client.post("/notes", json={"title": "Keep"}).json()
    assert client.patch(f"/notes/{note['id']}",
                        json={}).status_code == 422
    assert client.patch(f"/notes/{note['id']}",
                        json={"title": "   "}).status_code == 422
    assert client.patch("/notes/9999",
                        json={"title": "Nope"}).status_code == 404
    # Failed patches changed nothing, including updated_at.
    after = client.get("/notes").json()[0]
    assert after["title"] == "Keep"
    assert after["updated_at"] is None


def test_note_updated_at_survives_export_import(client, tmp_path):
    note = client.post("/notes", json={"title": "Edited note",
                                       "body": "v1"}).json()
    client.patch(f"/notes/{note['id']}", json={"body": "v2"})
    payload = client.get("/export").json()
    exported = [n for n in payload["notes"]
                if n["title"] == "Edited note"][0]
    assert exported["updated_at"] is not None

    fresh_app = create_app(Store(str(tmp_path / "fresh.db")))
    with TestClient(fresh_app) as fresh:
        assert fresh.post("/import", json=payload).status_code == 200
        imported = [n for n in fresh.get("/notes").json()
                    if n["title"] == "Edited note"][0]
        assert imported["body"] == "v2"
        assert imported["updated_at"] == exported["updated_at"]

    # An older export without updated_at still imports, as null
    # (unknown), never an invented edit time.
    legacy = {"schema_version": 1, "notes": [
        {"title": "Legacy note", "body": "old backup", "tags": [],
         "created_at": "2026-12-01T00:00:00+00:00"}],
        "tasks": [], "approvals": []}
    assert client.post("/import", json=legacy).status_code == 200
    legacy_note = [n for n in client.get("/notes").json()
                   if n["title"] == "Legacy note"][0]
    assert legacy_note["updated_at"] is None


def test_pre_updated_at_database_gains_column(tmp_path):
    import sqlite3
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', "
        "tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO notes(title, body, tags, created_at) "
        "VALUES ('Old note', 'from before', '[]', "
        "'2026-12-01T00:00:00+00:00')")
    conn.commit()
    conn.close()

    store = Store(db_path)
    notes = store.list_notes()
    assert notes[0]["title"] == "Old note"
    assert notes[0]["updated_at"] is None  # unknown, not backfilled
    edited = store.update_note(notes[0]["id"], body="now editable")
    assert edited["updated_at"] is not None
    assert edited["created_at"] == "2026-12-01T00:00:00+00:00"


def test_task_partial_edit_preserves_created_at(client):
    task = client.post("/tasks", json={
        "title": "Apply to roles", "detail": "first draft",
        "due_date": "2027-01-10", "tags": ["career"]}).json()
    assert task["updated_at"] is None  # never edited yet

    r = client.patch(f"/tasks/{task['id']}",
                     json={"detail": "revised Spring Boot detail"})
    assert r.status_code == 200
    edited = r.json()
    assert edited["detail"] == "revised Spring Boot detail"
    assert edited["title"] == "Apply to roles"   # omitted = kept
    assert edited["status"] == "todo"            # omitted = kept
    assert edited["due_date"] == "2027-01-10"    # omitted = kept
    assert edited["tags"] == ["career"]          # omitted = kept
    assert edited["created_at"] == task["created_at"]
    assert edited["updated_at"] is not None
    assert edited["next_occurrence"] is None

    # Tags cleaned/deduped like on create; due_date null clears it;
    # search sees the edited detail.
    r = client.patch(f"/tasks/{task['id']}",
                     json={"tags": [" java ", "java", ""],
                           "due_date": None})
    assert r.json()["tags"] == ["java"]
    assert r.json()["due_date"] is None
    hits = client.get("/search",
                      params={"q": "Spring Boot detail"}).json()
    assert hits and hits[0]["id"] == task["id"]
    assert "Edit task" in client.get("/").text


def test_task_edit_validation_and_recurrence_guard(client):
    task = client.post("/tasks", json={
        "title": "Weekly review", "due_date": "2027-01-04",
        "recurrence": "weekly"}).json()
    url = f"/tasks/{task['id']}"
    assert client.patch(url, json={}).status_code == 422
    assert client.patch(url, json={"title": "  "}).status_code == 422
    assert client.patch(url, json={"title": None}).status_code == 422
    assert client.patch(url, json={"status": None}).status_code == 422
    # Clearing the due date of a recurring task would strand the
    # recurrence, so the merged result is rejected, untouched.
    assert client.patch(url, json={"due_date": None}).status_code == 422
    assert client.patch("/tasks/9999",
                        json={"title": "x"}).status_code == 404
    after = client.get("/tasks").json()[0]
    assert after["title"] == "Weekly review"
    assert after["due_date"] == "2027-01-04"
    assert after["updated_at"] is None  # failed patches wrote nothing

    # Turning recurrence off and clearing the date together is fine.
    r = client.patch(url, json={"recurrence": "none",
                                "due_date": None})
    assert r.status_code == 200
    assert r.json()["recurrence"] == "none"
    assert r.json()["due_date"] is None


def test_task_edit_and_complete_spawns_edited_occurrence(client):
    task = client.post("/tasks", json={
        "title": "Old title", "due_date": "2027-01-04",
        "recurrence": "weekly", "tags": ["career"]}).json()
    r = client.patch(f"/tasks/{task['id']}", json={
        "title": "New title", "tags": ["java"], "status": "done"})
    assert r.status_code == 200
    done = r.json()
    assert done["status"] == "done"
    assert done["completed_at"] is not None
    nxt = done["next_occurrence"]
    assert nxt is not None
    # The spawn carries the edited fields, due one interval on,
    # and is itself never-edited.
    assert nxt["title"] == "New title"
    assert nxt["tags"] == ["java"]
    assert nxt["due_date"] == "2027-01-11"
    assert nxt["status"] == "todo"
    assert nxt["updated_at"] is None


def test_task_updated_at_export_import_and_legacy_db(client, tmp_path):
    task = client.post("/tasks", json={"title": "Editable"}).json()
    client.patch(f"/tasks/{task['id']}", json={"detail": "edited"})
    exported = client.get("/export").json()["tasks"][0]
    assert exported["updated_at"] is not None

    fresh = create_app(Store(str(tmp_path / "fresh.db")))
    with TestClient(fresh) as c2:
        payload = client.get("/export").json()
        assert c2.post("/import", json=payload).status_code == 200
        imported = c2.get("/tasks").json()[0]
        assert imported["updated_at"] == exported["updated_at"]
        # An older export without updated_at imports as null
        # (unknown), never stamped with the import date.
        legacy = {"schema_version": 1, "tasks": [{
            "title": "Legacy task",
            "created_at": "2026-12-01T00:00:00+00:00"}]}
        assert c2.post("/import", json=legacy).status_code == 200
        legacy_task = [t for t in c2.get("/tasks").json()
                       if t["title"] == "Legacy task"][0]
        assert legacy_task["updated_at"] is None

    # A pre-updated_at tasks table gains the column in place,
    # existing rows left null (unknown, not backfilled).
    import sqlite3
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'todo', due_date TEXT, "
        "tags TEXT NOT NULL DEFAULT '[]', "
        "recurrence TEXT NOT NULL DEFAULT 'none', "
        "created_at TEXT NOT NULL, completed_at TEXT)")
    conn.execute(
        "INSERT INTO tasks(title, created_at) VALUES "
        "('Old task', '2026-12-01T00:00:00+00:00')")
    conn.commit()
    conn.close()
    store = Store(db_path)
    old = store.list_tasks()[0]
    assert old["updated_at"] is None
    edited = store.update_task(old["id"], {"detail": "now editable"})
    assert edited["updated_at"] is not None
    assert edited["created_at"] == "2026-12-01T00:00:00+00:00"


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
    assert result == {"seeded": True, "notes": 5, "tasks": 5,
                      "habits": 2, "journal": 7, "goals": 1}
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


def _seed_export_source(client):
    client.post("/notes", json={"title": "Spring Boot notes",
                                "body": "JWT auth with BCrypt",
                                "tags": ["java"]})
    client.post("/tasks", json={"title": "Apply to backend roles",
                                "detail": "Pune first", "status": "doing",
                                "due_date": "2026-12-29", "tags": ["career"]})
    proposals = client.post(
        "/plan", json={"goal": "Apply for backend job roles"}
    ).json()["proposals"]
    client.post(f"/approvals/{proposals[0]['id']}/approve")
    return proposals


def test_export_shape_and_download_header(client):
    _seed_export_source(client)
    r = client.get("/export")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    assert "pios-export-" in r.headers["content-disposition"]
    data = r.json()
    assert data["schema_version"] == 2
    assert data["exported_at"]
    assert [n["title"] for n in data["notes"]] == ["Spring Boot notes"]
    assert data["tasks"][0]["status"] == "doing"
    assert data["tasks"][0]["due_date"] == "2026-12-29"
    assert {a["status"] for a in data["approvals"]} == {"pending", "approved"}


def test_export_import_round_trip_into_fresh_store(client, tmp_path):
    proposals = _seed_export_source(client)
    exported = client.get("/export").json()

    fresh_app = create_app(Store(str(tmp_path / "fresh.db")))
    with TestClient(fresh_app) as fresh:
        r = fresh.post("/import", json=exported)
        assert r.status_code == 200
        result = r.json()
        assert result["dry_run"] is False
        assert result["notes"] == {"received": 1, "imported": 1,
                                    "skipped_duplicates": 0,
                                    "skipped_non_pending": 0,
                                    "skipped_unresolvable": 0}
        assert result["tasks"]["imported"] == 1
        # Only pending approvals import, as pending; the approved one is
        # skipped rather than fabricating a decision on the new machine.
        assert result["approvals"]["imported"] == len(proposals) - 1
        assert result["approvals"]["skipped_non_pending"] == 1
        assert any(c["reason"] == "non_pending_approval"
                   for c in result["conflicts"])

        notes = fresh.get("/notes").json()
        assert notes[0]["title"] == "Spring Boot notes"
        assert notes[0]["body"] == "JWT auth with BCrypt"
        assert notes[0]["tags"] == ["java"]
        assert notes[0]["created_at"] == exported["notes"][0]["created_at"]
        tasks = fresh.get("/tasks").json()
        assert tasks[0]["status"] == "doing"
        assert tasks[0]["due_date"] == "2026-12-29"
        assert tasks[0]["tags"] == ["career"]
        approvals = fresh.get("/approvals").json()
        assert approvals and all(a["status"] == "pending" for a in approvals)


def test_import_dry_run_writes_nothing(client):
    _seed_export_source(client)
    exported = client.get("/export").json()
    before = (len(client.get("/notes").json()),
              len(client.get("/tasks").json()),
              len(client.get("/approvals").json()))

    # Dry-run against the same store: everything is a duplicate or
    # decided, and the counts say so without writing.
    r = client.post("/import", params={"dry_run": "true"}, json=exported)
    assert r.status_code == 200
    result = r.json()
    assert result["dry_run"] is True
    assert result["notes"]["imported"] == 0
    assert result["notes"]["skipped_duplicates"] == 1
    assert result["tasks"]["skipped_duplicates"] == 1
    assert result["approvals"]["imported"] == 0
    assert "nothing was written" in result["note"]
    after = (len(client.get("/notes").json()),
             len(client.get("/tasks").json()),
             len(client.get("/approvals").json()))
    assert after == before


def test_import_dedupes_and_never_overwrites(client):
    client.post("/notes", json={"title": "Keep me", "body": "original"})
    existing = client.get("/notes").json()[0]
    payload = {
        "schema_version": 1,
        "notes": [
            # Same title + created_at as the existing row, different
            # body: duplicate, original must survive untouched.
            {"title": "Keep me", "body": "OVERWRITTEN",
             "created_at": existing["created_at"]},
            {"title": "Brand new", "body": "fresh",
             "created_at": "2026-12-01T10:00:00+00:00"},
            # Duplicate within the payload itself.
            {"title": "Brand new", "body": "fresh again",
             "created_at": "2026-12-01T10:00:00+00:00"},
        ],
        "tasks": [], "approvals": [],
    }
    result = client.post("/import", json=payload).json()
    assert result["notes"]["imported"] == 1
    assert result["notes"]["skipped_duplicates"] == 2
    notes = {n["title"]: n for n in client.get("/notes").json()}
    assert notes["Keep me"]["body"] == "original"
    assert notes["Brand new"]["body"] == "fresh"
    # Re-importing the same payload imports nothing new.
    again = client.post("/import", json=payload).json()
    assert again["notes"]["imported"] == 0
    assert len(client.get("/notes").json()) == 2


def test_import_rejects_invalid_payloads(client):
    # Unsupported schema version.
    r = client.post("/import", json={"schema_version": 999, "notes": []})
    assert r.status_code == 422
    # Missing schema version.
    assert client.post("/import", json={"notes": []}).status_code == 422
    # Malformed items: blank title, bad task status, bad timestamp,
    # unknown approval status.
    bad_payloads = [
        {"schema_version": 1, "notes": [{"title": "   "}]},
        {"schema_version": 1, "tasks": [{"title": "x", "status": "bogus"}]},
        {"schema_version": 1,
         "notes": [{"title": "x", "created_at": "not-a-date"}]},
        {"schema_version": 1, "approvals": [
            {"goal": "g", "action": "a", "status": "executed"}]},
        {"schema_version": 1, "tasks": [{"title": "x",
                                         "due_date": "29-12-2026"}]},
    ]
    for payload in bad_payloads:
        assert client.post("/import", json=payload).status_code == 422
    # Not JSON at all.
    r = client.post("/import", content=b"not json",
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
    # Nothing from the rejected payloads landed.
    assert client.get("/notes").json() == []
    assert client.get("/tasks").json() == []
    assert client.get("/approvals").json() == []
    # An empty-but-valid snapshot is a clean no-op.
    r = client.post("/import", json={"schema_version": 1})
    assert r.status_code == 200
    assert r.json()["notes"]["received"] == 0


def test_ui_has_export_import_controls(client):
    r = client.get("/")
    assert "Export / import your data" in r.text
    assert "Download export" in r.text
    assert "Preview import" in r.text


def _seed_export_v2_source(client):
    """One of every v2 kind, created through the public API."""
    task = client.post("/tasks", json={
        "title": "Apply to backend roles", "due_date": "2026-12-29"}
    ).json()
    habit = client.post("/habits", json={
        "name": "DSA practice", "description": "One problem a day",
        "target_per_week": 5}).json()
    for day in ("2026-12-27", "2026-12-28"):
        assert client.post(
            f"/habits/{habit['id']}/checkins",
            json={"checkin_date": day, "note": "done"}).status_code == 201
    archived = client.post("/habits", json={
        "name": "Old routine", "target_per_week": 3}).json()
    assert client.post(
        f"/habits/{archived['id']}/checkins",
        json={"checkin_date": "2026-12-20"}).status_code == 201
    archived = client.patch(f"/habits/{archived['id']}",
                            json={"archived": True}).json()
    assert archived["archived"] is True and archived["archived_at"]
    for entry in (
            {"entry_date": "2026-12-27", "mood": 4, "energy": 3,
             "gratitude": ["family call"], "wins": ["SQL revision"],
             "tomorrow_focus": "Apply to two roles"},
            {"entry_date": "2026-12-28", "mood": None, "energy": 2,
             "gratitude": [], "wins": ["DSA streak"],
             "tomorrow_focus": ""}):
        assert client.post("/journal", json=entry).status_code == 201
    goal = client.post("/goals", json={
        "title": "Land a backend role", "description": "Pune first",
        "quarter": "2027-Q1"}).json()
    assert client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "Tailored applications sent", "unit": "applications",
        "start_value": 0, "current_value": 18, "target_value": 40,
        "weight": 2}).status_code == 201
    for kind, ref_id in (("task", task["id"]), ("habit", habit["id"])):
        assert client.post(f"/goals/{goal['id']}/links", json={
            "kind": kind, "ref_id": ref_id}).status_code == 201
    session = client.post("/focus/start", json={
        "task_id": task["id"], "minutes": 25}).json()
    assert client.post(
        f"/focus/{session['id']}/complete").status_code == 200
    return {"task": task, "habit": habit, "archived": archived,
            "goal": goal}


def test_export_v2_round_trip_all_kinds_into_fresh_store(client, tmp_path):
    seeded = _seed_export_v2_source(client)
    exported = client.get("/export").json()
    assert exported["schema_version"] == 2
    habits_by_name = {h["name"]: h for h in exported["habits"]}
    assert habits_by_name["Old routine"]["archived"] is True
    assert habits_by_name["Old routine"]["archived_at"]
    assert [c["checkin_date"] for c in
            habits_by_name["DSA practice"]["checkins"]] == [
                "2026-12-27", "2026-12-28"]
    assert [e["entry_date"] for e in exported["journal_entries"]] == [
        "2026-12-27", "2026-12-28"]
    assert exported["goals"][0]["key_results"][0]["current_value"] == 18
    assert {(link["kind"], link["ref_id"]) for link in
            exported["goals"][0]["links"]} == {
                ("task", seeded["task"]["id"]),
                ("habit", seeded["habit"]["id"])}
    assert exported["focus_sessions"][0]["status"] == "completed"
    assert exported["focus_sessions"][0]["task_id"] == seeded["task"]["id"]

    fresh_app = create_app(Store(str(tmp_path / "fresh-v2.db")))
    with TestClient(fresh_app) as fresh:
        result = fresh.post("/import", json=exported).json()
        for kind, received in (("habits", 2), ("habit_checkins", 3),
                               ("journal_entries", 2), ("goals", 1),
                               ("key_results", 1), ("goal_links", 2),
                               ("focus_sessions", 1)):
            assert result[kind]["received"] == received, kind
            assert result[kind]["imported"] == received, kind
            assert result[kind]["skipped_duplicates"] == 0, kind

        habits = {h["name"]: h for h in fresh.get(
            "/habits", params={"include_archived": "true"}).json()["habits"]}
        assert habits["Old routine"]["archived"] is True
        assert habits["Old routine"]["archived_at"] == \
            habits_by_name["Old routine"]["archived_at"]
        assert habits["DSA practice"]["total_checkins"] == 2
        checkins = fresh.get(
            f"/habits/{habits['DSA practice']['id']}/checkins").json()
        assert {c["checkin_date"] for c in checkins} == {
            "2026-12-27", "2026-12-28"}
        journal = {e["entry_date"]: e
                   for e in fresh.get("/journal").json()}
        assert journal["2026-12-27"]["mood"] == 4
        assert journal["2026-12-28"]["mood"] is None
        goal = fresh.get("/goals").json()[0]
        assert goal["key_results"][0]["title"] == \
            "Tailored applications sent"
        imported_task = fresh.get("/tasks").json()[0]
        assert [t["id"] for t in goal["linked_tasks"]] == [
            imported_task["id"]]
        assert [h["id"] for h in goal["linked_habits"]] == [
            habits["DSA practice"]["id"]]
        # Completed focus history landed, linked to the imported task,
        # and nothing is running on the fresh store.
        assert fresh.get("/focus/current").json() is None
        stats = fresh.get("/focus/stats").json()
        assert stats["today"]["completed"] == 1


def test_import_v2_reimport_is_all_duplicates_no_growth(client, tmp_path):
    _seed_export_v2_source(client)
    exported = client.get("/export").json()
    fresh_app = create_app(Store(str(tmp_path / "reimport.db")))
    with TestClient(fresh_app) as fresh:
        assert fresh.post("/import", json=exported).status_code == 200

        def counts():
            return (
                len(fresh.get("/tasks").json()),
                len(fresh.get("/habits", params={
                    "include_archived": "true"}).json()["habits"]),
                len(fresh.get("/journal").json()),
                len(fresh.get("/goals").json()),
                len(fresh.get("/goals").json()[0]["key_results"]),
                fresh.get("/focus/stats").json()["today"]["sessions_started"]
                + fresh.get("/focus/stats").json()["week"]["sessions_started"],
            )

        before = counts()
        again = fresh.post("/import", json=exported).json()
        for kind in ("tasks", "habits", "habit_checkins",
                     "journal_entries", "goals", "key_results",
                     "goal_links", "focus_sessions"):
            assert again[kind]["imported"] == 0, kind
            assert again[kind]["skipped_duplicates"] == \
                again[kind]["received"], kind
        assert counts() == before


def test_import_v1_payload_still_imports_unchanged(client):
    payload = {
        "schema_version": 1,
        "notes": [{"title": "Old backup note", "body": "from v1",
                   "created_at": "2026-12-01T10:00:00+00:00"}],
        "tasks": [{"title": "Old backup task", "status": "todo",
                   "created_at": "2026-12-01T10:00:00+00:00"}],
        "approvals": [{"goal": "g", "action": "a", "status": "pending",
                       "created_at": "2026-12-01T10:00:00+00:00"}],
    }
    r = client.post("/import", json=payload)
    assert r.status_code == 200
    result = r.json()
    assert result["schema_version"] == 1
    assert result["notes"]["imported"] == 1
    assert result["tasks"]["imported"] == 1
    assert result["approvals"]["imported"] == 1
    # New-kind counts are present and all zero for a v1 backup.
    for kind in ("habits", "habit_checkins", "journal_entries",
                 "goals", "key_results", "goal_links", "focus_sessions"):
        assert result[kind] == {"received": 0, "imported": 0,
                                "skipped_duplicates": 0,
                                "skipped_non_pending": 0,
                                "skipped_unresolvable": 0}, kind
    # A v1 payload smuggling v2 kinds is rejected whole, not half-read.
    bad = dict(payload, habits=[{"name": "Sneaky"}])
    assert client.post("/import", json=bad).status_code == 422
    assert client.get("/habits").json()["habits"] == []


def test_import_v2_dry_run_writes_nothing_for_new_kinds(client, tmp_path):
    _seed_export_v2_source(client)
    exported = client.get("/export").json()
    fresh_app = create_app(Store(str(tmp_path / "dry-v2.db")))
    with TestClient(fresh_app) as fresh:
        preview = fresh.post("/import", params={"dry_run": "true"},
                             json=exported).json()
        assert preview["dry_run"] is True
        assert preview["habits"]["imported"] == 2
        assert preview["journal_entries"]["imported"] == 2
        assert preview["goals"]["imported"] == 1
        assert preview["focus_sessions"]["imported"] == 1
        # Nothing landed anywhere.
        assert fresh.get("/tasks").json() == []
        assert fresh.get("/habits", params={
            "include_archived": "true"}).json()["habits"] == []
        assert fresh.get("/journal").json() == []
        assert fresh.get("/goals").json() == []
        assert fresh.get("/focus/current").json() is None
        # Applying for real reports the same counts the preview did.
        applied = fresh.post("/import", json=exported).json()
        for kind in ("habits", "habit_checkins", "journal_entries",
                     "goals", "key_results", "goal_links",
                     "focus_sessions"):
            assert applied[kind] == preview[kind], kind


def test_import_journal_date_conflict_never_overwrites(client):
    client.post("/journal", json={
        "entry_date": "2026-12-27", "mood": 5,
        "gratitude": ["original"], "tomorrow_focus": "keep me"})
    payload = {"schema_version": 2, "journal_entries": [
        {"entry_date": "2026-12-27", "mood": 1,
         "gratitude": ["OVERWRITTEN"], "tomorrow_focus": "changed"},
        {"entry_date": "2026-12-26", "mood": 3,
         "gratitude": ["new day"]},
        # Duplicate date inside the payload itself.
        {"entry_date": "2026-12-26", "mood": 2,
         "gratitude": ["second copy"]},
    ]}
    result = client.post("/import", json=payload).json()
    assert result["journal_entries"]["imported"] == 1
    assert result["journal_entries"]["skipped_duplicates"] == 2
    entry = client.get("/journal/2026-12-27").json()
    assert entry["mood"] == 5
    assert entry["gratitude"] == ["original"]
    assert entry["tomorrow_focus"] == "keep me"
    assert client.get("/journal/2026-12-26").json()["mood"] == 3


def test_import_running_focus_becomes_abandoned_not_running(client):
    payload = {"schema_version": 2, "focus_sessions": [{
        "task_id": 4242, "label": "Was running at export",
        "planned_minutes": 25, "status": "running",
        "started_at": "2026-12-29T09:00:00+00:00",
        "ended_at": None, "elapsed_seconds": None,
        "counted_minutes": None}]}
    result = client.post("/import", json=payload).json()
    assert result["focus_sessions"]["imported"] == 1
    # Not live here: no running session, and starting one works.
    assert client.get("/focus/current").json() is None
    stats = client.get("/focus/stats",
                       params={"date": "2026-12-29"}).json()
    assert stats["today"]["abandoned"] == 1
    assert stats["today"]["running"] == 0
    assert stats["today"]["partial_minutes"] == 0
    started = client.post("/focus/start", json={"minutes": 5})
    assert started.status_code == 201
    client.post(f"/focus/{started.json()['id']}/abandon")
    # Re-importing the same running session is a duplicate, not a
    # second abandoned copy.
    again = client.post("/import", json=payload).json()
    assert again["focus_sessions"]["imported"] == 0
    assert again["focus_sessions"]["skipped_duplicates"] == 1


def test_import_goal_link_unresolvable_skipped_and_reported(client):
    task = client.post("/tasks", json={"title": "Real task"}).json()
    payload = {"schema_version": 2, "goals": [{
        "title": "Goal with a dangling link", "quarter": "2027-Q1",
        "created_at": "2026-12-20T10:00:00+00:00",
        "key_results": [{"title": "KR", "target_value": 10}],
        "links": [
            # No task with this id in the payload: even though a
            # local task exists, the link must not point at it.
            {"kind": "task", "ref_id": 9999},
            {"kind": "habit", "ref_id": 8888},
        ]}]}
    result = client.post("/import", json=payload).json()
    assert result["goals"]["imported"] == 1
    assert result["key_results"]["imported"] == 1
    assert result["goal_links"]["received"] == 2
    assert result["goal_links"]["imported"] == 0
    assert result["goal_links"]["skipped_unresolvable"] == 2
    assert sum(1 for c in result["conflicts"]
               if c["reason"] == "unresolvable_goal_link") == 2
    goal = client.get("/goals").json()[0]
    assert goal["linked_tasks"] == []
    assert goal["linked_habits"] == []
    assert task["title"] == "Real task"  # untouched


def test_import_v2_children_attach_to_duplicate_parents(client):
    # Existing habit + goal; the payload repeats them (same dedupe
    # keys) but carries one new check-in / key result / link each.
    habit = client.post("/habits", json={
        "name": "DSA practice", "target_per_week": 5}).json()
    habit_created = client.get(f"/habits/{habit['id']}").json()["created_at"]
    client.post(f"/habits/{habit['id']}/checkins",
                json={"checkin_date": "2026-12-28"})
    task = client.post("/tasks", json={"title": "Linked task"}).json()
    task_created = task["created_at"]
    goal = client.post("/goals", json={
        "title": "Land a backend role", "quarter": "2027-Q1"}).json()
    goal_created = client.get(f"/goals/{goal['id']}").json()["created_at"]
    payload = {
        "schema_version": 2,
        "tasks": [{"id": 77, "title": "Linked task",
                   "created_at": task_created}],
        "habits": [{"id": 78, "name": "DSA practice",
                    "target_per_week": 5, "created_at": habit_created,
                    "checkins": [
                        {"checkin_date": "2026-12-28"},  # already here
                        {"checkin_date": "2026-12-27"},  # new
                    ]}],
        "goals": [{"title": "Land a backend role", "quarter": "2027-Q1",
                   "created_at": goal_created,
                   "key_results": [{"title": "Applications",
                                    "target_value": 40}],
                   "links": [{"kind": "task", "ref_id": 77},
                             {"kind": "habit", "ref_id": 78}]}],
    }
    result = client.post("/import", json=payload).json()
    assert result["habits"]["imported"] == 0
    assert result["habit_checkins"]["imported"] == 1
    assert result["goals"]["imported"] == 0
    assert result["key_results"]["imported"] == 1
    assert result["goal_links"]["imported"] == 2
    checkins = client.get(f"/habits/{habit['id']}/checkins").json()
    assert {c["checkin_date"] for c in checkins} == {
        "2026-12-27", "2026-12-28"}
    goal_after = client.get(f"/goals/{goal['id']}").json()
    assert [k["title"] for k in goal_after["key_results"]] == [
        "Applications"]
    assert [t["id"] for t in goal_after["linked_tasks"]] == [task["id"]]
    assert [h["id"] for h in goal_after["linked_habits"]] == [habit["id"]]
    # Second import: the links are now already linked, KR/check-in
    # duplicates — nothing grows.
    again = client.post("/import", json=payload).json()
    assert again["habit_checkins"]["imported"] == 0
    assert again["key_results"]["imported"] == 0
    assert again["goal_links"]["imported"] == 0
    assert again["goal_links"]["skipped_duplicates"] == 2
    assert any(c["reason"] == "already_linked"
               for c in again["conflicts"])


def test_export_includes_whole_journal_beyond_list_limit(client):
    # 35 entries: the journal list endpoint pages at 30 by default,
    # but a backup must contain every entry.
    from datetime import date, timedelta
    start = date(2026, 11, 1)
    for offset in range(35):
        day = (start + timedelta(days=offset)).isoformat()
        assert client.post("/journal", json={
            "entry_date": day, "mood": 3}).status_code == 201
    assert len(client.get("/journal").json()) == 30
    exported = client.get("/export").json()
    assert len(exported["journal_entries"]) == 35
    assert exported["journal_entries"][0]["entry_date"] == "2026-11-01"
    assert exported["journal_entries"][-1]["entry_date"] == "2026-12-05"


def test_import_v2_rejects_invalid_new_kind_items(client):
    bad_payloads = [
        {"schema_version": 2, "habits": [
            {"name": "x", "target_per_week": 8}]},
        {"schema_version": 2, "journal_entries": [
            {"entry_date": "2026-12-27", "mood": 6}]},
        {"schema_version": 2, "journal_entries": [
            {"entry_date": "2026-12-27", "energy": 0}]},
        {"schema_version": 2, "goals": [
            {"title": "x", "quarter": "2027-Q5"}]},
        {"schema_version": 2, "goals": [
            {"title": "x", "quarter": "2027-Q1", "key_results": [
                {"title": "k", "start_value": 5,
                 "target_value": 5}]}]},
        {"schema_version": 2, "goals": [
            {"title": "x", "quarter": "2027-Q1", "key_results": [
                {"title": "k", "target_value": 5, "weight": 0}]}]},
        {"schema_version": 2, "focus_sessions": [
            {"label": "x", "planned_minutes": 181,
             "status": "completed",
             "started_at": "2026-12-29T09:00:00+00:00"}]},
        {"schema_version": 2, "focus_sessions": [
            {"label": "x", "planned_minutes": 25, "status": "paused",
             "started_at": "2026-12-29T09:00:00+00:00"}]},
        {"schema_version": 3, "notes": []},
    ]
    for payload in bad_payloads:
        assert client.post("/import", json=payload).status_code == 422, \
            payload
    # Nothing from the rejected payloads landed.
    assert client.get("/habits").json()["habits"] == []
    assert client.get("/journal").json() == []
    assert client.get("/goals").json() == []
    assert client.get("/focus/current").json() is None


def test_next_due_date_arithmetic_and_month_end_clamp():
    from datetime import date

    from app.recurrence import next_due_date

    assert next_due_date(date(2026, 12, 27), "daily") == date(2026, 12, 28)
    assert next_due_date(date(2026, 12, 31), "daily") == date(2027, 1, 1)
    assert next_due_date(date(2026, 12, 27), "weekly") == date(2027, 1, 3)
    assert next_due_date(date(2026, 12, 15), "monthly") == date(2027, 1, 15)
    # Month-end clamp: shorter target months, incl. leap February.
    assert next_due_date(date(2026, 1, 31), "monthly") == date(2026, 2, 28)
    assert next_due_date(date(2028, 1, 31), "monthly") == date(2028, 2, 29)
    assert next_due_date(date(2026, 10, 31), "monthly") == date(2026, 11, 30)
    assert next_due_date(date(2026, 12, 31), "monthly") == date(2027, 1, 31)
    # Clamp is not sticky (stored due date is the only state).
    assert next_due_date(date(2026, 2, 28), "monthly") == date(2026, 3, 28)
    assert next_due_date(date(2026, 12, 27), "none") is None


def test_completing_recurring_task_spawns_next_occurrence(client):
    task = client.post("/tasks", json={
        "title": "Practise SQL", "detail": "joins and windows",
        "due_date": "2026-01-31", "tags": ["learning"],
        "recurrence": "monthly"}).json()
    assert task["recurrence"] == "monthly"

    done = client.patch(f"/tasks/{task['id']}", json={"status": "done"}).json()
    assert done["status"] == "done"
    nxt = done["next_occurrence"]
    assert nxt is not None and nxt["id"] != task["id"]
    # Advanced from the previous due date, month-end clamped.
    assert nxt["due_date"] == "2026-02-28"
    assert nxt["status"] == "todo"
    assert nxt["title"] == "Practise SQL"
    assert nxt["detail"] == "joins and windows"
    assert nxt["tags"] == ["learning"]
    assert nxt["recurrence"] == "monthly"

    # Re-marking the completed task done never spawns a duplicate.
    again = client.patch(f"/tasks/{task['id']}", json={"status": "done"}).json()
    assert again["next_occurrence"] is None
    assert len(client.get("/tasks").json()) == 2

    # Completing the spawned occurrence chains the cadence onward.
    chained = client.patch(f"/tasks/{nxt['id']}",
                           json={"status": "done"}).json()
    assert chained["next_occurrence"]["due_date"] == "2026-03-28"
    assert len(client.get("/tasks").json()) == 3


def test_recurrence_spawn_only_from_open_and_validation(client):
    # Daily from doing, weekly from todo.
    daily = client.post("/tasks", json={"title": "DSA problem",
                                        "status": "doing",
                                        "due_date": "2026-12-27",
                                        "recurrence": "daily"}).json()
    done = client.patch(f"/tasks/{daily['id']}", json={"status": "done"}).json()
    assert done["next_occurrence"]["due_date"] == "2026-12-28"

    # Non-recurring completion spawns nothing (field present, null).
    plain = client.post("/tasks", json={"title": "One-off",
                                        "due_date": "2026-12-27"}).json()
    assert plain["recurrence"] == "none"
    done = client.patch(f"/tasks/{plain['id']}", json={"status": "done"}).json()
    assert done["next_occurrence"] is None

    # Dropped recurring tasks do not spawn when later marked done.
    dropped = client.post("/tasks", json={"title": "Gym",
                                          "due_date": "2026-12-27",
                                          "recurrence": "weekly"}).json()
    client.patch(f"/tasks/{dropped['id']}", json={"status": "dropped"})
    done = client.patch(f"/tasks/{dropped['id']}",
                        json={"status": "done"}).json()
    assert done["next_occurrence"] is None

    # Recurrence without a due date, and unknown recurrence: 422.
    assert client.post("/tasks", json={
        "title": "No date", "recurrence": "weekly"}).status_code == 422
    assert client.post("/tasks", json={
        "title": "Bad", "due_date": "2026-12-27",
        "recurrence": "yearly"}).status_code == 422


def test_reminders_ordering_urgency_and_window(client):
    client.post("/tasks", json={"title": "Far future",
                                "due_date": "2027-01-20"})
    client.post("/tasks", json={"title": "In five days",
                                "due_date": "2027-01-01"})
    client.post("/tasks", json={"title": "Tomorrow todo",
                                "due_date": "2026-12-28"})
    client.post("/tasks", json={"title": "Tomorrow doing", "status": "doing",
                                "due_date": "2026-12-28",
                                "recurrence": "weekly"})
    client.post("/tasks", json={"title": "Due today",
                                "due_date": "2026-12-27"})
    client.post("/tasks", json={"title": "Overdue recent",
                                "due_date": "2026-12-25"})
    client.post("/tasks", json={"title": "Overdue ancient",
                                "due_date": "2026-11-01"})
    client.post("/tasks", json={"title": "No date"})
    client.post("/tasks", json={"title": "Done overdue", "status": "done",
                                "due_date": "2026-12-20"})
    client.post("/tasks", json={"title": "Dropped overdue",
                                "status": "dropped",
                                "due_date": "2026-12-20"})

    data = client.get("/reminders",
                      params={"date": "2026-12-27", "within_days": 7}).json()
    titles = [r["title"] for r in data["reminders"]]
    # Most urgent first; same date: doing before todo; closed/undated
    # and beyond-window tasks excluded, ancient overdue still shown.
    assert titles == ["Overdue ancient", "Overdue recent", "Due today",
                      "Tomorrow doing", "Tomorrow todo", "In five days"]
    by_title = {r["title"]: r for r in data["reminders"]}
    assert by_title["Overdue ancient"]["urgency"] == "overdue"
    assert by_title["Overdue ancient"]["days_until"] == -56
    assert by_title["Overdue recent"]["when"] == "overdue by 2 days"
    assert by_title["Due today"]["urgency"] == "due_today"
    assert by_title["Tomorrow doing"]["urgency"] == "due_soon"
    assert by_title["Tomorrow doing"]["when"] == "due tomorrow"
    assert by_title["Tomorrow doing"]["recurrence"] == "weekly"
    assert by_title["In five days"]["urgency"] == "upcoming"
    assert data["summary"] == {"total": 6, "overdue": 2, "due_today": 1,
                                "due_soon": 2, "upcoming": 1}
    assert "No notification was sent" in data["note"]

    # Narrower window trims upcoming, never overdue/due-today.
    data = client.get("/reminders",
                      params={"date": "2026-12-27", "within_days": 0}).json()
    assert [r["title"] for r in data["reminders"]] == [
        "Overdue ancient", "Overdue recent", "Due today"]
    # Window bounds validated; empty store is a clean empty list.
    assert client.get("/reminders",
                      params={"within_days": 91}).status_code == 422
    assert client.get("/reminders",
                      params={"within_days": -1}).status_code == 422


def test_reminders_empty_and_ui_controls(client):
    data = client.get("/reminders", params={"date": "2026-12-27"}).json()
    assert data["reminders"] == []
    assert data["summary"]["total"] == 0
    assert data["within_days"] == 7  # documented default
    html = client.get("/").text
    for marker in ("Reminders", "task-recurrence", "Does not repeat",
                   "Mark done", "no notification is sent"):
        assert marker in html


def test_recurrence_migration_and_export_import(tmp_path):
    import sqlite3

    # Pre-recurrence (and pre-tags) database migrates in place.
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'todo', due_date TEXT, "
        "created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO tasks(title, due_date, created_at) VALUES (?,?,?)",
        ("Legacy task", "2026-12-29", "2026-12-01T10:00:00+00:00"))
    conn.commit()
    conn.close()

    store = Store(db_path)
    legacy = store.list_tasks()[0]
    assert legacy["tags"] == [] and legacy["recurrence"] == "none"
    weekly = store.add_task("Weekly review", "", "todo", "2026-12-27",
                            ["career"], recurrence="weekly")
    assert weekly["recurrence"] == "weekly"

    # Recurrence survives export -> import into a fresh store, and an
    # older export without the field imports as "none".
    app = create_app(store)
    with TestClient(app) as c:
        exported = c.get("/export").json()
    by_title = {t["title"]: t for t in exported["tasks"]}
    assert by_title["Weekly review"]["recurrence"] == "weekly"
    assert by_title["Legacy task"]["recurrence"] == "none"

    fresh_app = create_app(Store(str(tmp_path / "fresh.db")))
    with TestClient(fresh_app) as fresh:
        assert fresh.post("/import", json=exported).status_code == 200
        imported = {t["title"]: t for t in fresh.get("/tasks").json()}
        assert imported["Weekly review"]["recurrence"] == "weekly"
        old_style = {"schema_version": 1, "tasks": [
            {"title": "Old export task", "due_date": "2026-12-30",
             "created_at": "2026-12-02T10:00:00+00:00"}]}
        assert fresh.post("/import", json=old_style).status_code == 200
        imported = {t["title"]: t for t in fresh.get("/tasks").json()}
        assert imported["Old export task"]["recurrence"] == "none"
        # Recurring import without a due date is rejected whole.
        bad = {"schema_version": 1, "tasks": [
            {"title": "Broken", "recurrence": "daily"}]}
        assert fresh.post("/import", json=bad).status_code == 422


def _seed_weekly_store(tmp_path):
    """Store with deterministic timestamps in the week Mon 2026-12-21
    to Sun 2026-12-27 (reference date 2026-12-27, a Sunday)."""
    store = Store(str(tmp_path / "weekly.db"))
    store.add_note("Week note", "spring boot", ["career"],
                   created_at="2026-12-21T09:00:00+00:00")
    store.add_note("Midweek note", "sql joins", ["learning"],
                   created_at="2026-12-23T09:00:00+00:00")
    store.add_note("Old note", "before the week", [],
                   created_at="2026-12-01T09:00:00+00:00")
    # Created before the week, completed inside it.
    store.add_task("Finish resume", "", "done", "2026-12-22",
                   ["career"], created_at="2026-12-20T09:00:00+00:00",
                   completed_at="2026-12-22T18:00:00+00:00")
    # Created and completed inside the week.
    store.add_task("Mock interview", "", "done", "2026-12-27",
                   ["career", "interview"],
                   created_at="2026-12-22T10:00:00+00:00",
                   completed_at="2026-12-27T11:00:00+00:00")
    # Overdue before the week and still open: carried.
    store.add_task("Carried overdue", "", "doing", "2026-12-18",
                   ["urgent"], created_at="2026-12-15T09:00:00+00:00")
    # Next-week and far-future open tasks.
    store.add_task("Apply Monday", "", "todo", "2026-12-28",
                   ["career"], created_at="2026-12-24T09:00:00+00:00")
    store.add_task("Far future", "", "todo", "2027-01-20",
                   ["urgent"], created_at="2026-12-24T10:00:00+00:00")
    # Legacy done task: completion date unknown, must not be guessed.
    legacy = store.add_task("Legacy done", "", "done", "2026-12-10", [],
                            created_at="2026-12-10T09:00:00+00:00")
    store._conn.execute("UPDATE tasks SET completed_at=NULL WHERE id=?",
                        (legacy["id"],))
    store._conn.commit()
    # Approvals: approved + rejected decided in week, one pending.
    a1 = store.add_approval("Apply for jobs", "Draft checklist", "r",
                            created_at="2026-12-22T12:00:00+00:00")
    store.decide_approval(a1["id"], "approved",
                          decided_at="2026-12-23T12:00:00+00:00")
    a2 = store.add_approval("Learn Docker", "Study plan", "r",
                            created_at="2026-12-24T12:00:00+00:00")
    store.decide_approval(a2["id"], "rejected",
                          decided_at="2026-12-25T12:00:00+00:00")
    store.add_approval("Build PIOS", "Define slice", "r",
                       created_at="2026-12-26T12:00:00+00:00")
    return store


def test_weekly_review_counts_completed_created_decisions(tmp_path):
    app = create_app(_seed_weekly_store(tmp_path))
    with TestClient(app) as c:
        r = c.get("/review/weekly", params={"date": "2026-12-27"})
        assert r.status_code == 200
        data = r.json()
    # Week resolves to Monday-Sunday containing the reference date;
    # a midweek reference resolves to the same week.
    assert data["week_start"] == "2026-12-21"
    assert data["week_end"] == "2026-12-27"
    assert data["summary"] == {
        "completed": 2, "notes_created": 2, "tasks_created": 3,
        "approvals_created": 3, "approvals_approved": 1,
        "approvals_rejected": 1, "overdue_carried": 1,
        "open_tasks": 3, "pending_approvals": 1,
        "completed_unknown_date": 1, "decided_unknown_date": 0,
    }
    assert [t["title"] for t in data["completed_tasks"]] == [
        "Finish resume", "Mock interview"]
    assert [n["title"] for n in data["created"]["notes"]] == [
        "Week note", "Midweek note"]
    assert {t["title"] for t in data["created"]["tasks"]} == {
        "Mock interview", "Apply Monday", "Far future"}
    assert len(data["created"]["approvals"]) == 3
    decisions = data["approval_decisions"]
    assert [a["action"] for a in decisions["approved"]] == ["Draft checklist"]
    assert [a["action"] for a in decisions["rejected"]] == ["Study plan"]
    assert decisions["pending_total"] == 1
    assert decisions["oldest_pending_at"] == "2026-12-26T12:00:00+00:00"
    # Honest labelling: derived, no search history claimed.
    assert "not an LLM" in data["note"]
    assert "No search history is logged" in data["note"]
    assert data["lists_truncated"] is False


def test_weekly_review_overdue_next_week_and_highlights(tmp_path):
    app = create_app(_seed_weekly_store(tmp_path))
    with TestClient(app) as c:
        data = c.get("/review/weekly",
                     params={"date": "2026-12-24"}).json()
        limited = c.get("/review/weekly",
                        params={"date": "2026-12-27", "limit": 1}).json()
        assert c.get("/review/weekly",
                     params={"limit": 0}).status_code == 422
        assert c.get("/review/weekly",
                     params={"limit": 21}).status_code == 422
    assert data["week_start"] == "2026-12-21"  # same week from Thursday
    carried = data["overdue_carried"]
    assert [t["title"] for t in carried] == ["Carried overdue"]
    assert carried[0]["days_overdue"] == 6  # 18th -> 24th reference
    # Next week is 28 Dec-3 Jan; overdue carried ranks first by
    # planner score, far-future (20 Jan) is excluded entirely.
    assert data["next_week"]["week_start"] == "2026-12-28"
    assert data["next_week"]["week_end"] == "2027-01-03"
    titles = [t["title"] for t in data["next_week"]["priorities"]]
    assert titles == ["Carried overdue", "Apply Monday"]
    for t in data["next_week"]["priorities"]:
        b = t["score_breakdown"]
        assert t["priority_score"] == b["due"] + b["status"] + b["tags"]
    assert len(limited["next_week"]["priorities"]) == 1
    # Top tag from created+completed items; highlights are derived
    # plain-language rules over the same numbers.
    assert data["top_tags"][0] == {"tag": "career", "count": 5}
    joined = " ".join(data["highlights"])
    assert "Completed 2 tasks" in joined
    assert "1 approved, 1 rejected" in joined
    assert "carried into the week" in joined
    assert "Next week's top priority: 'Carried overdue'" in joined


def test_weekly_review_activity_and_streaks(tmp_path):
    app = create_app(_seed_weekly_store(tmp_path))
    with TestClient(app) as c:
        data = c.get("/review/weekly",
                     params={"date": "2026-12-27"}).json()
    activity = data["activity"]
    assert [d["date"] for d in activity["days"]] == [
        f"2026-12-{day}" for day in range(21, 28)]
    by_date = {d["date"]: d for d in activity["days"]}
    assert by_date["2026-12-21"]["notes_created"] == 1
    assert by_date["2026-12-22"]["tasks_completed"] == 1
    assert by_date["2026-12-22"]["tasks_created"] == 1
    assert by_date["2026-12-22"]["approvals_created"] == 1
    assert by_date["2026-12-23"]["approvals_decided"] == 1
    assert by_date["2026-12-27"]["tasks_completed"] == 1
    for day in activity["days"]:
        assert day["total"] == sum(
            day[f] for f in ("notes_created", "tasks_created",
                             "tasks_completed", "approvals_created",
                             "approvals_decided"))
    # Every day Mon-Sun has a recorded event, and the run extends
    # back to the 20th (resume created) — streaks counted only from
    # stored timestamps, ending on the reference date.
    assert activity["active_days"] == 7
    assert activity["current_streak_days"] == 8
    assert activity["longest_streak_days"] == 8
    assert activity["total_events"] == sum(
        d["total"] for d in activity["days"])


def test_weekly_review_empty_store_and_ui(client):
    data = client.get("/review/weekly",
                      params={"date": "2026-12-27"}).json()
    assert data["summary"]["completed"] == 0
    assert data["completed_tasks"] == []
    assert data["created"] == {"notes": [], "tasks": [], "approvals": []}
    assert data["overdue_carried"] == []
    assert data["next_week"]["priorities"] == []
    assert data["activity"]["active_days"] == 0
    assert data["activity"]["current_streak_days"] == 0
    assert data["activity"]["longest_streak_days"] == 0
    assert data["top_tags"] == []
    assert data["highlights"] == [
        "No recorded activity this week yet — add a note or task "
        "and it will show up here."]
    # Read-only: reviewing created nothing.
    assert client.get("/tasks").json() == []
    assert client.get("/approvals").json() == []
    html = client.get("/").text
    for marker in ("Weekly review", "refresh-weekly",
                   "next week's priorities", "no search history is logged"):
        assert marker in html


def test_completed_and_decided_timestamps_lifecycle(client):
    task = client.post("/tasks", json={"title": "Ship it"}).json()
    assert task["completed_at"] is None
    done = client.patch(f"/tasks/{task['id']}",
                        json={"status": "done"}).json()
    assert done["completed_at"] is not None
    # Repeated done PATCH preserves the original completion date.
    again = client.patch(f"/tasks/{task['id']}",
                         json={"status": "done"}).json()
    assert again["completed_at"] == done["completed_at"]
    # Reopening clears it; the review must not count it completed.
    reopened = client.patch(f"/tasks/{task['id']}",
                            json={"status": "todo"}).json()
    assert reopened["completed_at"] is None
    # Created already-done records completion at creation time.
    born_done = client.post(
        "/tasks", json={"title": "Already finished",
                        "status": "done"}).json()
    assert born_done["completed_at"] == born_done["created_at"]
    # Approval decisions record decided_at; pending has none.
    proposals = client.post(
        "/plan", json={"goal": "Learn Docker basics"}).json()["proposals"]
    assert proposals[0]["decided_at"] is None
    approved = client.post(
        f"/approvals/{proposals[0]['id']}/approve").json()
    assert approved["decided_at"] is not None


def test_weekly_timestamps_migration_and_export_import(tmp_path):
    import sqlite3

    # Pre-completed_at/decided_at database migrates in place; legacy
    # done/decided rows keep unknown (NULL) dates, never backfilled.
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'todo', due_date TEXT, "
        "tags TEXT NOT NULL DEFAULT '[]', "
        "recurrence TEXT NOT NULL DEFAULT 'none', "
        "created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO tasks(title, status, created_at) VALUES (?,?,?)",
        ("Legacy done", "done", "2026-12-22T09:00:00+00:00"))
    conn.execute(
        "CREATE TABLE approvals (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "goal TEXT NOT NULL, action TEXT NOT NULL, "
        "rationale TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'pending', "
        "created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO approvals(goal, action, status, created_at) "
        "VALUES (?,?,?,?)",
        ("Goal", "Old decision", "approved", "2026-12-22T10:00:00+00:00"))
    conn.commit()
    conn.close()

    store = Store(db_path)
    assert store.list_tasks()[0]["completed_at"] is None
    assert store.list_approvals()[0]["decided_at"] is None
    app = create_app(store)
    with TestClient(app) as c:
        review = c.get("/review/weekly",
                       params={"date": "2026-12-27"}).json()
        # Unknown-date rows are reported, not guessed into the week.
        assert review["summary"]["completed"] == 0
        assert review["summary"]["completed_unknown_date"] == 1
        assert review["summary"]["decided_unknown_date"] == 1
        assert review["summary"]["approvals_approved"] == 0

    # completed_at survives export -> import; an older export without
    # it imports a done task with completion date still unknown.
    source = Store(str(tmp_path / "source.db"))
    source.add_task("Done in week", "", "done", None, ["career"],
                    created_at="2026-12-22T09:00:00+00:00",
                    completed_at="2026-12-24T09:00:00+00:00")
    with TestClient(create_app(source)) as c:
        exported = c.get("/export").json()
    assert exported["tasks"][0]["completed_at"] == "2026-12-24T09:00:00+00:00"

    fresh = Store(str(tmp_path / "fresh.db"))
    with TestClient(create_app(fresh)) as c:
        assert c.post("/import", json=exported).status_code == 200
        imported = c.get("/tasks").json()[0]
        assert imported["completed_at"] == "2026-12-24T09:00:00+00:00"
        review = c.get("/review/weekly",
                       params={"date": "2026-12-27"}).json()
        assert review["summary"]["completed"] == 1
        old_style = {"schema_version": 1, "tasks": [
            {"title": "Old done", "status": "done",
             "created_at": "2026-12-23T09:00:00+00:00"}]}
        assert c.post("/import", json=old_style).status_code == 200
        review = c.get("/review/weekly",
                       params={"date": "2026-12-27"}).json()
        assert review["summary"]["completed"] == 1  # unchanged
        assert review["summary"]["completed_unknown_date"] == 1


# -- knowledge graph -------------------------------------------------------


def _edges(data, edge_type):
    return [e for e in data["edges"] if e["type"] == edge_type]


def test_graph_nodes_tagged_and_shared_tag_edges(client):
    client.post("/notes", json={
        "title": "Spring Boot interview prep",
        "body": "JWT auth with BCrypt", "tags": ["Java", "interview"]})
    client.post("/tasks", json={
        "title": "Revise security filter chain",
        "detail": "JWT practice", "tags": ["java", "career"]})
    client.post("/notes", json={
        "title": "Cooking", "body": "rice and dal", "tags": ["food"]})
    data = client.get("/graph").json()

    kinds = {(n["kind"], n["label"]) for n in data["nodes"]}
    assert ("note", "Spring Boot interview prep") in kinds
    assert ("task", "Revise security filter chain") in kinds
    # Tag identity is case-insensitive: Java/java is one tag node,
    # labelled with the first-seen spelling.
    tag_nodes = [n for n in data["nodes"] if n["kind"] == "tag"]
    assert {n["id"] for n in tag_nodes} == {
        "tag:java", "tag:interview", "tag:career", "tag:food"}
    assert [n["label"] for n in tag_nodes if n["id"] == "tag:java"] == ["Java"]

    tagged = {(e["source"], e["target"]) for e in _edges(data, "tagged")}
    assert ("note:1", "tag:java") in tagged
    assert ("task:1", "tag:java") in tagged
    assert len(tagged) == 5

    shared = _edges(data, "shared_tag")
    assert len(shared) == 1
    assert {shared[0]["source"], shared[0]["target"]} == {"note:1", "task:1"}
    assert shared[0]["weight"] == 1
    assert shared[0]["label"] == "Java"

    summary = data["summary"]
    assert summary["notes"] == 2 and summary["tasks"] == 1
    assert summary["tags"] == 4 and summary["nodes"] == 7
    assert summary["edges"] == len(data["edges"])
    assert summary["total_items"] == 3 and data["truncated"] is False
    # Degree counts every edge touching the node.
    note = next(n for n in data["nodes"] if n["id"] == "note:1")
    assert note["degree"] == sum(
        1 for e in data["edges"]
        if "note:1" in (e["source"], e["target"]))
    assert "read-only" in data["note"]
    # Deterministic: same memory, same graph.
    assert client.get("/graph").json() == data
    # Read-only: graphing created nothing.
    assert len(client.get("/notes").json()) == 2
    assert len(client.get("/tasks").json()) == 1


def test_graph_similarity_threshold_and_breakdown(client):
    client.post("/notes", json={
        "title": "Spring Boot interview prep",
        "body": "JWT auth BCrypt security filter chain Spring Boot"})
    client.post("/tasks", json={
        "title": "Revise Spring Boot security",
        "detail": "JWT filter chain and BCrypt practice"})
    client.post("/notes", json={
        "title": "Cooking", "body": "rice dal recipe kitchen spices"})
    client.post("/notes", json={
        "title": "Groceries", "body": "milk bread eggs market shopping"})

    data = client.get("/graph").json()  # default threshold 0.25
    similar = _edges(data, "similar")
    pairs = [{e["source"], e["target"]} for e in similar]
    assert {"note:1", "task:1"} in pairs
    assert {"note:1", "note:2"} not in pairs  # unrelated cooking note
    edge = next(e for e in similar
                if {e["source"], e["target"]} == {"note:1", "task:1"})
    assert edge["score"] >= 0.25
    assert edge["weight"] == edge["score"]
    # Same recipe as search: 0.70*(0.65*word + 0.35*char) + 0.30*emb
    # (4 documents, so local LSA embeddings are active).
    expected = (0.70 * (0.65 * edge["word_score"]
                        + 0.35 * edge["char_score"])
                + 0.30 * edge["embedding_score"])
    assert abs(edge["score"] - expected) < 0.002
    # Non-similar edges carry no breakdown.
    assert all(e["score"] is None for e in data["edges"]
               if e["type"] != "similar")

    # A strict threshold above the pair's score removes the edge;
    # a loose one keeps at least as many similar edges.
    strict = client.get("/graph", params={"threshold": 0.99}).json()
    assert _edges(strict, "similar") == []
    loose = client.get("/graph", params={"threshold": 0.0}).json()
    assert len(_edges(loose, "similar")) >= len(similar)
    assert loose["threshold"] == 0.0
    # Out-of-range thresholds are rejected, not clamped silently.
    assert client.get("/graph",
                      params={"threshold": 1.5}).status_code == 422
    assert client.get("/graph",
                      params={"threshold": -0.1}).status_code == 422


def test_graph_mention_links_phrase_and_wikilink(client):
    client.post("/notes", json={
        "title": "Spring Boot interview prep",
        "body": "JWT auth questions"})
    client.post("/tasks", json={
        "title": "Revise security",
        "detail": "Work through Spring Boot interview prep before Friday"})
    client.post("/tasks", json={
        "title": "Apply to backend roles", "detail": "Pune first"})
    client.post("/notes", json={
        "title": "Job hunt plan",
        "body": "Next step: [[Apply to Backend Roles]] this week"})
    client.post("/notes", json={
        "title": "SQL", "body": "joins and group by"})
    client.post("/tasks", json={
        "title": "Practise queries",
        "detail": "SQL drills and mysql indexing"})

    data = client.get("/graph").json()
    mentions = {(e["source"], e["target"])
                for e in _edges(data, "mentions")}
    # Plain-phrase mention, task -> note.
    assert ("task:1", "note:1") in mentions
    # Wikilink mention, case-insensitive, note -> task.
    assert ("note:2", "task:2") in mentions
    # "SQL" is too short to mention-match, and "mysql" must not
    # count as mentioning it anyway.
    assert ("task:3", "note:3") not in mentions
    # No self-mentions, ever.
    assert all(src != dst for src, dst in mentions)
    edge = next(e for e in _edges(data, "mentions")
                if e["source"] == "task:1")
    assert "Spring Boot interview prep" in edge["label"]


def test_graph_empty_store_and_ui(client):
    data = client.get("/graph").json()
    assert data["nodes"] == [] and data["edges"] == []
    assert data["summary"]["nodes"] == 0
    assert data["summary"]["isolated_nodes"] == 0
    assert data["truncated"] is False

    # An untagged, unmentioned item is an isolated node, still shown.
    client.post("/notes", json={"title": "Lonely thought",
                                "body": "nothing links here yet"})
    data = client.get("/graph").json()
    assert len(data["nodes"]) == 1
    assert data["nodes"][0]["degree"] == 0
    assert data["summary"]["isolated_nodes"] == 1

    html = client.get("/").text
    for marker in ("Knowledge graph", "refresh-graph",
                   "graph-threshold", "Similarity threshold",
                   "not transformer embeddings", "[[wikilink]]",
                   "graph-legend", "loadGraph"):
        assert marker in html
    # Zero external assets, as everywhere in the demo UI.
    assert "http://" not in html and "https://" not in html


def test_graph_limit_truncates_to_most_recent(tmp_path):
    store = Store(str(tmp_path / "graph.db"))
    for i in range(3):
        store.add_note(f"Note {i}", "body", ["shared"],
                       created_at=f"2026-12-2{i}T09:00:00+00:00")
    store.add_task("Recent task", "detail", "todo", None, ["shared"],
                   created_at="2026-12-27T09:00:00+00:00")
    with TestClient(create_app(store)) as c:
        data = c.get("/graph", params={"limit": 2}).json()
        assert data["truncated"] is True
        assert data["summary"]["total_items"] == 4
        labels = {n["label"] for n in data["nodes"]
                  if n["kind"] in ("note", "task")}
        # Most recent two items win, regardless of kind.
        assert labels == {"Recent task", "Note 2"}
        # Edges only reference nodes that survived truncation.
        node_ids = {n["id"] for n in data["nodes"]}
        assert all(e["source"] in node_ids and e["target"] in node_ids
                   for e in data["edges"])
        assert c.get("/graph", params={"limit": 0}).status_code == 422
        assert c.get("/graph",
                     params={"limit": 501}).status_code == 422


def test_pairwise_similarity_units():
    from app.search import pairwise_similarities

    docs = [
        {"kind": "note", "id": 1, "title": "Car service",
         "text": "car engine oil change garage"},
        {"kind": "note", "id": 2, "title": "Car service",
         "text": "car engine oil change garage"},
        {"kind": "note", "id": 3, "title": "Cooking",
         "text": "rice dal recipe kitchen"},
    ]
    pairs = pairwise_similarities(docs)
    by_pair = {(p["i"], p["j"]): p for p in pairs}
    # Identical documents score (near) 1 on the lexical recipe;
    # 3 documents is below the LSA minimum, so embedding stays 0.
    assert by_pair[(0, 1)]["score"] > 0.99
    assert by_pair[(0, 1)]["embedding_score"] == 0.0
    # Unrelated pair is absent or far below any sane threshold.
    assert by_pair.get((0, 2), {"score": 0})["score"] < 0.25
    assert pairwise_similarities(docs[:1]) == []
    assert pairwise_similarities([]) == []


def test_graph_ubiquitous_tag_does_not_hairball(client):
    # A tag on almost everything (like the demo seed's "demo")
    # keeps its tag node + tagged edges but creates no shared-tag
    # edges; a meaningful shared tag still links.
    for i in range(5):
        tags = ["demo"] + (["career"] if i < 2 else [])
        client.post("/notes", json={
            "title": f"Seeded note {i}", "body": f"unique topic {i}",
            "tags": tags})
    data = client.get("/graph").json()
    shared = _edges(data, "shared_tag")
    assert len(shared) == 1
    assert shared[0]["label"] == "career"
    tagged_demo = [e for e in _edges(data, "tagged")
                   if e["target"] == "tag:demo"]
    assert len(tagged_demo) == 5


# -- focus sessions -------------------------------------------------------


def test_focus_lifecycle_complete_counts_actual_capped(client):
    task = client.post("/tasks", json={"title": "Revise SQL"}).json()
    r = client.post("/focus/start", json={"task_id": task["id"]})
    assert r.status_code == 201
    session = r.json()
    assert session["status"] == "running"
    assert session["planned_minutes"] == 25  # default
    assert session["label"] == "Revise SQL"  # task title snapshot
    assert session["counted_minutes"] is None  # not final while running
    assert session["remaining_seconds"] <= 25 * 60
    assert session["overdue"] is False
    # Starting a session does not move the task.
    assert client.get("/tasks").json()[0]["status"] == "todo"

    current = client.get("/focus/current").json()
    assert current["id"] == session["id"]

    done = client.post(f"/focus/{session['id']}/complete").json()
    assert done["status"] == "completed"
    assert done["ended_at"] is not None
    # Completed almost immediately: counted minutes are the actual
    # elapsed time (near zero), never the full planned 25.
    assert done["elapsed_seconds"] < 60
    assert done["counted_minutes"] < 1
    assert client.get("/focus/current").json() is None
    # Completing focus does not mark the task done.
    assert client.get("/tasks").json()[0]["status"] == "todo"


def test_focus_abandon_partial_and_double_end_conflicts(client):
    session = client.post(
        "/focus/start",
        json={"label": "Reading", "minutes": 50}).json()
    assert session["task_id"] is None
    abandoned = client.post(f"/focus/{session['id']}/abandon").json()
    assert abandoned["status"] == "abandoned"
    assert abandoned["counted_minutes"] < 1  # partial, honestly small
    # History cannot be rewritten by ending again either way.
    assert client.post(
        f"/focus/{session['id']}/abandon").status_code == 409
    assert client.post(
        f"/focus/{session['id']}/complete").status_code == 409
    assert client.post("/focus/9999/complete").status_code == 404
    assert client.post("/focus/9999/abandon").status_code == 404


def test_focus_one_running_and_validation(client):
    first = client.post("/focus/start", json={"minutes": 10}).json()
    assert first["label"] == "Focus session"
    # One focus at a time: no silent overlap or auto-abandon.
    assert client.post(
        "/focus/start", json={"minutes": 10}).status_code == 409
    client.post(f"/focus/{first['id']}/abandon")

    assert client.post(
        "/focus/start", json={"minutes": 0}).status_code == 422
    assert client.post(
        "/focus/start", json={"minutes": 181}).status_code == 422
    assert client.post(
        "/focus/start", json={"minutes": "abc"}).status_code == 422
    assert client.post(
        "/focus/start", json={"task_id": 9999}).status_code == 404
    task = client.post("/tasks", json={"title": "Done thing"}).json()
    client.patch(f"/tasks/{task['id']}", json={"status": "done"})
    assert client.post(
        "/focus/start",
        json={"task_id": task["id"]}).status_code == 422
    # Blank label falls back instead of storing an empty string.
    s = client.post("/focus/start",
                    json={"label": "   ", "minutes": 5}).json()
    assert s["label"] == "Focus session"
    client.post(f"/focus/{s['id']}/complete")


def test_focus_stats_today_week_and_completion_rate(tmp_path):
    store = Store(str(tmp_path / "focus.db"))
    app = create_app(store)
    with TestClient(app) as client:
        def seed(started, ended, outcome, minutes=25):
            s = store.start_focus(None, "seed", minutes,
                                  started_at=started)
            assert s is not None
            if outcome:
                store.end_focus(s["id"], outcome, ended_at=ended)
            return s

        # Reference: Sunday 2026-12-27; week Mon 21 - Sun 27.
        # Today: completed 30 elapsed on 25 planned -> capped at 25.
        seed("2026-12-27T09:00:00+00:00", "2026-12-27T09:30:00+00:00",
             "completed", 25)
        # Today: abandoned after 10 of 25 -> 10 partial minutes.
        seed("2026-12-27T10:00:00+00:00", "2026-12-27T10:10:00+00:00",
             "abandoned", 25)
        # Monday: completed early, 40 of 50 planned -> counts 40.
        seed("2026-12-21T09:00:00+00:00", "2026-12-21T09:40:00+00:00",
             "completed", 50)
        # Previous Sunday: outside this week entirely.
        seed("2026-12-20T09:00:00+00:00", "2026-12-20T09:25:00+00:00",
             "completed", 25)
        # Still running today: started counts, rate denominator does not.
        seed("2026-12-27T11:00:00+00:00", None, None, 25)

        stats = client.get(
            "/focus/stats", params={"date": "2026-12-27"}).json()
        assert stats["week_start"] == "2026-12-21"
        assert stats["week_end"] == "2026-12-27"
        today, week = stats["today"], stats["week"]
        assert today["sessions_started"] == 3
        assert (today["completed"], today["abandoned"],
                today["running"]) == (1, 1, 1)
        assert today["focus_minutes"] == 25  # capped, not 30
        assert today["partial_minutes"] == 10
        assert today["total_recorded_minutes"] == 35
        assert today["completion_rate"] == 0.5
        assert week["sessions_started"] == 4
        assert week["focus_minutes"] == 65  # 25 + 40, prev week excluded
        assert week["partial_minutes"] == 10
        assert week["completion_rate"] == round(2 / 3, 3)
        assert stats["running"]["label"] == "seed"
        assert "no background timer" in stats["note"]


def test_focus_stats_empty_current_null_and_ui(client):
    assert client.get("/focus/current").json() is None
    stats = client.get("/focus/stats").json()
    assert stats["today"]["sessions_started"] == 0
    assert stats["today"]["completion_rate"] is None  # not fabricated
    assert stats["today"]["focus_minutes"] == 0
    assert stats["week"]["completion_rate"] is None
    assert stats["running"] is None

    html = client.get("/").text
    for marker in ("Focus session", 'id="focus-start"',
                   'id="focus-complete"', 'id="focus-abandon"',
                   'id="focus-clock"', 'id="focus-task"',
                   'id="focus-minutes"', 'id="focus-stats"',
                   "never auto-completed"):
        assert marker in html


def test_focus_table_created_on_pre_focus_database(tmp_path):
    # A database from before focus sessions existed gains the table
    # in place (CREATE TABLE IF NOT EXISTS); existing rows survive.
    import sqlite3
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', "
        "tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO notes(title, body, tags, created_at) "
        "VALUES ('old note', '', '[]', '2026-12-20T09:00:00+00:00')")
    conn.commit()
    conn.close()

    store = Store(path)
    assert [n["title"] for n in store.list_notes()] == ["old note"]
    session = store.start_focus(None, "after upgrade", 25)
    assert session["status"] == "running"
    ended = store.end_focus(session["id"], "completed")
    assert ended["status"] == "completed"


# -- habits ---------------------------------------------------------------
# Reference week for seeded habit tests: Mon 2026-12-21 .. Sun 27,
# "today" = Sunday 2026-12-27 unless stated. Check-ins are seeded
# through the store so past dates are exact; the API is exercised
# for CRUD/check-in/undo and the ?date= as-of stats.

def _seed_habit(tmp_path, name="DSA practice", target=7, offsets=(),
                reference=None):
    from datetime import date, timedelta
    store = Store(str(tmp_path / "habits.db"))
    habit = store.add_habit(name, "", target)
    ref = reference or date(2026, 12, 27)  # a Sunday
    for offset in offsets:
        store.add_checkin(habit["id"],
                          (ref - timedelta(days=offset)).isoformat())
    return store, habit, ref


def test_habit_crud_checkin_undo_and_validation(client):
    r = client.post("/habits", json={"name": "  DSA practice ",
                                     "target_per_week": 5})
    assert r.status_code == 201
    habit = r.json()
    assert habit["name"] == "DSA practice"  # trimmed
    assert habit["checked_today"] is False
    assert habit["current_streak_days"] == 0
    assert habit["this_week"]["completion_rate"] == 0

    assert client.post("/habits", json={"name": "  "}).status_code == 422
    assert client.post("/habits", json={"name": "x",
                                        "target_per_week": 8}).status_code == 422
    assert client.post("/habits", json={"name": "x",
                                        "target_per_week": 0}).status_code == 422

    # Check in (explicit past date = backfill, allowed), duplicate
    # is a 409 and never double-counts.
    r = client.post(f"/habits/{habit['id']}/checkins",
                    json={"checkin_date": "2026-12-20", "note": "2 problems"})
    assert r.status_code == 201
    assert r.json()["note"] == "2 problems"
    assert client.post(f"/habits/{habit['id']}/checkins",
                       json={"checkin_date": "2026-12-20"}).status_code == 409
    checkins = client.get(f"/habits/{habit['id']}/checkins").json()
    assert len(checkins) == 1

    # Far-future check-ins are refused; unknown habit 404s.
    assert client.post(f"/habits/{habit['id']}/checkins",
                       json={"checkin_date": "2999-01-01"}).status_code == 422
    assert client.post("/habits/9999/checkins", json={}).status_code == 404
    assert client.get("/habits/9999").status_code == 404

    # Rename/retarget, then undo the check-in, then delete.
    r = client.patch(f"/habits/{habit['id']}",
                     json={"name": "DSA daily", "target_per_week": 7})
    assert r.json()["name"] == "DSA daily"
    assert r.json()["target_per_week"] == 7
    assert client.delete(
        f"/habits/{habit['id']}/checkins/2026-12-20").status_code == 204
    assert client.delete(
        f"/habits/{habit['id']}/checkins/2026-12-20").status_code == 404
    assert client.get(f"/habits/{habit['id']}/checkins").json() == []
    assert client.delete(f"/habits/{habit['id']}").status_code == 204
    assert client.get(f"/habits/{habit['id']}").status_code == 404
    assert client.get("/habits").json()["habits"] == []


def test_habit_streak_grace_at_risk_and_broken(tmp_path):
    # Checked Thu/Fri/Sat, today (Sun 27th) pending: streak 3 via
    # the today-grace, flagged at risk. Checking today extends it.
    store, habit, ref = _seed_habit(tmp_path, offsets=[1, 2, 3])
    with TestClient(create_app(store)) as c:
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-27"}).json()
        assert view["checked_today"] is False
        assert view["current_streak_days"] == 3
        assert view["streak_at_risk"] is True
        assert view["longest_streak_days"] == 3
        assert view["last_checkin_date"] == "2026-12-26"
        assert [d["checked"] for d in view["last_7_days"]] == \
            [False, False, False, True, True, True, False]

        # As of Monday 28th with Sunday missed: streak broken (no
        # skip-day grace), longest preserved.
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-28"}).json()
        assert view["current_streak_days"] == 0
        assert view["streak_at_risk"] is False
        assert view["longest_streak_days"] == 3

    # Checked today: streak includes today, not at risk. A gap
    # earlier caps the current streak but not the longest.
    store, habit, ref = _seed_habit(
        tmp_path, offsets=[0, 1, 3, 4, 5, 6, 7])
    with TestClient(create_app(store)) as c:
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-27"}).json()
        assert view["checked_today"] is True
        assert view["current_streak_days"] == 2
        assert view["streak_at_risk"] is False
        assert view["longest_streak_days"] == 5
        assert view["total_checkins"] == 7


def test_habit_weekly_completion_and_week_streaks(tmp_path):
    # Target 3/week. Weeks (Mon starts): Dec 7: 3 check-ins (met),
    # Dec 14: 3 (met), Dec 21 (current, ref Sun 27): 2 so far.
    # Offsets from Sun 27: current week 1,3; last week 8,10,12;
    # week before 15,17,19; plus an extra current-week check-in
    # would meet it — first assert the in-progress grace.
    store, habit, ref = _seed_habit(
        tmp_path, name="Morning walk", target=3,
        offsets=[1, 3, 8, 10, 12, 15, 17, 19])
    with TestClient(create_app(store)) as c:
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-27"}).json()
        assert view["this_week"] == {
            "week_start": "2026-12-21", "week_end": "2026-12-27",
            "checkins": 2, "target": 3,
            "completion_rate": round(2 / 3, 3), "target_met": False}
        assert view["last_week"]["checkins"] == 3
        assert view["last_week"]["completion_rate"] == 1.0
        assert view["last_week"]["target_met"] is True
        # Current week unmet but in progress: week streak stands
        # at 2 through last week; longest also 2.
        assert view["current_streak_weeks"] == 2
        assert view["longest_streak_weeks"] == 2
        # Last 28 days: 8 check-ins vs expected 12.
        assert view["last_28_days"] == {
            "checkins": 8, "expected": 12,
            "completion_rate": round(8 / 12, 3)}

        # One more current-week check-in (backfilled) meets the
        # target and extends the week streak to 3; rate caps at 1.
        store.add_checkin(habit["id"], "2026-12-27")
        store.add_checkin(habit["id"], "2026-12-22")
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-27"}).json()
        assert view["this_week"]["checkins"] == 4
        assert view["this_week"]["completion_rate"] == 1.0  # capped
        assert view["current_streak_weeks"] == 3
        assert view["longest_streak_weeks"] == 3

        # As of an earlier date, later check-ins never count.
        view = c.get(f"/habits/{habit['id']}",
                     params={"date": "2026-12-20"}).json()
        assert view["total_checkins"] == 6
        assert view["this_week"]["week_start"] == "2026-12-14"
        assert view["this_week"]["checkins"] == 3


def test_habit_archive_refuses_checkins_and_summary(tmp_path):
    store, habit, ref = _seed_habit(tmp_path, offsets=[0, 1])
    other = store.add_habit("Reading", "", 7)
    with TestClient(create_app(store)) as c:
        data = c.get("/habits", params={"date": "2026-12-27"}).json()
        assert data["date"] == "2026-12-27"
        assert data["summary"]["active_habits"] == 2
        assert data["summary"]["checked_today"] == 1
        assert data["summary"]["streaks_at_risk"] == 0
        assert data["summary"]["longest_current_streak_days"] == 2
        assert "missed day breaks" in data["note"]

        # Archive: hidden by default, check-ins refused (409),
        # history kept; unarchive restores check-ins.
        r = c.patch(f"/habits/{habit['id']}", json={"archived": True})
        assert r.json()["archived"] is True
        assert r.json()["archived_at"] is not None
        assert [h["id"] for h in
                c.get("/habits").json()["habits"]] == [other["id"]]
        included = c.get("/habits",
                         params={"include_archived": "true"}).json()
        assert len(included["habits"]) == 2
        assert included["summary"]["active_habits"] == 1
        assert c.post(f"/habits/{habit['id']}/checkins",
                      json={"checkin_date": "2026-12-25"}).status_code == 409
        assert len(c.get(f"/habits/{habit['id']}/checkins").json()) == 2
        r = c.patch(f"/habits/{habit['id']}", json={"archived": False})
        assert r.json()["archived"] is False
        assert r.json()["archived_at"] is None
        assert c.post(f"/habits/{habit['id']}/checkins",
                      json={"checkin_date": "2026-12-25"}).status_code == 201


def test_habits_empty_summary_and_ui(client):
    data = client.get("/habits").json()
    assert data["habits"] == []
    assert data["summary"]["active_habits"] == 0
    # Null, not a fabricated 0%, when nothing to average.
    assert data["summary"]["average_weekly_completion_rate"] is None
    assert data["summary"]["longest_current_streak_days"] == 0

    html = client.get("/").text
    for marker in ("Habits", 'id="habit-form"', 'id="habit-name"',
                   'id="habit-target"', 'id="habits-list"',
                   'id="habits-summary"', 'id="refresh-habits"',
                   "Check in today", "at risk"):
        assert marker in html


def test_habit_tables_created_on_pre_habit_database(tmp_path):
    # A database from before habits existed gains both tables in
    # place; existing rows survive and check-ins work.
    import sqlite3
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', "
        "tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO notes(title, body, tags, created_at) "
        "VALUES ('old note', '', '[]', '2026-12-20T09:00:00+00:00')")
    conn.commit()
    conn.close()

    store = Store(path)
    assert [n["title"] for n in store.list_notes()] == ["old note"]
    habit = store.add_habit("After upgrade", "", 7)
    assert store.add_checkin(habit["id"], "2026-12-27") is not None
    assert store.add_checkin(habit["id"], "2026-12-27") is None
    assert store.delete_habit(habit["id"]) is True
    assert store.list_checkins(habit["id"]) == []


def test_journal_crud_upsert_and_validation(client):
    r = client.post("/journal", json={
        "entry_date": "2026-12-26", "mood": 4, "energy": 3,
        "gratitude": [" family call ", "", "family call"],
        "wins": ["finished SQL revision"],
        "tomorrow_focus": " apply to two roles "})
    assert r.status_code == 201
    entry = r.json()
    assert entry["gratitude"] == ["family call"]  # trimmed/deduped
    assert entry["tomorrow_focus"] == "apply to two roles"

    # Saving the same date updates in place: same id, no duplicate.
    r = client.post("/journal", json={
        "entry_date": "2026-12-26", "mood": 5, "energy": 4,
        "wins": ["finished SQL revision", "mock interview"]})
    assert r.json()["id"] == entry["id"]
    assert r.json()["mood"] == 5
    assert r.json()["created_at"] == entry["created_at"]
    assert len(client.get("/journal").json()) == 1
    assert client.get("/journal/2026-12-26").json()["energy"] == 4

    # Blank mood/energy is allowed (never forced/fabricated);
    # out-of-scale and far-future dates are 422.
    r = client.post("/journal", json={"entry_date": "2026-12-25",
                                      "wins": ["rested"]})
    assert r.status_code == 201
    assert r.json()["mood"] is None
    assert client.post("/journal", json={"mood": 6}).status_code == 422
    assert client.post("/journal", json={"energy": 0}).status_code == 422
    assert client.post("/journal", json={
        "entry_date": "2999-01-01"}).status_code == 422

    # List is newest first; delete is a real delete.
    assert [e["entry_date"] for e in client.get("/journal").json()] == \
        ["2026-12-26", "2026-12-25"]
    assert client.delete("/journal/2026-12-26").status_code == 204
    assert client.get("/journal/2026-12-26").status_code == 404
    assert client.delete("/journal/2026-12-26").status_code == 404


def _seed_journal_week(store):
    """Journal Mon 21 - Sun 27 Dec 2026 with rising mood, completed
    focus minutes and habit check-ins on the same days."""
    moods = [2, 3, 4, 5, 4, 3, 5]
    energies = [2, 3, 3, 4, 5, 4, 5]
    focus_minutes = [0, 20, 30, 40, 30, 20, 50]
    for offset in range(7):
        day = f"2026-12-{21 + offset}"
        store.upsert_journal_entry(day, mood=moods[offset],
                                   energy=energies[offset],
                                   wins=[f"win {offset}"])
        if focus_minutes[offset]:
            session = store.start_focus(
                None, "demo focus", 60,
                started_at=f"{day}T09:00:00+00:00")
            end_minute = focus_minutes[offset]
            store.end_focus(
                session["id"], "completed",
                ended_at=f"{day}T09:{end_minute:02d}:00+00:00"
                if end_minute < 60 else f"{day}T10:00:00+00:00")
    habit = store.add_habit("DSA practice", "", 5)
    walk = store.add_habit("Morning walk", "", 3)
    for day in ("2026-12-23", "2026-12-24", "2026-12-25",
                "2026-12-27"):
        store.add_checkin(habit["id"], day)
    for day in ("2026-12-24", "2026-12-27"):
        store.add_checkin(walk["id"], day)


def test_journal_trend_weekly_and_correlations(tmp_path):
    store = Store(str(tmp_path / "journal.db"))
    _seed_journal_week(store)
    with TestClient(create_app(store)) as c:
        trend = c.get("/journal/trend",
                      params={"date": "2026-12-27", "weeks": 2}).json()
    assert trend["window_start"] == "2026-12-14"
    assert trend["entries_in_window"] == 7
    assert trend["average_mood"] == round(26 / 7, 2)
    assert trend["average_energy"] == round(26 / 7, 2)
    previous, current = trend["weekly"]
    # Empty week: null averages, never mood 0 for missing days.
    assert previous == {"week_start": "2026-12-14",
                        "week_end": "2026-12-20", "entries": 0,
                        "average_mood": None, "average_energy": None,
                        "focus_minutes": 0, "habit_checkins": 0}
    assert current["entries"] == 7
    assert current["average_mood"] == round(26 / 7, 2)
    assert current["focus_minutes"] == 190
    assert current["habit_checkins"] == 6

    corr = trend["correlations"]
    assert corr["mood_vs_focus_minutes"]["paired_days"] == 7
    assert corr["mood_vs_focus_minutes"]["r"] > 0.8
    assert corr["mood_vs_habit_checkins"]["r"] > 0.5
    assert corr["energy_vs_focus_minutes"]["r"] is not None
    grouped = trend["grouped_averages"]["mood_on_focus_days"]
    assert grouped == {"days_with": 6, "average_with": 4.0,
                       "days_without": 1, "average_without": 2.0}
    assert "not causation" in trend["note"]
    assert "descriptive" in trend["note"]


def test_journal_trend_insufficient_and_no_variation(tmp_path):
    store = Store(str(tmp_path / "journal2.db"))
    # Three journalled days: averages report, correlation withheld.
    for offset, mood in enumerate((2, 4, 5)):
        store.upsert_journal_entry(f"2026-12-{25 + offset}", mood=mood)
    with TestClient(create_app(store)) as c:
        trend = c.get("/journal/trend",
                      params={"date": "2026-12-27"}).json()
    corr = trend["correlations"]["mood_vs_focus_minutes"]
    assert corr["r"] is None
    assert corr["paired_days"] == 3
    assert "at least 5" in corr["reason"]
    assert trend["average_mood"] == round(11 / 3, 2)

    # Five days but mood never varies: r is undefined, not 0 or 1.
    store = Store(str(tmp_path / "journal3.db"))
    for offset in range(5):
        day = f"2026-12-{23 + offset}"
        store.upsert_journal_entry(day, mood=3, energy=offset + 1)
        session = store.start_focus(
            None, "focus", 60, started_at=f"{day}T09:00:00+00:00")
        store.end_focus(session["id"], "completed",
                        ended_at=f"{day}T09:{10 + offset * 10:02d}:00+00:00")
    with TestClient(create_app(store)) as c:
        trend = c.get("/journal/trend",
                      params={"date": "2026-12-27"}).json()
    corr = trend["correlations"]["mood_vs_focus_minutes"]
    assert corr["r"] is None
    assert "no variation" in corr["reason"]
    # Energy varies and rises with focus minutes: r is reported.
    assert trend["correlations"]["energy_vs_focus_minutes"]["r"] > 0.9


def test_journal_trend_empty_and_ui(client):
    trend = client.get("/journal/trend").json()
    assert trend["entries_in_window"] == 0
    assert trend["average_mood"] is None
    assert trend["average_energy"] is None
    assert len(trend["weekly"]) == 4
    assert all(w["entries"] == 0 for w in trend["weekly"])
    assert trend["correlations"]["mood_vs_focus_minutes"]["r"] is None
    assert client.get("/journal/trend",
                      params={"weeks": 13}).status_code == 422
    assert client.get("/journal").json() == []

    html = client.get("/").text
    for marker in ("Daily journal", 'id="journal-form"',
                   'id="journal-date"', 'id="journal-mood"',
                   'id="journal-energy"', 'id="journal-gratitude"',
                   'id="journal-wins"', 'id="journal-tomorrow"',
                   'id="journal-list"', 'id="journal-trend"',
                   'id="refresh-journal"', "not causation"):
        assert marker in html


def test_journal_table_created_on_pre_journal_database(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', "
        "tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO notes(title, body, tags, created_at) "
        "VALUES ('old note', '', '[]', '2026-12-20T09:00:00+00:00')")
    conn.commit()
    conn.close()

    store = Store(path)
    assert [n["title"] for n in store.list_notes()] == ["old note"]
    entry = store.upsert_journal_entry("2026-12-27", mood=4,
                                       wins=["upgraded"])
    assert entry["mood"] == 4
    assert store.get_journal_entry("2026-12-27")["wins"] == ["upgraded"]
    assert store.delete_journal_entry("2026-12-27") is True
    assert store.list_journal_entries() == []


def test_goal_crud_progress_null_without_key_results(client):
    r = client.post("/goals", json={"title": "Land a backend role",
                                    "quarter": "2027-Q1"})
    assert r.status_code == 201
    goal = r.json()
    # No KRs: progress is null, never a fabricated 0%.
    assert goal["progress_percent"] is None
    assert goal["status"] == "active"
    assert client.post("/goals", json={
        "title": "x", "quarter": "2027-Q5"}).status_code == 422
    assert client.post("/goals", json={"title": "  "}).status_code == 422
    assert len(client.get("/goals",
                          params={"quarter": "2027-Q1"}).json()) == 1
    assert client.get("/goals",
                      params={"quarter": "2027-Q2"}).json() == []
    # Completing records a timestamp; reopening clears it.
    done = client.patch(f"/goals/{goal['id']}",
                        json={"status": "completed"}).json()
    assert done["completed_at"]
    reopened = client.patch(f"/goals/{goal['id']}",
                            json={"status": "active"}).json()
    assert reopened["completed_at"] is None
    assert client.get("/goals/9999").status_code == 404
    assert client.delete(f"/goals/{goal['id']}").status_code == 204
    assert client.get("/goals").json() == []


def test_key_result_progress_weighted_and_capped(client):
    goal = client.post("/goals", json={
        "title": "Get hired", "quarter": "2027-Q1"}).json()
    kr1 = client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "Applications", "unit": "applications",
        "current_value": 18, "target_value": 40, "weight": 2})
    assert kr1.status_code == 201
    assert kr1.json()["progress_percent"] == 45.0
    kr2 = client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "Mocks", "current_value": 3, "target_value": 10})
    assert kr2.json()["progress_percent"] == 30.0
    view = client.get(f"/goals/{goal['id']}").json()
    # Weighted: (45*2 + 30*1) / 3 = 40.
    assert view["progress_percent"] == 40.0
    # Overshoot caps at 100 and does not auto-complete the goal.
    updated = client.patch(
        f"/goals/{goal['id']}/key-results/{kr1.json()['id']}",
        json={"current_value": 55}).json()
    assert updated["progress_percent"] == 100.0
    assert updated["target_reached"] is True
    view = client.get(f"/goals/{goal['id']}").json()
    assert view["status"] == "active"
    assert view["key_results_reached"] == 1
    # target == start is undefined progress: 422 on create and patch.
    assert client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "bad", "start_value": 5,
        "target_value": 5}).status_code == 422
    assert client.patch(
        f"/goals/{goal['id']}/key-results/{kr2.json()['id']}",
        json={"target_value": 0}).status_code == 422
    assert client.patch(
        f"/goals/{goal['id']}/key-results/9999",
        json={"current_value": 1}).status_code == 404
    assert client.delete(
        f"/goals/{goal['id']}/key-results/{kr2.json()['id']}"
    ).status_code == 204


def test_key_result_decreasing_metric(client):
    goal = client.post("/goals", json={
        "title": "Health", "quarter": "2027-Q1"}).json()
    kr = client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "Weight", "unit": "kg", "start_value": 80,
        "current_value": 75, "target_value": 70}).json()
    assert kr["progress_percent"] == 50.0
    # Backsliding past the start caps at 0, not negative.
    kr = client.patch(f"/goals/{goal['id']}/key-results/{kr['id']}",
                      json={"current_value": 84}).json()
    assert kr["progress_percent"] == 0.0


def test_goal_links_tasks_habits_evidence_not_progress(client):
    goal = client.post("/goals", json={
        "title": "Get hired", "quarter": "2027-Q1"}).json()
    client.post(f"/goals/{goal['id']}/key-results", json={
        "title": "Applications", "current_value": 10,
        "target_value": 20})
    task = client.post("/tasks", json={"title": "Apply"}).json()
    habit = client.post("/habits", json={
        "name": "DSA", "target_per_week": 5}).json()
    link = client.post(f"/goals/{goal['id']}/links",
                       json={"kind": "task", "ref_id": task["id"]})
    assert link.status_code == 201
    assert client.post(f"/goals/{goal['id']}/links", json={
        "kind": "task", "ref_id": task["id"]}).status_code == 409
    assert client.post(f"/goals/{goal['id']}/links", json={
        "kind": "habit", "ref_id": 9999}).status_code == 404
    assert client.post(f"/goals/{goal['id']}/links", json={
        "kind": "habit", "ref_id": habit["id"]}).status_code == 201
    view = client.get(f"/goals/{goal['id']}").json()
    assert view["linked_tasks_total"] == 1
    assert view["linked_tasks_done"] == 0
    assert view["linked_habits"][0]["name"] == "DSA"
    assert view["progress_percent"] == 50.0
    # Completing the linked task updates evidence, not progress.
    client.patch(f"/tasks/{task['id']}", json={"status": "done"})
    view = client.get(f"/goals/{goal['id']}").json()
    assert view["linked_tasks_done"] == 1
    assert view["progress_percent"] == 50.0
    assert client.delete(
        f"/goals/{goal['id']}/links/task/{task['id']}"
    ).status_code == 204
    assert client.delete(
        f"/goals/{goal['id']}/links/task/{task['id']}"
    ).status_code == 404


def test_goals_quarterly_view(client):
    g1 = client.post("/goals", json={
        "title": "Hired", "quarter": "2027-Q1"}).json()
    client.post(f"/goals/{g1['id']}/key-results", json={
        "title": "Apps", "current_value": 20, "target_value": 40})
    client.post("/goals", json={"title": "No KRs yet",
                                "quarter": "2027-Q1"})
    g3 = client.post("/goals", json={
        "title": "Done thing", "quarter": "2027-Q1"}).json()
    client.patch(f"/goals/{g3['id']}", json={"status": "completed"})
    client.post("/goals", json={"title": "Later",
                                "quarter": "2027-Q2"})
    data = client.get("/goals/quarter", params={
        "quarter": "2027-Q1", "date": "2027-02-15"}).json()
    assert data["quarter_start"] == "2027-01-01"
    assert data["quarter_end"] == "2027-03-31"
    assert data["state"] == "current"
    assert data["days_total"] == 90
    assert data["days_elapsed"] == 46
    sm = data["summary"]
    assert sm["total_goals"] == 3
    assert sm["active"] == 2
    assert sm["completed"] == 1
    assert sm["active_without_key_results"] == 1
    # Average over active goals WITH KRs only (50), not diluted by
    # the KR-less goal or the completed one.
    assert sm["average_active_progress_percent"] == 50.0
    assert "do not change the percentage" in data["note"]
    # Date resolution + validation + empty quarter null average.
    by_date = client.get("/goals/quarter",
                         params={"date": "2027-05-01"}).json()
    assert by_date["quarter"] == "2027-Q2"
    empty = client.get("/goals/quarter",
                       params={"quarter": "2028-Q3"}).json()
    assert empty["summary"]["average_active_progress_percent"] is None
    assert client.get("/goals/quarter",
                      params={"quarter": "Q1-2027"}).status_code == 422
    html = client.get("/").text
    for marker in ('id="goal-form"', 'id="kr-form"', 'id="goals-list"',
                   'id="goals-quarter"', 'id="refresh-goals"',
                   "Goals this quarter"):
        assert marker in html


def test_goals_tables_created_on_pre_goals_database(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', "
        "tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO notes(title, body, tags, created_at) "
        "VALUES ('old note', '', '[]', '2026-12-20T09:00:00+00:00')")
    conn.commit()
    conn.close()

    store = Store(path)
    assert [n["title"] for n in store.list_notes()] == ["old note"]
    goal = store.add_goal("Upgraded", "", "2027-Q1")
    kr = store.add_key_result(goal["id"], "Apps", "", 0, 5, 10)
    assert store.list_key_results(goal["id"])[0]["id"] == kr["id"]
    assert store.delete_goal(goal["id"]) is True
    assert store.list_key_results(goal["id"]) == []
