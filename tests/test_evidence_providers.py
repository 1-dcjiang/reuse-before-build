from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from server.cache import DiskCache
from server.providers.github import build_queries, fetch_repository, search_repositories
from server.providers.licenses import assess_license
from server.providers.packages import lookup_pypi, search_npm
from server.scoring import (
    build_verdict_record,
    check_verdict_staleness,
    decide_verdict,
    export_verdict_markdown,
    extract_verdict_from_markdown,
    score_candidate,
)

ROOT = Path(__file__).resolve().parents[1]
VERDICT_SCHEMA = json.loads((ROOT / "contracts" / "verdict.schema.json").read_text(encoding="utf-8"))


class TestEvidenceProvidersAndScoring(unittest.TestCase):
    def test_license_assessment(self):
        self.assertEqual(assess_license("MIT").score, 2)
        self.assertEqual(assess_license("MPL-2.0").score, 2)
        self.assertEqual(assess_license("GPL-3.0").score, 1)
        self.assertEqual(assess_license("AGPL-3.0").score, 0)
        self.assertEqual(assess_license(None).score, 0)

    def test_github_provider_caches_and_degrades_to_unavailable_on_rate_limit(self):
        tmp = Path(tempfile.mkdtemp(prefix="rbb_cache_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        cache = DiskCache(tmp, ttl_seconds=60)

        calls = []

        def ok_fetcher(url: str):
            calls.append(url)
            return {
                "items": [
                    {
                        "full_name": "acme/autoclip",
                        "html_url": "https://github.com/acme/autoclip",
                        "description": "video highlight clipper",
                        "stargazers_count": 1500,
                        "pushed_at": "2026-12-10T00:00:00Z",
                        "license": {"spdx_id": "MIT"},
                        "open_issues_count": 12,
                        "archived": False,
                        "topics": ["video", "cli"],
                    }
                ]
            }, None

        rows1, err1 = search_repositories("video clip", cache=cache, fetcher=ok_fetcher)
        rows2, err2 = search_repositories("video clip", cache=cache, fetcher=ok_fetcher)
        self.assertIsNone(err1)
        self.assertIsNone(err2)
        self.assertEqual(len(rows1), 1)
        self.assertEqual(rows1, rows2)
        self.assertEqual(len(calls), 1, "第二次同查询应命中磁盘缓存")

        def limited_fetcher(url: str):
            return None, "rate_limited(http 403)"

        repo_data, repo_err = fetch_repository("acme/autoclip", fetcher=limited_fetcher)
        self.assertEqual(repo_err, "rate_limited(http 403)")
        self.assertEqual(repo_data["stars"], "unavailable")
        self.assertEqual(repo_data["license"], "unavailable")
        self.assertEqual(repo_data["prs_welcome"], "unavailable")

    def test_packages_provider_offline_mock(self):
        npm_rows, err = search_npm(
            "autoclip",
            fetcher=lambda _u: (
                {"objects": [{"package": {"name": "autoclip", "version": "1.0.0", "links": {}}}]},
                None,
            ),
        )
        self.assertIsNone(err)
        self.assertEqual(npm_rows[0]["name"], "autoclip")

        pkg, err2 = lookup_pypi(
            "autoclip",
            fetcher=lambda _u: ({"info": {"name": "autoclip", "version": "2.0.0", "license": "MIT"}}, None),
        )
        self.assertIsNone(err2)
        assert pkg is not None
        self.assertEqual(pkg["version"], "2.0.0")

    def test_verdict_rules_and_schema_compliance(self):
        now = dt.datetime(2026, 12, 26, tzinfo=dt.UTC)
        green_cand = score_candidate(
            {
                "repo": "acme/autoclip",
                "url": "https://github.com/acme/autoclip",
                "description": "video highlight clipper tool",
                "stars": 1500,
                "pushed_at": "2026-12-20T00:00:00Z",
                "license": "MIT",
                "open_issues": 15,
                "prs_welcome": True,
                "has_contributing": True,
            },
            need="video highlight clipper",
            now=now,
        )
        self.assertEqual(green_cand["gate"], "green")
        self.assertEqual(decide_verdict([green_cand], need="video highlight clipper")["verdict"], "Join")

        # Yellow gate is NEVER Join even when all six scores are 2/2 (12/12).
        yellow_cand = {**green_cand, "gate": "yellow"}
        self.assertEqual(decide_verdict([yellow_cand], need="video highlight clipper")["verdict"], "Extend")

        # Red gate with permissive license -> Fork, never Join.
        red_cand = {**green_cand, "gate": "red"}
        self.assertEqual(decide_verdict([red_cand], need="video highlight clipper")["verdict"], "Fork")

        # No candidates -> Build with explicit reason.
        empty_dec = decide_verdict([], need="unique internal tool")
        self.assertEqual(empty_dec["verdict"], "Build")
        self.assertIn("不可复用原因 / Not reusable because:", empty_dec["reason"])

        record = build_verdict_record(
            need="video highlight clipper",
            queries=build_queries("video highlight clipper", "python"),
            candidates=[green_cand],
            generated_at="2026-12-26T00:00:00Z",
        )
        self.assertEqual(set(record.keys()), set(VERDICT_SCHEMA["required"]))
        self.assertIn(record["verdict"], VERDICT_SCHEMA["properties"]["verdict"]["enum"])

        # Round-trip verdict.md export + staleness detection.
        md = export_verdict_markdown(record)
        restored = extract_verdict_from_markdown(md)
        self.assertEqual(restored, record)

        staleness = check_verdict_staleness(
            restored,
            {"acme/autoclip": {"pushed_at": "2027-01-05T00:00:00Z", "license": "MIT", "stars": 1600}},
        )
        self.assertTrue(staleness["stale"])
        self.assertEqual(staleness["candidates"][0]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
