"""Popular topics: fetch from Wikimedia Pageviews (+ Google Trends), score, store; snapshot fallback."""
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import popularity
from ..config import settings
from ..models import KV, Topic, utcnow
from ..sources import pageviews, trends, wikipedia
from ..sources.http import SourceError, gather_limited, make_client
from .snapshot import snapshot_info, snapshot_topics

log = logging.getLogger(__name__)
META_KEY = "topics_meta"
WEEK = 7
# per-article Pageviews requests are rate-limited (HTTP 429 + Retry-After); never wait longer than this
PER_ARTICLE_BUDGET_S = 12.0


def combine_week(per_day: list[int | None], floors: list[int | None]) -> tuple[float | None, bool]:
    """Average views over the previous week.

    per_day[i] — exact views of the article that day, or None if the article was not in that day's
    top-1000 list; floors[i] — views of the last (1000th) article in that list, None if the list
    itself is unavailable. A missing day is replaced by the floor: the article had fewer views than
    that, so the average is an upper bound and the growth computed from it is a lower bound
    (the topic is never over-rated). Returns (average or None, estimated?)."""
    vals: list[int] = []
    estimated = False
    for v, f in zip(per_day, floors):
        if v is not None:
            vals.append(v)
        elif f is not None:
            vals.append(f)
            estimated = True
    if not vals:
        return None, False
    return sum(vals) / len(vals), estimated


async def weekly_baseline(client, lang: str, titles: list[str], day: date) -> tuple[dict, dict]:
    """Views over the 7 days before `day` for every title.

    1) 7 requests: daily top-1000 lists (exact numbers for articles that stayed in the top);
    2) per-article API only for the rest, time-boxed (rate limit);
    3) still unknown days are estimated with the top-1000 threshold (see combine_week)."""
    days = [day - timedelta(days=i) for i in range(WEEK, 0, -1)]
    lists = await gather_limited([pageviews.top_articles(client, lang, d) for d in days], limit=2)
    maps: list[dict | None] = []
    floors: list[int | None] = []
    for res in lists:
        if isinstance(res, Exception):
            maps.append(None)
            floors.append(None)
        else:
            m = {a["title"]: a["views"] for a in res}
            maps.append(m)
            floors.append(min(m.values()) if m else None)
    known = {t: [m.get(t) if m is not None else None for m in maps] for t in titles}
    need = [t for t, vals in known.items() if any(v is None for v in vals)]
    stats = {"top_days_ok": sum(m is not None for m in maps), "from_top": len(titles) - len(need),
             "per_article_ok": 0, "per_article_failed": 0, "estimated": 0}
    if need:
        sem = asyncio.Semaphore(2)

        async def one(title: str) -> list[int]:
            async with sem:
                return await pageviews.daily_views(client, lang, title, days[0], days[-1], retries=1)

        tasks = {asyncio.create_task(one(t)): t for t in need}
        done, pending = await asyncio.wait(tasks, timeout=PER_ARTICLE_BUDGET_S)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.exception() is None and len(task.result()) == WEEK:
                known[tasks[task]] = task.result()
                stats["per_article_ok"] += 1
        stats["per_article_failed"] = len(need) - stats["per_article_ok"]
    out = {}
    for t in titles:
        avg, est = combine_week(known[t], floors)
        out[t] = (avg, est)
        stats["estimated"] += int(est)
    return out, stats


