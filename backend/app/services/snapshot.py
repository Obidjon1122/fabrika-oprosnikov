"""Offline snapshot of real data (topics + materials), committed to the repo in app/seed/.

Created by scripts/make_snapshot.py from live APIs; used when DATA_MODE=offline or when the
network is unavailable in DATA_MODE=auto.
"""
import json
from functools import lru_cache
from pathlib import Path

from ..config import settings


@lru_cache(maxsize=1)
def load_snapshot() -> dict:
    p = Path(settings.snapshot_path)
    if not p.exists():
        return {}
    return json.loads(p.read_text("utf-8"))


def snapshot_topics() -> list[dict]:
    return load_snapshot().get("topics", [])


def snapshot_materials(title: str) -> list[dict] | None:
    return load_snapshot().get("materials", {}).get(title)


def snapshot_info() -> dict:
    s = load_snapshot()
    return {"created_at": s.get("created_at"), "pageviews_date": s.get("pageviews_date"), "lang": s.get("lang")}
