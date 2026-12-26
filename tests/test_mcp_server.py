from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from mcp.server import RbbMcpServer
from server.app import EvidenceService

ROOT = Path(__file__).resolve().parents[1]


class TestMcpServer(unittest.TestCase):
    def setUp(self):
        def fake_gh_search(query: str, *, limit: int = 6, cache=None):
            return [
                {
                    "repo": "acme/autoclip",
                    "url": "https://github.com/acme/autoclip",
                    "description": "video highlight clipper",
                    "stars": 1200,
                    "pushed_at": "2026-12-20T00:00:00Z",
                    "license": "MIT",
                    "open_issues": 8,
                    "archived": False,
                    "topics": ["video"],
                }
            ], None

        def fake_npm(query: str, *, limit: int = 4, cache=None):
            return [], None

        self.server = RbbMcpServer(
            EvidenceService(
                root=ROOT,
                gh_search=fake_gh_search,
                gh_issues=lambda *a, **kw: ([], None),
                npm_search=fake_npm,
                crates_search=lambda *a, **kw: ([], None),
                pypi_lookup=lambda *a, **kw: (None, None),
                hn_search=lambda *a, **kw: ([], None),
            )
        )

    def test_initialize_and_list_four_tools(self):
        init = self.server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init is not None
        self.assertEqual(init["result"]["serverInfo"]["name"], "reuse-before-build")

        notif = self.server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertIsNone(notif)

        listed = self.server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert listed is not None
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "rbb_candidates",
                "rbb_verdict",
                "rbb_pack",
                "rbb_check",
                "rbb_audit",
                "rbb_workshop_check",
                "rbb_workshop_sandbox",
                "rbb_workshop_pack",
            ],
        )

    def test_all_four_tools_via_jsonrpc(self):
        # 1. rbb_candidates
        cands_resp = self.server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "rbb_candidates", "arguments": {"need": "video highlight clipper"}},
            }
        )
        assert cands_resp is not None
        self.assertFalse(cands_resp["result"]["isError"])
        cands_data = cands_resp["result"]["structuredContent"]
        self.assertEqual(cands_data["candidates"][0]["repo"], "acme/autoclip")

        # 2. rbb_verdict
        verdict_resp = self.server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "rbb_verdict",
                    "arguments": {
                        "candidates": cands_data["candidates"],
                        "need": "video highlight clipper",
                    },
                },
            }
        )
        assert verdict_resp is not None
        self.assertIn(verdict_resp["result"]["structuredContent"]["verdict"], {"Join", "Extend", "Fork", "Build"})

        # 3. rbb_pack
        pack_resp = self.server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "rbb_pack", "arguments": {"host": "cursor"}},
            }
        )
        assert pack_resp is not None
        pack = pack_resp["result"]["structuredContent"]
        self.assertEqual(pack["target"], ".cursor/rules/reuse-before-build.mdc")
        self.assertIn("RBB:INVARIANTS:BEGIN", pack["content"])

        # 4. rbb_check
        check_resp = self.server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "rbb_check", "arguments": {"host": "cursor", "text": pack["content"]}},
            }
        )
        assert check_resp is not None
        self.assertTrue(check_resp["result"]["structuredContent"]["ok"])

    def test_stdio_subprocess_roundtrip(self):
        requests = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "rbb_pack", "arguments": {"host": "codex"}},
                    }
                ),
            ]
        ) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "mcp.server"],
            cwd=str(ROOT),
            input=requests,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]["id"], 1)
        self.assertEqual(len(lines[1]["result"]["tools"]), 8)
        self.assertEqual(lines[2]["result"]["structuredContent"]["target"], "AGENTS.md")


if __name__ == "__main__":
    unittest.main()