async def fetch_live_topics(lang: str, geo: str, limit: int, today: date | None = None) -> dict:
    """Real data: top articles for the latest available day, filtered, enriched and scored."""
    async with make_client() as client:
        day, top = await pageviews.latest_top(client, lang, today)
        rejected = []
        candidates = []
        for a in top:
            ok, why = pageviews.is_candidate_title(a["title"])
            if ok:
                candidates.append(a)
            elif len(rejected) < 30:
                rejected.append({"title": a["title"], "reason": why})
            if len(candidates) >= limit * 2:
                break

        summaries = await gather_limited(
            [wikipedia.summary(client, lang, a["title"]) for a in candidates], limit=4
        )
        chosen = []
        for a, s in zip(candidates, summaries):
            if isinstance(s, Exception):
                rejected.append({"title": a["title"], "reason": "нет краткого описания"})
                continue
            if s.get("type") != "standard" or len(s.get("extract") or "") < 120:
                rejected.append({"title": a["title"], "reason": "страница значений или мало текста"})
                continue
            chosen.append((a, s))
            if len(chosen) >= limit:
                break

        baseline, baseline_stats = await weekly_baseline(client, lang, [a["title"] for a, _ in chosen], day)
        trends_ok, trends_error, trend_items = True, None, []
        try:
            trend_items = await trends.fetch_trends(client, geo)
        except SourceError as e:
            trends_ok, trends_error = False, e.message

    views = [a["views"] for a, _ in chosen] or [1]
    vmin, vmax = min(views), max(views)
    topics = []
    for a, s in chosen:
        avg7, estimated = baseline[a["title"]]
        tr = trends.match_trend(s["title"], trend_items) if trend_items else None
        topics.append({
            "title": s["title"],
            "description": s.get("description"),
            "extract": s.get("extract"),
            "thumbnail_url": s.get("thumbnail"),
            "page_url": s.get("page_url"),
            "wikibase_item": s.get("wikibase_item"),
            "rank": a["rank"],
            "views_1d": a["views"],
            "views_7d_avg": round(avg7, 1) if avg7 else 0.0,
            "views_7d_estimated": estimated,
            "growth": round(a["views"] / avg7, 2) if avg7 else 1.0,
            "trend": tr,
            "components": popularity.compute_components(a["views"], avg7, vmin, vmax, tr),
        })
    return {
        "pageviews_date": day.isoformat(),
        "topics": topics,
        "rejected": rejected,
        "trends_ok": trends_ok,
        "trends_error": trends_error,
        "trends_count": len(trend_items),
        "trends_sample": [t["query"] for t in trend_items[:10]],
        "baseline": baseline_stats,
    }


def _upsert(db: Session, lang: str, items: list[dict], pageviews_date: str, data_source: str) -> None:
    db.query(Topic).filter(Topic.lang == lang).update({Topic.is_current: False})
    now = utcnow()
    for it in items:
        t = db.scalar(select(Topic).where(Topic.lang == lang, Topic.title == it["title"]))
        if t is None:
            t = Topic(lang=lang, title=it["title"], page_url=it.get("page_url") or "")
            db.add(t)
        for k in ("description", "extract", "thumbnail_url", "page_url", "wikibase_item", "rank",
                  "views_1d", "views_7d_avg", "views_7d_estimated", "growth", "trend", "components"):
            if k in it:
                setattr(t, k, it[k])
        t.pageviews_date = pageviews_date
        t.data_source = data_source
        t.is_current = True
        t.fetched_at = now
    db.commit()


def get_meta(db: Session) -> dict:
    kv = db.get(KV, META_KEY)
    return dict(kv.value) if kv else {}


