"""Generation job with fault injection: failure is shown at the right stage; retry resumes and finishes."""
import asyncio

from app.generation.pipeline import create_job, run_job
from app.models import GenerationJob, Quiz, Topic
from app.services.snapshot import load_snapshot
from app.services.topics import load_snapshot_topics


def test_failed_stage_then_retry(db):
    load_snapshot_topics(db)
    title = list(load_snapshot()["materials"].keys())[0]
    topic = db.query(Topic).filter_by(title=title).one()
    job = create_job(db, topic, fail_stage="validation")
    asyncio.run(run_job(job.id))
    db.expire_all()
    job = db.get(GenerationJob, job.id)
    assert job.status == "error"
    st = {s["key"]: s["status"] for s in job.stages}
    assert st["materials"] == st["facts"] == st["questions"] == "done"
    assert st["validation"] == "error" and st["assemble"] == "pending"
    assert "Проверка вопросов" in job.error
    quizzes = db.query(Quiz).filter(Quiz.job_id == job.id).all()
    assert len(quizzes) == 5 and all(q.status == "error" and "Проверка вопросов" in q.error for q in quizzes)

    asyncio.run(run_job(job.id, from_stage="validation"))  # = POST /api/jobs/{id}/retry
    db.expire_all()
    job = db.get(GenerationJob, job.id)
    assert job.status == "done", job.error
    assert all(s["status"] == "done" for s in job.stages)
    quizzes = db.query(Quiz).filter(Quiz.job_id == job.id).all()
    assert sum(q.status == "draft" for q in quizzes) >= 4
    for q in quizzes:
        for x in q.questions:
            assert x.source_ids and x.support_snippet and x.revisions[0].status == "current"


def test_job_interrupted_by_restart_can_be_retried(db):
    from app.generation.pipeline import recover_interrupted_jobs

    topic = Topic(lang="ru", title="Прерванная генерация", page_url="x")
    db.add(topic)
    db.flush()
    job = create_job(db, topic, generator="rule")
    job.status, job.current_stage = "running", "questions"
    db.commit()
    assert recover_interrupted_jobs(db) == 1
    db.refresh(job)
    assert job.status == "error" and "Генерация вопросов" in job.error and "перезапущен" in job.error
    stage = next(s for s in job.stages if s["key"] == "questions")
    assert stage["status"] == "error"
    quizzes = db.query(Quiz).filter(Quiz.job_id == job.id).all()
    assert len(quizzes) == 5 and all(q.status == "error" for q in quizzes)
    assert recover_interrupted_jobs(db) == 0  # nothing left to recover
