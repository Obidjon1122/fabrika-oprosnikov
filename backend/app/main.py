"""FastAPI application: API under /api, built frontend (frontend/dist) served at /."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import adaptation
from .config import settings
from .db import SessionLocal, init_db
from .models import Quiz
from .routers import adaptation as adaptation_router
from .routers import editor, play, topics
from .services.snapshot import snapshot_info

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


async def seed_demo() -> None:
    """First start on an empty DB: build quizzes for the first topic of the offline snapshot so the
    player view is not empty. Uses only the committed snapshot (no network)."""
    from .generation.pipeline import create_job, run_job
    from .services import topics as topics_service
    from .services.materials import store_materials
    from .services.snapshot import load_snapshot

    db = SessionLocal()
    try:
        if db.scalar(select(Quiz.id).limit(1)):
            return
        snap = load_snapshot()
        titles = list((snap.get("materials") or {}).keys())
        if not titles:
            return
        topics_service.load_snapshot_topics(db)
        from .models import Topic

        topic = db.scalar(select(Topic).where(Topic.title == titles[0]))
        if topic is None:
            return
        store_materials(db, topic, snap["materials"][titles[0]], "cache")
        job = create_job(db, topic, generator="rule")
        job.context = {"skip_media_check": True}  # start-up must work offline
        db.commit()
        await run_job(job.id)
        db.expire_all()
        for q in db.scalars(select(Quiz).where(Quiz.job_id == job.id, Quiz.status == "draft")):
            q.status = "ready"
            for x in q.questions:
                x.status = "approved"
        db.commit()
        # the first /api/topics request shows the snapshot at once and loads live data in the background
        topics_service.mark_needs_refresh(db)
        log.info("demo quizzes created for %s", topic.title)
    except Exception:  # noqa: BLE001 — demo seed must never block start-up
        log.exception("demo seed failed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        adaptation.ensure_params(db)
        from .generation.pipeline import recover_interrupted_jobs

        if n := recover_interrupted_jobs(db):
            log.warning("%d generation job(s) were interrupted by a restart and marked as failed", n)
    finally:
        db.close()
    if settings.seed_demo:
        await seed_demo()
    yield


app = FastAPI(title="Фабрика опросников", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(topics.router)
app.include_router(editor.router)
app.include_router(play.router)
app.include_router(adaptation_router.router)


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "data_mode": settings.data_mode,
        "wiki_lang": settings.wiki_lang,
        "llm_provider": settings.resolved_llm_provider,
        "snapshot": snapshot_info(),
    }


@app.exception_handler(Exception)
async def unhandled(_request: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": {"message": f"Внутренняя ошибка: {type(exc).__name__}: {exc}",
                                                             "stage": None}})


_static = Path(settings.static_dir)
if _static.is_dir() and (_static / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": {"message": "Not found"}})
        f = _static / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(_static / "index.html")
