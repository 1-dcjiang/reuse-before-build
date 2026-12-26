from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler.budgets import BudgetOverflowError
from compiler.canonical import (
    block_hash,
    extract_invariants_inner,
    load_canonical,
    parse_frontmatter,
)
from compiler.compile import (
    compile_all,
    compile_host,
    verify_disk_matches,
    write_output,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA_PATH = ROOT / "contracts" / "manifest.schema.json"
VERIFY_SCRIPT = ROOT / "scripts" / "verify_localized.py"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PREF_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class TestCompileInvariants(unittest.TestCase):
    """门禁 2 + 3：全量产物含完整 INVARIANTS、预算合规、frontmatter 合法、可复现且可检测漂移。"""

    @classmethod
    def setUpClass(cls):
        cls.sources = load_canonical(ROOT)
        cls.schema = json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.result = compile_all(ROOT)

    def test_all_hosts_compile_without_failures_or_degradation(self):
        self.assertEqual(self.result.failures, [])
        self.assertEqual(self.result.degraded_hosts, [])
        self.assertEqual(
            len(self.result.manifest["entries"]),
            len(self.sources.registry["hosts"]),
        )

    def test_manifest_conforms_to_frozen_schema(self):
        manifest = self.result.manifest
        self.assertEqual(
            set(manifest.keys()),
            set(self.schema["required"]),
        )
        self.assertEqual(manifest["version"], 1)
        self.assertRegex(manifest["canonical_digest"], PREF_SHA256_RE)

        entry_schema = self.schema["properties"]["entries"]["items"]
        required_keys = set(entry_schema["required"])
        allowed_keys = set(entry_schema["properties"].keys())

        for entry in manifest["entries"]:
            with self.subTest(slug=entry["slug"]):
                self.assertFalse(required_keys - set(entry.keys()))
                self.assertFalse(set(entry.keys()) - allowed_keys)
                self.assertRegex(entry["sha256"], SHA256_RE)
                self.assertRegex(entry["invariants_digest"], PREF_SHA256_RE)
                self.assertIsInstance(entry["trimmed"], list)

                budget = entry["budget"]
                self.assertEqual(set(budget.keys()), {"unit", "field", "limit", "used"})
                self.assertLessEqual(
                    budget["used"],
                    budget["limit"],
                    f"{entry['slug']} 超出预算：{budget}",
                )

    def test_invariants_block_is_byte_identical_in_every_artifact(self):
        valid_digests = {
            f"sha256:{self.sources.en_invariants_sha256}",
            f"sha256:{self.sources.zh_invariants_sha256}",
        }
        for entry in self.result.manifest["entries"]:
            rel = entry["path"].removeprefix("dist/")
            text = self.result.files[rel].decode("utf-8")
            with self.subTest(slug=entry["slug"], path=entry["path"]):
                inner = extract_invariants_inner(text)
                digest = f"sha256:{block_hash(inner)}"
                self.assertIn(digest, valid_digests)
                self.assertEqual(digest, entry["invariants_digest"])
                if digest == f"sha256:{self.sources.en_invariants_sha256}":
                    self.assertIn(self.sources.en_invariants_block, text)
                else:
                    self.assertIn(self.sources.zh_invariants_block, text)

    def test_frontmatter_valid_for_frontmatter_variants(self):
        for entry in self.result.manifest["entries"]:
            if entry["variant"] in {"skill_dir", "cursor_mdc"}:
                with self.subTest(slug=entry["slug"], variant=entry["variant"]):
                    self.assertTrue(entry["frontmatter_valid"])
                    rel = entry["path"].removeprefix("dist/")
                    text = self.result.files[rel].decode("utf-8")
                    fm = parse_frontmatter(text)
                    self.assertIsNotNone(fm)
                    assert fm is not None
                    self.assertLessEqual(len(fm["description"]), 500)

    def test_all_six_variants_pass_independent_verify_localized(self):
        """每种变体抽检至少一个真实产物，独立校验脚本 verify_localized.py 必须 PASS。"""
        tmp = Path(tempfile.mkdtemp(prefix="rbb_verify_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        write_output(tmp, self.result.files)

        seen_variants: set[str] = set()
        for entry in self.result.manifest["entries"]:
            variant = entry["variant"]
            if variant in seen_variants:
                continue
            seen_variants.add(variant)
            rel = entry["path"].removeprefix("dist/")
            target = tmp / Path(rel)
            if variant == "skill_dir":
                # Class A ships verbatim canonical SKILL.md; verify invariants hash directly.
                self.assertEqual(
                    target.read_text(encoding="utf-8"),
                    self.sources.skill_md,
                )
                continue
            with self.subTest(slug=entry["slug"], variant=variant):
                proc = subprocess.run(
                    [sys.executable, str(VERIFY_SCRIPT), str(target)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                    timeout=30,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"{entry['slug']} ({variant}) 未通过 verify_localized.py：\n{proc.stdout}\n{proc.stderr}",
                )
                self.assertIn("PASS", proc.stdout)

        self.assertEqual(
            seen_variants,
            {"skill_dir", "agents_md", "claude_md", "cursor_mdc", "chat_prompt", "system_prompt"},
        )

    def test_tight_budget_trims_only_examples_and_preserves_invariants(self):
        agents_entry = next(
            e for e in self.result.manifest["entries"] if e["slug"] == "agents-md"
        )
        self.assertIn("worked-examples", agents_entry["trimmed"])
        self.assertLessEqual(agents_entry["budget"]["used"], agents_entry["budget"]["limit"])

    def test_impossible_budget_fails_and_degrades_to_class_c(self):
        impossible_host = {
            "slug": "tiny-host",
            "name": "Tiny Host",
            "class": "B",
            "target": "AGENTS.md",
            "variant": "agents_md",
            "lang": "en",
            "budget": {"unit": "chars", "field": "file", "limit": 200},
            "verified_at": "2026-12-25",
            "source_url": "https://example.com",
            "doc_anchor": "b-类规则文件对照",
        }
        compiled = compile_host(impossible_host, self.sources)
        self.assertTrue(compiled.degraded)
        self.assertIsNotNone(compiled.error)
        self.assertEqual(compiled.entry["effective_class"], "C")
        self.assertEqual(compiled.entry["variant"], "chat_prompt")
        self.assertEqual(
            compiled.entry["invariants_digest"],
            f"sha256:{self.sources.zh_invariants_sha256}",
        )
        # compile_all must report failure loudly rather than silently succeeding.
        res = compile_all(ROOT, hosts_override=[impossible_host])
        self.assertEqual(res.degraded_hosts, ["tiny-host"])
        self.assertEqual(len(res.failures), 1)
        self.assertIn("degrade to class C", res.failures[0])
        self.assertTrue(issubclass(BudgetOverflowError, ValueError))

    def test_deterministic_and_detects_hand_edited_dist_drift(self):
        second = compile_all(ROOT)
        self.assertEqual(self.result.files, second.files)

        tmp = Path(tempfile.mkdtemp(prefix="rbb_dist_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        write_output(tmp, self.result.files)
        self.assertEqual(verify_disk_matches(tmp, self.result.files), [])

        # Tamper with one compiled artifact and ensure drift is caught.
        tampered = tmp / "codex" / "AGENTS.md"
        tampered.write_text("tampered\n", encoding="utf-8")
        diffs = verify_disk_matches(tmp, self.result.files)
        self.assertEqual(diffs, ["content drift in " + tmp.name + "/: codex/AGENTS.md"])

    def test_cli_check_exits_zero(self):
        proc = subprocess.run(
            [sys.executable, "-m", "compiler.compile", "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main()
