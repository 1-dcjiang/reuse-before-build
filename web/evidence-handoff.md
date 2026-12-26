# evidence.html 分工交接与数据契约（草案 v1）

> 分工：A 接静态站前端（含 evidence.html 渲染），B（组长）留后端接口。
> 原则：照搬本项目自己的集成哲学——**稳定接入口 = evidence.json schema v1，薄适配层 = 前端数据加载模块**。两人隔着契约并行，互不阻塞。
> 现状基线：commit `ebe3323`（compare.html 已落地）。开工前先 `git fetch`  rebase，别在旧基线上开分支。

## 1. 边界

| 项 | A（前端） | B（后端） |
|---|---|---|
| `web/evidence.html` | ✅ 页面骨架、元素 id | — |
| `web/assets/evidence.js`（渲染） | ✅ 只渲染，不计算任何校验 | — |
| `web/assets/evidence.js`（数据位） | 消费 `var EVIDENCE` | ✅ 生成器写入该文件 |
| `web/fixtures/evidence.sample.json` | 用样例开发 | 维护样例与 schema 一致 |
| `web/fixtures/evidence.schema.json` | 只读 | ✅ 契约 owner，改 schema 走 PR |
| `scripts/build_evidence.py` | — | ✅ 跑真实校验 → evidence.json |
| `tests/test_web_contract.py` | 元素 id 契约断言 | schema 校验断言 |
| CSS | 复用 app.css 现有类 | — |

**接入口形态（已定，别改）**：构建期生成静态数据，`evidence.js` 里 `var EVIDENCE = {...}`，与 `hosts.js` 的 `var HOSTS` 完全同构。**不用 fetch**——保持 `file://` 双击打开零网络可用（PR #13 确立的约束）。将来要 live 模式再加 HTTP，不动 schema。

## 2. 数据契约

- `web/fixtures/evidence.schema.json`：version=1，顶层 `generated_at / sample / repo / checks[] / prompts[]`。
- `checks[].id` 五个：`localized-canonical / prompt-digests / offline-tests / release-bundle / version-sync`。
- `status` 三态：`pass / fail / unverified`。**unverified 不是 fail**，渲染成灰，不许标红。
- `sample: true` 时页面顶部**必须**显示「演示数据 · 非实时校验结果」横幅（项目红线：不编造证据）。
- 样例里静态哈希（canonical_sha256、四段 prompt p4 指纹）是官方真实值；运行类数值（测试计数、exit code）是样例，生成器实跑后覆盖。

## 3. A 的元素 id 契约（与 compare.html 命名风格一致）

```
#generated-at        生成时间（sample 时显示横幅）
#sample-banner       演示数据横幅（sample=false 时隐藏）
#checks              校验卡片容器
  .check-card[data-check-id=<id>]
    .tag.ok|.tag.warn|.tag.fail   状态标签
    .check-cmd       原样命令（等宽，可复制）
    .check-summary   一行结论
#prompts-table       指纹表：id / version / sha256 / chars / match
#repo-version        版本与一致性
```

渲染规则：沿用 compare.js 的 IIFE + `esc()` 转义 + `verify-row` k/v 行；sha256 全长展示不截断（项目要求原样保留）；`details` 按 check id 选模板，未知 id 降级为通用 k/v 渲染（向前兼容）。

## 4. B 的后端任务

1. `scripts/build_evidence.py`：依次跑 4 个真实校验（verify_localized --canonical / prompt_digest --verify / pytest -q / 发布包 sha256 核对），收集退出码与摘要 → 写 `web/fixtures/evidence.json` + 包一层 `var EVIDENCE` 写 `web/assets/evidence.js`。
2. 任何一步失败：对应 check 标 `fail` 并保留 stderr 摘要（脱敏），**不中断其它检查**；生成器自身退出码语义写清。
3. 无 gh / 无网络环境下可运行（这 4 个校验本来就全离线）；发布包核对需要 release zip，不在本地时标 `unverified`。
4. `tests/test_web_contract.py`：sample 与 schema 一致性 + 元素 id 契约（A 侧断言 DOM，B 侧断言数据）。
5. CI 加一步 `python scripts/build_evidence.py --check`（只校验不写文件）。

## 5. 验收四条（照 integration-seam.md）

1. **替换测试**：把 EVIDENCE 换成任意合法样例，页面照常渲染，零网络请求。
2. **隔离检查**：evidence.js 渲染代码里没有任何校验逻辑（不在 JS 里算哈希/跑测试）。
3. **升级演练**：schema 加字段（version 仍 1，向后兼容）只改渲染模板，不改页面骨架。
4. **写进交付**：PR 描述写明接入口 = evidence.json schema v1、适配层文件、契约测试命令。

## 6. Issue 草稿（issue 先行，维护者点头再开工）

```markdown
**Problem**：web/ 已有 index/compare，evidence.html 缺位；项目的可校验证据（契约/指纹/测试/发布包）没有展示入口。前后端若不定契约就开工，会互相等。
**Proposal**：先合入 evidence.json schema v1 + sample + 交接文档（本 PR）；随后 A 开 feat/evidence-web 做渲染，B 开 feat/evidence-backend 做生成器，隔着 schema 并行。
**Scope**：本 PR 只加 web/fixtures/evidence.schema.json、evidence.sample.json、docs 交接说明；不改现有页面、不引入 fetch。预计 <300 行。
**Alternatives**：live HTTP 接口——违反 file:// 零网络约束，弃；前端直算哈希——违反"校验器在模型/渲染之外"原则，弃。
```

## 7. 分支与顺序

1. `feat/evidence-contract`（B 提，先合）：schema + sample + 本文档
2. `feat/evidence-web`（A）与 `feat/evidence-backend`（B）并行，都基于合入后的 main
3. 各自小 PR、带测试；合并前跑 `test_web_contract.py`

## 8. 顺手提醒

- issue #18（预算红标按全文累加 vs 字段级）是 index 页的 bug，与 evidence 页无关，别混进这个分支。
- PR #17（测试打桩修复）还没合，A 本地跑测试若见 `4 != 3` 失败，是已知环境问题，不是自己改坏的。
- 仓库自身还没有 CONTRIBUTING——第一个 PR 顺手补上，正好践行技能自己的规则。
