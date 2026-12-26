#!/usr/bin/env python3
"""Compile canonical reuse-before-build sources into per-host artifacts + dist/manifest.json.

Usage:
    python -m compiler.compile                 # compile all registered hosts into dist/
    python -m compiler.compile --check         # verify reproducibility, invariants, budgets, and dist drift
    python -m compiler.compile --host codex    # compile a single host slug
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from compiler.budgets import BudgetOverflowError, apply_budget, join_sections
from compiler.canonical import (
    ROOT,
    CanonicalSources,
    block_hash,
    extract_invariants_inner,
    load_canonical,
    sha256_bytes,
)
from compiler.manifest import (
    build_manifest,
    deterministic_timestamp,
    serialize_manifest,
)
from compiler.renderers import (
    RenderedArtifact,
    agents_md,
    chat_prompt,
    claude_md,
    cursor_mdc,
    skill_dir,
    system_prompt,
)

RENDERERS = {
    "skill_dir": skill_dir.render,
    "agents_md": agents_md.render,
    "claude_md": claude_md.render,
    "cursor_mdc": cursor_mdc.render,
    "chat_prompt": chat_prompt.render,
    "system_prompt": system_prompt.render,
}


@dataclass(frozen=True)
class CompiledHost:
    entry: dict
    files: dict[str, bytes]
    degraded: bool
    error: str | None


@dataclass(frozen=True)
class CompileResult:
    manifest: dict
    files: dict[str, bytes]
    failures: list[str]
    degraded_hosts: list[str]


def _default_budget(host: dict) -> dict:
    if "budget" in host and isinstance(host["budget"], dict):
        return host["budget"]
    return {"unit": "chars", "field": "file", "limit": 32000}


def _verify_invariants_intact(text: str, expected_digest: str) -> None:
    inner = extract_invariants_inner(text)
    actual_digest = f"sha256:{block_hash(inner)}"
    if actual_digest != expected_digest:
        msg = f"invariants digest mismatch: got {actual_digest}, expected {expected_digest}"
        raise ValueError(msg)


def compile_host(host: dict, sources: CanonicalSources) -> CompiledHost:
    slug = host["slug"]
    variant = host["variant"]
    renderer = RENDERERS.get(variant)
    if renderer is None:
        msg = f"{slug}: unsupported variant {variant!r}"
        raise ValueError(msg)

    rendered: RenderedArtifact = renderer(host, sources)
    budget_cfg = _default_budget(host)

    degraded = False
    error: str | None = None
    effective_class = host["class"]
    effective_variant = variant

    try:
        budget_res = apply_budget(slug, rendered.sections, budget_cfg)
    except BudgetOverflowError as exc:
        # Hard rule #3 (§6): fail loudly AND provide a degraded C-class fallback,
        # never silently ship a broken artifact with trimmed invariants.
        degraded = True
        error = str(exc)
        effective_class = "C"
        effective_variant = "chat_prompt"
        fallback_host = {**host, "class": "C", "variant": "chat_prompt", "lang": "zh"}
        rendered = chat_prompt.render(fallback_host, sources)
        fallback_text = join_sections(rendered.sections)
        budget_res = apply_budget(
            slug,
            rendered.sections,
            {
                "unit": budget_cfg["unit"],
                "field": budget_cfg["field"],
                "limit": max(int(budget_cfg["limit"]), len(fallback_text)),
            },
        )

    _verify_invariants_intact(budget_res.text, rendered.invariants_digest)

    primary_rel = f"{slug}/{rendered.primary_relpath}"
    primary_bytes = budget_res.text.encode("utf-8")
    files: dict[str, bytes] = {primary_rel: primary_bytes}
    for rel, content in sorted(rendered.extra_files.items()):
        files[f"{slug}/{rel}"] = content.encode("utf-8")

    file_records = [
        {
            "path": f"dist/{rel}",
            "bytes": len(raw),
            "sha256": sha256_bytes(raw),
        }
        for rel, raw in sorted(files.items())
    ]

    entry: dict = {
        "slug": slug,
        "name": host["name"],
        "class": host["class"],
        "effective_class": effective_class,
        "variant": effective_variant,
        "target": host["target"],
        "path": f"dist/{primary_rel}",
        "bytes": len(primary_bytes),
        "sha256": sha256_bytes(primary_bytes),
        "budget": {
            "unit": budget_res.unit,
            "field": budget_res.field,
            "limit": int(budget_cfg["limit"]),
            "used": budget_res.used,
        },
        "trimmed": budget_res.trimmed,
        "invariants_digest": rendered.invariants_digest,
        "verified_at": host["verified_at"],
        "source_url": host["source_url"],
        "frontmatter_valid": rendered.frontmatter_valid,
        "degraded": degraded,
        "files": file_records,
    }
    if "paths" in host:
        entry["paths"] = host["paths"]

    return CompiledHost(entry=entry, files=files, degraded=degraded, error=error)


def compile_all(
    root: Path | None = None,
    *,
    hosts_override: list[dict] | None = None,
    only_slugs: set[str] | None = None,
    generated_at: str | None = None,
) -> CompileResult:
    sources = load_canonical(root)
    host_list = hosts_override if hosts_override is not None else sources.registry["hosts"]
    if only_slugs:
        known = {h["slug"] for h in host_list}
        unknown = sorted(only_slugs - known)
        if unknown:
            msg = f"Unknown host slug(s): {', '.join(unknown)}"
            raise ValueError(msg)
        host_list = [h for h in host_list if h["slug"] in only_slugs]

    entries: list[dict] = []
    all_files: dict[str, bytes] = {}
    failures: list[str] = []
    degraded_hosts: list[str] = []

    for host in host_list:
        compiled = compile_host(host, sources)
        entries.append(compiled.entry)
        all_files.update(compiled.files)
        if compiled.degraded:
            degraded_hosts.append(host["slug"])
        if compiled.error:
            failures.append(compiled.error)

    timestamp = generated_at or deterministic_timestamp(sources.root)
    manifest = build_manifest(
        canonical_digest=sources.canonical_digest,
        entries=entries,
        generated_at=timestamp,
    )
    all_files["manifest.json"] = serialize_manifest(manifest).encode("utf-8")

    return CompileResult(
        manifest=manifest,
        files=all_files,
        failures=failures,
        degraded_hosts=degraded_hosts,
    )


def write_output(out_dir: Path, files: dict[str, bytes]) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, raw in sorted(files.items()):
        target = out_dir / Path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def verify_disk_matches(out_dir: Path, expected_files: dict[str, bytes]) -> list[str]:
    """Compare an existing dist/ directory byte-for-byte against freshly compiled output."""
    diffs: list[str] = []
    actual_relpaths = {
        p.relative_to(out_dir).as_posix()
        for p in out_dir.rglob("*")
        if p.is_file()
    }
    expected_relpaths = set(expected_files.keys())

    for missing in sorted(expected_relpaths - actual_relpaths):
        diffs.append(f"missing in {out_dir.name}/: {missing}")
    for extra in sorted(actual_relpaths - expected_relpaths):
        diffs.append(f"unexpected file in {out_dir.name}/: {extra}")
    for rel in sorted(expected_relpaths & actual_relpaths):
        actual = (out_dir / Path(rel)).read_bytes()
        if actual != expected_files[rel]:
            diffs.append(f"content drift in {out_dir.name}/: {rel}")
    return diffs


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            continue


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(
        description="Compile canonical reuse-before-build sources into dist/<host>/ + manifest.json"
    )
    parser.add_argument(
        "--out-dir",
        default="dist",
        help="Output directory (relative to repo root or absolute), default: dist",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify budgets, invariants, reproducibility, and existing dist/ consistency without modifying dist/",
    )
    parser.add_argument(
        "--host",
        action="append",
        default=[],
        help="Compile only the specified host slug (repeatable)",
    )
    args = parser.parse_args(argv)

    out_path = Path(args.out_dir)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    only_slugs = set(args.host) if args.host else None

    try:
        result = compile_all(ROOT, only_slugs=only_slugs)
    except (OSError, ValueError) as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        return 2

    if result.failures:
        for err in result.failures:
            print(f"FAIL  {err}", file=sys.stderr)
        return 1

    if args.check:
        # Verify deterministic reproducibility across two back-to-back builds.
        second = compile_all(ROOT, only_slugs=only_slugs)
        if result.files != second.files:
            print("FAIL  non-deterministic compiler output between consecutive runs", file=sys.stderr)
            return 1
        if out_path.exists():
            diffs = verify_disk_matches(out_path, result.files)
            if diffs:
                for diff in diffs[:20]:
                    print(f"FAIL  {diff}", file=sys.stderr)
                if len(diffs) > 20:
                    print(f"... and {len(diffs) - 20} more differences", file=sys.stderr)
                return 1
        print(
            f"PASS  compiled {len(result.manifest['entries'])} hosts "
            f"({len(result.files)} files, canonical={result.manifest['canonical_digest'][:23]}…)"
        )
        return 0

    write_output(out_path, result.files)
    print(
        f"OK  wrote {len(result.manifest['entries'])} hosts "
        f"({len(result.files)} files) to {out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
