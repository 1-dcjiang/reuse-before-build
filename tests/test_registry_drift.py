from __future__ import annotations

import datetime as dt
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "hosts.registry.json"
SCHEMA_PATH = ROOT / "contracts" / "hosts.registry.schema.json"
ADAPTERS_PATH = ROOT / "references" / "host-adapters.md"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_RE = re.compile(r"^https?://\S+$")

CLASS_ALLOWED_VARIANTS = {
    "A": {"skill_dir"},
    "B": {"agents_md", "claude_md", "cursor_mdc"},
    "C": {"chat_prompt"},
    "D": {"system_prompt"},
}


def github_heading_anchor(title: str) -> str:
    """GitHub-flavored Markdown heading slugification (matches host-adapters.md TOC)."""
    text = title.strip().lower()
    # Keep ASCII word chars, CJK unified ideographs, spaces, and hyphens; drop punctuation.
    cleaned = re.sub(r"[^a-z0-9\u4e00-\u9fff\s-]", "", text)
    return re.sub(r"\s+", "-", cleaned.strip())


def extract_doc_anchors(markdown: str) -> set[str]:
    anchors: set[str] = set()
    in_fence = False
    for line in markdown.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if match:
            anchors.add(github_heading_anchor(match.group(1)))
    return anchors


def extract_section_table_cells(markdown: str, anchor: str, col_index: int) -> list[str]:
    """Return data cells from column `col_index` of the markdown table under `anchor`."""
    lines = markdown.splitlines()
    in_section = False
    rows: list[str] = []
    for line in lines:
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            if in_section:
                break
            if github_heading_anchor(heading.group(1)) == anchor:
                in_section = True
            continue
        if not in_section:
            continue
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", cell) for cell in cells if cell):
            continue
        if len(cells) > col_index:
            rows.append(cells[col_index])
    # Drop the header row.
    return rows[1:] if len(rows) > 1 else []


def split_host_mentions(cell: str) -> list[str]:
    """Split a table cell listing one or more hosts (separated by `、` or `/`) into tokens."""
    # Protect parenthetical notes such as `Claude（Skills / Claude Code）` or `GitHub Copilot（Chat / Coding Agent）`.
    protected = re.sub(r"（[^）]*）", lambda m: m.group(0).replace("/", "§").replace("、", "¤"), cell)
    parts = re.split(r"[、/]", protected)
    tokens: list[str] = []
    for part in parts:
        token = part.replace("§", "/").replace("¤", "、").strip()
        token = re.sub(r"\s*等$", "", token).strip()
        if token:
            tokens.append(token)
    return tokens


def registry_lookup_keys(hosts: list[dict]) -> set[str]:
    keys: set[str] = set()
    for host in hosts:
        keys.add(host["slug"].casefold())
        keys.add(host["name"].casefold())
        for alias in host.get("doc_aliases", []):
            keys.add(alias.casefold())
    return keys


class TestRegistryDrift(unittest.TestCase):
    """门禁 1：hosts.registry.json 与 references/host-adapters.md 双向全覆盖，防止幽灵支持。"""

    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.adapters_md = ADAPTERS_PATH.read_text(encoding="utf-8")
        cls.doc_anchors = extract_doc_anchors(cls.adapters_md)

    def test_registry_matches_frozen_schema(self):
        self.assertIsInstance(self.registry, dict)
        self.assertEqual(set(self.registry.keys()), {"version", "hosts"})
        self.assertEqual(self.registry["version"], 1)

        hosts = self.registry["hosts"]
        self.assertIsInstance(hosts, list)
        self.assertGreaterEqual(len(hosts), 50, "宿主矩阵应覆盖 50+ 宿主")

        host_schema = self.schema["properties"]["hosts"]["items"]
        required_keys = set(host_schema["required"])
        allowed_keys = set(host_schema["properties"].keys())
        allowed_classes = set(host_schema["properties"]["class"]["enum"])
        allowed_variants = set(host_schema["properties"]["variant"]["enum"])
        allowed_units = set(host_schema["properties"]["budget"]["properties"]["unit"]["enum"])

        seen_slugs: set[str] = set()
        for entry in hosts:
            with self.subTest(slug=entry.get("slug")):
                self.assertIsInstance(entry, dict)
                missing = required_keys - set(entry.keys())
                extra = set(entry.keys()) - allowed_keys
                self.assertFalse(missing, f"缺少必需字段：{missing}")
                self.assertFalse(extra, f"存在 schema 未允许字段：{extra}")

                slug = entry["slug"]
                self.assertRegex(slug, SLUG_RE)
                self.assertNotIn(slug, seen_slugs, f"重复 slug：{slug}")
                seen_slugs.add(slug)

                self.assertIn(entry["class"], allowed_classes)
                self.assertIn(entry["variant"], allowed_variants)
                self.assertIn(
                    entry["variant"],
                    CLASS_ALLOWED_VARIANTS[entry["class"]],
                    f"{slug}: class={entry['class']} 与 variant={entry['variant']} 不匹配",
                )

                self.assertRegex(entry["verified_at"], DATE_RE)
                dt.date.fromisoformat(entry["verified_at"])
                self.assertRegex(entry["source_url"], URL_RE)

                if "budget" in entry:
                    budget = entry["budget"]
                    self.assertEqual(set(budget.keys()), {"unit", "field", "limit"})
                    self.assertIn(budget["unit"], allowed_units)
                    self.assertIsInstance(budget["field"], str)
                    self.assertTrue(budget["field"])
                    self.assertIsInstance(budget["limit"], int)
                    self.assertGreaterEqual(budget["limit"], 1)

                if "paths" in entry:
                    self.assertEqual(set(entry["paths"].keys()), {"win", "mac", "linux"})

    def test_every_registry_anchor_exists_in_host_adapters(self):
        for entry in self.registry["hosts"]:
            with self.subTest(slug=entry["slug"], anchor=entry["doc_anchor"]):
                self.assertIn(
                    entry["doc_anchor"],
                    self.doc_anchors,
                    f"{entry['slug']} 的 doc_anchor={entry['doc_anchor']!r} 在 host-adapters.md 中不存在",
                )

    def test_every_prose_table_host_exists_in_registry(self):
        lookup = registry_lookup_keys(self.registry["hosts"])

        table_specs = [
            ("先认清四类落位", 1),
            ("b-类规则文件对照", 0),
            ("c-类聊天平台落位", 0),
        ]
        missing: list[tuple[str, str]] = []
        for anchor, col in table_specs:
            cells = extract_section_table_cells(self.adapters_md, anchor, col)
            self.assertTrue(cells, f"未在 {anchor} 下解析到宿主表格")
            for cell in cells:
                for token in split_host_mentions(cell):
                    if token.casefold() not in lookup:
                        missing.append((anchor, token))

        self.assertEqual(
            missing,
            [],
            f"host-adapters.md 散文表格里有宿主未在 hosts.registry.json 登记：{missing}",
        )


if __name__ == "__main__":
    unittest.main()
