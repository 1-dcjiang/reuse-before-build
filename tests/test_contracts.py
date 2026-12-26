from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "contracts"

EXPECTED_SCHEMAS = {
    "hosts.registry.schema.json": {"version", "hosts"},
    "manifest.schema.json": {"version", "generated_at", "canonical_digest", "entries"},
    "verdict.schema.json": {
        "version",
        "need",
        "queries",
        "generated_at",
        "candidates",
        "verdict",
        "reason",
        "next_action",
    },
}


class TestFrozenContracts(unittest.TestCase):
    """三份冻结契约必须合法、带 draft 2020-12 声明，且顶层必需字段完整。"""

    def test_all_three_schemas_exist_and_parse(self):
        for filename, required_keys in EXPECTED_SCHEMAS.items():
            with self.subTest(schema=filename):
                path = CONTRACTS_DIR / filename
                self.assertTrue(path.is_file(), f"缺少契约文件：{filename}")
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    data.get("$schema"),
                    "https://json-schema.org/draft/2020-12/schema",
                )
                self.assertEqual(data.get("type"), "object")
                self.assertEqual(set(data.get("required", [])), required_keys)
                self.assertEqual(data["properties"]["version"].get("const"), 1)

    def test_host_registry_schema_enums(self):
        schema = json.loads(
            (CONTRACTS_DIR / "hosts.registry.schema.json").read_text(encoding="utf-8")
        )
        host_props = schema["properties"]["hosts"]["items"]["properties"]
        self.assertEqual(host_props["class"]["enum"], ["A", "B", "C", "D"])
        self.assertEqual(
            host_props["variant"]["enum"],
            [
                "skill_dir",
                "agents_md",
                "claude_md",
                "cursor_mdc",
                "chat_prompt",
                "system_prompt",
            ],
        )

    def test_verdict_schema_has_exactly_four_verdicts(self):
        schema = json.loads(
            (CONTRACTS_DIR / "verdict.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            schema["properties"]["verdict"]["enum"],
            ["Join", "Extend", "Fork", "Build"],
        )

    def test_gitignore_excludes_dist(self):
        lines = [
            line.strip()
            for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertIn("dist/", lines)


if __name__ == "__main__":
    unittest.main()
