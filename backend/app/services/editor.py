"""Editorial actions: edit a question, AI/rule regeneration into a draft, approve/reject drafts, quiz status.

Rule: a generator never overwrites the live text of a question. Regeneration creates a *pending*
revision; only the editor's approval makes it current. Editor edits are trusted (reviewed) and become
current immediately — but they are validated too (schema errors block saving, a snippet that is not
found in the source becomes a warning).
"""
import random

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptation
from ..config import settings
from ..errors import api_error
from ..generation.facts import Mat, Material, extract_facts
from ..generation.llm import generate_llm_candidates
from ..generation.rule_based import generate_candidates
from ..generation.validate import check_content
from ..models import Question, QuestionRevision, Quiz, Source, utcnow
from ..sources.http import SourceError
from .materials import current_sources, ensure_materials

CONTENT_KEYS = ("mechanic", "prompt", "options", "answer", "explanation", "support_snippet", "source_ids",
                "image_source_id", "difficulty")


def topic_sources(db: Session, topic_id: int) -> dict[int, Mat]:
    return {s.id: Mat.from_row(s) for s in db.scalars(select(Source).where(Source.topic_id == topic_id))}


def _content_of(q: Question) -> dict:
    return {"mechanic": q.mechanic, "prompt": q.prompt, "options": q.options, "answer": q.answer,
            "explanation": q.explanation, "support_snippet": q.support_snippet, "source_ids": q.source_ids,
            "image_source_id": q.image_source_id, "difficulty": q.base_difficulty}


def _apply_content(q: Question, c: dict) -> None:
    q.prompt = c["prompt"]
    q.options = c.get("options") or []
    q.answer = c["answer"]
    q.explanation = c.get("explanation", "")
    q.support_snippet = c["support_snippet"]
    q.source_ids = c["source_ids"]
    q.image_source_id = c.get("image_source_id")


def edit_question(db: Session, q: Question, data: dict) -> Question:
    quiz = q.quiz
    sources = topic_sources(db, quiz.topic_id)
    content = {**_content_of(q), **{k: v for k, v in data.items() if k in CONTENT_KEYS and v is not None},
               "mechanic": q.mechanic}
    if "image_source_id" in data:
        content["image_source_id"] = data["image_source_id"]
    parsed, errors, warnings = check_content(content, sources, strict_snippet=False)
    if errors:
        raise api_error(422, "Вопрос не сохранён: " + "; ".join(errors), stage="editing", errors=errors)
    clean = parsed.model_dump()
    for r in q.revisions:
        if r.status == "current":
            r.status = "superseded"
    q.version += 1
    q.edits += 1
    # append through the relationship so the loaded q.revisions stays up to date in this session
    q.revisions.append(QuestionRevision(version=q.version, status="current", author="editor", content=clean,
                                        warnings=warnings, note=data.get("note") or "Правка редактора",
                                        reviewed_at=utcnow()))
    _apply_content(q, clean)
    q.warnings = warnings
    q.status = "approved"
    if clean["difficulty"] != q.base_difficulty:
        old = q.rating
        q.base_difficulty = clean["difficulty"]
        q.rating = adaptation.INITIAL_RATING[clean["difficulty"]]
        adaptation.log_event(db, "editor_edit", "editor", f"question:{q.id}", f"Сложность вопроса #{q.id}", old, q.rating,
                             f"Редактор вручную задал сложность «{adaptation.LEVEL_LABELS[clean['difficulty']]}»",
                             {"question_id": q.id})
    adaptation.editor_edit(db, q)
    db.commit()
    return q


