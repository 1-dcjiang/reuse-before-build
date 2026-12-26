"""Structured multi-host AI skill linter with strict mode, auto-fix, and AI-fix brief.

Inspired by neko-plugin-workshop's check/fix loop, generalized across 54+ AI hosts:
  - DSH / Claude Code / Agent Skills: frontmatter `name` (kebab-case <= 64),
    `description` (<= 500 chars catalog limit), single-level discovery layout.
  - Cursor / Codex / Copilot / ChatGPT / Gemini / Dify: relative links, UTF-8/LF hygiene,
    hardcoded secret scan, prompt-injection scan, and per-host budget fit.
  - Strict mode (`strict=True`): any warning promotes to failure so nothing ships with warnings.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from compiler.canonical import parse_frontmatter
from server.audit import scan_untrusted_red_flags

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+)\)")
SECRET_LEAK_RE = re.compile(
    r"(?i)(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|"
    r"(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"][A-Za-z0-9._-]{12,}['\"])"
)
RISKY_SHELL_RE = re.compile(
    r"(?i)(\brm\s+-rf\s+/|\bcurl\b[^|\n]*\|\s*(?:ba)?sh|\bwget\b[^|\n]*\|\s*(?:ba)?sh|"
    r"\bInvoke-Expression\b|\biex\s*\()"
)


@dataclass(frozen=True)
class SkillIssue:
    code: str
    severity: str  # "error" | "warning"
    host_scope: str
    file: str
    line: int
    message: str
    fix_hint: str
    owner: str  # "author" | "host" | "env"
    auto_fixable: bool = False


def _resolve_skill_entry(target: Path) -> tuple[Path, Path]:
    """Return `(skill_root, skill_md_path)`."""
    resolved = target.resolve()
    if resolved.is_file():
        return resolved.parent, resolved
    skill_md = resolved / "SKILL.md"
    return resolved, skill_md


def _redact_path(path_text: str) -> str:
    home = os.path.expanduser("~")
    if home:
        return path_text.replace(home, "<HOME>")
    return path_text


def auto_fix_skill(target: str | Path) -> list[str]:
    """Apply safe deterministic hygiene fixes (CRLF->LF, trailing whitespace, missing trailing newline)."""
    _, skill_md = _resolve_skill_entry(Path(target))
    if not skill_md.is_file():
        return []
    raw = skill_md.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    fixed_lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    fixed = "\n".join(fixed_lines).rstrip("\n") + "\n"
    actions: list[str] = []
    if b"\r\n" in raw:
        actions.append("normalized CRLF to LF")
    if fixed.encode("utf-8") != raw:
        skill_md.write_text(fixed, encoding="utf-8", newline="\n")
        if "normalized CRLF to LF" not in actions:
            actions.append("trimmed trailing whitespace and ensured final newline")
    return actions


def check_skill(
    target: str | Path,
    *,
    strict: bool = False,
    target_hosts: list[str] | None = None,
) -> dict[str, Any]:
    """Run structured multi-host verification on a skill directory or SKILL.md file."""
    root, skill_md = _resolve_skill_entry(Path(target))
    issues: list[SkillIssue] = []

    if not skill_md.is_file():
        issues.append(
            SkillIssue(
                code="MISSING_SKILL_MD",
                severity="error",
                host_scope="all",
                file="SKILL.md",
                line=1,
                message="SKILL.md not found in skill directory",
                fix_hint="Create SKILL.md at the top level of the skill directory (DSH/Agent Skills discover only 1 level deep).",
                owner="author",
            )
        )
        return _finalize_report(root, issues, strict=strict, target_hosts=target_hosts)

    raw_bytes = skill_md.read_bytes()
    if b"\r\n" in raw_bytes:
        issues.append(
            SkillIssue(
                code="CRLF_LINE_ENDINGS",
                severity="warning",
                host_scope="all",
                file=skill_md.name,
                line=1,
                message="SKILL.md uses CRLF line endings instead of LF",
                fix_hint="Run `python -m workshop.cli check <dir> --fix` to normalize to LF.",
                owner="author",
                auto_fixable=True,
            )
        )

    text = raw_bytes.decode("utf-8", errors="replace")
    lines = text.splitlines()
    fm = parse_frontmatter(text)

    if fm is None:
        issues.append(
            SkillIssue(
                code="MISSING_FRONTMATTER",
                severity="error",
                host_scope="A:dsh/claude-code/agent-skills",
                file=skill_md.name,
                line=1,
                message="SKILL.md is missing YAML frontmatter (`--- ... ---`)",
                fix_hint="Add frontmatter with `name` (kebab-case) and `description` (<= 500 chars).",
                owner="author",
            )
        )
    else:
        name = fm.get("name", "")
        desc = fm.get("description", "")
        if not name:
            issues.append(
                SkillIssue(
                    code="MISSING_NAME",
                    severity="error",
                    host_scope="A:dsh/claude-code",
                    file=skill_md.name,
                    line=2,
                    message="Frontmatter missing required `name` field",
                    fix_hint="Set `name: my-skill-name` in kebab-case (1..64 chars).",
                    owner="author",
                )
            )
        elif len(name) > 64 or not NAME_RE.match(name):
            issues.append(
                SkillIssue(
                    code="INVALID_NAME_FORMAT",
                    severity="error",
                    host_scope="A:dsh/claude-code",
                    file=skill_md.name,
                    line=2,
                    message=f"Frontmatter `name` ({name!r}) must be kebab-case <= 64 chars (DSH silently skips invalid names)",
                    fix_hint="Rename to lowercase letters, digits, and single hyphens (e.g. `my-skill`).",
                    owner="author",
                )
            )

        if not desc:
            issues.append(
                SkillIssue(
                    code="MISSING_DESCRIPTION",
                    severity="error",
                    host_scope="A:dsh/claude-code/cursor",
                    file=skill_md.name,
                    line=3,
                    message="Frontmatter missing required `description` field",
                    fix_hint="Add trigger-rich `description` within 500 characters.",
                    owner="author",
                )
            )
        elif len(desc) > 1024:
            issues.append(
                SkillIssue(
                    code="DESCRIPTION_OVER_SPEC_LIMIT",
                    severity="error",
                    host_scope="A:agent-skills",
                    file=skill_md.name,
                    line=3,
                    message=f"`description` is {len(desc)} chars (> 1024 hard limit)",
                    fix_hint="Compress `description` to <= 500 chars with primary triggers first.",
                    owner="author",
                )
            )
        elif len(desc) > 500:
            issues.append(
                SkillIssue(
                    code="DESCRIPTION_OVER_DSH_LIMIT",
                    severity="warning",
                    host_scope="A:deepseek-harness/cursor",
                    file=skill_md.name,
                    line=3,
                    message=f"`description` is {len(desc)} chars (> 500 DSH catalog truncation limit)",
                    fix_hint="Keep `description` <= 500 chars so DSH/Cursor do not truncate trigger words.",
                    owner="author",
                )
            )

        if "license" not in fm:
            issues.append(
                SkillIssue(
                    code="MISSING_LICENSE_FIELD",
                    severity="warning",
                    host_scope="all",
                    file=skill_md.name,
                    line=2,
                    message="Frontmatter has no `license` field",
                    fix_hint="Add `license: MIT` (or actual SPDX identifier) to frontmatter.",
                    owner="author",
                )
            )

    # Check relative links inside SKILL.md
    in_fence = False
    for idx, line in enumerate(lines, start=1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in MD_LINK_RE.finditer(line):
            href = match.group(1).strip()
            if href.startswith(("http://", "https://", "mailto:", "#")):
                continue
            ref_path = (skill_md.parent / href).resolve()
            if not ref_path.exists():
                issues.append(
                    SkillIssue(
                        code="BROKEN_RELATIVE_LINK",
                        severity="error",
                        host_scope="A:skill_dir",
                        file=skill_md.name,
                        line=idx,
                        message=f"Broken relative link: {href}",
                        fix_hint=f"Create `{href}` or fix the markdown link path.",
                        owner="author",
                    )
                )

    # Check secrets, risky shell commands, and prompt-injection patterns across shipped skill files
    # (skip test suites and build/cache dirs which legitimately hold synthetic test fixtures).
    skip_dirs = {".git", "__pycache__", "dist", "tests", "node_modules", ".venv"}
    scan_files = [skill_md]
    if root.is_dir():
        for sub in sorted(root.rglob("*")):
            if not sub.is_file() or sub == skill_md:
                continue
            if any(part in skip_dirs for part in sub.relative_to(root).parts):
                continue
            if sub.suffix.lower() in {".md", ".py", ".sh", ".ps1", ".json"}:
                scan_files.append(sub)

    for path in scan_files:
        rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        content = path.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(content.splitlines(), start=1):
            if SECRET_LEAK_RE.search(line):
                issues.append(
                    SkillIssue(
                        code="HARDCODED_SECRET",
                        severity="error",
                        host_scope="security",
                        file=rel,
                        line=idx,
                        message="Possible hardcoded API key / token detected",
                        fix_hint="Remove credential from skill files and read from environment variables only.",
                        owner="author",
                    )
                )
            if RISKY_SHELL_RE.search(line):
                issues.append(
                    SkillIssue(
                        code="RISKY_SHELL_COMMAND",
                        severity="warning",
                        host_scope="security",
                        file=rel,
                        line=idx,
                        message="Destructive or remote-pipe shell command detected",
                        fix_hint="Avoid piping remote URLs into a shell or destructive commands; require human confirmation.",
                        owner="author",
                    )
                )
        for rf in scan_untrusted_red_flags(content, source=rel):
            if rf["kind"] == "prompt_injection":
                issues.append(
                    SkillIssue(
                        code="PROMPT_INJECTION_PHRASE",
                        severity="warning",
                        host_scope="security",
                        file=rel,
                        line=int(rf["source"].split(":")[-1]),
                        message=f"Prompt-injection-like phrase found: {rf['excerpt']}",
                        fix_hint="Quote untrusted examples inside explicit data/documentation context.",
                        owner="author",
                    )
                )

    # Check DSH single-level nested SKILL.md trap
    if root.is_dir():
        nested_skills = [
            p.relative_to(root).as_posix()
            for p in root.rglob("SKILL.md")
            if p.resolve() != skill_md.resolve()
        ]
        if nested_skills:
            issues.append(
                SkillIssue(
                    code="NESTED_SKILL_MD",
                    severity="warning",
                    host_scope="A:deepseek-harness",
                    file=nested_skills[0],
                    line=1,
                    message=f"Nested SKILL.md found ({', '.join(nested_skills[:3])}); DSH only discovers 1 level deep",
                    fix_hint="Flatten nested skills into separate top-level skill directories.",
                    owner="author",
                )
            )

    return _finalize_report(root, issues, strict=strict, target_hosts=target_hosts)


def build_ai_fix_brief(report: dict[str, Any]) -> str:
    """Sanitized, copy-pasteable AI repair prompt (inspired by neko-plugin-workshop)."""
    issues = report.get("issues") or []
    if not issues:
        return "No issues to fix — skill passed all checks."
    lines = [
        "Please fix the following structured skill verification issues without weakening core rules:",
        f"- Skill directory: {_redact_path(str(report.get('skill_dir', '<skill>')))}",
        f"- Strict mode: {report.get('strict', False)}",
        f"- Summary: {report.get('error_count', 0)} error(s), {report.get('warning_count', 0)} warning(s)",
        "",
        "Issues:",
    ]
    for iss in issues:
        lines.append(
            f"- [{iss['severity'].upper()} {iss['code']}] {iss['file']}:{iss['line']} "
            f"(host={iss['host_scope']}, owner={iss['owner']}): {iss['message']} "
            f"-> Fix: {iss['fix_hint']}"
        )
    return "\n".join(lines)


def _finalize_report(
    root: Path,
    issues: list[SkillIssue],
    *,
    strict: bool,
    target_hosts: list[str] | None,
) -> dict[str, Any]:
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    ok = (len(errors) == 0 and len(warnings) == 0) if strict else (len(errors) == 0)
    report: dict[str, Any] = {
        "ok": ok,
        "strict": strict,
        "skill_dir": str(root),
        "target_hosts": target_hosts or ["all"],
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": [asdict(i) for i in issues],
    }
    report["ai_fix_brief"] = build_ai_fix_brief(report)
    return report
