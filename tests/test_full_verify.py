from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestFullVerify(unittest.TestCase):
    def test_full_verify_no_tests_passes_all_eight_gates(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "full_verify.py"), "--no-tests", "--json"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["passed"], 8)
        self.assertEqual(report["total"], 8)


if __name__ == "__main__":
    unittest.main()