def _set_meta(db: Session, meta: dict) -> None:
    meta = {**meta, "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    meta.pop("needs_refresh", None)
    kv = db.get(KV, META_KEY)
    if kv is None:
        db.add(KV(key=META_KEY, value=meta))
    else:
        kv.value = meta
    db.commit()


def load_snapshot_topics(db: Session, error: str | None = None) -> dict:
    items = snapshot_topics()
    info = snapshot_info()
    if not items:
        raise SourceError("Снимок данных", "файл снимка отсутствует — нужен доступ к сети")
    _upsert(db, info.get("lang") or settings.wiki_lang, items, info.get("pageviews_date") or "", "cache")
    meta = {
        "source": "cache",
        "fetched_at": info.get("created_at"),
        "pageviews_date": info.get("pageviews_date"),
        "error": error,
        "trends_ok": True,
        "trends_error": None,
        "rejected": [],
    }
    _set_meta(db, meta)
    return meta


async def refresh_topics(db: Session) -> dict:
    """Fetch live topics. In 'auto' mode falls back to the snapshot (and says so)."""
    if settings.data_mode == "offline":
        return load_snapshot_topics(db, error=None)
    try:
        data = await fetch_live_topics(settings.wiki_lang, settings.trends_geo, settings.topics_limit)
        if not data["topics"]:
            raise SourceError("Wikimedia Pageviews", "после фильтрации не осталось тем")
    except SourceError as e:
        log.warning("live topics failed: %s", e)
        if settings.data_mode == "live":
            raise
        has_current = db.scalar(select(Topic.id).where(Topic.is_current.is_(True)).limit(1))
        if has_current:
            meta = get_meta(db)
            meta["error"] = f"Не удалось обновить темы: {e}. Показаны темы из прошлой загрузки."
            _set_meta(db, meta)
            return meta
        return load_snapshot_topics(db, error=f"Сеть недоступна ({e}). Показан сохранённый снимок.")
    _upsert(db, settings.wiki_lang, data["topics"], data["pageviews_date"], "live")
    meta = {
        "source": "live",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pageviews_date": data["pageviews_date"],
        "error": None,
        "trends_ok": data["trends_ok"],
        "trends_error": data["trends_error"],
        "trends_count": data["trends_count"],
        "trends_sample": data["trends_sample"],
        "baseline": data["baseline"],
        "rejected": data["rejected"],
    }
    _set_meta(db, meta)
    return meta


def has_current(db: Session) -> bool:
    return db.scalar(select(Topic.id).where(Topic.is_current.is_(True)).limit(1)) is not None


def mark_needs_refresh(db: Session) -> None:
    """Keep the current (snapshot) topics but try live data on the next request."""
    meta = get_meta(db)
    if meta:
        meta["needs_refresh"] = True
        kv = db.get(KV, META_KEY)
        kv.value = meta
        db.commit()


def topics_stale(db: Session) -> bool:
    meta = get_meta(db)
    if not meta or meta.get("needs_refresh"):
        return True
    if meta.get("error") and not _older_than(meta, 2):
        return False  # the last attempt just failed: do not hammer the APIs, the UI offers «Обновить»
    if not has_current(db):
        return True
    if settings.data_mode == "offline":
        return False
    if meta.get("source") == "cache":
        return _older_than(meta, 10)  # retry the network at most every 10 minutes
    return _older_than(meta, settings.topics_ttl_minutes)


# ---- background refresh: requests never wait for the network ----
_refresh_task: asyncio.Task | None = None


def refreshing() -> bool:
    return _refresh_task is not None and not _refresh_task.done()


async def _refresh_job() -> None:
    from ..db import SessionLocal

    db = SessionLocal()
    try:
        await refresh_topics(db)
    except Exception as e:  # noqa: BLE001 — the error is shown in the UI through meta
        log.warning("topics refresh failed: %s", e)
        meta = get_meta(db)
        meta["error"] = f"Не удалось загрузить темы: {e}"
        _set_meta(db, meta)
    finally:
        db.close()


def start_refresh() -> bool:
    """Start a live refresh in the server's event loop (no-op if one is already running)."""
    global _refresh_task
    if refreshing():
        return False
    _refresh_task = asyncio.get_running_loop().create_task(_refresh_job())
    return True


async def wait_refresh(timeout: float = 60.0) -> None:
    """For scripts/tests: wait until the background refresh is over."""
    if _refresh_task is not None:
        await asyncio.wait_for(asyncio.shield(_refresh_task), timeout)


def _older_than(meta: dict, minutes: int) -> bool:
    ts = meta.get("checked_at") or meta.get("fetched_at")
    if not ts:
        return True
    try:
        t = datetime.fromisoformat(ts)
    except ValueError:
        return True
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - t > timedelta(minutes=minutes)
