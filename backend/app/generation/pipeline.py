"""Generation job: materials -> facts -> questions -> validation -> media -> assemble.

Every stage persists its status/detail. On failure the job stops, the failed stage is marked and the
quizzes show which stage did not finish; POST /api/jobs/{id}/retry resumes from that stage
(results of earlier stages are kept in job.context).
"""
import asyncio
import copy
import logging
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptation
from ..config import settings
from ..db import SessionLocal
from ..models import GenerationJob, Question, QuestionRevision, Quiz, Source, Topic, utcnow
from ..services.materials import ensure_materials
from ..sources.http import SourceError, make_client
from .facts import FACT_TYPE_LABELS, Mat, Material, extract_facts, fact_stats
from .llm import generate_llm_candidates
from .rule_based import generate_candidates
from .specs import MIN_QUESTIONS, QUIZ_SPECS, SPEC_BY_KIND, assemble, initial_rating, subtopic_for
from .validate import check_content, dedupe

log = logging.getLogger(__name__)

STAGES = [
    ("materials", "Сбор материалов"),
    ("facts", "Извлечение фактов"),
    ("questions", "Генерация вопросов"),
    ("validation", "Проверка вопросов"),
    ("media", "Проверка медиа"),
    ("assemble", "Сборка опросников"),
]
STAGE_LABELS = dict(STAGES)
_running: set[asyncio.Task] = set()


class StageError(Exception):
    pass


class SimulatedFailure(StageError):
    pass


# ---------------------------------------------------------------- job creation / control
def create_job(db: Session, topic: Topic, generator: str = "rule", fail_stage: str | None = None) -> GenerationJob:
    job = GenerationJob(
        topic_id=topic.id, status="queued", generator=generator,
        fail_stage=fail_stage if fail_stage in STAGE_LABELS else None,
        stages=[{"key": k, "label": lbl, "status": "pending", "detail": "", "error": None,
                 "started_at": None, "finished_at": None} for k, lbl in STAGES],
        context={}, log=[],
    )
    db.add(job)
    db.flush()
    for spec in QUIZ_SPECS:
        db.add(Quiz(topic_id=topic.id, job_id=job.id, slot=spec["slot"], kind=spec["kind"], title=spec["title"],
                    description=spec["description"], mechanic=spec["mechanic"], difficulty=spec["difficulty"],
                    status="generating", questions_per_play=spec["per_play"], generator=generator))
    db.commit()
    return job


def start_job(job_id: int, from_stage: str | None = None) -> None:
    """Run in the background of the server's event loop."""
    task = asyncio.get_running_loop().create_task(run_job(job_id, from_stage))
    _running.add(task)
    task.add_done_callback(_running.discard)


def _set_stage(job: GenerationJob, key: str, **fields) -> None:
    stages = copy.deepcopy(job.stages)
    for s in stages:
        if s["key"] == key:
            s.update(fields)
    job.stages = stages


def recover_interrupted_jobs(db: Session) -> int:
    """Jobs run inside the server process. After a restart, a job that was running is marked as
    failed at the stage it was in, so the editor sees the stage and can press «Повторить»."""
    n = 0
    for job in db.scalars(select(GenerationJob).where(GenerationJob.status.in_(("queued", "running")))):
        key = job.current_stage or next((s["key"] for s in job.stages if s["status"] != "done"), STAGES[0][0])
        msg = "сервер был перезапущен во время генерации"
        _set_stage(job, key, status="error", error=msg, finished_at=utcnow().isoformat())
        job.status = "error"
        job.error = f"Этап «{STAGE_LABELS[key]}» не завершён: {msg}"
        db.query(Quiz).filter(Quiz.job_id == job.id, Quiz.status == "generating").update(
            {Quiz.status: "error", Quiz.error: job.error})
        n += 1
    db.commit()
    return n


