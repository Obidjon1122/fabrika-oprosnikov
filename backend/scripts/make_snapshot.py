"""Create the offline snapshot (backend/app/seed/snapshot.json) from LIVE APIs.

    cd backend && .venv/bin/python -m scripts.make_snapshot --materials 6

Topics: Wikimedia Pageviews top + Google Trends; materials (Wikipedia/Wikidata/Commons) for the
first N topics. The snapshot is used when DATA_MODE=offline or when the network is down.
"""
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.services.materials import collect_materials
from app.services.topics import fetch_live_topics


async def main(n_materials: int, extra: list[str]) -> None:
    data = await fetch_live_topics(settings.wiki_lang, settings.trends_geo, settings.topics_limit)
    topics = data["topics"]
    titles = [t["title"] for t in topics[:n_materials]] + [t for t in extra if t]
    materials = {}
    for title in titles:
        try:
            materials[title] = await collect_materials(settings.wiki_lang, title)
            print(f"materials: {title}: {len(materials[title])} sources")
        except Exception as e:  # noqa: BLE001
            print(f"materials FAILED for {title}: {e}")
    snap = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lang": settings.wiki_lang,
        "pageviews_date": data["pageviews_date"],
        "note": "Real data snapshot: Wikimedia Pageviews, Google Trends RSS, Wikipedia, Wikidata, Wikimedia Commons.",
        "topics": topics,
        "materials": materials,
    }
    out = Path(settings.snapshot_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, ensure_ascii=False, indent=1), "utf-8")
    print(f"saved {out} ({out.stat().st_size // 1024} KB): {len(topics)} topics, {len(materials)} with materials")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--materials", type=int, default=6)
    ap.add_argument("--extra", nargs="*", default=[])
    args = ap.parse_args()
    asyncio.run(main(args.materials, args.extra))
