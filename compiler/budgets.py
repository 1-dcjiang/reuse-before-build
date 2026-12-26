"""Per-host budget enforcement and rule-safe section trimming.

Trimming policy (v1.3.0 §6):
- Allowed to trim (in priority order): `worked-examples`, `secondary-table-notes`.
- Forbidden to trim: `RBB:INVARIANTS`, `When not to reuse`, hard constraints,
  untrusted-repo rules, and `localized:` declaration.
- If the protected core still exceeds the budget limit, raise `BudgetOverflowError`
  so the compiler fails loudly and emits a degraded C-class fallback instead of
  silently shipping a broken artifact.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from compiler.canonical import parse_frontmatter

ALLOWED_TRIM_IDS = frozenset({"worked-examples", "secondary-table-notes"})


@dataclass(frozen=True)
class RenderSection:
    section_id: str
    content: str
    trimmable: bool = False


@dataclass(frozen=True)
class BudgetResult:
    text: str
    unit: str
    field: str
    limit: int
    used: int
    trimmed: list[str]


class BudgetOverflowError(ValueError):
    """Raised when protected rules alone exceed the host's configured budget."""

    def __init__(self, slug: str, field: str, used: int, limit: int, unit: str) -> None:
        self.slug = slug
        self.field = field
        self.used = used
        self.limit = limit
        self.unit = unit
        super().__init__(
            f"{slug}: protected rules exceed budget on {field} "
            f"({used} > {limit} {unit}); refusing to trim invariants — degrade to class C"
        )


def measure_units(text: str, unit: str) -> int:
    if unit == "chars":
        return len(text)
    if unit == "tokens":
        # Conservative offline heuristic (~4 ASCII bytes or ~1.5 CJK chars per token).
        return max(1, math.ceil(len(text.encode("utf-8")) / 3.5)) if text else 0
    msg = f"Unsupported budget unit: {unit!r}"
    raise ValueError(msg)


def measure_field(text: str, field: str, unit: str) -> int:
    if field == "description":
        fm = parse_frontmatter(text)
        if fm is None or "description" not in fm:
            msg = "Budget targets frontmatter `description`, but artifact has no description field"
            raise ValueError(msg)
        return measure_units(fm["description"], unit)
    return measure_units(text, unit)


def join_sections(sections: list[RenderSection]) -> str:
    parts = [s.content.strip("\n") for s in sections if s.content.strip()]
    return "\n\n".join(parts) + "\n"


def apply_budget(
    slug: str,
    sections: list[RenderSection],
    budget: dict,
) -> BudgetResult:
    unit = str(budget["unit"])
    field = str(budget["field"])
    limit = int(budget["limit"])

    active = list(sections)
    trimmed: list[str] = []
    text = join_sections(active)
    used = measure_field(text, field, unit)

    if used <= limit:
        return BudgetResult(
            text=text,
            unit=unit,
            field=field,
            limit=limit,
            used=used,
            trimmed=trimmed,
        )

    # Description field budgets cannot be solved by trimming body sections.
    if field == "description":
        raise BudgetOverflowError(slug, field, used, limit, unit)

    # Trim only explicitly trimmable sections in priority order.
    for section in list(active):
        if not section.trimmable:
            continue
        if section.section_id not in ALLOWED_TRIM_IDS:
            msg = f"Section {section.section_id!r} is not in ALLOWED_TRIM_IDS"
            raise ValueError(msg)
        active.remove(section)
        trimmed.append(section.section_id)
        text = join_sections(active)
        used = measure_field(text, field, unit)
        if used <= limit:
            return BudgetResult(
                text=text,
                unit=unit,
                field=field,
                limit=limit,
                used=used,
                trimmed=trimmed,
            )

    raise BudgetOverflowError(slug, field, used, limit, unit)
