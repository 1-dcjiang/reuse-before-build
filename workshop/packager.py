"""Universal multi-host packager: compile ANY AI skill to any of the 54 registered hosts."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from compiler.canonical import ROOT, normalize_lf, parse_frontmatter, sha256_bytes

REGISTRY_PATH = ROOT / "hosts.registry.json"
ZIP_FIXED_TIME = (2026, 12, 25, 0, 0, 0)
SKIP_DIRS = frozenset({".git", "__pycache__", "dist", "node_modules", ".venv"})


def load_hosts_registry(root: Path = ROOT) -> list[dict]:
    data = json.loads((root / "hosts.registry.json").read_text(encoding="utf-8"))
    return list(data["hosts"])


def _strip_frontmatter(text: str) -> str:
    lines = normalize_lf(text).splitlines()
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                return "\n".join(lines[idx + 1 :]).lstrip("\n")
    return normalize_lf(text)


def _compact_for_chat(name: str, description: str, body: str, limit: int) -> tuple[str, bool]:
    """Produce a chat-box-safe prompt preserving core headings/rules within `limit` chars."""
    header = f"# {name}\n\n{description}\n\n"
    full = (header + body.strip() + "\n").strip() + "\n"
    if len(full) <= limit:
        return full, False

    # Keep numbered rules & headings first so rules survive tight chat budgets (e.g. 1500 chars).
    kept_lines: list[str] = [f"# {name}", "", description, ""]
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^(#{1,3}\s|\d+\.\s|-\s)", s):
            candidate = "\n".join([*kept_lines, s]) + "\n"
            if len(candidate) <= limit:
                kept_lines.append(s)
    result = "\n".join(kept_lines).rstrip() + "\n"
    if len(result) > limit:
        result = result[: max(1, limit - 2)].rstrip() + "…\n"
    return result, True


def compile_generic_skill(
    skill_path: str | Path,
    *,
    hosts: list[str] | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Compile any AI skill directory or SKILL.md into artifacts for the requested host slugs."""
    target = Path(skill_path).resolve()
    skill_root = target.parent if target.is_file() else target
    skill_md_path = target if target.is_file() else (target / "SKILL.md")
    if not skill_md_path.is_file():
        msg = f"SKILL.md not found at {skill_md_path}"
        raise ValueError(msg)

    raw_md = normalize_lf(skill_md_path.read_text(encoding="utf-8"))
    fm = parse_frontmatter(raw_md) or {}
    skill_name = fm.get("name") or skill_root.name
    description = fm.get("description") or f"AI skill: {skill_name}"
    body = _strip_frontmatter(raw_md)

    all_hosts = load_hosts_registry(root)
    if hosts:
        wanted = set(hosts)
        known = {h["slug"] for h in all_hosts}
        unknown = sorted(wanted - known)
        if unknown:
            msg = f"Unknown host slug(s): {', '.join(unknown)}"
            raise ValueError(msg)
        selected = [h for h in all_hosts if h["slug"] in wanted]
    else:
        selected = all_hosts

    # Collect extra bundle files for Class A skill_dir hosts (DSH / Claude Code / Agent Skills)
    bundle_extras: dict[str, bytes] = {}
    if skill_root.is_dir():
        for sub in sorted(skill_root.rglob("*")):
            if not sub.is_file() or sub.resolve() == skill_md_path.resolve():
                continue
            rel_parts = sub.relative_to(skill_root).parts
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            bundle_extras[sub.relative_to(skill_root).as_posix()] = sub.read_bytes()

    files: dict[str, bytes] = {}
    entries: list[dict[str, Any]] = []

    for host in selected:
        slug = host["slug"]
        variant = host["variant"]
        budget = host.get("budget") or {"unit": "chars", "field": "file", "limit": 8000}
        limit = int(budget["limit"])
        trimmed = False

        if variant == "skill_dir":
            primary_rel = f"{slug}/{skill_name}/SKILL.md"
            primary_text = raw_md
            for extra_rel, extra_bytes in bundle_extras.items():
                files[f"{slug}/{skill_name}/{extra_rel}"] = extra_bytes
            used = len(description) if budget["field"] == "description" else len(primary_text)
        elif variant == "cursor_mdc":
            primary_rel = f"{slug}/.cursor/rules/{skill_name}.mdc"
            desc_safe = description[:500]
            primary_text = (
                "---\n"
                f"name: {skill_name}\n"
                f"description: {desc_safe}\n"
                'globs: ["**/*"]\n'
                "alwaysApply: true\n"
                "---\n\n"
                f"{body.strip()}\n"
            )
            used = len(desc_safe) if budget["field"] == "description" else len(primary_text)
        elif variant == "claude_md":
            primary_rel = f"{slug}/CLAUDE.md"
            primary_text, trimmed = _compact_for_chat(f"CLAUDE.md — {skill_name}", description, body, limit)
            used = len(primary_text)
        elif variant == "agents_md":
            target_file = host["target"].strip().lstrip("/")
            if not target_file or target_file.endswith("/") or "*" in target_file:
                target_file = "AGENTS.md"
            primary_rel = f"{slug}/{target_file}"
            primary_text, trimmed = _compact_for_chat(f"{skill_name} ({host['name']})", description, body, limit)
            used = len(primary_text)
        elif variant == "chat_prompt":
            primary_rel = f"{slug}/chat_prompt.md"
            primary_text, trimmed = _compact_for_chat(skill_name, description, body, limit)
            used = len(primary_text)
        else:  # system_prompt
            primary_rel = f"{slug}/system_prompt.md"
            primary_text, trimmed = _compact_for_chat(
                f"System Prompt — {skill_name} ({host['name']})",
                f"Placement: {host['target']}. {description}",
                body,
                limit,
            )
            used = len(primary_text)

        raw_out = primary_text.encode("utf-8")
        files[primary_rel] = raw_out
        entries.append(
            {
                "host": slug,
                "name": host["name"],
                "class": host["class"],
                "variant": variant,
                "target": host["target"],
                "path": primary_rel,
                "bytes": len(raw_out),
                "sha256": sha256_bytes(raw_out),
                "budget": {
                    "unit": budget["unit"],
                    "field": budget["field"],
                    "limit": limit,
                    "used": used,
                    "ok": used <= limit,
                },
                "trimmed": trimmed,
            }
        )

    manifest = {
        "version": 1,
        "skill": skill_name,
        "description": description,
        "host_count": len(entries),
        "entries": entries,
    }
    files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return {"manifest": manifest, "files": files}