async def run_job(job_id: int, from_stage: str | None = None) -> None:
    db = SessionLocal()
    try:
        job = db.get(GenerationJob, job_id)
        if job is None:
            return
        keys = [k for k, _ in STAGES]
        start = keys.index(from_stage) if from_stage in keys else 0
        job.status = "running"
        job.error = None
        for k in keys[start:]:
            _set_stage(job, k, status="pending", detail="", error=None, started_at=None, finished_at=None)
        db.query(Quiz).filter(Quiz.job_id == job.id).update({Quiz.status: "generating", Quiz.error: None})
        db.commit()
        ctx = copy.deepcopy(job.context or {})
        for key in keys[start:]:
            job.current_stage = key
            _set_stage(job, key, status="running", started_at=utcnow().isoformat())
            db.commit()
            try:
                if job.fail_stage == key and not ctx.get("simulated_done"):
                    ctx["simulated_done"] = True
                    job.context = copy.deepcopy(ctx)
                    raise SimulatedFailure(
                        f"Имитация сбоя на этапе «{STAGE_LABELS[key]}» (режим проверки ошибок). Нажмите «Повторить»."
                    )
                detail = await STAGE_FUNCS[key](db, job, ctx)
                job.context = copy.deepcopy(ctx)
                _set_stage(job, key, status="done", detail=detail, finished_at=utcnow().isoformat())
                db.commit()
            except Exception as e:  # noqa: BLE001 — every failure must be shown in the UI
                db.rollback()
                job = db.get(GenerationJob, job_id)
                msg = e.message if isinstance(e, SourceError) else str(e)
                if isinstance(e, SourceError):
                    msg = f"{e.service}: {e.message}"
                elif not isinstance(e, StageError):
                    log.exception("stage %s failed", key)
                    msg = f"{type(e).__name__}: {e}"
                if isinstance(e, SimulatedFailure):
                    job.context = {**(job.context or {}), "simulated_done": True}
                _set_stage(job, key, status="error", error=msg, finished_at=utcnow().isoformat())
                job.status = "error"
                job.error = f"Этап «{STAGE_LABELS[key]}» не завершён: {msg}"
                db.query(Quiz).filter(Quiz.job_id == job.id, Quiz.status == "generating").update(
                    {Quiz.status: "error", Quiz.error: job.error})
                db.commit()
                return
        job.status = "done"
        job.current_stage = None
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------- helpers
def load_material(db: Session, topic: Topic, source_ids: list[int] | None = None) -> Material:
    q = select(Source).where(Source.topic_id == topic.id)
    q = q.where(Source.id.in_(source_ids)) if source_ids else q.where(Source.stale.is_(False))
    rows = list(db.scalars(q.order_by(Source.position)))
    return Material(topic.title, [Mat.from_row(s) for s in rows], lang=topic.lang)


# ---------------------------------------------------------------- stages
async def stage_materials(db: Session, job: GenerationJob, ctx: dict) -> str:
    topic = db.get(Topic, job.topic_id)
    sources, warning = await ensure_materials(db, topic, force=bool(ctx.get("force_refresh")))
    if not any(s.kind in ("summary", "section") for s in sources):
        raise StageError("В статье нет текста для вопросов")
    ctx["source_ids"] = [s.id for s in sources]
    c = Counter(s.kind for s in sources)
    detail = (f"Аннотация: {c.get('summary', 0)}, разделов: {c.get('section', 0)}, "
              f"Wikidata: {'есть' if c.get('wikidata') else 'нет'}, изображений Commons: {c.get('image', 0)}, "
              f"похожих статей: {c.get('related', 0)}")
    data_src = {s.data_source for s in sources}
    if "cache" in data_src:
        detail += " · из сохранённого снимка"
    if warning:
        detail += f" · {warning}"
    return detail


async def stage_facts(db: Session, job: GenerationJob, ctx: dict) -> str:
    topic = db.get(Topic, job.topic_id)
    mat = load_material(db, topic, ctx.get("source_ids"))
    facts = extract_facts(mat)
    if len(facts) < 5:
        raise StageError(f"Найдено слишком мало фактов ({len(facts)}) — статья слишком короткая для викторины")
    ctx["facts"] = facts
    st = fact_stats(facts)
    return f"Фактов: {len(facts)} — " + ", ".join(f"{FACT_TYPE_LABELS.get(k, k)}: {v}" for k, v in st.items())


