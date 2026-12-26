"""Lightweight TTL disk cache under server/cache/ (never stores credentials)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "cache"


class DiskCache:
    def __init__(self, directory: Path | None = None, ttl_seconds: int = 1800) -> None:
        self.directory = Path(directory or DEFAULT_CACHE_DIR)
        self.ttl_seconds = max(0, int(ttl_seconds))

    def _key_path(self, namespace: str, key: str) -> Path:
        digest = hashlib.sha256(f"{namespace}:{key}".encode()).hexdigest()[:32]
        return self.directory / f"{namespace}_{digest}.json"

    def get(self, namespace: str, key: str) -> Any | None:
        path = self._key_path(namespace, key)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        stored_at = float(payload.get("stored_at", 0))
        if self.ttl_seconds and (time.time() - stored_at) > self.ttl_seconds:
            return None
        return payload.get("data")

    def set(self, namespace: str, key: str, data: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._key_path(namespace, key)
        body = json.dumps({"stored_at": time.time(), "data": data}, ensure_ascii=False)
        path.write_text(body, encoding="utf-8", newline="\n")
