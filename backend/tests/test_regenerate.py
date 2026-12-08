"""AI regeneration goes to a draft: with a key configured the LLM is used; if it fails, the draft is
made by the rule-based generator and the note says so. The live question never changes by itself."""
import time

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import editor as editor_service
from app.services.snapshot import load_snapshot
from app.sources.http import SourceError


def _quiz_with_questions(c: TestClient) -> dict:
    topics = c.get("/api/topics").json()["topics"]
    titles = list(load_snapshot()["materials"])
    topic = next(t for t in topics if t["title"] == titles[-1])
    assert c.post(f"/api/topics/{topic['id']}/materials").status_code == 200
    job = c.post(f"/api/topics/{topic['id']}/generate", json={"generator": "rule"}).json()["job"]
    t0 = time.time()
    while time.time() - t0 < 60:
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job["error"]
    quiz_id = next(q["id"] for q in job["quizzes"] if q["status"] == "draft" and q["mechanic"] == "mcq")
    return c.get(f"/api/quizzes/{quiz_id}").json()


def test_auto_regeneration_falls_back_to_rules_when_ai_fails(monkeypatch):
    calls = {"llm": 0}

    async def broken_llm(*_a, **_k):
        calls["llm"] += 1
        raise SourceError("Gemini", "HTTP 503")

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key-not-real")
    monkeypatch.setattr(editor_service, "generate_llm_candidates", broken_llm)
    with TestClient(app) as c:
        quiz = _quiz_with_questions(c)
        q = quiz["questions"][0]
        r = c.post(f"/api/questions/{q['id']}/regenerate", json={"generator": "auto"})
        assert r.status_code == 200, r.text
        rev = r.json()["revision"]
        assert calls["llm"] == 1, "auto must try the AI first when a key is configured"
        assert rev["status"] == "pending" and rev["author"] == "generator:rule"
        assert "ИИ недоступен" in rev["note"]
        live = next(x for x in r.json()["quiz"]["questions"] if x["id"] == q["id"])
        assert live["prompt"] == q["prompt"], "the draft does not replace the question until approved"

        # explicit 'llm' reports the failure with the stage instead of silently falling back
        c.post(f"/api/revisions/{rev['id']}/reject")
        r = c.post(f"/api/questions/{q['id']}/regenerate", json={"generator": "llm"})
        assert r.status_code == 502 and r.json()["detail"]["stage"] == "questions"
