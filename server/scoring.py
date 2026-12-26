"""Six-dimension scoring, modifiability gate, verdict engine, and verdict.md export/recheck."""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from server.providers.licenses import assess_license

VERDICT_JSON_BEGIN = "<!-- RBB:VERDICT:JSON:BEGIN"
VERDICT_JSON_END = "RBB:VERDICT:JSON:END -->"
PLUGIN_KEYWORDS = frozenset({"plugin", "plugins", "extension", "extensions", "addon", "theme", "sdk", "hooks"})


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _days_since(iso_ts: Any, now: dt.datetime | None = None) -> int | None:
    if not isinstance(iso_ts, str) or not iso_ts or iso_ts == "unavailable":
        return None
    try:
        parsed = dt.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        ref = now or dt.datetime.now(dt.UTC)
        return max(0, (ref - parsed).days)
    except ValueError:
        return None


def score_candidate(
    raw: dict[str, Any],
    *,
    need: str = "",
    gate_override: str | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Score one repository candidate across 6 dimensions (0..2 each) without inventing data."""
    repo = str(raw.get("repo") or "").strip()
    url = str(raw.get("url") or (f"https://github.com/{repo}" if repo else "https://github.com"))
    stars = raw.get("stars", "unavailable")
    pushed_at = raw.get("pushed_at", "unavailable")
    open_issues = raw.get("open_issues", "unavailable")
    prs_welcome = raw.get("prs_welcome", "unavailable")
    has_contributing = raw.get("has_contributing", "unavailable")
    archived = bool(raw.get("archived", False))
    topics = [str(t).lower() for t in (raw.get("topics") or [])]
    description = str(raw.get("description") or "")

    evidence: dict[str, str] = {}

    # 1. Activity (0..2)
    days = _days_since(pushed_at, now=now)
    if archived:
        activity: int | str = 0
        evidence["activity"] = f"archived=true, pushed_at={pushed_at}"
    elif days is None:
        activity = "unavailable"
        evidence["activity"] = "pushed_at=unavailable"
    elif days <= 90:
        activity = 2
        evidence["activity"] = f"pushed_at={pushed_at} ({days}d ago)"
    elif days <= 365:
        activity = 1
        evidence["activity"] = f"pushed_at={pushed_at} ({days}d ago)"
    else:
        activity = 0
        evidence["activity"] = f"pushed_at={pushed_at} ({days}d ago, stalled)"

    # 2. Responsiveness (0..2)
    if archived:
        responsiveness: int | str = 0
        evidence["responsiveness"] = "archived repository"
    elif prs_welcome is True and activity == 2:
        responsiveness = 2
        evidence["responsiveness"] = "active + PR-welcome labels present"
    elif isinstance(open_issues, int) and days is not None:
        responsiveness = 1 if days <= 180 else 0
        evidence["responsiveness"] = f"open_issues={open_issues}, pushed={days}d ago"
    else:
        responsiveness = "unavailable"
        evidence["responsiveness"] = "issue/PR responsiveness signals unavailable"

    # 3. License (0..2)
    lic_raw = raw.get("license")
    if lic_raw == "unavailable":
        lic_score: int | str = "unavailable"
        lic_label = "unavailable"
        evidence["license"] = "license=unavailable"
    else:
        assessment = assess_license(str(lic_raw) if lic_raw is not None else None)
        lic_score = assessment.score
        lic_label = assessment.spdx
        evidence["license"] = f"{assessment.spdx} ({assessment.category}): {assessment.obligation}"

    # 4. Contribution friendliness (0..2)
    if archived:
        contribution: int | str = 0
        evidence["contribution"] = "archived=true"
    elif has_contributing is True and prs_welcome is True:
        contribution = 2
        evidence["contribution"] = "CONTRIBUTING present + PR-welcome labels"
    elif has_contributing is True or prs_welcome is True:
        contribution = 1
        evidence["contribution"] = f"has_contributing={has_contributing}, prs_welcome={prs_welcome}"
    elif has_contributing == "unavailable" and prs_welcome == "unavailable":
        contribution = "unavailable"
        evidence["contribution"] = "community profile & labels unavailable"
    else:
        contribution = 0
        evidence["contribution"] = "no CONTRIBUTING or PR-welcome signals found"

    # 5. Requirement fit (0..2)
    need_terms = {t.lower() for t in re.findall(r"[A-Za-z0-9_-]{3,}", need)}
    haystack = f"{repo} {description} {' '.join(topics)}".lower()
    if not need_terms:
        fit: int | str = 1
        evidence["fit"] = "no need keywords supplied; baseline fit=1"
    else:
        hits = sorted(t for t in need_terms if t in haystack)
        ratio = len(hits) / len(need_terms)
        if ratio >= 0.5:
            fit = 2
        elif hits:
            fit = 1
        else:
            fit = 0
        evidence["fit"] = f"matched {len(hits)}/{len(need_terms)} terms ({', '.join(hits) or 'none'})"

    # 6. Code quality proxy (0..2) — marked conservative unless inspected
    if isinstance(stars, int) and days is not None:
        quality: int | str = 2 if (stars >= 200 and not archived and days <= 180) else 1
        evidence["quality"] = f"stars={stars}, active={days <= 180} (inspect tests/code before final Join)"
    else:
        quality = "unavailable"
        evidence["quality"] = "stars/activity unavailable"

    # Modifiability gate (never guess green when archived or data unavailable)
    if gate_override in {"green", "yellow", "red", "unavailable"}:
        gate = gate_override
    elif archived or lic_score == 0:
        gate = "red"
    elif activity == "unavailable" or lic_score == "unavailable":
        gate = "unavailable"
    elif activity == 2 and (has_contributing is True or (isinstance(stars, int) and stars >= 200)):
        gate = "green"
    elif activity in {1, 2}:
        gate = "yellow"
    else:
        gate = "red"

    return {
        "repo": repo,
        "url": url,
        "stars": stars if isinstance(stars, int) else "unavailable",
        "pushed_at": pushed_at if (isinstance(pushed_at, str) and pushed_at) else "unavailable",
        "license": lic_label,
        "open_issues": open_issues if isinstance(open_issues, int) else "unavailable",
        "prs_welcome": prs_welcome if isinstance(prs_welcome, bool) else "unavailable",
        "scores": {
            "activity": activity,
            "responsiveness": responsiveness,
            "license": lic_score,
            "contribution": contribution,
            "fit": fit,
            "quality": quality,
        },
        "gate": gate,
        "evidence": evidence,
    }


def _numeric_total(scores: dict[str, Any]) -> int:
    return sum(v for v in scores.values() if isinstance(v, int))


def _has_plugin_hint(candidate: dict[str, Any]) -> bool:
    blob = " ".join(
        [
            str(candidate.get("repo", "")),
            str(candidate.get("evidence", {}).get("fit", "")),
            str(candidate.get("evidence", {}).get("quality", "")),
        ]
    ).lower()
    return any(kw in blob for kw in PLUGIN_KEYWORDS)


def decide_verdict(candidates: list[dict[str, Any]], *, need: str = "") -> dict[str, Any]:
    """Apply SKILL.md verdict table strictly: Join (green only) → Extend → Fork → Build."""
    if not candidates:
        return {
            "verdict": "Build",
            "reason": "不可复用原因 / Not reusable because: no matching public repository verified.",
            "next_action": {
                "kind": "search_checklist",
                "text": f"Run manual 3-round GitHub/registry/issue search for: {need or '<need>'} before scaffolding.",
            },
        }

    ranked = sorted(
        candidates,
        key=lambda c: (
            {"green": 3, "yellow": 2, "unavailable": 1, "red": 0}.get(str(c.get("gate")), 0),
            _numeric_total(c.get("scores") or {}),
            c.get("stars") if isinstance(c.get("stars"), int) else -1,
        ),
        reverse=True,
    )
    best = ranked[0]
    scores = best.get("scores") or {}
    total = _numeric_total(scores)
    lic_score = scores.get("license")
    lic_ok = isinstance(lic_score, int) and lic_score >= 1
    gate = str(best.get("gate") or "unavailable")
    repo = best.get("repo", "unknown/repo")

    # Join: total >= 8, license >= 1, modifiability green ONLY.
    if gate == "green" and lic_ok and total >= 8:
        return {
            "verdict": "Join",
            "reason": f"{repo} scores {total}/12 with license score {lic_score} and modifiability gate=green; contribute upstream.",
            "next_action": {
                "kind": "issue_draft",
                "text": (
                    f"Read {repo} CONTRIBUTING.md, then open an issue proposing the incremental change "
                    f"for '{need or 'the requested feature'}' on a short-lived feat/ branch."
                ),
            },
        }

    # Extend: yellow gate (never Join, even at 12/12!) OR total 6..7 with plugin hint.
    if lic_ok and (gate == "yellow" or (6 <= total <= 7 and _has_plugin_hint(best))):
        return {
            "verdict": "Extend",
            "reason": (
                f"{repo} scores {total}/12 (gate={gate}); do not modify core internals — "
                "extend behind a stable seam and thin adapter."
            ),
            "next_action": {
                "kind": "adapter_plan",
                "text": (
                    f"Identify the official extension/public API seam of {repo} and isolate calls "
                    "behind one thin adapter (<=150 lines) with contract tests."
                ),
            },
        }

    # Fork: license allows, including single red candidate or score <= 5 / 6..7 without plugin.
    if lic_ok:
        return {
            "verdict": "Fork",
            "reason": (
                f"{repo} allows reuse (license={best.get('license')}), but score={total}/12 and gate={gate} "
                "do not qualify for Join/Extend; fork, sync upstream, and PR improvements back."
            ),
            "next_action": {
                "kind": "fork_plan",
                "text": f"Fork {repo}, keep upstream remote, apply minimal targeted patch with tests, and PR back.",
            },
        }

    # Build: license forbids or every candidate unusable.
    return {
        "verdict": "Build",
        "reason": (
            f"不可复用原因 / Not reusable because: license or modifiability blocks all candidates "
            f"(top candidate {repo}: license={best.get('license')}, gate={gate})."
        ),
        "next_action": {
            "kind": "build_brief",
            "text": "Document non-reusability reason first, then reuse permissive libraries where possible.",
        },
    }


def build_verdict_record(
    *,
    need: str,
    queries: list[str],
    candidates: list[dict[str, Any]],
    generated_at: str | None = None,
) -> dict[str, Any]:
    decision = decide_verdict(candidates, need=need)
    return {
        "version": 1,
        "need": need.strip() or "(unspecified need)",
        "queries": list(queries),
        "generated_at": generated_at or _now_iso(),
        "candidates": candidates,
        "verdict": decision["verdict"],
        "reason": decision["reason"],
        "next_action": decision["next_action"],
    }


def export_verdict_markdown(record: dict[str, Any]) -> str:
    lines = [
        f"# Reuse-Before-Build Verdict: {record['verdict']}",
        "",
        f"- **Need**: {record['need']}",
        f"- **Generated at**: {record['generated_at']}",
        f"- **Queries**: {', '.join(record.get('queries') or []) or '(none)'}",
        "",
        "## What I found",
        "",
        "| Repo | Stars | Last push | License | Gate | Total |",
        "|---|---:|---|---|---|---:|",
    ]
    for cand in record.get("candidates") or []:
        total = _numeric_total(cand.get("scores") or {})
        lines.append(
            f"| [{cand['repo']}]({cand['url']}) | {cand['stars']} | {cand['pushed_at']} "
            f"| {cand['license']} | {cand['gate']} | {total}/12 |"
        )
    lines.extend(
        [
            "",
            "## Verdict & Reason",
            "",
            f"**{record['verdict']}** — {record['reason']}",
            "",
            "## Next Action",
            "",
            f"- `{record['next_action']['kind']}`: {record['next_action']['text']}",
            "",
            VERDICT_JSON_BEGIN,
            json.dumps(record, ensure_ascii=False, indent=2),
            VERDICT_JSON_END,
            "",
        ]
    )
    return "\n".join(lines)


def extract_verdict_from_markdown(markdown: str) -> dict[str, Any] | None:
    pattern = re.compile(
        re.escape(VERDICT_JSON_BEGIN) + r"\s*(.*?)\s*" + re.escape(VERDICT_JSON_END),
        re.DOTALL,
    )
    match = pattern.search(markdown)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(1))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def check_verdict_staleness(
    record: dict[str, Any],
    fresh_by_repo: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compare a previously exported verdict against newly fetched repository metadata."""
    changes: list[dict[str, Any]] = []
    for old in record.get("candidates") or []:
        repo = old.get("repo", "")
        fresh = fresh_by_repo.get(repo)
        if not fresh:
            changes.append({"repo": repo, "status": "unavailable", "diff": ["fresh metadata unavailable"]})
            continue
        diffs: list[str] = []
        for field in ("pushed_at", "license", "stars"):
            if old.get(field) != fresh.get(field):
                diffs.append(f"{field}: {old.get(field)} -> {fresh.get(field)}")
        changes.append({"repo": repo, "status": "stale" if diffs else "current", "diff": diffs})
    any_stale = any(item["status"] == "stale" for item in changes)
    return {"stale": any_stale, "candidates": changes}
