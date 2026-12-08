"""Model -> JSON helpers (editor views get everything; player views never include answers)."""
from .adaptation import INITIAL_RATING, LEVEL_LABELS, level_of
from .models import Question, QuestionRevision, Quiz, Source, Topic
from .popularity import explain, normalized_weights, score
from .scoring import TIME_LIMITS_S
from .sources import pageviews, trends
from .config import settings

IMAGE_META_KEYS = ("thumb_url", "image_url", "file_page", "author", "license", "license_url", "credit", "description",
                   "label", "relation", "entity_url", "width", "height", "is_topic")


def iso(dt):
    return dt.isoformat() if dt else None


def topic_brief(t: Topic, params: dict, quiz_counts: dict | None = None) -> dict:
    w = normalized_weights(params)
    comps = t.components or {}
    return {
        "id": t.id, "title": t.title, "description": t.description, "extract": t.extract,
        "thumbnail_url": t.thumbnail_url, "page_url": t.page_url, "rank": t.rank, "views_1d": t.views_1d,
        "views_7d_avg": t.views_7d_avg, "views_7d_estimated": bool(t.views_7d_estimated), "growth": t.growth, "trend": t.trend, "components": comps,
        "score": score(comps, w),
        "contributions": {f: round(100 * w[f] * float(comps.get(f, 0)), 1) for f in w},
        "reasons": explain(t.views_1d, t.views_7d_avg, t.growth, t.trend, comps, w, t.pageviews_date,
                           bool(t.views_7d_estimated)),
        "pageviews_date": t.pageviews_date, "data_source": t.data_source, "hidden": t.hidden,
        "is_current": t.is_current,
        "fetched_at": iso(t.fetched_at),
        "links": {
            "wikipedia": t.page_url,
            "pageviews": pageviews.pageviews_tool_url(t.lang, t.title),
            "trends": trends.trends_url(settings.trends_geo) if t.trend else None,
        },
        "quizzes": (quiz_counts or {}).get(t.id, {}),
    }


def source_dict(s: Source, full_text: bool = True) -> dict:
    meta = s.meta or {}
    d = {
        "id": s.id, "kind": s.kind, "title": s.title, "url": s.url, "position": s.position, "stale": s.stale,
        "data_source": s.data_source, "retrieved_at": iso(s.retrieved_at),
        "text": s.text if full_text else s.text[:300],
    }
    if s.kind == "image":
        d["image"] = {k: meta.get(k) for k in IMAGE_META_KEYS}
    elif s.kind == "section":
        d["meta"] = {"level": meta.get("level"), "index": meta.get("index"), "revision": meta.get("revision"),
                     "is_lead": meta.get("is_lead")}
    elif s.kind == "summary":
        d["meta"] = {"description": meta.get("description"), "revision": meta.get("revision"),
                     "page_url": meta.get("page_url"), "notes": meta.get("notes", [])}
    elif s.kind == "wikidata":
        d["meta"] = {"qid": meta.get("qid"), "facts_count": len(meta.get("facts", []))}
    elif s.kind == "related":
        d["meta"] = {"qid": meta.get("qid"), "description": meta.get("description"), "is_human": meta.get("is_human")}
    return d


def quiz_brief(q: Quiz) -> dict:
    qs = q.questions
    return {
        "id": q.id, "topic_id": q.topic_id, "job_id": q.job_id, "slot": q.slot, "kind": q.kind, "title": q.title,
        "description": q.description, "mechanic": q.mechanic, "difficulty": q.difficulty, "subtopic": q.subtopic,
        "status": q.status, "error": q.error, "questions_per_play": q.questions_per_play, "generator": q.generator,
        "questions_total": len(qs), "questions_enabled": sum(1 for x in qs if x.enabled),
        "pending_drafts": sum(1 for x in qs for r in x.revisions if r.status == "pending"),
        "warnings": sum(1 for x in qs if x.warnings),
        "mechanics": sorted({x.mechanic for x in qs}),
        "created_at": iso(q.created_at), "updated_at": iso(q.updated_at), "ready_at": iso(q.ready_at),
        "topic_title": q.topic.title if q.topic else None,
    }


def revision_dict(r: QuestionRevision) -> dict:
    return {"id": r.id, "version": r.version, "status": r.status, "author": r.author, "content": r.content,
            "warnings": r.warnings, "note": r.note, "created_at": iso(r.created_at), "reviewed_at": iso(r.reviewed_at)}


def question_editor(q: Question) -> dict:
    lvl = level_of(q.rating)
    pending = next((r for r in q.revisions if r.status == "pending"), None)
    return {
        "id": q.id, "quiz_id": q.quiz_id, "position": q.position, "mechanic": q.mechanic, "prompt": q.prompt,
        "options": q.options, "answer": q.answer, "explanation": q.explanation, "support_snippet": q.support_snippet,
        "source_ids": q.source_ids, "image_source_id": q.image_source_id, "tags": q.tags, "warnings": q.warnings,
        "base_difficulty": q.base_difficulty, "base_level": LEVEL_LABELS.get(q.base_difficulty),
        "initial_rating": INITIAL_RATING.get(q.base_difficulty, 1000.0), "rating": round(q.rating, 1),
        "level": lvl, "level_label": LEVEL_LABELS[lvl], "level_changed": lvl != q.base_difficulty,
        "weight": q.weight, "initial_weight": (q.tags or {}).get("initial_weight", 1.0), "enabled": q.enabled,
        "status": q.status, "origin": q.origin, "version": q.version,
        "stats": {
            "attempts": q.attempts, "accuracy": round(q.correct_sum / q.attempts, 3) if q.attempts else None,
            "skips": q.skips, "avg_time_s": round(q.total_time_ms / q.attempts / 1000, 1) if q.attempts else None,
            "thumbs_up": q.thumbs_up, "thumbs_down": q.thumbs_down, "edits": q.edits,
        },
        "pending": revision_dict(pending) if pending else None,
        "updated_at": iso(q.updated_at),
    }


def image_public(s: Source | None) -> dict | None:
    if s is None:
        return None
    m = s.meta or {}
    return {"source_id": s.id, "thumb_url": m.get("thumb_url"), "author": m.get("author"), "license": m.get("license"),
            "license_url": m.get("license_url")}


def question_public(q: Question, sources: dict[int, Source], order: list[str] | None = None) -> dict:
    """What the player sees — no answer, no labels of pictured subjects."""
    opts = q.options
    if order:
        by_id = {o["id"]: o for o in q.options}
        opts = [by_id[i] for i in order if i in by_id]
    return {
        "id": q.id, "mechanic": q.mechanic, "prompt": q.prompt, "version": q.version,
        "options": [{"id": o["id"], "text": o.get("text", ""),
                     "image": image_public(sources.get(o["image_source_id"])) if o.get("image_source_id") else None}
                    for o in opts],
        "image": image_public(sources.get(q.image_source_id)) if q.image_source_id else None,
        "time_limit_s": TIME_LIMITS_S.get(q.mechanic, 20),
        "level": level_of(q.rating), "level_label": LEVEL_LABELS[level_of(q.rating)],
    }


def answer_text(q: Question) -> str:
    if q.mechanic == "truefalse":
        return "Правда" if q.answer else "Вымысел"
    by_id = {o["id"]: o for o in q.options}
    if q.mechanic == "ordering":
        return " → ".join(by_id[i].get("text", "") for i in q.answer if i in by_id)
    o = by_id.get(q.answer, {})
    return o.get("text") or ""
