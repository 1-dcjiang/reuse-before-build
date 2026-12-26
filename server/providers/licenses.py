"""SPDX license compatibility scoring and obligations (aligned with repo-triage.md)."""

from __future__ import annotations

from dataclasses import dataclass

PERMISSIVE_SPDX = frozenset({
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "0BSD",
    "Unlicense",
    "CC0-1.0",
    "Zlib",
})
WEAK_COPYLEFT_SPDX = frozenset({
    "MPL-2.0",
    "LGPL-2.1",
    "LGPL-2.1-only",
    "LGPL-2.1-or-later",
    "LGPL-3.0",
    "LGPL-3.0-only",
    "LGPL-3.0-or-later",
    "EPL-2.0",
})
STRONG_COPYLEFT_SPDX = frozenset({
    "GPL-2.0",
    "GPL-2.0-only",
    "GPL-2.0-or-later",
    "GPL-3.0",
    "GPL-3.0-only",
    "GPL-3.0-or-later",
})
NETWORK_COPYLEFT_SPDX = frozenset({
    "AGPL-3.0",
    "AGPL-3.0-only",
    "AGPL-3.0-or-later",
})

OBLIGATIONS_BY_GROUP = {
    "permissive": "Keep copyright & LICENSE notice (Apache-2.0 also requires NOTICE + patent terms).",
    "weak-copyleft": "File/library-level copyleft: disclose modifications to the covered files/library.",
    "strong-copyleft": "Copyleft on distribution: derivative works distributed must disclose source under same license.",
    "network-copyleft": "Network copyleft (AGPL): offering over a network triggers full source disclosure.",
    "none": "No LICENSE = all rights reserved; do not copy or contribute.",
    "unknown": "Unrecognized or custom license — read LICENSE file manually before reusing.",
}


@dataclass(frozen=True)
class LicenseAssessment:
    spdx: str
    category: str
    score: int  # 0..2 scale per repo-triage.md
    obligation: str


def normalize_spdx(raw: str | None) -> str:
    if not raw:
        return "NOASSERTION"
    cleaned = raw.strip()
    if cleaned.upper() in {"NONE", "NOASSERTION", "UNAVAILABLE"}:
        return cleaned.upper()
    return cleaned


def assess_license(raw: str | None) -> LicenseAssessment:
    spdx = normalize_spdx(raw)
    if spdx in {"NONE", "NOASSERTION"}:
        return LicenseAssessment(spdx=spdx, category="none", score=0, obligation=OBLIGATIONS_BY_GROUP["none"])
    if spdx == "UNAVAILABLE":
        return LicenseAssessment(
            spdx="unavailable",
            category="unknown",
            score=0,
            obligation="License could not be fetched; verify LICENSE manually.",
        )
    if spdx in PERMISSIVE_SPDX:
        return LicenseAssessment(spdx=spdx, category="permissive", score=2, obligation=OBLIGATIONS_BY_GROUP["permissive"])
    if spdx in WEAK_COPYLEFT_SPDX:
        return LicenseAssessment(
            spdx=spdx,
            category="weak-copyleft",
            score=2,
            obligation=OBLIGATIONS_BY_GROUP["weak-copyleft"],
        )
    if spdx in STRONG_COPYLEFT_SPDX:
        return LicenseAssessment(
            spdx=spdx,
            category="strong-copyleft",
            score=1,
            obligation=OBLIGATIONS_BY_GROUP["strong-copyleft"],
        )
    if spdx in NETWORK_COPYLEFT_SPDX:
        return LicenseAssessment(
            spdx=spdx,
            category="network-copyleft",
            score=0,
            obligation=OBLIGATIONS_BY_GROUP["network-copyleft"],
        )
    return LicenseAssessment(spdx=spdx, category="unknown", score=1, obligation=OBLIGATIONS_BY_GROUP["unknown"])