async def regenerate_question(db: Session, q: Question, generator: str = "rule") -> QuestionRevision:
    quiz: Quiz = q.quiz
    topic = quiz.topic
    rows = current_sources(db, topic.id)
    if not rows:
        try:
            rows, _ = await ensure_materials(db, topic)
        except SourceError as e:
            raise api_error(502, f"{e.service}: {e.message}", stage="materials") from e
    mat = Material(topic.title, [Mat.from_row(s) for s in rows], lang=topic.lang)
    facts = extract_facts(mat)
    used = {(x.tags or {}).get("fact_key") for x in quiz.questions}
    for x in quiz.questions:
        used.update((x.tags or {}).get("covers", []))
    note = "Черновик перегенерации: ждёт проверки редактора, текущий вопрос не изменён"
    if generator == "auto":  # AI when a key is configured, otherwise the rule-based generator
        generator = "llm" if settings.resolved_llm_provider != "none" and q.mechanic != "image" else "rule"
        fallback = True
    else:
        fallback = False
    cands: list[dict] = []
    if generator == "llm" and q.mechanic != "image":
        try:
            cands, _ = await generate_llm_candidates(mat, need=f"5 вопросов механики {q.mechanic}")
        except SourceError as e:
            if not fallback:
                raise api_error(502, f"{e.service}: {e.message}", stage="questions") from e
            note += f" · ИИ недоступен ({e.service}: {e.message}), вариант создан по правилам"
    sources = topic_sources(db, topic.id)

    def valid_pool(items: list[dict]) -> list[dict]:
        out = []
        for c in items:
            if c["mechanic"] != q.mechanic or c["tags"].get("fact_key") in used:
                continue
            _, errors, warnings = check_content(c, sources)
            if not errors:
                out.append({**c, "warnings": warnings})
        return out

    pool = valid_pool(cands)
    if not pool and (generator == "rule" or fallback):
        if cands:
            note += " · ИИ не дал подходящего проверяемого вопроса, вариант создан по правилам"
        pool = valid_pool(generate_candidates(mat, facts, seed=random.randint(1, 10**6)))
    if not pool:
        raise api_error(422, "Не нашлось нового проверяемого факта для этой механики — отредактируйте вопрос вручную.",
                        stage="questions")
    random.shuffle(pool)
    best = min(pool, key=lambda c: abs(c["difficulty"] - q.base_difficulty))
    for r in q.revisions:
        if r.status == "pending":
            r.status = "rejected"
            r.note = (r.note + " · заменён новым черновиком").strip(" ·")
    content = {k: best.get(k) for k in CONTENT_KEYS}
    content["tags"] = best["tags"]
    rev = QuestionRevision(version=None, status="pending", author=f"generator:{best['tags'].get('origin', generator)}",
                           content=content, warnings=best["warnings"], note=note)
    q.revisions.append(rev)
    db.commit()
    return rev


def approve_revision(db: Session, rev: QuestionRevision) -> Question:
    if rev.status != "pending":
        raise api_error(409, "Черновик уже рассмотрен", stage="editing")
    q = rev.question
    for r in q.revisions:
        if r.status == "current":
            r.status = "superseded"
    c = rev.content
    q.version += 1
    rev.version = q.version
    rev.status = "current"
    rev.reviewed_at = utcnow()
    _apply_content(q, c)
    q.warnings = rev.warnings
    q.status = "approved"
    q.origin = rev.author.split(":", 1)[-1]
    if c.get("tags"):
        q.tags = {**c["tags"], "initial_weight": (q.tags or {}).get("initial_weight", 1.0)}
    if c.get("difficulty") and c["difficulty"] != q.base_difficulty:
        q.base_difficulty = c["difficulty"]
        q.rating = adaptation.INITIAL_RATING[c["difficulty"]]
    db.commit()
    return q


def reject_revision(db: Session, rev: QuestionRevision) -> None:
    if rev.status != "pending":
        raise api_error(409, "Черновик уже рассмотрен", stage="editing")
    rev.status = "rejected"
    rev.reviewed_at = utcnow()
    db.commit()


def readiness_problems(quiz: Quiz) -> list[str]:
    problems = []
    enabled = [q for q in quiz.questions if q.enabled]
    if quiz.status not in ("draft", "ready"):
        problems.append(f"опросник в состоянии «{quiz.status}» — сначала дождитесь окончания генерации")
    if len(enabled) < 3:
        problems.append("включено меньше 3 вопросов")
    if quiz.questions_per_play > len(enabled):
        problems.append(f"за игру показывается {quiz.questions_per_play} вопросов, а включено {len(enabled)}")
    pending = [q.id for q in quiz.questions if any(r.status == "pending" for r in q.revisions)]
    if pending:
        problems.append(f"есть непроверенные черновики ИИ в вопросах {pending}")
    return problems


def set_quiz_status(db: Session, quiz: Quiz, status: str) -> Quiz:
    if status == "ready":
        problems = readiness_problems(quiz)
        if problems:
            raise api_error(422, "Нельзя отметить готовым: " + "; ".join(problems), stage="editing", errors=problems)
        for q in quiz.questions:
            if q.enabled:
                q.status = "approved"
        quiz.status = "ready"
        quiz.ready_at = utcnow()
    elif status == "draft":
        if quiz.status not in ("draft", "ready"):
            raise api_error(409, "Опросник ещё не создан", stage=quiz.status)
        quiz.status = "draft"
        quiz.ready_at = None
    else:
        raise api_error(400, f"Неизвестный статус {status}")
    db.commit()
    return quiz
