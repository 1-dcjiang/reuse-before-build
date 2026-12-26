"""Renderer registry mapping host variants to renderer implementations."""

from __future__ import annotations

from dataclasses import dataclass

from compiler.budgets import RenderSection


@dataclass(frozen=True)
class RenderedArtifact:
    """Intermediate rendered output before budget enforcement and disk emission."""

    primary_relpath: str
    sections: list[RenderSection]
    invariants_digest: str
    frontmatter_valid: bool | None
    extra_files: dict[str, str]
