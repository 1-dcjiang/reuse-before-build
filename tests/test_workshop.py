from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from workshop.checker import auto_fix_skill, check_skill
from workshop.packager import write_skill_bundle
from workshop.sandbox import run_sandbox
from workshop.scaffold import scaffold_skill
from workshop.templates import list_templates

ROOT = Path(__file__).resolve().parents[1]


class TestUniversalSkillWorkshop(unittest.TestCase):
    def test_templates_scaffold_strict_check_sandbox_and_pack_end_to_end(self):
        self.assertGreaterEqual(len(list_templates()), 4)

        tmp = Path(tempfile.mkdtemp(prefix="rbb_ws_"))
        self.addCleanup(shutil.rmtree, tmp, True)

        skill_dir, files = scaffold_skill(
            name="Drink Water Reminder",
            goal="Remind the user to hydrate every 30 minutes with a brief check-in",
            out_dir=tmp / "skills",
            template_id="tool-skill",
        )
        self.assertEqual(skill_dir.name, "drink-water-reminder")
        self.assertGreaterEqual(len(files), 4)

        # Strict check must pass with 0 errors and 0 warnings on freshly scaffolded skill.
        report = check_skill(skill_dir, strict=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["warning_count"], 0)

        # 7-step dry-run sandbox must pass all 7 steps cleanly.
        sbx = run_sandbox(skill_dir, strict=True)
        self.assertTrue(sbx["ok"], sbx)
        self.assertEqual(len(sbx["steps"]), 7)
        self.assertTrue(all(st["status"] in {"pass", "needs_confirm"} for st in sbx["steps"]))

        # Pack to ALL 54 hosts + zip + SHA256SUMS!
        bundle = write_skill_bundle(skill_dir, tmp / "out")
        self.assertGreaterEqual(bundle["manifest"]["host_count"], 54)
        self.assertTrue(Path(bundle["zip_path"]).is_file())
        self.assertTrue(Path(bundle["sha256sums"]).is_file())

        with zipfile.ZipFile(bundle["zip_path"]) as zf:
            names = set(zf.namelist())
            self.assertIn("drink-water-reminder/deepseek-harness/drink-water-reminder/SKILL.md", names)
            self.assertIn("drink-water-reminder/cursor/.cursor/rules/drink-water-reminder.mdc", names)
            self.assertIn("drink-water-reminder/chatgpt/chat_prompt.md", names)
            self.assertIn("drink-water-reminder/dify/system_prompt.md", names)

    def test_strict_mode_auto_fix_and_secret_detection(self):
        tmp = Path(tempfile.mkdtemp(prefix="rbb_ws_bad_"))
        self.addCleanup(shutil.rmtree, tmp, True)

        # Skill with CRLF + missing license + long description (>500) + leaked secret
        bad = tmp / "bad-skill"
        bad.mkdir()
        (bad / "SKILL.md").write_bytes(
            (
                "---\r\n"
                "name: Bad_Name\r\n"
                f"description: {'x' * 520}\r\n"
                "---\r\n"
                "token = 'sk-abcdefghijklmnopqrstuvwxyz123456'\r\n"
            ).encode("utf-8")
        )
        rep = check_skill(bad, strict=True)
        self.assertFalse(rep["ok"])
        codes = {i["code"] for i in rep["issues"]}
        self.assertIn("CRLF_LINE_ENDINGS", codes)
        self.assertIn("INVALID_NAME_FORMAT", codes)
        self.assertIn("DESCRIPTION_OVER_DSH_LIMIT", codes)
        self.assertIn("HARDCODED_SECRET", codes)
        self.assertIn("Please fix the following", rep["ai_fix_brief"])

        # Auto-fix cleans CRLF without touching semantic issues.
        actions = auto_fix_skill(bad)
        self.assertIn("normalized CRLF to LF", actions)
        rep2 = check_skill(bad, strict=True)
        self.assertNotIn("CRLF_LINE_ENDINGS", {i["code"] for i in rep2["issues"]})

    def test_cli_sandbox_on_repo_root_skill(self):
        proc = subprocess.run(
            [sys.executable, "-m", "workshop.cli", "sandbox", str(ROOT), "--json"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        parsed = json.loads(proc.stdout)
        self.assertTrue(parsed["ok"])
        self.assertEqual(len(parsed["steps"]), 7)


if __name__ == "__main__":
    unittest.main()