async def stage_questions(db: Session, job: GenerationJob, ctx: dict) -> str:
    topic = db.get(Topic, job.topic_id)
    mat = load_material(db, topic, ctx.get("source_ids"))
    rule = generate_candidates(mat, ctx["facts"], seed=job.id)
    if job.generator == "llm":
        llm_cands, llm_errors = await generate_llm_candidates(mat)
        if not llm_cands:
            raise StageError("LLM не вернул ни одного вопроса: " + "; ".join(llm_errors[:3]))
        cands = llm_cands + rule
        ctx["llm_errors"] = llm_errors[:20]
        extra = f" (LLM: {len(llm_cands)}, правила: {len(rule)} — изображения и резерв)"
    else:
        cands = rule
        extra = ""
    ctx["candidates"] = cands
    c = Counter(x["mechanic"] for x in cands)
    return f"Кандидатов: {len(cands)}{extra} — выбор ответа {c.get('mcq', 0)}, по картинке {c.get('image', 0)}, " \
           f"правда/вымысел {c.get('truefalse', 0)}, хронология {c.get('ordering', 0)}"


async def stage_validation(db: Session, job: GenerationJob, ctx: dict) -> str:
    topic = db.get(Topic, job.topic_id)
    mat = load_material(db, topic, ctx.get("source_ids"))
    valid, rejected = [], []
    reasons: Counter = Counter()
    cands = dedupe(ctx.get("candidates", []))
    for c in cands:
        _, errors, warnings = check_content(c, mat.by_id)
        if errors:
            rejected.append({"prompt": c["prompt"][:140], "errors": errors, "origin": c["tags"].get("origin")})
            reasons[errors[0].split(":")[0]] += 1
        else:
            valid.append({**c, "warnings": warnings})
    if not valid:
        raise StageError("Ни один вопрос не прошёл проверку: " + "; ".join(f"{k} ({v})" for k, v in reasons.most_common(3)))
    ctx["valid"] = valid
    ctx["rejected"] = rejected[:60]
    detail = f"Прошли проверку: {len(valid)} из {len(cands)}"
    if rejected:
        detail += " · отклонено: " + ", ".join(f"{k} — {v}" for k, v in reasons.most_common(3))
    return detail


async def _check_url(client, url: str) -> bool:
    try:
        r = await client.head(url)
        if r.status_code == 405:
            r = await client.get(url, headers={"Range": "bytes=0-0"})
        return r.status_code < 400
    except Exception:  # noqa: BLE001
        return False


async def stage_media(db: Session, job: GenerationJob, ctx: dict) -> str:
    valid = ctx.get("valid", [])
    ids = {c["image_source_id"] for c in valid if c.get("image_source_id")}
    ids |= {o["image_source_id"] for c in valid for o in c.get("options", []) if o.get("image_source_id")}
    if not ids:
        return "Вопросов с изображениями нет"
    rows = {s.id: s for s in db.scalars(select(Source).where(Source.id.in_(ids)))}
    if settings.data_mode == "offline" or ctx.get("skip_media_check"):
        ctx["broken_images"] = []
        return f"Изображений: {len(ids)} · проверка ссылок пропущена (офлайн-режим / демо-данные)"
    async with make_client(timeout=10) as client:
        sem = asyncio.Semaphore(6)

        async def check(sid: int) -> tuple[int, bool]:
            async with sem:
                return sid, await _check_url(client, (rows[sid].meta or {}).get("thumb_url", ""))

        results = await asyncio.gather(*(check(i) for i in ids if i in rows))
    broken = [sid for sid, ok in results if not ok]
    if results and len(broken) == len(results):
        raise StageError(f"Не загрузилось ни одно из {len(results)} изображений (Wikimedia недоступна?)")
    if broken:
        bset = set(broken)
        ctx["valid"] = [c for c in valid if c.get("image_source_id") not in bset
                        and not any(o.get("image_source_id") in bset for o in c.get("options", []))]
    ctx["broken_images"] = broken
    return f"Проверено изображений: {len(results)} · доступно {len(results) - len(broken)}" + (
        f" · недоступно {len(broken)} (вопросы с ними исключены)" if broken else "")


