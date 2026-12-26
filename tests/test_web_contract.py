from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_evidence as ev  # noqa: E402

WEB_DIR = ROOT / "web"
SAMPLE_PATH = WEB_DIR / "fixtures" / "evidence.sample.json"
SCHEMA_PATH = WEB_DIR / "fixtures" / "evidence.schema.json"

INDEX_REQUIRED_IDS = {"search", "host-list", "install-card", "content-card", "verify-panel"}
COMPARE_REQUIRED_IDS = {
    "select-left",
    "select-right",
    "diff-summary",
    "head-left",
    "body-left",
    "head-right",
    "body-right",
}
EVIDENCE_REQUIRED_IDS = {"generated-at", "sample-banner", "checks", "prompts-table", "repo-version"}
EXTERNAL_REF_RE = re.compile(r"""(?:src|href)\s*=\s*["']https?://""", re.IGNORECASE)


def extract_html_ids(html: str) -> set[str]:
    return set(re.findall(r"""\bid\s*=\s*["']([^"']+)["']""", html))


class TestWebContract(unittest.TestCase):
    """门禁 3：静态站 HTML 元素 id、零外部请求约束与 evidence 数据契约校验。"""

    def test_index_and_compare_dom_ids_exist(self):
        index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        compare_html = (WEB_DIR / "compare.html").read_text(encoding="utf-8")
        self.assertTrue(INDEX_REQUIRED_IDS.issubset(extract_html_ids(index_html)))
        self.assertTrue(COMPARE_REQUIRED_IDS.issubset(extract_html_ids(compare_html)))

        evidence_html_path = WEB_DIR / "evidence.html"
        if evidence_html_path.is_file():
            ev_html = evidence_html_path.read_text(encoding="utf-8")
            self.assertTrue(EVIDENCE_REQUIRED_IDS.issubset(extract_html_ids(ev_html)))

    def test_static_pages_have_zero_external_network_assets(self):
        for html_file in sorted(WEB_DIR.glob("*.html")):
            text = html_file.read_text(encoding="utf-8")
            # Strip anchor tags (`<a href=...>` external doc links are allowed; script/link/img are not).
            no_anchors = re.sub(r"<a\b[^>]*>", "", text, flags=re.IGNORECASE)
            self.assertIsNone(
                EXTERNAL_REF_RE.search(no_anchors),
                f"{html_file.name} 存在外部网络资源引用（违反零外部请求约束）",
            )

    def test_evidence_sample_matches_schema(self):
        sample = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(ev.validate_evidence_payload(sample, schema), [])
        self.assertTrue(sample["sample"])

    def test_build_evidence_live_payload_matches_schema(self):
        payload = ev.build_evidence(skip_tests=True)
        self.assertEqual(ev.validate_evidence_payload(payload), [])
        self.assertFalse(payload["sample"])
        by_id = {c["id"]: c for c in payload["checks"]}
        self.assertEqual(by_id["localized-canonical"]["status"], "pass")
        self.assertEqual(by_id["prompt-digests"]["status"], "pass")
        self.assertEqual(by_id["version-sync"]["status"], "pass")
        self.assertEqual(by_id["release-bundle"]["status"], "unverified")
        self.assertEqual(by_id["offline-tests"]["status"], "unverified")
        self.assertEqual(len(payload["prompts"]), 4)
        self.assertTrue(all(p["match"] is True for p in payload["prompts"]))


if __name__ == "__main__":
    unittest.main()
