"""Popularity inputs and topic refresh: weekly baseline (top-1000 lists + time-boxed per-article API)
and the non-blocking background refresh in DATA_MODE=auto."""
import asyncio
import time
from datetime import date

from fastapi.testclient import TestClient

from app import popularity
from app.config import settings
from app.main import app
from app.services import topics as topics_service
from app.sources.http import SourceError


def test_combine_week_exact_and_estimated():
    avg, est = topics_service.combine_week([10, 20, 30, 40, 50, 60, 70], [5] * 7)
    assert avg == 40 and est is False
    # missing days are replaced by that day's top-1000 threshold -> upper bound of the average
    avg, est = topics_service.combine_week([None, None, 100, 100, 100, 100, 100], [80, 90, 50, 50, 50, 50, 50])
    assert est is True and avg == (80 + 90 + 500) / 7
    # a day whose top list itself failed is skipped, not estimated
    avg, est = topics_service.combine_week([None, 10, 10, 10, 10, 10, 10], [None] * 7)
    assert avg == 10 and est is False
    assert topics_service.combine_week([None] * 7, [None] * 7) == (None, False)


def test_estimated_growth_is_a_lower_bound_in_explanation():
    w = {"views": 0.55, "growth": 0.30, "trends": 0.15}
    comps = popularity.compute_components(8000, 1000, 1000, 8000, None)
    reasons = popularity.explain(8000, 1000, 8.0, None, comps, w, "2026-12-07", estimated=True)
    assert any("минимум" in r and "оценён снизу" in r for r in reasons)


def test_weekly_baseline_time_boxed(monkeypatch):
    day = date(2026, 12, 7)
    # A is in every daily top list, B only in the last 3, C in none, D's per-article request hangs
    async def fake_top(_client, _lang, d):
        n = (day - d).days  # 7..1
        arts = [{"title": "A", "views": 500, "rank": 1}, {"title": "Z", "views": 100, "rank": 1000}]
        if n <= 3:
            arts.insert(1, {"title": "B", "views": 300, "rank": 2})
        return arts

    async def fake_daily(_client, _lang, title, start, end, retries=3):
        if title == "B":
            raise SourceError("Wikimedia Pageviews", "HTTP 429", 429)
        if title == "D":
            await asyncio.sleep(30)
        return [7] * 7

    monkeypatch.setattr(topics_service.pageviews, "top_articles", fake_top)
    monkeypatch.setattr(topics_service.pageviews, "daily_views", fake_daily)
    monkeypatch.setattr(topics_service, "PER_ARTICLE_BUDGET_S", 0.5)

    t0 = time.monotonic()
    out, stats = asyncio.run(topics_service.weekly_baseline(None, "ru", ["A", "B", "C", "D"], day))
    assert time.monotonic() - t0 < 5, "per-article requests must not exceed the time budget"
    assert out["A"] == (500, False)  # exact, from the top lists
    assert out["C"] == (7, False)  # exact, from the per-article API
    avg_b, est_b = out["B"]  # 429: 4 days estimated with the threshold (100)
    assert est_b is True and avg_b == (4 * 100 + 3 * 300) / 7
    assert out["D"] == (100, True)  # timed out: all 7 days estimated
    assert stats["from_top"] == 1 and stats["per_article_ok"] == 1 and stats["per_article_failed"] == 2


def _wait_refresh(c, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = c.get("/api/topics").json()
        if not d["refreshing"]:
            return d
        time.sleep(0.05)
    raise AssertionError("refresh did not finish")


def test_background_refresh_never_blocks(monkeypatch, db):
    monkeypatch.setattr(settings, "data_mode", "auto")
    calls = {"n": 0}

    async def slow_live(lang, geo, limit, today=None):
        calls["n"] += 1
        await asyncio.sleep(0.6)
        comps = popularity.compute_components(5000, 1000, 5000, 5000, None)
        return {
            "pageviews_date": "2026-12-07", "rejected": [], "trends_ok": True, "trends_error": None,
            "trends_count": 0, "trends_sample": [], "baseline": {"estimated": 0},
            "topics": [{"title": "Живая тема для теста", "description": "d", "extract": "x" * 200,
                        "page_url": "https://ru.wikipedia.org/wiki/T", "rank": 1, "views_1d": 5000,
                        "views_7d_avg": 1000.0, "views_7d_estimated": False, "growth": 5.0, "trend": None,
                        "components": comps}],
        }

    monkeypatch.setattr(topics_service, "fetch_live_topics", slow_live)
    with TestClient(app) as c:
        topics_service.mark_needs_refresh(db)
        t0 = time.monotonic()
        r = c.post("/api/topics/refresh")
        assert time.monotonic() - t0 < 0.5, "the request must not wait for the network"
        d = r.json()
        assert d["refreshing"] is True and d["topics"], "stored topics are shown while refreshing"
        d = _wait_refresh(c)
        assert d["meta"]["source"] == "live"
        assert [t["title"] for t in d["topics"]] == ["Живая тема для теста"]
        assert calls["n"] == 1

        # network failure in auto mode: previous topics stay, the error is visible, no retry storm
        async def broken(*_a, **_k):
            raise SourceError("Wikimedia Pageviews", "сеть недоступна")

        monkeypatch.setattr(topics_service, "fetch_live_topics", broken)
        d = c.post("/api/topics/refresh").json()
        d = _wait_refresh(c)
        assert d["meta"]["error"] and "Не удалось обновить" in d["meta"]["error"]
        assert [t["title"] for t in d["topics"]] == ["Живая тема для теста"]
        assert c.get("/api/topics").json()["refreshing"] is False, "a fresh failure must not trigger a new refresh"

    # leave the shared test DB with snapshot topics
    monkeypatch.setattr(settings, "data_mode", "offline")
    topics_service.load_snapshot_topics(db)
