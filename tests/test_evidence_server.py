from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from server.app import EvidenceHTTPServer, EvidenceService, resolve_bind_config


def _request_json(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    token: str = "",
) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        finally:
            exc.close()


class TestEvidenceHTTPServer(unittest.TestCase):
    def setUp(self):
        def fake_gh_search(query: str, *, limit: int = 6, cache=None):
            return [
                {
                    "repo": "acme/autoclip",
                    "url": "https://github.com/acme/autoclip",
                    "description": "video highlight clipper",
                    "stars": 1400,
                    "pushed_at": "2026-12-20T00:00:00Z",
                    "license": "MIT",
                    "open_issues": 10,
                    "archived": False,
                    "topics": ["video"],
                }
            ], None

        def fake_gh_repo(repo: str, *, cache=None):
            return {
                "repo": repo,
                "url": f"https://github.com/{repo}",
                "description": "video highlight clipper",
                "stars": 1400,
                "pushed_at": "2026-12-20T00:00:00Z",
                "license": "MIT",
                "open_issues": 10,
                "prs_welcome": True,
                "has_contributing": True,
                "archived": False,
                "topics": ["video"],
            }, None

        def fake_npm(query: str, *, limit: int = 4, cache=None):
            return [], None

        self.svc = EvidenceService(
            gh_search=fake_gh_search,
            gh_repo=fake_gh_repo,
            gh_issues=lambda *a, **kw: ([], None),
            npm_search=fake_npm,
            crates_search=lambda *a, **kw: ([], None),
            pypi_lookup=lambda *a, **kw: (None, None),
            hn_search=lambda *a, **kw: ([], None),
        )
        self.httpd = EvidenceHTTPServer(("127.0.0.1", 0), self.svc)
        port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def test_bind_security_defaults_and_lan_token_guard(self):
        host, port, token = resolve_bind_config(allow_lan=False, port=8787, token="")
        self.assertEqual((host, port, token), ("127.0.0.1", 8787, ""))
        with self.assertRaisesRegex(ValueError, "--allow-lan requires"):
            resolve_bind_config(allow_lan=True, port=8787, token="")
        host2, _, tok2 = resolve_bind_config(allow_lan=True, port=8787, token="secret-123")
        self.assertEqual((host2, tok2), ("0.0.0.0", "secret-123"))

    def test_all_five_api_endpoints_and_recheck(self):
        # 1. /api/discover
        status, disc = _request_json(
            self.base_url,
            "/api/discover",
            method="POST",
            body={"need": "video highlight clipper", "lang": "python", "limit": 6},
        )
        self.assertEqual(status, 200)
        self.assertTrue(disc["queries"])
        self.assertEqual(disc["candidates"][0]["repo"], "acme/autoclip")

        # 2. /api/score
        status, scored = _request_json(
            self.base_url,
            "/api/score",
            method="POST",
            body={"repo": "acme/autoclip", "need": "video highlight clipper"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(scored["gate"], "green")
        self.assertIn("activity", scored["evidence"])

        # 3. /api/verdict
        status, verd = _request_json(
            self.base_url,
            "/api/verdict",
            method="POST",
            body={"candidates": [scored["candidate"]], "need": "video highlight clipper"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(verd["verdict"], "Join")
        self.assertIn("next_action", verd)
        self.assertIn("RBB:VERDICT:JSON:BEGIN", verd["markdown"])

        # 4. /api/recheck
        status, recheck = _request_json(
            self.base_url,
            "/api/recheck",
            method="POST",
            body={"markdown": verd["markdown"]},
        )
        self.assertEqual(status, 200)
        self.assertFalse(recheck["stale"])

        # 5. /api/pack/{slug}
        status, pack = _request_json(self.base_url, "/api/pack/codex")
        self.assertEqual(status, 200)
        self.assertEqual(pack["entry"]["slug"], "codex")
        self.assertIn("RBB:INVARIANTS:BEGIN", pack["content"])

        # 6. /api/verify (good & tampered)
        status, ok_ver = _request_json(
            self.base_url,
            "/api/verify",
            method="POST",
            body={"slug": "codex", "text": pack["content"]},
        )
        self.assertEqual(status, 200)
        self.assertTrue(ok_ver["ok"])
        self.assertEqual(ok_ver["issues"], [])

        status, bad_ver = _request_json(
            self.base_url,
            "/api/verify",
            method="POST",
            body={"slug": "codex", "text": "tampered text without invariants"},
        )
        self.assertEqual(status, 200)
        self.assertFalse(bad_ver["ok"])
        self.assertIn("missing_invariants_block", bad_ver["issues"])

    def test_bearer_token_enforcement(self):
        secured = EvidenceHTTPServer(("127.0.0.1", 0), self.svc, auth_token="top-secret")
        url = f"http://127.0.0.1:{secured.server_address[1]}"
        t = threading.Thread(target=secured.serve_forever, daemon=True)
        t.start()
        try:
            code_no_auth, _ = _request_json(url, "/api/health")
            self.assertEqual(code_no_auth, 401)
            code_ok, data = _request_json(url, "/api/health", token="top-secret")
            self.assertEqual(code_ok, 200)
            self.assertTrue(data["ok"])
        finally:
            secured.shutdown()
            secured.server_close()
            t.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
