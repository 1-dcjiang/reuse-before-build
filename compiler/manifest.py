"""Generate and validate dist/manifest.json."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
from pathlib import Path

DEFAULT_TIMESTAMP = "2026-12-25T00:00:00Z"


def deterministic_timestamp(root: Path) -> str:
    """Return a deterministic ISO-8601 UTC timestamp for reproducible builds."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if epoch.isdigit():
        ts = dt.datetime.fromtimestamp(int(epoch), tz=dt.UTC)
        return ts.strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%cI"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=10,
        )
        raw = proc.stdout.strip()
        if proc.returncode == 0 and raw:
            parsed = dt.datetime.fromisoformat(raw).astimezone(dt.UTC)
            return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return DEFAULT_TIMESTAMP


def build_manifest(
    *,
    canonical_digest: str,
    entries: list[dict],
    generated_at: str,
) -> dict:
    return {
        "version": 1,
        "generated_at": generated_at,
        "canonical_digest": canonical_digest,
        "entries": entries,
    }


def serialize_manifest(manifest: dict) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
