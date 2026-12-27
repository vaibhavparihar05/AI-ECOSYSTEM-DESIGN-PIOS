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
    assert data["schema_version"] == 1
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
                                    "skipped_non_pending": 0}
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
