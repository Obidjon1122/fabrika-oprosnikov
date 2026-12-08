"""Topics, materials, generation jobs."""
from collections import defaultdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptation
from ..config import settings
from ..db import get_db
from ..errors import api_error, from_source_error
from ..generation.pipeline import STAGE_LABELS, create_job, start_job
from ..models import GenerationJob, Quiz, Source, Topic
from ..popularity import FACTOR_LABELS, normalized_weights
from ..serialize import quiz_brief, source_dict, topic_brief
from ..services import topics as topics_service
from ..services.materials import current_sources, ensure_materials
from ..sources.http import SourceError

router = APIRouter(prefix="/api", tags=["topics"])

FORMULA = {
    "text": "Популярность = 100 × (w₁·C_просмотры + w₂·C_рост + w₃·C_тренды)",
    "components": {
        "views": "C_просмотры = log-нормировка просмотров статьи за сутки среди тем дня (0…1)",
        "growth": "C_рост = log₂(просмотры за сутки / среднее за 7 предыдущих дней) / 3, обрезано до 0…1 (×8 и больше = 1)",
        "trends": "C_тренды = 1, если тема совпадает с запросом из Google Trends «Trending now», иначе 0",
    },
    "labels": FACTOR_LABELS,
}


def _quiz_counts(db: Session) -> dict:
    out: dict = defaultdict(lambda: defaultdict(int))
    for tid, status in db.execute(select(Quiz.topic_id, Quiz.status)):
        out[tid][status] += 1
    return {k: dict(v) for k, v in out.items()}


def _topics_payload(db: Session, include_hidden: bool = False) -> dict:
    params = adaptation.get_params(db)
    q = select(Topic).where(Topic.is_current.is_(True))
    if not include_hidden:
        q = q.where(Topic.hidden.is_(False))
    rows = list(db.scalars(q))
    counts = _quiz_counts(db)
    items = sorted((topic_brief(t, params, counts) for t in rows), key=lambda x: -x["score"])
    hidden_count = db.query(Topic).filter(Topic.is_current.is_(True), Topic.hidden.is_(True)).count()
    # topics that already have quizzes stay reachable after they leave today's top
    earlier = [db.get(Topic, tid) for tid in counts]
    earlier = [t for t in earlier if t is not None and not t.is_current]
    return {
        "topics": items, "meta": topics_service.get_meta(db), "weights": normalized_weights(params),
        "formula": FORMULA, "hidden_count": hidden_count, "data_mode": settings.data_mode,
        "refreshing": topics_service.refreshing(),
        "earlier": sorted((topic_brief(t, params, counts) for t in earlier), key=lambda x: x["title"]),
    }


async def _refresh(db: Session, force: bool) -> None:
    """Offline: load the snapshot synchronously (instant). Otherwise never block the request:
    show what is stored (or the snapshot on an empty DB in auto mode) and refresh in the background."""
    if not force and not topics_service.topics_stale(db):
        return
    if settings.data_mode == "offline":
        try:
            topics_service.load_snapshot_topics(db)
        except SourceError as e:
            raise from_source_error(e, "topics") from e
        return
    if settings.data_mode == "auto" and not topics_service.has_current(db):
        try:
            topics_service.load_snapshot_topics(db)
            topics_service.mark_needs_refresh(db)
        except SourceError:
            pass  # no snapshot: wait for the live refresh
    topics_service.start_refresh()


@router.get("/topics")
async def list_topics(include_hidden: bool = False, db: Session = Depends(get_db)):
    await _refresh(db, force=False)
    return _topics_payload(db, include_hidden)


@router.post("/topics/refresh")
async def refresh_topics(db: Session = Depends(get_db)):
    await _refresh(db, force=True)
    return _topics_payload(db)


def _get_topic(db: Session, topic_id: int) -> Topic:
    t = db.get(Topic, topic_id)
    if t is None:
        raise api_error(404, "Тема не найдена")
    return t


def _job_dict(job: GenerationJob, db: Session) -> dict:
    quizzes = list(db.scalars(select(Quiz).where(Quiz.job_id == job.id).order_by(Quiz.slot)))
    return {
        "id": job.id, "topic_id": job.topic_id, "status": job.status, "current_stage": job.current_stage,
        "stages": job.stages, "generator": job.generator, "fail_stage": job.fail_stage, "error": job.error,
        "log": job.log, "rejected": (job.context or {}).get("rejected", [])[:30],
        "llm_errors": (job.context or {}).get("llm_errors", []),
        "created_at": job.created_at.isoformat(), "updated_at": job.updated_at.isoformat(),
        "quizzes": [quiz_brief(q) for q in quizzes],
    }


