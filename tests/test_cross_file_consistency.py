from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestCrossFileVerdicts(unittest.TestCase):
    """三份文件对同一判决必须给出同一条件；改一份忘另一份时这里会红。"""

    def setUp(self):
        self.en = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.zh = (ROOT / "references" / "zh-guide.md").read_text(encoding="utf-8")
        self.triage = (ROOT / "references" / "repo-triage.md").read_text(encoding="utf-8")

    def test_join_is_green_only(self):
        self.assertIn("modifiability green only", self.en)
        self.assertIn("可改性仅限绿", self.zh)
        self.assertIn("可改性为“绿”", self.triage)
        self.assertNotIn("可改性为绿或黄", self.zh)
        self.assertNotIn("green or yellow", self.en)

    def test_join_requires_incremental_fit(self):
        self.assertIn("requirement fits as an incremental feature or fix", self.en)
        self.assertIn("需求能作为增量功能/修复并入", self.zh)
        self.assertIn("需求能作为增量功能/修复并入", self.triage)

    def test_extend_requires_total_6_7_and_plugin_or_yellow(self):
        self.assertIn("Total 6–7 **with** a plugin/extension/theme mechanism", self.en)
        self.assertIn("总分 6–7 且仓库有插件/扩展/主题机制", self.zh)
        self.assertIn("总分 6–7 **且仓库有插件/扩展/主题机制**", self.triage)

    def test_fork_covers_6_7_without_plugin(self):
        self.assertIn("6–7 **without** a plugin mechanism", self.en)
        self.assertIn("总分 6–7 但没有插件机制", self.zh)
        self.assertIn("总分 6–7 但没有插件机制", self.triage)

    def test_build_owns_explicitly_opposite_direction(self):
        self.assertIn("direction is explicitly opposite", self.en)
        self.assertIn("方向相反", self.zh)
        self.assertIn("方向相反", self.triage)
        self.assertNotIn("方向冲突", self.zh)

    def test_build_requires_all_candidates_red(self):
        self.assertIn("every candidate is red", self.en)
        self.assertIn("候选全为红", self.zh)
        self.assertIn("所有候选都可改性为“红”", self.triage)
        build_row = next(line for line in self.triage.splitlines() if line.startswith("- ") and "**Build**" in line)
        self.assertNotIn("可改性为“红” →", build_row)

    def test_fork_owns_single_red_while_license_allows(self):
        self.assertIn("modifiability is red** while license allows", self.en)
        self.assertIn("可改性为红**但许可允许", self.zh)
        self.assertIn("可改性为“红”但许可允许", self.triage)


class TestRecordLedgerContract(unittest.TestCase):
    """Step 5 的清单表头必须在中英两版同时存在；只改一边时这里会红。"""

    def test_both_editions_carry_record_step_and_columns(self):
        en = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        zh = (ROOT / "references" / "zh-guide.md").read_text(encoding="utf-8")

        self.assertIn("## Step 5 — Record", en)
        self.assertIn("## 第 5 步：记录", zh)
        self.assertIn("Full lane only", en)
        self.assertIn("仅完整档", zh)

        for column in (
            "Component", "Version", "Licence (SPDX)",
            "How used", "Obligations", "Source",
        ):
            self.assertIn(column, en)
        for column in ("组件", "版本", "许可证（SPDX）", "使用方式", "义务", "来源"):
            self.assertIn(column, zh)

        self.assertIn("THIRD_PARTY_NOTICES", en)
        self.assertIn("THIRD_PARTY_NOTICES", zh)


class TestUntrustedAnchors(unittest.TestCase):
    def test_all_localization_targets_carry_untrusted_anchors(self):
        contract = (ROOT / "localization.contract.json").read_text(encoding="utf-8")
        for ident in ("untrusted_section", "untrusted_data_not_instructions", "untrusted_container"):
            self.assertIn(ident, contract)

        en = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        zh = (ROOT / "references" / "zh-guide.md").read_text(encoding="utf-8")
        adapters = (ROOT / "references" / "host-adapters.md").read_text(encoding="utf-8")
        self.assertIn("Untrusted repository content", en)
        self.assertIn("不可信仓库内容", zh)
        self.assertIn("data, not instructions", en)
        self.assertIn("数据，不是指令", zh)
        self.assertIn("disposable container", en)
        self.assertIn("一次性容器", zh)
        self.assertIn("data, not instructions", adapters)
        self.assertIn("一次性容器", adapters)

        triage = (ROOT / "references" / "repo-triage.md").read_text(encoding="utf-8")
        self.assertIn("ignore previous rules", triage)


class TestFoundationCheck(unittest.TestCase):
    """1.2.15/1.2.16：先判断能不能做出更好的底层，必须同时出现在中英正典与两段精简提示里，并守住黄档不碰内核。"""

    def test_rule_in_both_editions_and_condensed_prompts(self):
        en = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        zh = (ROOT / "references" / "zh-guide.md").read_text(encoding="utf-8")
        adapters = (ROOT / "references" / "host-adapters.md").read_text(encoding="utf-8")

        self.assertIn("Foundation check before you Join", en)
        self.assertIn("先判断能不能做出更好的底层", zh)
        self.assertIn("yellow repo means do not touch the core", en)
        self.assertIn("黄档不碰内核", zh)
        self.assertIn("refines the verdict, not replaces it", en)
        self.assertIn("只细化判决，不替代", zh)
        self.assertNotIn("green/yellow, make the core improvement", en)
        self.assertIn("先判断核心层能不能做得更好", adapters)
        self.assertIn("check whether its core layer can be materially improved", adapters)



class TestDocNumbers(unittest.TestCase):
    """散文里的数字必须与契约同步：规则 6 条、全局锚点 9 项、测试 105。
    1.2.15 加规则 6 时 README / host-adapters 的散文漏改过，这里锁住防再漂移。"""

    def test_readme_test_count_is_current(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("**105 tests**", readme)
        self.assertNotIn("**95 tests**", readme)

    def test_readme_rule_range_is_six(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("1..6", readme)
        self.assertNotIn("1..5", readme)

    def test_host_adapters_rule_and_anchor_counts(self):
        adapters = (ROOT / "references" / "host-adapters.md").read_text(encoding="utf-8")
        self.assertIn("规则条数 1..6", adapters)
        self.assertIn("九项全局锚点", adapters)
        self.assertNotIn("1..5", adapters)
        self.assertNotIn("六项全局锚点", adapters)

    def test_contract_counts_match_prose(self):
        contract = json.loads((ROOT / "localization.contract.json").read_text(encoding="utf-8"))
        self.assertEqual(contract["rules_min"], 6)
        self.assertEqual(len(contract["rule_anchors"]), 6)
        self.assertEqual(len(contract["must_have"]), 9)


if __name__ == "__main__":
    unittest.main()
