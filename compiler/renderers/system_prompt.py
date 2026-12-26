"""Class D renderer: self-hosted agent system prompt."""

from __future__ import annotations

from compiler.canonical import CanonicalSources
from compiler.renderers import RenderedArtifact
from compiler.renderers._common import standard_en_sections


def render(host: dict, sources: CanonicalSources) -> RenderedArtifact:
    header = (
        f"# System Prompt — Reuse Before Build ({host['name']} · v{sources.version})\n\n"
        f"> Placement: {host['target']}. Bind `search`, `fetch`, and `gh` tools if available; "
        "without network/tools, output a copy-paste search checklist and mark facts unverified.\n\n"
        "## Core rules"
    )
    sections = standard_en_sections(
        header=header,
        host=host,
        sources=sources,
        changed=f"system-prompt({host['slug']})",
        unsupported="host-specific-tool-bindings-supplied-at-runtime",
    )
    return RenderedArtifact(
        primary_relpath="system_prompt.md",
        sections=sections,
        invariants_digest=f"sha256:{sources.en_invariants_sha256}",
        frontmatter_valid=None,
        extra_files={},
    )
