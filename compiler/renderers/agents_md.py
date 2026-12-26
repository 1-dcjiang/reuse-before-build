"""Class B renderer: AGENTS.md and repository rule markdown files."""

from __future__ import annotations

from compiler.canonical import CanonicalSources
from compiler.renderers import RenderedArtifact
from compiler.renderers._common import standard_en_sections


def _target_relpath(target: str) -> str:
    cleaned = target.strip().lstrip("/")
    if not cleaned or cleaned.endswith("/") or "*" in cleaned:
        return "AGENTS.md"
    return cleaned


def render(host: dict, sources: CanonicalSources) -> RenderedArtifact:
    relpath = _target_relpath(host["target"])
    header = (
        f"# Reuse Before Build ({host['name']})\n\n"
        f"> Target: `{host['target']}` · Canonical v{sources.version}\n\n"
        "## Core rules"
    )
    sections = standard_en_sections(
        header=header,
        host=host,
        sources=sources,
        changed=f"repo-rule-file({relpath})",
        unsupported="none",
    )
    return RenderedArtifact(
        primary_relpath=relpath,
        sections=sections,
        invariants_digest=f"sha256:{sources.en_invariants_sha256}",
        frontmatter_valid=None,
        extra_files={},
    )
