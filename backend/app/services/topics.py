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

        start, end = day - timedelta(days=7), day - timedelta(days=1)
        weekly = await gather_limited(
            [pageviews.daily_views(client, lang, a["title"], start, end) for a, _ in chosen], limit=3
        )
        # second, sequential pass for requests that hit the API rate limit
        for i, ((a, _), w) in enumerate(zip(chosen, weekly)):
            if isinstance(w, Exception):
                await asyncio.sleep(0.4)
                try:
                    weekly[i] = await pageviews.daily_views(client, lang, a["title"], start, end)
                except SourceError as e:
                    weekly[i] = e
        weekly_failed = sum(1 for w in weekly if isinstance(w, Exception))
        trends_ok, trends_error, trend_items = True, None, []
        try:
            trend_items = await trends.fetch_trends(client, geo)
        except SourceError as e:
            trends_ok, trends_error = False, e.message

    views = [a["views"] for a, _ in chosen] or [1]
    vmin, vmax = min(views), max(views)
    topics = []
    for (a, s), w in zip(chosen, weekly):
        avg7 = (sum(w) / len(w)) if isinstance(w, list) and w else None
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
        "weekly_failed": weekly_failed,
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
                  "views_1d", "views_7d_avg", "growth", "trend", "components"):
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
        "weekly_failed": data["weekly_failed"],
        "rejected": data["rejected"],
    }
    _set_meta(db, meta)
    return meta


def topics_stale(db: Session) -> bool:
    meta = get_meta(db)
    has_current = db.scalar(select(Topic.id).where(Topic.is_current.is_(True)).limit(1))
    if not has_current or not meta:
        return True
    if settings.data_mode == "offline":
        return False
    if meta.get("source") == "cache":
        return _older_than(meta, 10)  # retry the network at most every 10 minutes
    return _older_than(meta, settings.topics_ttl_minutes)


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
