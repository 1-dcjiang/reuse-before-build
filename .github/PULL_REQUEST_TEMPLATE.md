## What
<一句话说清改了什么>

## Why
Closes #<issue>（或：无 issue，属于 <小 bug>，描述现象）

## How tested
- [ ] `python -m pytest -q tests` 通过
- [ ] `ruff check .` 通过
- [ ] 涉及规则正文：`verify_localized.py` 双正典 PASS + `prompt_digest.py --verify` PASS
- [ ] 新增测试覆盖 <场景>
- [ ] 手动验证：<命令与实际输出摘要>

## Notes
- 破坏性变更：无 / 有（说明迁移方式）
- AI 协助：本 PR 由 AI 辅助编写，代码已逐行审阅并在本地跑通测试（若属实才写）
- 涉及集成时：接入口等级 / 适配层文件 / 契约测试命令
