"""Refresh tourism summaries incrementally, with a durable position for each source."""

from __future__ import annotations

import asyncio
import logging
import sys
from bisect import bisect_right
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from datetime import timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai.summarizer import Summarizer, create_summarizer_from_settings  # noqa: E402
from app.cache.memory import MemoryCache  # noqa: E402
from app.clients import tourapi_client  # noqa: E402
from app.config import settings  # noqa: E402
from app.repositories.spot_repo import JsonSpotRepository  # noqa: E402
from app.repositories.summary_repo import SummaryRepository  # noqa: E402
from app.services import festival_service  # noqa: E402
from app.services.festival_detail_service import clean_description  # noqa: E402
from app.services.summary_batch_service import process_one  # noqa: E402
from app.util.time import now_kst  # noqa: E402
from scripts.build_spot_summaries import (  # noqa: E402
    QuotaExhausted, RateLimiter, _fetch_overview_with_backoff,
)

logger = logging.getLogger("sumeungil.summary_refresh")
MAX_CONSECUTIVE_FAILURES = 3


def next_ids(ids: Iterable[int], after: int, limit: int) -> list[int]:
    ordered = sorted(set(ids))
    start = bisect_right(ordered, after)
    return (ordered[start:] + ordered[:start])[:limit]


async def model_available() -> bool:
    configured = settings.ollama_model
    if ":" not in configured.rsplit("/", 1)[-1]:
        configured += ":latest"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            response.raise_for_status()
            return any(model.get("name") == configured for model in response.json()["models"])
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning("Cannot check installed summary model: %s", type(exc).__name__)
        return False


async def recently_modified_spots(known_ids: set[int]) -> set[int]:
    since = (now_kst().date() - timedelta(days=3)).strftime("%Y%m%d")
    params = {"showflag": "1", "arrange": "C", "modifiedtime": since}
    changed: set[int] = set()
    async with httpx.AsyncClient(timeout=settings.upstream_timeout_sec) as client:
        for page in range(1, 4):
            items, total = await tourapi_client.fetch_service_page(
                "KorService2/areaBasedSyncList2", params, num_of_rows=100, page_no=page, client=client,
            )
            for item in items:
                content_id = str(item.get("contentid", ""))
                if content_id.isascii() and content_id.isdigit() and len(content_id) <= 15:
                    changed.add(int(content_id))
            if not items or page * 100 >= total:
                break
    return changed & known_ids


async def refresh_source(
    kind: str,
    ids: Iterable[int],
    load_source: Callable[[int], Awaitable[str | None]],
    store: SummaryRepository,
    model: Summarizer,
    positions: dict[str, int],
    *,
    limit: int,
    seconds: int,
    position_key: str | None = None,
) -> Counter[str]:
    outcomes: Counter[str] = Counter()
    consecutive_failures = 0
    key = position_key or kind
    try:
        async with asyncio.timeout(seconds):
            for content_id in next_ids(ids, positions.get(key, 0), limit):
                raw = await load_source(content_id)
                result = await process_one(store, model, kind, content_id, raw, retries=0)
                outcomes[result] += 1
                consecutive_failures = consecutive_failures + 1 if result == "failed" else 0
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    outcomes["model_paused"] += 1
                    break
                positions[key] = content_id
                store.write_refresh_positions(positions)
    except TimeoutError:
        outcomes["time_budget_reached"] += 1
    logger.info("Summary refresh slot=%s counts=%s", key, dict(outcomes))
    return outcomes


async def main() -> int:
    store = SummaryRepository(settings.summary_store_dir, settings.ollama_model)
    totals: Counter[str] = Counter()
    def report(status):
        store.save_report(status, now_kst().isoformat(timespec="seconds"), dict(totals))

    async def run_batch(*args, **kwargs):
        outcomes = await refresh_source(*args, **kwargs)
        totals.update(outcomes)
        report("running")
        return outcomes

    if not await model_available():
        report("model_unavailable")
        logger.error("Summary refresh skipped: configured Ollama model is unavailable")
        return 1

    model = create_summarizer_from_settings(settings)
    limiter = RateLimiter(15)

    async def spot_source(content_id):
        return await _fetch_overview_with_backoff(content_id, limiter)

    try:
        with store.batch_lock():
            report("running")
            positions = store.refresh_positions()
            try:
                async with asyncio.timeout(120):
                    entries = await festival_service._load_nationwide(MemoryCache())
            except TimeoutError:
                logger.warning("Festival list timed out; continuing with spot refresh")
                entries = []
            festivals = {entry.festival.id: entry for entry in entries}

            async def festival_source(content_id):
                raw = (festivals[content_id].description if festival_service.is_synthetic_id(content_id)
                       else await spot_source(content_id))
                return clean_description(raw)

            festival_stats = await run_batch(
                "festival", festivals, festival_source, store, model, positions, limit=25, seconds=600,
            )
            if festival_stats["model_paused"]:
                report("failed")
                return 1
            spot_ids = {spot.id for spot in JsonSpotRepository().all_spots()}
            if not spot_ids:
                logger.error("Summary refresh skipped: spot seed is empty")
                report("failed")
                return 1
            try:
                changed = await recently_modified_spots(spot_ids)
            except tourapi_client.TourApiError:
                logger.warning("TourAPI change list unavailable; continuing the regular spot pass")
                changed = set()
            checked: set[int] = set()

            async def changed_source(content_id):
                raw = await spot_source(content_id)
                checked.add(content_id)
                return raw

            changed_stats = await run_batch(
                "spot", changed, changed_source, store, model, positions,
                limit=60, seconds=600, position_key="spot_changed",
            )
            if changed_stats["model_paused"]:
                report("failed")
                return 1
            spot_stats = await run_batch(
                "spot", spot_ids - checked, spot_source, store, model, positions, limit=100, seconds=900,
            )
            report("partial" if totals["failed"] or totals["time_budget_reached"] else "done")
    except QuotaExhausted:
        report("quota")
        logger.warning("Summary refresh stopped at the saved position: TourAPI quota exhausted")
        return 1
    except RuntimeError as exc:
        if str(exc) != "another summary batch is running":
            report("failed")
            raise
        logger.info("Summary refresh skipped: another batch is running")
        return 0
    except Exception:
        report("failed")
        raise
    return int(bool(festival_stats["failed"] or changed_stats["failed"] or spot_stats["failed"]))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    raise SystemExit(asyncio.run(main()))
