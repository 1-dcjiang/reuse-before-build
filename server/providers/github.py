"""GitHub public REST provider with caching and strict unavailable degradation.

Security rules (v1.3.0 §8):
- Reads GITHUB_TOKEN / GH_TOKEN only from environment variables; never logs or persists tokens.
- On rate-limit (403/429) or network errors, NEVER guesses — returns `unavailable`.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from server.cache import DiskCache

API_BASE = "https://api.github.com"
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
USER_AGENT = "reuse-before-build-evidence/1.3.0"


def _auth_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _http_get_json(url: str, timeout: float = 12.0) -> tuple[Any | None, str | None]:
    req = urllib.request.Request(url, headers=_auth_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        if exc.code in {403, 429}:
            return None, f"rate_limited(http {exc.code})"
        return None, f"http_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return None, f"network_error({type(exc).__name__})"


def build_queries(need: str, lang: str = "") -> list[str]:
    """Generate three discovery-round search queries from a raw user need."""
    cleaned = " ".join(need.strip().split())
    if not cleaned:
        return []
    lang_clause = f" language:{lang.strip()}" if lang.strip() else ""
    tokens = [t for t in re.findall(r"[A-Za-z0-9_-]{2,}", cleaned)]
    core = " ".join(tokens[:5]) if tokens else cleaned[:80]
    queries = [
        f"{core}{lang_clause} archived:false",
        f"{core} awesome OR plugin OR cli{lang_clause}",
        f"{core} alternative OR tool{lang_clause}",
    ]
    deduped: list[str] = []
    for q in queries:
        if q not in deduped:
            deduped.append(q)
    return deduped


def search_repositories(
    query: str,
    *,
    limit: int = 6,
    cache: DiskCache | None = None,
    fetcher=_http_get_json,
) -> tuple[list[dict], str | None]:
    per_page = max(1, min(10, int(limit)))
    cache_key = f"{query}|{per_page}"
    if cache is not None:
        cached = cache.get("gh_search", cache_key)
        if isinstance(cached, list):
            return cached, None

    params = urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": per_page})
    data, err = fetcher(f"{API_BASE}/search/repositories?{params}")
    if err or not isinstance(data, dict):
        return [], err or "unavailable"

    items: list[dict] = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict) or not raw.get("full_name"):
            continue
        lic = raw.get("license") or {}
        items.append(
            {
                "repo": raw["full_name"],
                "url": raw.get("html_url") or f"https://github.com/{raw['full_name']}",
                "description": raw.get("description") or "",
                "stars": raw.get("stargazers_count", "unavailable"),
                "pushed_at": raw.get("pushed_at") or "unavailable",
                "license": lic.get("spdx_id") or lic.get("key") or "NOASSERTION",
                "open_issues": raw.get("open_issues_count", "unavailable"),
                "archived": bool(raw.get("archived", False)),
                "topics": list(raw.get("topics") or []),
                "default_branch": raw.get("default_branch") or "main",
            }
        )
    if cache is not None:
        cache.set("gh_search", cache_key, items)
    return items, None


def fetch_repository(
    repo: str,
    *,
    cache: DiskCache | None = None,
    fetcher=_http_get_json,
) -> tuple[dict, str | None]:
    """Fetch metadata + contributing/PR-welcome signals for `owner/name`."""
    cleaned = repo.strip()
    if not REPO_NAME_RE.match(cleaned):
        msg = f"Invalid repository format (expected owner/name): {repo!r}"
        raise ValueError(msg)

    if cache is not None:
        cached = cache.get("gh_repo", cleaned.lower())
        if isinstance(cached, dict):
            return cached, None

    meta, err = fetcher(f"{API_BASE}/repos/{cleaned}")
    if err or not isinstance(meta, dict):
        return {
            "repo": cleaned,
            "url": f"https://github.com/{cleaned}",
            "stars": "unavailable",
            "pushed_at": "unavailable",
            "license": "unavailable",
            "open_issues": "unavailable",
            "prs_welcome": "unavailable",
            "has_contributing": "unavailable",
            "archived": False,
            "topics": [],
            "description": "",
            "error": err or "unavailable",
        }, err or "unavailable"

    community, _ = fetcher(f"{API_BASE}/repos/{cleaned}/community/profile")
    has_contributing: bool | str = "unavailable"
    if isinstance(community, dict):
        files = community.get("files") or {}
        has_contributing = bool(files.get("contributing"))

    labels_data, _ = fetcher(f"{API_BASE}/repos/{cleaned}/labels?per_page=30")
    prs_welcome: bool | str = "unavailable"
    if isinstance(labels_data, list):
        label_names = {str(item.get("name", "")).lower() for item in labels_data if isinstance(item, dict)}
        prs_welcome = any(
            kw in name
            for name in label_names
            for kw in ("good first issue", "help wanted", "pr welcome", "contributions welcome")
        )

    lic = meta.get("license") or {}
    record = {
        "repo": meta.get("full_name") or cleaned,
        "url": meta.get("html_url") or f"https://github.com/{cleaned}",
        "description": meta.get("description") or "",
        "stars": meta.get("stargazers_count", "unavailable"),
        "pushed_at": meta.get("pushed_at") or "unavailable",
        "license": lic.get("spdx_id") or lic.get("key") or "NOASSERTION",
        "open_issues": meta.get("open_issues_count", "unavailable"),
        "prs_welcome": prs_welcome,
        "has_contributing": has_contributing,
        "archived": bool(meta.get("archived", False)),
        "topics": list(meta.get("topics") or []),
        "has_wiki_or_docs": bool(meta.get("homepage") or meta.get("has_wiki")),
    }
    if cache is not None:
        cache.set("gh_repo", cleaned.lower(), record)
    return record, None


def search_issues(
    query: str,
    *,
    repo: str = "",
    limit: int = 5,
    cache: DiskCache | None = None,
    fetcher=_http_get_json,
) -> tuple[list[dict], str | None]:
    """Round 3 people/issue archaeology via GitHub Search Issues API."""
    per_page = max(1, min(10, int(limit)))
    q = f"{query.strip()} is:issue"
    if repo.strip() and REPO_NAME_RE.match(repo.strip()):
        q = f"repo:{repo.strip()} {q}"
    cache_key = f"{q}|{per_page}"
    if cache is not None:
        cached = cache.get("gh_issues", cache_key)
        if isinstance(cached, list):
            return cached, None

    params = urllib.parse.urlencode({"q": q, "sort": "comments", "order": "desc", "per_page": per_page})
    data, err = fetcher(f"{API_BASE}/search/issues?{params}")
    if err or not isinstance(data, dict):
        return [], err or "unavailable"

    items: list[dict] = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        repo_url = str(raw.get("repository_url") or "")
        repo_name = "/".join(repo_url.rstrip("/").split("/")[-2:]) if "/repos/" in repo_url else ""
        labels = [str(lb.get("name", "")) for lb in (raw.get("labels") or []) if isinstance(lb, dict)]
        pr_welcome = any(
            kw in lb.lower()
            for lb in labels
            for kw in ("pr welcome", "help wanted", "good first issue", "contributions welcome")
        )
        items.append(
            {
                "repo": repo_name,
                "number": raw.get("number"),
                "title": raw.get("title") or "",
                "state": raw.get("state") or "unknown",
                "comments": raw.get("comments", 0),
                "labels": labels,
                "pr_welcome": pr_welcome,
                "url": raw.get("html_url") or "",
            }
        )
    if cache is not None:
        cache.set("gh_issues", cache_key, items)
    return items, None


def fetch_repository_deep(
    repo: str,
    *,
    cache: DiskCache | None = None,
    fetcher=_http_get_json,
) -> tuple[dict[str, Any], str | None]:
    """Deep inspection: base metadata + releases + merged PRs + CI runs + root seams + README text."""
    base, err = fetch_repository(repo, cache=cache, fetcher=fetcher)
    cleaned = repo.strip()
    if err:
        return {
            **base,
            "releases_count": "unavailable",
            "latest_release": "unavailable",
            "recent_merged_prs": "unavailable",
            "ci_status": "unavailable",
            "root_entries": [],
            "readme_excerpt": "",
        }, err

    releases, _ = fetcher(f"{API_BASE}/repos/{cleaned}/releases?per_page=3")
    rel_count: int | str = len(releases) if isinstance(releases, list) else "unavailable"
    latest_rel = (
        releases[0].get("tag_name", "unavailable")
        if isinstance(releases, list) and releases and isinstance(releases[0], dict)
        else "none"
    )

    pulls, _ = fetcher(f"{API_BASE}/repos/{cleaned}/pulls?state=closed&sort=updated&direction=desc&per_page=5")
    merged_prs: int | str = (
        sum(1 for p in pulls if isinstance(p, dict) and p.get("merged_at"))
        if isinstance(pulls, list)
        else "unavailable"
    )

    runs, _ = fetcher(f"{API_BASE}/repos/{cleaned}/actions/runs?per_page=5")
    ci_status = "unavailable"
    if isinstance(runs, dict) and isinstance(runs.get("workflow_runs"), list):
        wruns = runs["workflow_runs"]
        if not wruns:
            ci_status = "none"
        else:
            latest = wruns[0]
            ci_status = str(latest.get("conclusion") or latest.get("status") or "unknown")

    contents, _ = fetcher(f"{API_BASE}/repos/{cleaned}/contents")
    root_entries = (
        sorted(str(item.get("name", "")) for item in contents if isinstance(item, dict) and item.get("name"))
        if isinstance(contents, list)
        else []
    )

    readme_data, _ = fetcher(f"{API_BASE}/repos/{cleaned}/readme")
    readme_text = ""
    if isinstance(readme_data, dict) and isinstance(readme_data.get("content"), str):
        try:
            readme_text = base64.b64decode(readme_data["content"]).decode("utf-8", errors="replace")
        except ValueError:
            readme_text = ""

    return {
        **base,
        "releases_count": rel_count,
        "latest_release": latest_rel,
        "recent_merged_prs": merged_prs,
        "ci_status": ci_status,
        "root_entries": root_entries,
        "readme_text": readme_text,
    }, None