async def stage_assemble(db: Session, job: GenerationJob, ctx: dict) -> str:
    params = adaptation.get_params(db)
    groups, alog = assemble(ctx.get("valid", []), params, seed=job.id, generator=job.generator)
    quizzes = list(db.scalars(select(Quiz).where(Quiz.job_id == job.id)))
    ok, failed = 0, 0
    for quiz in quizzes:
        for q in list(quiz.questions):  # idempotent retry
            db.delete(q)
        db.flush()
        chosen = groups.get(quiz.kind, [])
        spec = SPEC_BY_KIND[quiz.kind]
        if len(chosen) < MIN_QUESTIONS:
            quiz.status = "error"
            quiz.error = (f"Этап «Сборка опросников»: недостаточно материала для механики — найдено {len(chosen)} "
                          f"подходящих вопросов, нужно минимум {MIN_QUESTIONS}. Попробуйте другую тему или ИИ-генератор.")
            failed += 1
            continue
        for pos, c in enumerate(chosen):
            kind = c["tags"].get("source_kind", "section")
            init_w = adaptation.initial_question_weight(params, c["mechanic"], kind)
            tags = {**c["tags"], "initial_weight": init_w}
            origin = c["tags"].get("origin", "rule")
            content = {k: c.get(k) for k in ("mechanic", "prompt", "options", "answer", "explanation",
                                              "support_snippet", "source_ids", "image_source_id", "difficulty")}
            q = Question(quiz_id=quiz.id, position=pos, mechanic=c["mechanic"], prompt=c["prompt"],
                         options=c["options"], answer=c["answer"], explanation=c.get("explanation", ""),
                         support_snippet=c["support_snippet"], source_ids=c["source_ids"],
                         image_source_id=c.get("image_source_id"), tags=tags, warnings=c.get("warnings", []),
                         base_difficulty=c["difficulty"], rating=initial_rating(c["difficulty"]), weight=init_w,
                         status="draft", origin=origin, version=1)
            db.add(q)
            db.flush()
            db.add(QuestionRevision(question_id=q.id, version=1, status="current", author=f"generator:{origin}",
                                    content=content, warnings=c.get("warnings", []), note="Создано генератором"))
        quiz.subtopic = subtopic_for(quiz.kind, chosen)
        if quiz.kind == "expert":
            # name it after the deepest part of the article it uses (not the summary / introduction)
            text_secs = Counter(c["tags"].get("section") for c in chosen
                                if c["tags"].get("source_kind") == "section" and c["tags"].get("section"))
            if not text_secs:
                text_secs = Counter(c["tags"].get("section") for c in chosen
                                    if c["tags"].get("source_kind") == "lead" and c["tags"].get("section"))
            if text_secs:
                quiz.title = "Эксперт: " + text_secs.most_common(1)[0][0].split("→")[-1].strip()[:60]
        quiz.questions_per_play = min(spec["per_play"], len(chosen))
        quiz.status = "draft"
        quiz.error = None
        ok += 1
    job.log = alog
    if ok == 0:
        raise StageError("Не удалось собрать ни одного опросника — слишком мало проверенных вопросов")
    db.commit()
    return f"Опросников собрано: {ok} из {len(quizzes)}" + (f" · {failed} с ошибкой (мало материала)" if failed else "")


STAGE_FUNCS = {
    "materials": stage_materials,
    "facts": stage_facts,
    "questions": stage_questions,
    "validation": stage_validation,
    "media": stage_media,
    "assemble": stage_assemble,
}
