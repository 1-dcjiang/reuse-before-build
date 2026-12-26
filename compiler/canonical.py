"""Read-only loader for canonical reuse-before-build sources."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INVARIANTS_BEGIN = "RBB:INVARIANTS:BEGIN"
INVARIANTS_END = "RBB:INVARIANTS:END"


@dataclass(frozen=True)
class CanonicalSources:
    root: Path
    version: str
    description: str
    skill_md: str
    zh_guide_md: str
    en_invariants_inner: str
    en_invariants_block: str
    en_invariants_sha256: str
    zh_invariants_inner: str
    zh_invariants_block: str
    zh_invariants_sha256: str
    canonical_digest: str
    references: dict[str, str]
    scripts: dict[str, str]
    contract_json: str
    prompt_digests_json: str
    registry: dict


def normalize_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha256_text(text: str) -> str:
    return hashlib.sha256(normalize_lf(text).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def block_hash(inner: str) -> str:
    norm = "\n".join(line.rstrip() for line in normalize_lf(inner).strip().splitlines())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def parse_frontmatter(text: str) -> dict[str, str] | None:
    lines = normalize_lf(text).splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            data: dict[str, str] = {}
            for line in lines[1:idx]:
                if ":" in line and not line.startswith((" ", "\t")):
                    key, val = line.split(":", 1)
                    data[key.strip()] = val.strip()
            return data
    return None


def extract_invariants_inner(text: str) -> str:
    """Extract the canonical RBB:INVARIANTS block outside fenced code blocks."""
    lines = normalize_lf(text).splitlines()
    in_fence = False
    fenced: list[bool] = []
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            fenced.append(True)
            continue
        fenced.append(in_fence)

    begin_rx = re.compile(rf"^<!--\s*{re.escape(INVARIANTS_BEGIN)}\s*-->$")
    end_rx = re.compile(rf"^<!--\s*{re.escape(INVARIANTS_END)}\s*-->$")

    begins = [i for i, ln in enumerate(lines) if not fenced[i] and begin_rx.match(ln.strip())]
    ends = [i for i, ln in enumerate(lines) if not fenced[i] and end_rx.match(ln.strip())]
    for b in begins:
        e = next((x for x in ends if x > b), None)
        if e is not None:
            return "\n".join(lines[b + 1 : e]).strip()
    msg = "Canonical source missing <!-- RBB:INVARIANTS:BEGIN -->...<!-- RBB:INVARIANTS:END -->"
    raise ValueError(msg)


def _compute_canonical_digest(root: Path, files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        content = normalize_lf(path.read_text(encoding="utf-8")).encode("utf-8")
        digest.update(rel + b"\0" + content + b"\0")
    return f"sha256:{digest.hexdigest()}"


def load_canonical(root: Path | None = None) -> CanonicalSources:
    base = (root or ROOT).resolve()
    skill_path = base / "SKILL.md"
    zh_path = base / "references" / "zh-guide.md"
    contract_path = base / "localization.contract.json"
    digests_path = base / "prompt-digests.json"
    registry_path = base / "hosts.registry.json"

    skill_md = normalize_lf(skill_path.read_text(encoding="utf-8"))
    zh_guide_md = normalize_lf(zh_path.read_text(encoding="utf-8"))
    contract_json = normalize_lf(contract_path.read_text(encoding="utf-8"))
    prompt_digests_json = normalize_lf(digests_path.read_text(encoding="utf-8"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))

    fm = parse_frontmatter(skill_md) or {}
    version = fm.get("version", "")
    description = fm.get("description", "")
    if not version or not description:
        msg = "SKILL.md frontmatter must provide both version and description"
        raise ValueError(msg)

    en_inner = extract_invariants_inner(skill_md)
    en_sha = block_hash(en_inner)
    contract = json.loads(contract_json)
    expected_sha = str((contract.get("block") or {}).get("canonical_sha256") or "").lower()
    if expected_sha and en_sha != expected_sha:
        msg = (
            f"SKILL.md invariants sha256 ({en_sha}) does not match "
            f"localization.contract.json ({expected_sha})"
        )
        raise ValueError(msg)

    zh_inner = extract_invariants_inner(zh_guide_md)
    zh_sha = block_hash(zh_inner)

    ref_files = sorted((base / "references").glob("*.md"))
    references = {
        p.name: normalize_lf(p.read_text(encoding="utf-8"))
        for p in ref_files
    }
    script_files = sorted((base / "scripts").glob("*.py"))
    scripts = {
        p.name: normalize_lf(p.read_text(encoding="utf-8"))
        for p in script_files
    }

    digest_inputs = [
        skill_path,
        contract_path,
        digests_path,
        registry_path,
        *ref_files,
    ]
    canonical_digest = _compute_canonical_digest(base, digest_inputs)

    return CanonicalSources(
        root=base,
        version=version,
        description=description,
        skill_md=skill_md,
        zh_guide_md=zh_guide_md,
        en_invariants_inner=en_inner,
        en_invariants_block=f"<!-- {INVARIANTS_BEGIN} -->\n{en_inner}\n<!-- {INVARIANTS_END} -->",
        en_invariants_sha256=en_sha,
        zh_invariants_inner=zh_inner,
        zh_invariants_block=f"<!-- {INVARIANTS_BEGIN} -->\n{zh_inner}\n<!-- {INVARIANTS_END} -->",
        zh_invariants_sha256=zh_sha,
        canonical_digest=canonical_digest,
        references=references,
        scripts=scripts,
        contract_json=contract_json,
        prompt_digests_json=prompt_digests_json,
        registry=registry,
    )
