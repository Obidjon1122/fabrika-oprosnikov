"""Shared HTTP helpers: one client config, retries with exponential backoff, readable errors."""
import asyncio
import random

import httpx

from ..config import settings

RETRY_STATUS = {429, 500, 502, 503, 504}


class SourceError(Exception):
    """A failure of an external service, with a human-readable message (shown in the UI)."""

    def __init__(self, service: str, message: str, status: int | None = None):
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.status = status


def make_client(timeout: float | None = None) -> httpx.AsyncClient:
    ua = settings.user_agent
    return httpx.AsyncClient(
        timeout=timeout or settings.http_timeout,
        headers={"User-Agent": ua, "Api-User-Agent": ua},
        follow_redirects=True,
    )


def _backoff(attempt: int, retry_after: str | None = None) -> float:
    if retry_after:
        try:
            return min(10.0, float(retry_after))
        except ValueError:
            pass
    return min(8.0, 0.6 * 2**attempt) + random.uniform(0, 0.3)


async def request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    service: str,
    params: dict | None = None,
    json: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    retries: int | None = None,
    as_json: bool = True,
):
    """Perform a request with retries on network errors / 429 / 5xx. Raises SourceError."""
    attempts = (settings.http_retries if retries is None else retries) + 1
    for i in range(attempts):
        last_try = i == attempts - 1
        try:
            r = await client.request(method, url, params=params, json=json, data=data, headers=headers)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            if not last_try:
                await asyncio.sleep(_backoff(i))
                continue
            kind = "таймаут" if isinstance(e, httpx.TimeoutException) else "сеть недоступна"
            raise SourceError(service, f"{kind} ({type(e).__name__}) после {attempts} попыток") from e
        if r.status_code in RETRY_STATUS and not last_try:
            await asyncio.sleep(_backoff(i, r.headers.get("retry-after")))
            continue
        if r.status_code >= 400:
            detail = ""
            try:
                body = r.json()
                detail = str(body.get("error", body.get("detail", "")))[:200] if isinstance(body, dict) else ""
            except ValueError:
                pass
            raise SourceError(service, f"HTTP {r.status_code} {detail}".strip(), r.status_code)
        if not as_json:
            return r.text
        try:
            return r.json()
        except ValueError as e:
            raise SourceError(service, "некорректный ответ (ожидался JSON)") from e
    raise SourceError(service, "не удалось выполнить запрос")


async def gather_limited(coros, limit: int = 6, return_exceptions: bool = True):
    """asyncio.gather with a concurrency limit (be polite to Wikimedia)."""
    sem = asyncio.Semaphore(limit)

    async def run(c):
        async with sem:
            return await c

    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=return_exceptions)
