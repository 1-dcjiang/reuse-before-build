"""Class B renderer: Cursor .cursor/rules/reuse-before-build.mdc."""

from __future__ import annotations

from compiler.canonical import CanonicalSources, parse_frontmatter
from compiler.renderers import RenderedArtifact
from compiler.renderers._common import standard_en_sections


def validate_mdc_frontmatter(text: str) -> bool:
    fm = parse_frontmatter(text)
    if fm is None:
        return False
    desc = fm.get("description", "")
    return bool(desc and len(desc) <= 500 and "globs" in fm and "alwaysApply" in fm)


def render(host: dict, sources: CanonicalSources) -> RenderedArtifact:
    frontmatter = (
        "---\n"
        "name: reuse-before-build\n"
        f"description: {sources.description}\n"
        'globs: ["**/*"]\n'
        "alwaysApply: true\n"
        "---\n\n"
        "# Reuse Before Build (Cursor Rule)\n\n"
        "## Core rules"
    )
    sections = standard_en_sections(
        header=frontmatter,
        host=host,
        sources=sources,
        changed="cursor-mdc-frontmatter(.cursor/rules/reuse-before-build.mdc)",
        unsupported="none",
    )
    return RenderedArtifact(
        primary_relpath=".cursor/rules/reuse-before-build.mdc",
        sections=sections,
        invariants_digest=f"sha256:{sources.en_invariants_sha256}",
        frontmatter_valid=validate_mdc_frontmatter(frontmatter),
        extra_files={},
    )
