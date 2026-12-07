"""Tiny on-disk response cache keyed by request, with a TTL."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path


class DiskCache:
    def __init__(self, directory: Path, ttl: int) -> None:
        self.directory = directory
        self.ttl = ttl

    @staticmethod
    def key(method: str, url: str, body: bytes | str | None = None) -> str:
        h = hashlib.sha256(f"{method.upper()} {url}\n".encode())
        if body:
            h.update(body.encode() if isinstance(body, str) else body)
        return h.hexdigest()

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / key

    def get(self, key: str) -> bytes | None:
        if self.ttl <= 0:
            return None
        path = self._path(key)
        try:
            if time.time() - path.stat().st_mtime > self.ttl:
                return None
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def set(self, key: str, data: bytes) -> None:
        if self.ttl <= 0:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