def write_skill_bundle(
    skill_path: str | Path,
    out_dir: str | Path,
    *,
    hosts: list[str] | None = None,
    make_zip: bool = True,
) -> dict[str, Any]:
    """Write compiled multi-host artifacts (+ optional deterministic zip & SHA256SUMS) to `out_dir`."""
    result = compile_generic_skill(skill_path, hosts=hosts)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    skill_name = result["manifest"]["skill"]

    for rel, raw in sorted(result["files"].items()):
        dest = out / Path(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)

    zip_path: Path | None = None
    sums_path: Path | None = None
    if make_zip:
        zip_path = out / f"{skill_name}-multi-host.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel, raw in sorted(result["files"].items()):
                info = zipfile.ZipInfo(filename=f"{skill_name}/{rel}", date_time=ZIP_FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, raw)
        zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        man_sha = hashlib.sha256((out / "manifest.json").read_bytes()).hexdigest()
        sums_path = out / "SHA256SUMS"
        sums_path.write_text(
            f"{zip_sha}  {zip_path.name}\n{man_sha}  manifest.json\n",
            encoding="utf-8",
            newline="\n",
        )

    return {
        "out_dir": str(out),
        "manifest": result["manifest"],
        "zip_path": str(zip_path) if zip_path else None,
        "sha256sums": str(sums_path) if sums_path else None,
    }
