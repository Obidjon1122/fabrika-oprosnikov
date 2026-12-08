"""Player API: players, play sessions, answers (scoring + adaptation)."""
import random
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adaptation, scoring
from ..db import get_db
from ..errors import api_error
from ..models import Answer, Play, Player, Question, Quiz, Source, utcnow
from ..serialize import answer_text, question_public, source_dict

router = APIRouter(prefix="/api", tags=["play"])


class PlayerIn(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    name: str = Field(default="Игрок", max_length=100)


def _player_dict(p: Player) -> dict:
    lvl = adaptation.level_of(p.rating)
    return {"id": p.id, "name": p.name, "rating": round(p.rating, 1), "level": lvl,
            "level_label": adaptation.LEVEL_LABELS[lvl], "games": p.games, "answers": p.answers}


@router.post("/players")
def upsert_player(body: PlayerIn, db: Session = Depends(get_db)):
    pid = body.id or uuid.uuid4().hex
    p = db.get(Player, pid)
    params = adaptation.get_params(db)
    if p is None:
        p = Player(id=pid, name=body.name.strip() or "Игрок", rating=params["player.default_rating"])
        db.add(p)
    elif body.name and body.name != p.name:
        p.name = body.name.strip() or p.name
    db.commit()
    return _player_dict(p)


@router.get("/players/{pid}")
def get_player(pid: str, db: Session = Depends(get_db)):
    p = db.get(Player, pid)
    if p is None:
        raise api_error(404, "Игрок не найден")
    return _player_dict(p)


@router.post("/players/{pid}/reset")
def reset_player(pid: str, db: Session = Depends(get_db)):
    p = db.get(Player, pid)
    if p is None:
        raise api_error(404, "Игрок не найден")
    params = adaptation.get_params(db)
    old = p.rating
    p.rating = params["player.default_rating"]
    adaptation.log_event(db, "reset", f"player:{p.id[:8]}", f"player:{p.id}", f"Рейтинг игрока «{p.name}»", old, p.rating,
                         "Игрок сбросил свой уровень сложности")
    db.commit()
    return _player_dict(p)


def _sources_for(db: Session, q: Question) -> dict[int, Source]:
    ids = set(q.source_ids or [])
    if q.image_source_id:
        ids.add(q.image_source_id)
    ids.update(o["image_source_id"] for o in q.options if o.get("image_source_id"))
    return {s.id: s for s in db.scalars(select(Source).where(Source.id.in_(ids)))} if ids else {}


def _shuffled_order(q: Question, rng: random.Random) -> list[str]:
    ids = [o["id"] for o in q.options]
    if q.mechanic != "ordering":
        return ids
    for _ in range(10):
        rng.shuffle(ids)
        if ids != list(q.answer):
            break
    return ids


def _present(db: Session, play: Play, q: Question, reason: str) -> dict:
    rng = random.Random(f"{play.id}:{q.id}")
    order = _shuffled_order(q, rng)
    play.current_question_id = q.id
    play.current_reason = reason
    play.current_order = order
    return {"question": question_public(q, _sources_for(db, q), order), "reason": reason,
            "position": play.answered + 1, "total": play.total}


def _play_state(play: Play) -> dict:
    return {"id": play.id, "quiz_id": play.quiz_id, "status": play.status, "preview": play.preview, "total": play.total,
            "answered": play.answered, "score": play.score, "streak": play.streak, "max_streak": play.max_streak,
            "correct": round(play.correct, 2), "rating_start": play.rating_start, "rating_end": play.rating_end}


def edited_unseen(db: Session, player_id: str, questions: list[Question]) -> set[int]:
    """Questions changed by the editor (version > 1) that this player has not answered in that version."""
    edited = {q.id: q.version for q in questions if q.version > 1}
    if not edited:
        return set()
    rows = db.execute(
        select(Answer.question_id, Answer.question_version).join(Play, Play.id == Answer.play_id)
        .where(Play.player_id == player_id, Answer.question_id.in_(list(edited)))
    )
    seen = {(qid, ver) for qid, ver in rows}
    return {qid for qid, v in edited.items() if (qid, v) not in seen}


class StartIn(BaseModel):
    quiz_id: int
    player_id: str
    preview: bool = False


@router.post("/play/start")
def start(body: StartIn, db: Session = Depends(get_db)):
    quiz = db.get(Quiz, body.quiz_id)
    if quiz is None:
        raise api_error(404, "Опросник не найден")
    if quiz.status != "ready" and not body.preview:
        raise api_error(409, "Опросник ещё не готов к публикации — откройте предпросмотр из редактора", stage=quiz.status)
    if quiz.status in ("generating", "error"):
        raise api_error(409, "Опросник ещё не собран", stage=quiz.status)
    player = db.get(Player, body.player_id)
    if player is None:
        raise api_error(404, "Игрок не найден — обновите страницу")
    enabled = [q for q in quiz.questions if q.enabled]
    if not enabled:
        raise api_error(409, "В опроснике нет включённых вопросов", stage="editing")
    total = min(quiz.questions_per_play, len(enabled))
    play = Play(quiz_id=quiz.id, player_id=player.id, preview=body.preview, total=total, rating_start=player.rating)
    db.add(play)
    db.flush()
    params = adaptation.get_params(db)
    q, reason = adaptation.pick_next(enabled, player.rating, params, set(), random.Random(play.id),
                                     priority=edited_unseen(db, player.id, enabled))
    payload = _present(db, play, q, reason)
    db.commit()
    return {"play": _play_state(play), "quiz": {"id": quiz.id, "title": quiz.title, "mechanic": quiz.mechanic,
                                                 "topic_title": quiz.topic.title, "description": quiz.description},
            "player": _player_dict(player), **payload}


class AnswerIn(BaseModel):
    question_id: int
    response: Any = None
    time_ms: int = Field(default=0, ge=0)
    skipped: bool = False


def _feedback_sources(db: Session, q: Question) -> list[dict]:
    srcs = _sources_for(db, q)
    out = []
    for sid in (q.source_ids or []):
        if sid in srcs:
            d = source_dict(srcs[sid], full_text=False)
            out.append(d)
    if q.image_source_id and q.image_source_id in srcs and q.image_source_id not in (q.source_ids or []):
        out.append(source_dict(srcs[q.image_source_id], full_text=False))
    return out


@router.post("/play/{play_id}/answer")
def answer(play_id: int, body: AnswerIn, db: Session = Depends(get_db)):
    play = db.get(Play, play_id)
    if play is None:
        raise api_error(404, "Игра не найдена")
    if play.status != "active":
        raise api_error(409, "Игра уже завершена")
    if body.question_id != play.current_question_id:
        raise api_error(409, "Это не текущий вопрос (страница устарела?)")
    q = db.get(Question, body.question_id)
    player = db.get(Player, play.player_id)
    params = adaptation.get_params(db)
    limit_ms = scoring.TIME_LIMITS_S.get(q.mechanic, 20) * 1000
    time_ms = min(body.time_ms, limit_ms + 5000)
    level = adaptation.level_of(q.rating)
    partial = 0.0 if body.skipped else scoring.check_answer(q.mechanic, q.answer, body.response)
    pts = scoring.compute_points(q.mechanic, level, partial, time_ms, play.streak, skipped=body.skipped)
    if pts["skipped"] or pts["timed_out"]:
        partial = 0.0
        if body.skipped and not play.preview:
            q.skips += 1
    upd = adaptation.apply_answer(db, player, q, partial, time_ms, limit_ms, body.skipped, params,
                                  preview=play.preview)
    db.add(Answer(play_id=play.id, question_id=q.id, question_version=q.version, response=body.response,
                  skipped=body.skipped, partial=partial, is_correct=pts["is_correct"], points=pts["points"],
                  breakdown=pts, time_ms=time_ms, reason=play.current_reason,
                  player_rating_before=upd["player_before"], player_rating_after=upd["player_after"],
                  question_rating_before=upd["question_before"], question_rating_after=upd["question_after"]))
    play.answered += 1
    play.score += pts["points"]
    play.max_score += scoring.max_points(q.mechanic, level)
    play.correct += partial
    play.streak = pts["new_streak"]
    play.max_streak = max(play.max_streak, play.streak)
    play.asked = [*play.asked, q.id]

    feedback = {
        "question_id": q.id, "is_correct": pts["is_correct"], "partial": pts["partial"], "points": pts,
        "correct_answer": q.answer, "correct_text": answer_text(q), "your_response": body.response,
        "explanation": q.explanation, "support_snippet": q.support_snippet, "sources": _feedback_sources(db, q),
        "rating": {"before": round(upd["player_before"], 1), "after": round(upd["player_after"], 1),
                   "delta": round(upd["player_after"] - upd["player_before"], 1), "applied": upd["applied"],
                   "expected": upd["expected"], "time_note": upd["time_note"]},
        "question_rating": {"before": round(upd["question_before"], 1), "after": round(upd["question_after"], 1)},
    }
    result = {"feedback": feedback}
    enabled = [x for x in play_quiz_questions(db, play) if x.enabled]
    if play.answered >= play.total:
        play.status = "finished"
        play.finished_at = utcnow()
        play.rating_end = player.rating
        play.current_question_id = None
        if not play.preview:
            player.games += 1
        result["finished"] = True
    else:
        nq, reason = adaptation.pick_next(enabled, player.rating, params, set(play.asked),
                                          random.Random(f"{play.id}:{play.answered}"),
                                          priority=edited_unseen(db, player.id, enabled))
        if nq is None:
            play.status = "finished"
            play.finished_at = utcnow()
            play.rating_end = player.rating
            result["finished"] = True
        else:
            result["next"] = _present(db, play, nq, reason)
            result["finished"] = False
    db.commit()
    result["play"] = _play_state(play)
    result["player"] = _player_dict(player)
    return result


def play_quiz_questions(db: Session, play: Play) -> list[Question]:
    return list(db.scalars(select(Question).where(Question.quiz_id == play.quiz_id).order_by(Question.position)))


@router.get("/play/{play_id}")
def get_play(play_id: int, db: Session = Depends(get_db)):
    play = db.get(Play, play_id)
    if play is None:
        raise api_error(404, "Игра не найдена")
    quiz = db.get(Quiz, play.quiz_id)
    player = db.get(Player, play.player_id)
    accuracy = play.correct / play.answered if play.answered else 0.0
    title, text = scoring.grade(accuracy)
    answers = []
    for a in play.answers_rel:
        q = db.get(Question, a.question_id)
        srcs = _sources_for(db, q)
        answers.append({
            "question_id": q.id, "prompt": q.prompt, "mechanic": q.mechanic, "version_played": a.question_version,
            "current_version": q.version, "response": a.response, "skipped": a.skipped, "is_correct": a.is_correct,
            "partial": a.partial, "points": a.points, "breakdown": a.breakdown, "time_ms": a.time_ms,
            "correct_text": answer_text(q), "explanation": q.explanation, "support_snippet": q.support_snippet,
            "options": [{"id": o["id"], "text": o.get("text", "")} for o in q.options],
            "image": question_public(q, srcs)["image"], "sources": _feedback_sources(db, q), "reason": a.reason,
            "rating_before": a.player_rating_before, "rating_after": a.player_rating_after,
        })
    pending = None
    if play.status == "active" and play.current_question_id:
        cq = db.get(Question, play.current_question_id)
        pending = {"question": question_public(cq, _sources_for(db, cq), play.current_order or None),
                   "reason": play.current_reason, "position": play.answered + 1, "total": play.total}
    return {
        "play": _play_state(play), "quiz": {"id": quiz.id, "title": quiz.title, "topic_title": quiz.topic.title,
                                            "mechanic": quiz.mechanic, "description": quiz.description},
        "player": _player_dict(player), "answers": answers, "accuracy": round(accuracy, 3),
        "max_score": play.max_score, "grade": {"title": title, "text": text}, "current": pending,
    }
