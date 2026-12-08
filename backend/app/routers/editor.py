"""Editor API: quizzes, questions, revisions."""
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptation
from ..db import get_db
from ..errors import api_error
from ..models import Question, QuestionRevision, Quiz, Source
from ..serialize import question_editor, quiz_brief, revision_dict, source_dict
from ..services import editor as editor_service

router = APIRouter(prefix="/api", tags=["editor"])


def _quiz(db: Session, quiz_id: int) -> Quiz:
    q = db.get(Quiz, quiz_id)
    if q is None:
        raise api_error(404, "Опросник не найден")
    return q


def _question(db: Session, qid: int) -> Question:
    q = db.get(Question, qid)
    if q is None:
        raise api_error(404, "Вопрос не найден")
    return q


def quiz_detail(db: Session, quiz: Quiz) -> dict:
    ids: set[int] = set()
    for q in quiz.questions:
        ids.update(q.source_ids or [])
        if q.image_source_id:
            ids.add(q.image_source_id)
        ids.update(o["image_source_id"] for o in q.options if o.get("image_source_id"))
        for r in q.revisions:
            if r.status == "pending":
                ids.update(r.content.get("source_ids") or [])
                if r.content.get("image_source_id"):
                    ids.add(r.content["image_source_id"])
                ids.update(o["image_source_id"] for o in r.content.get("options") or [] if o.get("image_source_id"))
    sources = list(db.scalars(select(Source).where(Source.id.in_(ids)))) if ids else []
    images = list(db.scalars(select(Source).where(Source.topic_id == quiz.topic_id, Source.kind == "image",
                                                  Source.stale.is_(False))))
    text_sources = list(db.scalars(select(Source).where(Source.topic_id == quiz.topic_id, Source.stale.is_(False),
                                                        Source.kind.in_(("summary", "section", "wikidata")))
                                   .order_by(Source.position)))
    return {
        "quiz": quiz_brief(quiz),
        "topic": {"id": quiz.topic.id, "title": quiz.topic.title, "page_url": quiz.topic.page_url},
        "questions": [question_editor(q) for q in quiz.questions],
        "sources": {s.id: source_dict(s) for s in sources},
        "available_sources": [{"id": s.id, "kind": s.kind, "title": s.title} for s in text_sources],
        "available_images": [source_dict(s, full_text=False) for s in images],
        "readiness_problems": editor_service.readiness_problems(quiz),
    }


@router.get("/quizzes")
def list_quizzes(status: str | None = None, topic_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Quiz).order_by(Quiz.id.desc())
    if status:
        q = q.where(Quiz.status == status)
    if topic_id:
        q = q.where(Quiz.topic_id == topic_id)
    return {"quizzes": [quiz_brief(x) for x in db.scalars(q)]}


@router.get("/quizzes/{quiz_id}")
def get_quiz(quiz_id: int, db: Session = Depends(get_db)):
    return quiz_detail(db, _quiz(db, quiz_id))


class QuizPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    questions_per_play: int | None = Field(default=None, ge=1, le=30)


@router.patch("/quizzes/{quiz_id}")
def patch_quiz(quiz_id: int, body: QuizPatch, db: Session = Depends(get_db)):
    quiz = _quiz(db, quiz_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(quiz, k, v)
    db.commit()
    return quiz_detail(db, quiz)


class StatusIn(BaseModel):
    status: str


@router.post("/quizzes/{quiz_id}/status")
def set_status(quiz_id: int, body: StatusIn, db: Session = Depends(get_db)):
    quiz = editor_service.set_quiz_status(db, _quiz(db, quiz_id), body.status)
    return quiz_detail(db, quiz)


class QuestionEdit(BaseModel):
    prompt: str | None = None
    options: list[dict] | None = None
    answer: Any = None
    explanation: str | None = None
    support_snippet: str | None = None
    source_ids: list[int] | None = None
    image_source_id: int | None = None
    difficulty: int | None = Field(default=None, ge=1, le=3)
    note: str | None = None


@router.put("/questions/{qid}")
def edit_question(qid: int, body: QuestionEdit, db: Session = Depends(get_db)):
    q = _question(db, qid)
    data = body.model_dump(exclude_unset=True)
    editor_service.edit_question(db, q, data)
    return {"question": question_editor(q), "quiz": quiz_detail(db, q.quiz)}


class VoteIn(BaseModel):
    vote: str  # up | down


@router.post("/questions/{qid}/vote")
def vote(qid: int, body: VoteIn, db: Session = Depends(get_db)):
    if body.vote not in ("up", "down"):
        raise api_error(400, "vote должен быть up или down")
    q = _question(db, qid)
    changes = adaptation.editor_vote(db, q, body.vote)
    db.commit()
    return {"question": question_editor(q), "adaptation": changes}


class EnabledIn(BaseModel):
    enabled: bool


@router.post("/questions/{qid}/enabled")
def set_enabled(qid: int, body: EnabledIn, db: Session = Depends(get_db)):
    q = _question(db, qid)
    q.enabled = body.enabled
    db.commit()
    return {"question": question_editor(q), "quiz": quiz_detail(db, q.quiz)}


class RegenIn(BaseModel):
    generator: str = "auto"  # auto (AI if a key is set, else rules) | rule | llm


@router.post("/questions/{qid}/regenerate")
async def regenerate(qid: int, body: RegenIn, db: Session = Depends(get_db)):
    q = _question(db, qid)
    rev = await editor_service.regenerate_question(db, q, body.generator)
    return {"revision": revision_dict(rev), "quiz": quiz_detail(db, q.quiz)}


@router.get("/questions/{qid}/revisions")
def revisions(qid: int, db: Session = Depends(get_db)):
    q = _question(db, qid)
    return {"revisions": [revision_dict(r) for r in reversed(q.revisions)]}


def _rev(db: Session, rid: int) -> QuestionRevision:
    r = db.get(QuestionRevision, rid)
    if r is None:
        raise api_error(404, "Черновик не найден")
    return r


@router.post("/revisions/{rid}/approve")
def approve(rid: int, db: Session = Depends(get_db)):
    r = _rev(db, rid)
    q = editor_service.approve_revision(db, r)
    return {"question": question_editor(q), "quiz": quiz_detail(db, q.quiz)}


@router.post("/revisions/{rid}/reject")
def reject(rid: int, db: Session = Depends(get_db)):
    r = _rev(db, rid)
    editor_service.reject_revision(db, r)
    return {"quiz": quiz_detail(db, r.question.quiz)}
