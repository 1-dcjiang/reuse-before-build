from __future__ import annotations

import unittest

from server.research import expand_keywords, run_three_round_research


class TestThreeRoundResearch(unittest.TestCase):
    def test_chinese_need_expands_into_english_four_categories(self):
        exp = expand_keywords("帮我写一个把长视频自动切成短视频的工具", lang="python")
        self.assertIn("video", exp["english_terms"])
        self.assertIn("shorts", exp["english_terms"])
        self.assertEqual(
            set(exp["categories"].keys()),
            {"function", "domain", "mechanism", "alternative"},
        )
        self.assertGreaterEqual(len(exp["queries"]), 3)

    def test_three_round_research_collects_provenance_and_pr_welcome_signal(self):
        def fake_gh(query: str, *, limit: int = 6, cache=None):
            return [
                {
                    "repo": "acme/autoclip",
                    "url": "https://github.com/acme/autoclip",
                    "description": "video shorts auto clipper",
                    "stars": 1800,
                    "pushed_at": "2026-12-20T00:00:00Z",
                    "license": "MIT",
                    "open_issues": 14,
                    "archived": False,
                    "topics": ["video", "shorts"],
                }
            ], None

        def fake_issues(query: str, *, repo: str = "", limit: int = 5, cache=None):
            return [
                {
                    "repo": "acme/autoclip",
                    "number": 212,
                    "title": "Add subtitle highlight detection",
                    "state": "open",
                    "comments": 9,
                    "labels": ["PR welcome"],
                    "pr_welcome": True,
                    "url": "https://github.com/acme/autoclip/issues/212",
                }
            ], None

        def fake_npm(q: str, *, limit: int = 4, cache=None):
            return [{"registry": "npm", "name": "video-clipper", "version": "1.0.0", "url": "https://npmjs.com/package/video-clipper"}], None

        def fake_crates(q: str, *, limit: int = 4, cache=None):
            return [{"registry": "crates.io", "name": "clip-rs", "version": "0.4.0", "url": "https://crates.io/crates/clip-rs"}], None

        def fake_pypi(name: str, *, cache=None):
            return {"registry": "pypi", "name": name, "version": "0.9.0", "url": f"https://pypi.org/project/{name}/"}, None

        def fake_hn(q: str, *, limit: int = 5, cache=None):
            return [{"source": "hacker_news", "title": "Show HN: AutoClip", "points": 240, "comments": 55, "url": "https://github.com/acme/autoclip", "hn_url": "https://news.ycombinator.com/item?id=1"}], None

        dossier = run_three_round_research(
            "长视频切短视频工具",
            lang="python",
            gh_search=fake_gh,
            gh_issues=fake_issues,
            npm_search=fake_npm,
            crates_search=fake_crates,
            pypi_lookup=fake_pypi,
            hn_search=fake_hn,
        )
        self.assertEqual(len(dossier["candidates"]), 1)
        cand = dossier["candidates"][0]
        self.assertTrue(cand["prs_welcome"])
        self.assertTrue(cand["found_via"])
        self.assertEqual(len(dossier["rounds"]["round2_ecosystem"]["npm"]), 1)
        self.assertEqual(len(dossier["rounds"]["round2_ecosystem"]["crates"]), 1)
        self.assertEqual(len(dossier["rounds"]["round2_ecosystem"]["pypi"]), 1)
        self.assertEqual(len(dossier["rounds"]["round3_people"]["github_issues"]), 1)
        self.assertEqual(len(dossier["rounds"]["round3_people"]["discussions"]), 1)
        self.assertGreaterEqual(len(dossier["manual_checklist"]), 7)
        self.assertTrue(dossier["needs_wider_search"])

    def test_offline_degradation_never_invents_candidates_and_returns_checklist(self):
        dossier = run_three_round_research(
            "obsidian note sync",
            gh_search=lambda q, **kw: ([], "network_error(URLError)"),
            gh_issues=lambda q, **kw: ([], "network_error(URLError)"),
            npm_search=lambda q, **kw: ([], "network_error(URLError)"),
            crates_search=lambda q, **kw: ([], "network_error(URLError)"),
            pypi_lookup=lambda n, **kw: (None, "network_error(URLError)"),
            hn_search=lambda q, **kw: ([], "network_error(URLError)"),
        )
        self.assertEqual(dossier["candidates"], [])
        self.assertTrue(dossier["warnings"])
        self.assertGreaterEqual(len(dossier["manual_checklist"]), 7)


if __name__ == "__main__":
    unittest.main()
