"""Class B renderer: CLAUDE.md repository instruction file."""

from __future__ import annotations

from compiler.canonical import CanonicalSources
from compiler.renderers import RenderedArtifact
from compiler.renderers._common import standard_en_sections


def render(host: dict, sources: CanonicalSources) -> RenderedArtifact:
    header = (
        "# CLAUDE.md — Reuse Before Build\n\n"
        f"> Canonical v{sources.version} · Coexists with `AGENTS.md` and `.claude/skills/reuse-before-build/`.\n\n"
        "## Core rules"
    )
    sections = standard_en_sections(
        header=header,
        host=host,
        sources=sources,
        changed="claude-md-memory-file(CLAUDE.md)",
        unsupported="none",
    )
    return RenderedArtifact(
        primary_relpath="CLAUDE.md",
        sections=sections,
        invariants_digest=f"sha256:{sources.en_invariants_sha256}",
        frontmatter_valid=None,
        extra_files={},
    )
