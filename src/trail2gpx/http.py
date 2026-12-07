"""Shared HTTP client: User-Agent, disk cache, polite rate limiting, backoff on 429/5xx."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from trail2gpx.cache import DiskCache
from trail2gpx.config import Config

RETRY_STATUS = {429, 502, 503, 504}
# Minimum seconds between requests to the same host (Nominatim policy: max 1 req/s).
MIN_INTERVAL = 1.1


class ServiceError(RuntimeError):
    pass


class HttpClient:
    def __init__(
        self,
        config: Config,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.cache = DiskCache(config.cache_dir, config.cache_ttl)
        self._sleep = sleep
        self._clock = clock
        self._last: dict[str, float] = {}
        self._client = httpx.Client(
            headers={"User-Agent": config.user_agent},
            timeout=config.timeout,
            transport=transport,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _throttle(self, url: str) -> None:
        host = urlsplit(url).netloc
        last = self._last.get(host)
        if last is not None:
            wait = MIN_INTERVAL - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last[host] = self._clock()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        use_cache: bool = True,
        validate: Callable[[bytes], str | None] | None = None,
    ) -> bytes:
        """`validate` returns an error message for a bad 200 body (retried, never cached)."""
        full_url = str(httpx.URL(url, params=params)) if params else url
        body = "&".join(f"{k}={v}" for k, v in sorted(data.items())) if data else None
        key = DiskCache.key(method, full_url, body)
        if use_cache and (hit := self.cache.get(key)) is not None:
            return hit

        delay = 2.0
        for attempt in range(1, self.config.max_retries + 1):
            self._throttle(url)
            try:
                resp = self._client.request(method, url, params=params, data=data)
            except httpx.TransportError as exc:
                if attempt == self.config.max_retries:
                    raise ServiceError(f"{method} {url}: {exc}") from exc
                self._sleep(delay)
                delay *= 2
                continue
            if resp.status_code in RETRY_STATUS and attempt < self.config.max_retries:
                retry_after = resp.headers.get("Retry-After", "")
                self._sleep(float(retry_after) if retry_after.isdigit() else delay)
                delay *= 2
                continue
            if resp.status_code >= 400:
                snippet = resp.text[:300].strip()
                raise ServiceError(f"{method} {url} -> HTTP {resp.status_code}: {snippet}")
            problem = validate(resp.content) if validate else None
            if problem:
                if attempt == self.config.max_retries:
                    raise ServiceError(f"{method} {url}: {problem}")
                self._sleep(delay)
                delay *= 2
                continue
            if use_cache:
                self.cache.set(key, resp.content)
            return resp.content
        raise ServiceError(f"{method} {url}: gave up after {self.config.max_retries} attempts")

    def get(self, url: str, params: dict[str, str] | None = None, **kw: Any) -> bytes:
        return self.request("GET", url, params=params, **kw)

    def post(self, url: str, data: dict[str, str], **kw: Any) -> bytes:
        return self.request("POST", url, data=data, **kw)
