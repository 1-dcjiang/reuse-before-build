"""Package ecosystem discovery provider (PyPI / npm) with graceful unavailable fallback."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from server.cache import DiskCache

USER_AGENT = "reuse-before-build-evidence/1.3.0"
PKG_NAME_RE = re.compile(r"^[A-Za-z0-9._/@-]+$")


def _fetch_json(url: str, timeout: float = 8.0) -> tuple[Any | None, str | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        return None, f"http_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return None, f"network_error({type(exc).__name__})"


def search_npm(
    query: str,
    *,
    limit: int = 4,
    cache: DiskCache | None = None,
    fetcher=_fetch_json,
) -> tuple[list[dict], str | None]:
    size = max(1, min(10, int(limit)))
    cache_key = f"{query}|{size}"
    if cache is not None:
        cached = cache.get("npm_search", cache_key)
        if isinstance(cached, list):
            return cached, None

    params = urllib.parse.urlencode({"text": query, "size": size})
    data, err = fetcher(f"https://registry.npmjs.org/-/v1/search?{params}")
    if err or not isinstance(data, dict):
        return [], err or "unavailable"

    results: list[dict] = []
    for obj in data.get("objects") or []:
        pkg = (obj or {}).get("package") or {}
        if not pkg.get("name"):
            continue
        links = pkg.get("links") or {}
        results.append(
            {
                "registry": "npm",
                "name": pkg["name"],
                "version": pkg.get("version") or "unavailable",
                "description": pkg.get("description") or "",
                "url": links.get("repository") or links.get("npm") or f"https://www.npmjs.com/package/{pkg['name']}",
            }
        )
    if cache is not None:
        cache.set("npm_search", cache_key, results)
    return results, None


def lookup_pypi(
    package_name: str,
    *,
    cache: DiskCache | None = None,
    fetcher=_fetch_json,
) -> tuple[dict | None, str | None]:
    name = package_name.strip()
    if not name or not PKG_NAME_RE.match(name):
        return None, "invalid_package_name"
    if cache is not None:
        cached = cache.get("pypi_pkg", name.lower())
        if isinstance(cached, dict):
            return cached, None

    encoded = urllib.parse.quote(name, safe="")
    data, err = fetcher(f"https://pypi.org/pypi/{encoded}/json")
    if err or not isinstance(data, dict):
        return None, err or "unavailable"

    info = data.get("info") or {}
    project_urls = info.get("project_urls") or {}
    repo_url = (
        project_urls.get("Source")
        or project_urls.get("Repository")
        or project_urls.get("Homepage")
        or info.get("home_page")
        or f"https://pypi.org/project/{name}/"
    )
    record = {
        "registry": "pypi",
        "name": info.get("name") or name,
        "version": info.get("version") or "unavailable",
        "license": info.get("license_expression") or info.get("license") or "unavailable",
        "description": info.get("summary") or "",
        "url": repo_url,
    }
    if cache is not None:
        cache.set("pypi_pkg", name.lower(), record)
    return record, None


def search_crates(
    query: str,
    *,
    limit: int = 4,
    cache: DiskCache | None = None,
    fetcher=_fetch_json,
) -> tuple[list[dict], str | None]:
    """Search Rust crates.io public API with graceful unavailable degradation."""
    per_page = max(1, min(10, int(limit)))
    cache_key = f"{query}|{per_page}"
    if cache is not None:
        cached = cache.get("crates_search", cache_key)
        if isinstance(cached, list):
            return cached, None

    params = urllib.parse.urlencode({"q": query, "per_page": per_page})
    data, err = fetcher(f"https://crates.io/api/v1/crates?{params}")
    if err or not isinstance(data, dict):
        return [], err or "unavailable"

    results: list[dict] = []
    for crate in data.get("crates") or []:
        if not isinstance(crate, dict) or not crate.get("name"):
            continue
        results.append(
            {
                "registry": "crates.io",
                "name": crate["name"],
                "version": crate.get("newest_version") or "unavailable",
                "downloads": crate.get("downloads", "unavailable"),
                "description": crate.get("description") or "",
                "url": crate.get("repository") or f"https://crates.io/crates/{crate['name']}",
            }
        )
    if cache is not None:
        cache.set("crates_search", cache_key, results)
    return results, None
