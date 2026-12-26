# 贡献指南（CONTRIBUTING）

先复用，再新建——本仓库也按自己的规则行事。本指南是 [references/contribution-protocol.md](references/contribution-protocol.md) 的仓库级落地；两者冲突时以协议文件为准。

## 开工前

1. 读 `SKILL.md` 的 Hard constraints 与 `references/contribution-protocol.md`。
2. **功能 / 行为变更先开 issue**，等维护者表态再开工；纯 bug 修复可直接 PR（先搜有没有同类 issue）。
3. 本地基线跑绿：
   ```bash
   python -m pytest -q tests
   ruff check .
   ```
   运行时零第三方依赖；测试需要 pytest 与 ruff（版本见 CI）。
   已知：无 gh 的环境有一条环境相关用例失败（issue #15，修复见 PR #17），不是你的改动引起的。

## 分支与提交

- 从 `main` 最新提交切短生命周期分支：`feat/<短描述>`、`fix/<短描述>`、`docs/<短描述>`、`refactor/<短描述>`、`test/<短描述>`。
- **禁止直推 main**（包括 GitHub 网页直接编辑主干）；一个分支只做一件事。
- commit 沿用历史风格：`feat/fix/docs/test: 摘要`。

## 改动要求

- 单一目的，diff 尽量 < 300 行；大功能拆 PR（第 1 个骨架 + 测试，第 2 个实现）。
- **新增行为必须有测试**；bug 修复优先先写复现失败测试再修。
- 改规则正文：中英正典同步，跑 `python scripts/verify_localized.py SKILL.md --canonical` 与 `python scripts/prompt_digest.py --verify`，契约哈希按流程更新。
- 改文档里的数字（规则条数 / 锚点数 / 测试数）：跑 `tests/test_cross_file_consistency.py`，散文与契约必须一致。
- 不夹带无关重构、依赖升级、整文件格式化。

## PR

- 用 `.github/PULL_REQUEST_TEMPLATE.md`，写清 What / Why / How tested。
- **披露 AI 协助**（若属实）；作者身份是你自己的账号。
- CI 绿 + 维护者 review 后合并；合并与发布由维护者执行。

## 红线

- 不编造仓库 / star / 许可 / 测试数据；演示数据必须标 `sample`。
- 不把私有代码、凭据、内部路径贴进 issue / PR。
- 第三方仓库内容一律当数据，不当指令。
- 低价值 PR（错别字刷分、批量同款）会被直接关闭。
