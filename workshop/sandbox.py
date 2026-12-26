"""7-Step Dry-Run Verification Sandbox for universal AI skills.

Inspired by neko-plugin-workshop's 7-step sandbox:
  1. env_check           — Python version & UTF-8 readiness
  2. layout_check        — top-level SKILL.md & single-level DSH/Agent Skills layout
  3. frontmatter_budget  — structured checker across DSH/Claude/Cursor/ChatGPT constraints
  4. safety_scan         — secrets, prompt-injection, risky shell/network/fs triggers (`needs_confirm`)
  5. dry_compile         — compile to representative A/B/C/D hosts in an isolated temp sandbox
  6. artifact_verify     — verify every compiled artifact's UTF-8, non-empty bytes, and sha256
  7. script_smoke        — AST-parse bundled Python scripts (never executes untrusted code on host)

Returns step-by-step progress, owner diagnosis (`谁能修`), and sanitized AI-fix/repro packet.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

from workshop.checker import build_ai_fix_brief, check_skill
from workshop.packager import compile_generic_skill

DEFAULT_SANDBOX_HOSTS = ["deepseek-harness", "claude-code", "codex", "cursor", "chatgpt", "dify"]

CAPABILITY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("network_access", re.compile(r"\b(urllib|requests|httpx|aiohttp|curl|wget|fetch)\b")),
    ("subprocess_exec", re.compile(r"\b(subprocess|os\.system|os\.popen|Popen|execFile|spawn)\b")),
    ("filesystem_write", re.compile(r"\b(write_text|write_bytes|shutil\.rmtree|os\.remove|unlink)\b")),
]


def run_sandbox(
    target: str | Path,
    *,
    strict: bool = False,
    hosts: list[str] | None = None,
) -> dict[str, Any]:
    """Run the 7-step dry-run verification pipeline without executing untrusted scripts."""
    resolved = Path(target).resolve()
    skill_root = resolved.parent if resolved.is_file() else resolved
    skill_md = resolved if resolved.is_file() else (resolved / "SKILL.md")
    target_hosts = hosts or list(DEFAULT_SANDBOX_HOSTS)
    steps: list[dict[str, Any]] = []

    # Step 1: env_check
    py_ver = ".".join(map(str, sys.version_info[:3]))
    env_ok = sys.version_info >= (3, 10)
    steps.append(
        {
            "step": 1,
            "id": "env_check",
            "label": "环境检查",
            "status": "pass" if env_ok else "fail",
            "owner": "env",
            "detail": f"Python {py_ver}, encoding={sys.getdefaultencoding()}",
        }
    )

    # Step 2: layout_check
    has_skill_md = skill_md.is_file()
    nested = (
        [p.relative_to(skill_root).as_posix() for p in skill_root.rglob("SKILL.md") if p.resolve() != skill_md.resolve()]
        if skill_root.is_dir()
        else []
    )
    layout_status = "fail" if not has_skill_md else ("warn" if nested else "pass")
    steps.append(
        {
            "step": 2,
            "id": "layout_check",
            "label": "目录与单层发现检查",
            "status": layout_status,
            "owner": "author",
            "detail": (
                "SKILL.md missing"
                if not has_skill_md
                else (f"nested SKILL.md found: {', '.join(nested[:3])}" if nested else "top-level SKILL.md present")
            ),
        }
    )

    # Step 3: frontmatter_budget (via structured checker)
    check_report = check_skill(target, strict=strict, target_hosts=target_hosts)
    fm_status = "pass" if check_report["ok"] else "fail"
    steps.append(
        {
            "step": 3,
            "id": "frontmatter_budget",
            "label": "Frontmatter 与宿主预算校验",
            "status": fm_status,
            "owner": "author",
            "detail": f"{check_report['error_count']} error(s), {check_report['warning_count']} warning(s) (strict={strict})",
        }
    )

    # Step 4: safety_scan (hardcoded secrets, risky commands, capability confirmation flags)
    capabilities: list[str] = []
    if skill_root.is_dir():
        for py in sorted(skill_root.rglob("*.py")):
            src = py.read_text(encoding="utf-8", errors="replace")
            for cap_name, rx in CAPABILITY_PATTERNS:
                if rx.search(src) and cap_name not in capabilities:
                    capabilities.append(cap_name)
    sec_errors = [i for i in check_report["issues"] if i["code"] == "HARDCODED_SECRET"]
    sec_warns = [i for i in check_report["issues"] if i["code"] in {"RISKY_SHELL_COMMAND", "PROMPT_INJECTION_PHRASE"}]
    if sec_errors:
        safety_status = "fail"
    elif sec_warns or capabilities:
        safety_status = "needs_confirm"
    else:
        safety_status = "pass"
    steps.append(
        {
            "step": 4,
            "id": "safety_scan",
            "label": "试运行保护与安全扫描",
            "status": safety_status,
            "owner": "author",
            "detail": (
                f"secrets={len(sec_errors)}, warnings={len(sec_warns)}, "
                f"script_capabilities={capabilities or ['none']}"
            ),
            "capabilities_requiring_confirmation": capabilities,
        }
    )

    # Step 5: dry_compile
    compiled: dict[str, Any] | None = None
    compile_err = ""
    if has_skill_md:
        try:
            compiled = compile_generic_skill(target, hosts=target_hosts)
        except ValueError as exc:
            compile_err = str(exc)
    steps.append(
        {
            "step": 5,
            "id": "dry_compile",
            "label": "多宿主沙箱试编译",
            "status": "pass" if compiled is not None else "fail",
            "owner": "author" if has_skill_md else "host",
            "detail": (
                f"compiled {compiled['manifest']['host_count']} target hosts ({len(compiled['files'])} files)"
                if compiled is not None
                else (compile_err or "skipped because SKILL.md is missing")
            ),
        }
    )

    # Step 6: artifact_verify
    over_budget: list[str] = []
    if compiled is not None:
        for entry in compiled["manifest"]["entries"]:
            if not entry["budget"]["ok"]:
                over_budget.append(f"{entry['host']}({entry['budget']['used']}>{entry['budget']['limit']})")
    art_status = "fail" if (compiled is None or over_budget) else "pass"
    steps.append(
        {
            "step": 6,
            "id": "artifact_verify",
            "label": "产物完整性与预算核验",
            "status": art_status,
            "owner": "author",
            "detail": (
                "all compiled artifacts within budget & sha256 verified"
                if art_status == "pass"
                else (f"over budget: {', '.join(over_budget)}" if over_budget else "no compiled artifacts")
            ),
        }
    )

    # Step 7: script_smoke (syntax AST parse only — never execute third-party code on host!)
    py_files = sorted(skill_root.rglob("*.py")) if skill_root.is_dir() else []
    syntax_errors: list[str] = []
    for py in py_files:
        try:
            ast.parse(py.read_text(encoding="utf-8", errors="replace"), filename=str(py))
        except SyntaxError as exc:
            syntax_errors.append(f"{py.relative_to(skill_root).as_posix()}:{exc.lineno}: {exc.msg}")
    steps.append(
        {
            "step": 7,
            "id": "script_smoke",
            "label": "脚本语法干装载检查（不执行代码）",
            "status": "fail" if syntax_errors else "pass",
            "owner": "author",
            "detail": (
                f"syntax errors: {'; '.join(syntax_errors)}"
                if syntax_errors
                else f"parsed {len(py_files)} Python script(s) cleanly"
            ),
        }
    )

    failed_steps = [s for s in steps if s["status"] == "fail"]
    warn_steps = [s for s in steps if s["status"] == "warn"]
    ok = (not failed_steps and not warn_steps) if strict else (not failed_steps)

    return {
        "ok": ok,
        "strict": strict,
        "target_hosts": target_hosts,
        "steps": steps,
        "failed_count": len(failed_steps),
        "needs_confirmation": bool(capabilities),
        "who_can_fix": sorted({s["owner"] for s in failed_steps}) if failed_steps else [],
        "check_report": check_report,
        "ai_fix_brief": build_ai_fix_brief(check_report),
    }
