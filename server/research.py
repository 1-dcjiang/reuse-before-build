"""Three-round structured research engine implementing references/discovery-playbook.md.

Rounds:
  0. Keyword expansion: 4 categories (function, domain, mechanism, alternative) + ZH->EN hints
  1. Direct GitHub: qualified repository search + awesome-list lookup
  2. Ecosystem: npm + crates.io + PyPI lookups
  3. People / issue archaeology: GitHub issue search + Hacker News (hn.algolia.com)

Offline / rate-limited runs NEVER invent repos; they return a structured manual search
checklist and mark unavailable sources explicitly.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from server.cache import DiskCache
from server.providers.github import search_issues, search_repositories
from server.providers.packages import lookup_pypi, search_crates, search_npm
from server.scoring import score_candidate

USER_AGENT = "reuse-before-build-evidence/1.3.0"

ZH_EN_HINTS: dict[str, list[str]] = {
    "视频": ["video", "ffmpeg", "clip"],
    "短视频": ["shorts", "reels", "highlight"],
    "剪辑": ["clip", "editor", "cut"],
    "同步": ["sync", "mirror", "backup"],
    "笔记": ["notes", "obsidian", "markdown"],
    "插件": ["plugin", "extension", "addon"],
    "爬虫": ["crawler", "scraper", "spider"],
    "代理": ["proxy", "tunnel", "gateway"],
    "监控": ["monitor", "metrics", "observability"],
    "搜索": ["search", "index", "rag"],
    "翻译": ["translate", "i18n", "localization"],
    "压缩": ["compress", "archive", "optimizer"],
    "自动化": ["automation", "workflow", "scheduler"],
    "工具": ["cli", "tool", "utility"],
    "服务": ["server", "service", "daemon"],
    "调度": ["scheduler", "cron", "queue"],
    "日志": ["logging", "log", "tracer"],
    "权限": ["auth", "rbac", "oauth"],
    "测试": ["testing", "benchmark", "linter"],
}


def _fetch_hn_json(url: str, timeout: float = 8.0) -> tuple[Any | None, str | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        return None, f"http_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return None, f"network_error({type(exc).__name__})"


def search_hacker_news(
    query: str,
    *,
    limit: int = 5,
    cache: DiskCache | None = None,
    fetcher=_fetch_hn_json,
) -> tuple[list[dict], str | None]:
    """Round 3 community discussions via hn.algolia.com public API."""
    hits = max(1, min(10, int(limit)))
    cache_key = f"{query}|{hits}"
    if cache is not None:
        cached = cache.get("hn_search", cache_key)
        if isinstance(cached, list):
            return cached, None

    params = urllib.parse.urlencode({"query": query, "tags": "story", "hitsPerPage": hits})
    data, err = fetcher(f"https://hn.algolia.com/api/v1/search?{params}")
    if err or not isinstance(data, dict):
        return [], err or "unavailable"

    discussions: list[dict] = []
    for hit in data.get("hits") or []:
        if not isinstance(hit, dict) or not hit.get("title"):
            continue
        obj_id = hit.get("objectID") or ""
        discussions.append(
            {
                "source": "hacker_news",
                "title": hit["title"],
                "points": hit.get("points", 0),
                "comments": hit.get("num_comments", 0),
                "url": hit.get("url") or f"https://news.ycombinator.com/item?id={obj_id}",
                "hn_url": f"https://news.ycombinator.com/item?id={obj_id}",
            }
        )
    if cache is not None:
        cache.set("hn_search", cache_key, discussions)
    return discussions, None


def expand_keywords(need: str, lang: str = "") -> dict[str, Any]:
    """Expand a user need into the 4 discovery-playbook categories + ZH->EN translations."""
    raw = " ".join(need.strip().split())
    ascii_tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{1,}", raw)]
    translated: list[str] = []
    for zh, en_list in ZH_EN_HINTS.items():
        if zh in raw:
            for word in en_list:
                if word not in translated and word not in ascii_tokens:
                    translated.append(word)

    base_terms = list(dict.fromkeys([*ascii_tokens, *translated]))
    core = " ".join(base_terms[:4]) if base_terms else raw[:60]
    first_term = base_terms[0] if base_terms else core

    lang_part = f" language:{lang.strip()}" if lang.strip() else ""
    function_terms = [core, f"{core} tool", f"{core} library"]
    domain_terms = [f"awesome {first_term}", f"{core} self-hosted", f"{core} open-source"]
    mechanism_terms = [f"{core} cli", f"{core} plugin", f"{core} api"]
    alternative_terms = [f"{core} alternative", f"{core} alternatives{lang_part}"]

    queries = list(
        dict.fromkeys(
            [
                f"{core}{lang_part} archived:false",
                f"awesome {first_term} archived:false",
                f"{core} plugin OR extension OR cli{lang_part}",
                f"{core} alternative{lang_part}",
            ]
        )
    )
    return {
        "raw_need": raw,
        "english_terms": base_terms,
        "categories": {
            "function": function_terms,
            "domain": domain_terms,
            "mechanism": mechanism_terms,
            "alternative": alternative_terms,
        },
        "queries": queries,
    }


def build_manual_checklist(expanded: dict[str, Any], lang: str = "") -> list[dict[str, str]]:
    """Copy-pasteable search links when network/API is unavailable (never invent repos)."""
    core = " ".join(expanded.get("english_terms") or [])[:80] or expanded.get("raw_need", "")
    enc = urllib.parse.quote_plus(core)
    lang_q = f"+language%3A{urllib.parse.quote_plus(lang)}" if lang.strip() else ""
    return [
        {
            "round": "round1_github_repos",
            "label": "GitHub Repositories",
            "url": f"https://github.com/search?q={enc}+stars%3A%3E50{lang_q}&type=repositories",
        },
        {
            "round": "round1_github_code",
            "label": "GitHub Code",
            "url": f"https://github.com/search?q={enc}{lang_q}&type=code",
        },
        {
            "round": "round2_pypi",
            "label": "PyPI Search",
            "url": f"https://pypi.org/search/?q={enc}",
        },
        {
            "round": "round2_npm",
            "label": "npm Search",
            "url": f"https://www.npmjs.com/search?q={enc}",
        },
        {
            "round": "round2_crates",
            "label": "crates.io Search",
            "url": f"https://crates.io/search?q={enc}",
        },
        {
            "round": "round3_github_issues",
            "label": "GitHub Issues (PR welcome)",
            "url": f"https://github.com/search?q={enc}+is%3Aissue&type=issues",
        },
        {
            "round": "round3_hn",
            "label": "Hacker News Discussions",
            "url": f"https://hn.algolia.com/?q={enc}",
        },
    ]


def run_three_round_research(
    need: str,
    *,
    lang: str = "",
    limit: int = 6,
    cache: DiskCache | None = None,
    gh_search=search_repositories,
    gh_issues=search_issues,
    npm_search=search_npm,
    crates_search=search_crates,
    pypi_lookup=lookup_pypi,
    hn_search=search_hacker_news,
) -> dict[str, Any]:
    """Execute full 3-round research dossier with provenance, warnings, and offline checklist."""
    cleaned = need.strip()
    if not cleaned:
        msg = "Field `need` must be a non-empty string"
        raise ValueError(msg)

    cap = max(1, min(10, int(limit)))
    expanded = expand_keywords(cleaned, lang=lang)
    core_query = " ".join(expanded["english_terms"][:4]) or cleaned
    warnings: list[str] = []

    # Round 1: GitHub repositories + awesome-lists
    merged_repos: dict[str, dict[str, Any]] = {}
    provenance: dict[str, list[str]] = {}
    for q in expanded["queries"][:3]:
        rows, err = gh_search(q, limit=cap, cache=cache)
        if err:
            warnings.append(f"round1:github({q}): {err}")
        for row in rows:
            key = row["repo"].lower()
            provenance.setdefault(key, []).append(f"round1:github:{q}")
            if key not in merged_repos:
                merged_repos[key] = row

    # Round 2: Ecosystem packages (npm + crates.io + direct PyPI candidate check)
    npm_pkgs, npm_err = npm_search(core_query, limit=min(4, cap), cache=cache)
    if npm_err:
        warnings.append(f"round2:npm: {npm_err}")
    crates_pkgs, crates_err = crates_search(core_query, limit=min(4, cap), cache=cache)
    if crates_err:
        warnings.append(f"round2:crates.io: {crates_err}")

    pypi_pkgs: list[dict] = []
    if expanded["english_terms"]:
        candidate_pkg = "-".join(expanded["english_terms"][:2])
        pkg, pypi_err = pypi_lookup(candidate_pkg, cache=cache)
        if pkg is not None:
            pypi_pkgs.append(pkg)
        elif pypi_err and pypi_err != "http_404":
            warnings.append(f"round2:pypi({candidate_pkg}): {pypi_err}")

    # Round 3: People / issue archaeology (GitHub issues + Hacker News)
    issues, issue_err = gh_issues(core_query, limit=5, cache=cache)
    if issue_err:
        warnings.append(f"round3:github_issues: {issue_err}")
    discussions, hn_err = hn_search(core_query, limit=5, cache=cache)
    if hn_err:
        warnings.append(f"round3:hacker_news: {hn_err}")

    # Boost PR-welcome signal if round-3 issue archaeology found an open PR-welcome issue on a candidate.
    issue_welcome_repos = {i["repo"].lower() for i in issues if i.get("pr_welcome") and i.get("repo")}
    candidates: list[dict[str, Any]] = []
    for key, raw in list(merged_repos.items())[:cap]:
        enriched = dict(raw)
        if key in issue_welcome_repos:
            enriched["prs_welcome"] = True
        scored = score_candidate(enriched, need=core_query)
        scored["found_via"] = provenance.get(key, [])
        candidates.append(scored)

    checklist = build_manual_checklist(expanded, lang=lang)
    needs_more_breadth = len(candidates) < 3

    return {
        "need": cleaned,
        "lang": lang,
        "expanded_keywords": expanded,
        "queries": expanded["queries"],
        "rounds": {
            "round1_github": {"count": len(merged_repos), "queries": expanded["queries"][:3]},
            "round2_ecosystem": {
                "npm": npm_pkgs,
                "crates": crates_pkgs,
                "pypi": pypi_pkgs,
            },
            "round3_people": {
                "github_issues": issues,
                "discussions": discussions,
            },
        },
        "candidates": candidates,
        "packages": [*npm_pkgs, *crates_pkgs, *pypi_pkgs],
        "manual_checklist": checklist,
        "needs_wider_search": needs_more_breadth,
        "warnings": warnings,
    }
