"""Database models.

Traceability chain: Topic -> Source (materials) -> Question.source_ids / support_snippet.
Editorial states: Quiz.status (generating/draft/ready/error), Question.status (draft/approved),
QuestionRevision (history + AI drafts that wait for editor review).
Adaptation: AdaptationParam (global weights), Player.rating / Question.rating+weight,
AdaptationEvent (what data changed which parameter).
"""
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class KV(Base):
    """Small key/value store for app state (e.g. last topics fetch metadata)."""

    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Topic(Base):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("lang", "title"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    lang: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    extract: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    page_url: Mapped[str] = mapped_column(String(1000))
    wikibase_item: Mapped[str | None] = mapped_column(String(32), nullable=True)

    rank: Mapped[int] = mapped_column(Integer, default=0)
    views_1d: Mapped[int] = mapped_column(Integer, default=0)
    views_7d_avg: Mapped[float] = mapped_column(Float, default=0.0)
    # True when some days of the previous week were estimated from the daily top-1000 threshold
    # (the article was not in the top that day and the per-article API was rate-limited)
    views_7d_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    growth: Mapped[float] = mapped_column(Float, default=1.0)
    trend: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    components: Mapped[dict] = mapped_column(JSON, default=dict)
    pageviews_date: Mapped[str] = mapped_column(String(10), default="")
    data_source: Mapped[str] = mapped_column(String(16), default="live")  # live | cache
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    sources: Mapped[list["Source"]] = relationship(back_populates="topic", cascade="all, delete-orphan")
    quizzes: Mapped[list["Quiz"]] = relationship(back_populates="topic", cascade="all, delete-orphan")


class Source(Base):
    """One piece of material: article section, summary, Wikidata facts, Commons image, related article."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # summary | section | wikidata | image | related
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1500))
    text: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    position: Mapped[int] = mapped_column(Integer, default=0)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    data_source: Mapped[str] = mapped_column(String(16), default="live")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    topic: Mapped[Topic] = relationship(back_populates="sources")


class GenerationJob(Base):
    __tablename__ = "generation_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|running|done|error
    current_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stages: Mapped[list] = mapped_column(JSON, default=list)
    generator: Mapped[str] = mapped_column(String(16), default="rule")  # rule | llm
    fail_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    log: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Quiz(Base):
    __tablename__ = "quizzes"

    id: Mapped[int] = mapped_column(primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("generation_jobs.id", ondelete="SET NULL"), nullable=True)
    slot: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(32))  # basics | picture | truefalse | timeline | expert
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    mechanic: Mapped[str] = mapped_column(String(16))  # mcq | image | truefalse | ordering | mixed
    difficulty: Mapped[str] = mapped_column(String(16), default="medium")
    subtopic: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(16), default="generating")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    questions_per_play: Mapped[int] = mapped_column(Integer, default=5)
    generator: Mapped[str] = mapped_column(String(16), default="rule")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    topic: Mapped[Topic] = relationship(back_populates="quizzes")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan", order_by="Question.position"
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    mechanic: Mapped[str] = mapped_column(String(16))
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[Any] = mapped_column(JSON)
    explanation: Mapped[str] = mapped_column(Text, default="")
    support_snippet: Mapped[str] = mapped_column(Text, default="")
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    image_source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)

    base_difficulty: Mapped[int] = mapped_column(Integer, default=2)
    rating: Mapped[float] = mapped_column(Float, default=1000.0)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | approved
    origin: Mapped[str] = mapped_column(String(16), default="rule")  # rule | llm | editor
    version: Mapped[int] = mapped_column(Integer, default=1)

    attempts: Mapped[int] = mapped_column(Integer, default=0)
    correct_sum: Mapped[float] = mapped_column(Float, default=0.0)
    skips: Mapped[int] = mapped_column(Integer, default=0)
    total_time_ms: Mapped[int] = mapped_column(Integer, default=0)
    thumbs_up: Mapped[int] = mapped_column(Integer, default=0)
    thumbs_down: Mapped[int] = mapped_column(Integer, default=0)
    edits: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    quiz: Mapped[Quiz] = relationship(back_populates="questions")
    revisions: Mapped[list["QuestionRevision"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="QuestionRevision.id"
    )


class QuestionRevision(Base):
    """Every version of a question. status: current | superseded | pending (AI draft) | rejected."""

    __tablename__ = "question_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    author: Mapped[str] = mapped_column(String(32))  # generator:rule | generator:llm | editor
    content: Mapped[dict] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    question: Mapped[Question] = relationship(back_populates="revisions")


class Player(Base):
    __tablename__ = "players"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), default="Игрок")
    rating: Mapped[float] = mapped_column(Float, default=1000.0)
    games: Mapped[int] = mapped_column(Integer, default=0)
    answers: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Play(Base):
    __tablename__ = "plays"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"), index=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"), index=True)
    preview: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | finished
    total: Mapped[int] = mapped_column(Integer, default=0)
    answered: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[int] = mapped_column(Integer, default=0)
    max_score: Mapped[int] = mapped_column(Integer, default=0)
    correct: Mapped[float] = mapped_column(Float, default=0.0)
    streak: Mapped[int] = mapped_column(Integer, default=0)
    max_streak: Mapped[int] = mapped_column(Integer, default=0)
    rating_start: Mapped[float] = mapped_column(Float, default=1000.0)
    rating_end: Mapped[float | None] = mapped_column(Float, nullable=True)
    asked: Mapped[list] = mapped_column(JSON, default=list)
    current_question_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_reason: Mapped[str] = mapped_column(Text, default="")
    current_order: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    answers_rel: Mapped[list["Answer"]] = relationship(
        back_populates="play", cascade="all, delete-orphan", order_by="Answer.id"
    )


class Answer(Base):
    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    play_id: Mapped[int] = mapped_column(ForeignKey("plays.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    question_version: Mapped[int] = mapped_column(Integer, default=1)
    response: Mapped[Any] = mapped_column(JSON, nullable=True)
    skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    partial: Mapped[float] = mapped_column(Float, default=0.0)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    points: Mapped[int] = mapped_column(Integer, default=0)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    time_ms: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(Text, default="")
    player_rating_before: Mapped[float] = mapped_column(Float, default=1000.0)
    player_rating_after: Mapped[float] = mapped_column(Float, default=1000.0)
    question_rating_before: Mapped[float] = mapped_column(Float, default=1000.0)
    question_rating_after: Mapped[float] = mapped_column(Float, default=1000.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    play: Mapped[Play] = relationship(back_populates="answers_rel")


class AdaptationParam(Base):
    __tablename__ = "adaptation_params"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    group: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[float] = mapped_column(Float)
    default: Mapped[float] = mapped_column(Float)
    min_value: Mapped[float] = mapped_column(Float)
    max_value: Mapped[float] = mapped_column(Float)
    adaptive: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AdaptationEvent(Base):
    __tablename__ = "adaptation_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    signal: Mapped[str] = mapped_column(String(32))  # answer | skip | editor_vote | editor_edit | topic_pick | topic_dismiss | reset
    actor: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(120))
    target_label: Mapped[str] = mapped_column(String(300), default="")
    old_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    new_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[dict] = mapped_column(JSON, default=dict)
