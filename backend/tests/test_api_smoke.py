"""End-to-end smoke test of the check scenario through the HTTP API (offline snapshot data):
topic -> materials -> 5 quizzes -> edit -> saved -> ready -> play (edited text shown) -> feedback -> adaptation -> reset."""
import time

from fastapi.testclient import TestClient

from app.main import app


def wait_job(c, job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.2)
    raise AssertionError("job timeout")


def answer_for(q_public, editor_q):
    m = editor_q["mechanic"]
    return editor_q["answer"] if m != "ordering" else list(editor_q["answer"])


def test_check_scenario():
    with TestClient(app) as c:
        # 1. topics with source + popularity explanation
        r = c.get("/api/topics")
        assert r.status_code == 200
        data = r.json()
        assert data["topics"] and data["meta"]["source"] == "cache"
        t = data["topics"][0]
        assert t["score"] > 0 and t["reasons"] and t["links"]["wikipedia"].startswith("https://")
        snap_titles = {x["title"] for x in data["topics"]}

        # 2. materials of a topic that is in the snapshot
        from app.services.snapshot import load_snapshot
        title = next(x for x in load_snapshot()["materials"] if x in snap_titles)
        topic = next(x for x in data["topics"] if x["title"] == title)
        m = c.post(f"/api/topics/{topic['id']}/materials").json()
        kinds = {s["kind"] for s in m["sources"]}
        assert {"summary", "section", "image"} <= kinds
        img = next(s for s in m["sources"] if s["kind"] == "image")
        assert img["image"]["license"] and img["image"]["file_page"].startswith("https://")

        # 3. generate five quizzes
        w_before = c.get("/api/adaptation").json()["params"]
        g = c.post(f"/api/topics/{topic['id']}/generate", json={"generator": "rule"})
        assert g.status_code == 200, g.text
        job = wait_job(c, g.json()["job"]["id"])
        assert job["status"] == "done", job["error"]
        assert len(job["quizzes"]) == 5
        drafts = [q for q in job["quizzes"] if q["status"] == "draft"]
        assert len(drafts) >= 4
        mechanics = {mm for q in drafts for mm in q["mechanics"]}
        assert {"mcq", "image"} <= mechanics

        # 4. edit a question -> saved with a new revision
        quiz = c.get(f"/api/quizzes/{drafts[0]['id']}").json()
        q0 = quiz["questions"][0]
        new_prompt = q0["prompt"] + " (уточнено редактором)"
        e = c.put(f"/api/questions/{q0['id']}", json={"prompt": new_prompt})
        assert e.status_code == 200, e.text
        saved = c.get(f"/api/quizzes/{drafts[0]['id']}").json()
        q0s = next(x for x in saved["questions"] if x["id"] == q0["id"])
        assert q0s["prompt"] == new_prompt and q0s["version"] == 2 and q0s["status"] == "approved"
        revs = c.get(f"/api/questions/{q0['id']}/revisions").json()["revisions"]
        assert revs[0]["author"] == "editor" and revs[1]["status"] == "superseded"
        # invalid edit is rejected with stage info
        bad = c.put(f"/api/questions/{q0['id']}", json={"options": []})
        assert bad.status_code == 422 and bad.json()["detail"]["stage"] == "editing"

        # 5. regeneration goes to a pending draft, the live question does not change
        regen = c.post(f"/api/questions/{q0['id']}/regenerate", json={"generator": "rule"})
        if regen.status_code == 200:
            rev = regen.json()["revision"]
            assert rev["status"] == "pending"
            # the response already shows the draft (the UI renders it without reloading)
            in_resp = next(x for x in regen.json()["quiz"]["questions"] if x["id"] == q0["id"])
            assert in_resp["pending"] and in_resp["pending"]["id"] == rev["id"]
            live = next(x for x in c.get(f"/api/quizzes/{drafts[0]['id']}").json()["questions"] if x["id"] == q0["id"])
            assert live["prompt"] == new_prompt and live["pending"]["id"] == rev["id"]
            # cannot be marked ready with a pending draft
            assert c.post(f"/api/quizzes/{drafts[0]['id']}/status", json={"status": "ready"}).status_code == 422
            c.post(f"/api/revisions/{rev['id']}/reject")

        # 6. ready status
        rd = c.post(f"/api/quizzes/{drafts[0]['id']}/status", json={"status": "ready"})
        assert rd.status_code == 200 and rd.json()["quiz"]["status"] == "ready"

        # 7. play: the edited question is shown in its edited form; answers are scored
        player = c.post("/api/players", json={"name": "Тестер"}).json()
        editor_qs = {x["id"]: x for x in c.get(f"/api/quizzes/{drafts[0]['id']}").json()["questions"]}
        st = c.post("/api/play/start", json={"quiz_id": drafts[0]["id"], "player_id": player["id"]}).json()
        assert "answer" not in st["question"]
        seen_prompts = []
        cur = st
        while True:
            qp = cur["question"]
            seen_prompts.append(qp["prompt"])
            eq = editor_qs[qp["id"]]
            res = c.post(f"/api/play/{st['play']['id']}/answer",
                         json={"question_id": qp["id"], "response": answer_for(qp, eq), "time_ms": 3000}).json()
            assert res["feedback"]["is_correct"] and res["feedback"]["points"]["points"] > 0
            assert res["feedback"]["sources"]
            if res["finished"]:
                break
            cur = res["next"]
        summary = c.get(f"/api/play/{st['play']['id']}").json()
        assert summary["accuracy"] == 1.0 and summary["play"]["max_streak"] == len(seen_prompts)
        assert summary["player"]["rating"] > 1000  # adaptation: player level went up
        # the edited question goes first in the next playthrough (the player has not seen the new version)
        assert seen_prompts[0] == new_prompt

        # 8. editor feedback changes system behaviour (weights) and is logged; reset restores
        v = c.post(f"/api/questions/{q0['id']}/vote", json={"vote": "down"}).json()
        assert v["adaptation"]
        ad = c.get("/api/adaptation").json()
        changed = {p["key"] for p in ad["params"] if p["changed"]}
        assert f"generation.mech.{q0['mechanic']}" in changed
        assert any(e["signal"] == "editor_vote" for e in ad["events"])
        assert any(e["signal"] == "topic_pick" for e in ad["events"])
        rs = c.post("/api/adaptation/reset", json={"scope": "all"}).json()
        assert not any(p["changed"] for p in rs["params"])
        assert c.get(f"/api/players/{player['id']}").json()["rating"] == 1000
        assert {p["key"]: p["value"] for p in rs["params"]} == {p["key"]: p["default"] for p in w_before}
