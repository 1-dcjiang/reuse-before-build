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
REGISTRY_PATH = ROOT / "hosts.registry.json"

INDEX_REQUIRED_IDS = {
    "search",
    "host-list",
    "install-card",
    "content-card",
    "verify-panel",
    "quick-paste-btn",
    "quick-paste-drawer",
}
COMPARE_REQUIRED_IDS = {
    "select-left",
    "select-right",
    "diff-summary",
    "head-left",
    "body-left",
    "head-right",
    "body-right",
}
EVIDENCE_REQUIRED_IDS = {
    "generated-at",
    "sample-banner",
    "checks",
    "prompts-table",
    "repo-version",
}
WORKSHOP_REQUIRED_IDS = {
    "ws-template",
    "ws-name",
    "ws-goal",
    "ws-editor",
    "ws-strict",
    "ws-check",
    "ws-sandbox",
    "ws-target-host",
    "ws-pack",
}
EXTERNAL_REF_RE = re.compile(r"""(?:src|href)\s*=\s*["']https?://""", re.IGNORECASE)


def extract_html_ids(html: str) -> set[str]:
    return set(re.findall(r"""\bid\s*=\s*["']([^"']+)["']""", html))


class TestWebContract(unittest.TestCase):
    """门禁 3：静态站 HTML 元素 id、零外部请求约束、hosts.js 54 宿主覆盖与 evidence 数据契约校验。"""

    def test_index_compare_and_evidence_dom_ids_exist(self):
        index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        compare_html = (WEB_DIR / "compare.html").read_text(encoding="utf-8")
        evidence_html = (WEB_DIR / "evidence.html").read_text(encoding="utf-8")
        workshop_html = (WEB_DIR / "workshop.html").read_text(encoding="utf-8")

        self.assertTrue(INDEX_REQUIRED_IDS.issubset(extract_html_ids(index_html)))
        self.assertTrue(COMPARE_REQUIRED_IDS.issubset(extract_html_ids(compare_html)))
        self.assertTrue(EVIDENCE_REQUIRED_IDS.issubset(extract_html_ids(evidence_html)))
        self.assertTrue(WORKSHOP_REQUIRED_IDS.issubset(extract_html_ids(workshop_html)))

    def test_static_pages_have_zero_external_network_assets(self):
        for html_file in sorted(WEB_DIR.glob("*.html")):
            text = html_file.read_text(encoding="utf-8")
            no_anchors = re.sub(r"<a\b[^>]*>", "", text, flags=re.IGNORECASE)
            self.assertIsNone(
                EXTERNAL_REF_RE.search(no_anchors),
                f"{html_file.name} 存在外部网络资源引用（违反零外部请求约束）",
            )

    def test_hosts_js_covers_all_registered_hosts(self):
        registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        hosts_js = (WEB_DIR / "assets" / "hosts.js").read_text(encoding="utf-8")
        match = re.search(r"var HOSTS = (\[.*?\]);\nvar PREVIEWS =", hosts_js, re.DOTALL)
        self.assertIsNotNone(match, "web/assets/hosts.js 缺少 var HOSTS 数组")
        assert match is not None
        exported = json.loads(match.group(1))
        self.assertEqual(
            [h["slug"] for h in exported],
            [h["slug"] for h in registry["hosts"]],
        )

    def test_evidence_sample_matches_schema(self):
        sample = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(ev.validate_evidence_payload(sample, schema), [])
        self.assertTrue(sample["sample"])

    def test_generated_evidence_js_matches_schema(self):
        ev_js = (WEB_DIR / "assets" / "evidence.js").read_text(encoding="utf-8")
        match = re.search(r"var EVIDENCE = (\{.*\});\s*$", ev_js, re.DOTALL)
        self.assertIsNotNone(match, "web/assets/evidence.js 缺少 var EVIDENCE 对象")
        assert match is not None
        parsed = json.loads(match.group(1))
        self.assertEqual(ev.validate_evidence_payload(parsed), [])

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