@router.get("/topics/{topic_id}")
def get_topic(topic_id: int, db: Session = Depends(get_db)):
    t = _get_topic(db, topic_id)
    params = adaptation.get_params(db)
    jobs = list(db.scalars(select(GenerationJob).where(GenerationJob.topic_id == t.id).order_by(GenerationJob.id.desc())))
    quizzes = list(db.scalars(select(Quiz).where(Quiz.topic_id == t.id).order_by(Quiz.job_id.desc(), Quiz.slot)))
    return {
        "topic": topic_brief(t, params, _quiz_counts(db)),
        "jobs": [_job_dict(j, db) for j in jobs[:5]],
        "quizzes": [quiz_brief(q) for q in quizzes],
        "llm_provider": settings.resolved_llm_provider,
        "stages": STAGE_LABELS,
        "formula": FORMULA,
    }


@router.get("/topics/{topic_id}/materials")
def get_materials(topic_id: int, db: Session = Depends(get_db)):
    _get_topic(db, topic_id)
    rows = current_sources(db, topic_id)
    return {"sources": [source_dict(s) for s in rows], "fetched": bool(rows),
            "data_source": rows[0].data_source if rows else None,
            "retrieved_at": rows[0].retrieved_at.isoformat() if rows else None}


@router.post("/topics/{topic_id}/materials")
async def fetch_materials(topic_id: int, force: bool = False, db: Session = Depends(get_db)):
    t = _get_topic(db, topic_id)
    try:
        rows, warning = await ensure_materials(db, t, force=force)
    except SourceError as e:
        raise from_source_error(e, "materials") from e
    return {"sources": [source_dict(s) for s in rows], "fetched": True, "warning": warning,
            "data_source": rows[0].data_source if rows else None,
            "retrieved_at": rows[0].retrieved_at.isoformat() if rows else None}


@router.get("/sources/{source_id}")
def get_source(source_id: int, db: Session = Depends(get_db)):
    s = db.get(Source, source_id)
    if s is None:
        raise api_error(404, "Источник не найден")
    return source_dict(s)


class GenerateIn(BaseModel):
    generator: str = "rule"  # rule | llm
    fail_stage: str | None = None  # fault injection for checking error states


@router.post("/topics/{topic_id}/generate")
async def generate(topic_id: int, body: GenerateIn, db: Session = Depends(get_db)):
    t = _get_topic(db, topic_id)
    if body.generator == "llm" and settings.resolved_llm_provider == "none":
        raise api_error(400, "ИИ-генератор недоступен: не задан GEMINI_API_KEY или GROQ_API_KEY (.env). "
                             "Используйте генератор по правилам.", stage="questions")
    running = db.scalar(select(GenerationJob).where(GenerationJob.topic_id == t.id,
                                                    GenerationJob.status.in_(("queued", "running"))))
    if running:
        raise api_error(409, "Для этой темы уже идёт генерация", stage=running.current_stage, job_id=running.id)
    changes = adaptation.topic_signal(db, t, +1)
    job = create_job(db, t, generator=body.generator if body.generator in ("rule", "llm") else "rule",
                     fail_stage=body.fail_stage)
    db.commit()
    start_job(job.id)
    return {"job": _job_dict(job, db), "adaptation": changes}


@router.post("/topics/{topic_id}/dismiss")
def dismiss(topic_id: int, db: Session = Depends(get_db)):
    t = _get_topic(db, topic_id)
    changes = adaptation.topic_signal(db, t, -1)
    t.hidden = True
    db.commit()
    return {"ok": True, "adaptation": changes}


@router.post("/topics/{topic_id}/restore")
def restore(topic_id: int, db: Session = Depends(get_db)):
    t = _get_topic(db, topic_id)
    t.hidden = False
    db.commit()
    return {"ok": True}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(GenerationJob, job_id)
    if job is None:
        raise api_error(404, "Задача генерации не найдена")
    return _job_dict(job, db)


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(GenerationJob, job_id)
    if job is None:
        raise api_error(404, "Задача генерации не найдена")
    if job.status in ("queued", "running"):
        raise api_error(409, "Задача ещё выполняется", stage=job.current_stage)
    failed = next((s["key"] for s in job.stages if s["status"] == "error"), None)
    if failed is None:
        # A finished job is never re-run: it would overwrite questions the editor may have changed.
        raise api_error(409, "Задача уже завершена. Чтобы получить новые вопросы, запустите новую генерацию.",
                        stage=None)
    start_job(job.id, from_stage=failed)
    job.status = "queued"
    db.commit()
    return _job_dict(job, db)
