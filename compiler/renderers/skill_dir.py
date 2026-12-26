"""Class A renderer: full Agent Skills directory package (`dist/<slug>/skill/`)."""

from __future__ import annotations

import re

from compiler.budgets import RenderSection
from compiler.canonical import CanonicalSources, parse_frontmatter
from compiler.renderers import RenderedArtifact

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def validate_skill_frontmatter(skill_md: str) -> bool:
    fm = parse_frontmatter(skill_md)
    if fm is None:
        return False
    name = fm.get("name", "")
    desc = fm.get("description", "")
    return bool(name and len(name) <= 64 and NAME_RE.match(name) and desc and len(desc) <= 1024)


def render(host: dict, sources: CanonicalSources) -> RenderedArtifact:
    extra_files: dict[str, str] = {
        "skill/localization.contract.json": sources.contract_json,
        "skill/prompt-digests.json": sources.prompt_digests_json,
    }
    for name, content in sources.references.items():
        extra_files[f"skill/references/{name}"] = content
    for name, content in sources.scripts.items():
        extra_files[f"skill/scripts/{name}"] = content

    return RenderedArtifact(
        primary_relpath="skill/SKILL.md",
        sections=[RenderSection("canonical-skill", sources.skill_md, trimmable=False)],
        invariants_digest=f"sha256:{sources.en_invariants_sha256}",
        frontmatter_valid=validate_skill_frontmatter(sources.skill_md),
        extra_files=extra_files,
    )
