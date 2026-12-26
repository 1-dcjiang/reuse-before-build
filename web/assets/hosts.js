/* 宿主数据（假数据，来自 references/host-adapters.md 摘录）
   TODO: 等 hosts.registry.json 正式版出来替换 */
var HOSTS = [
  {
    slug: "claude-code",
    name: "Claude Code",
    class: "A",
    variant: "skill_dir",
    target: ".claude/skills/",
    paths: {
      win:   "%USERPROFILE%\\.claude\\skills\\",
      mac:   "~/.claude/skills/",
      linux: "~/.claude/skills/"
    },
    budget: { unit: "chars", field: "description", limit: 500, used: 475 },
    verified_at: "2026-11-09",
    source_url: "https://docs.claude.com/en/docs/claude-code/skills"
  },
  {
    slug: "agents-md",
    name: "AGENTS.md（Codex CLI / Jules / Amp / OpenCode / Zed / Cline / Junie）",
    class: "B",
    variant: "agents_md",
    target: "AGENTS.md",
    paths: {
      win:   "<项目根>\\AGENTS.md",
      mac:   "<项目根>/AGENTS.md",
      linux: "<项目根>/AGENTS.md"
    },
    budget: { unit: "chars", field: "file", limit: 4000, used: 1200 },
    verified_at: "2026-11-09",
    source_url: "https://agents.md"
  },
  {
    slug: "cursor",
    name: "Cursor",
    class: "B",
    variant: "cursor_mdc",
    target: ".cursor/rules/*.mdc",
    paths: {
      win:   "<项目根>\\.cursor\\rules\\reuse-before-build.mdc",
      mac:   "<项目根>/.cursor/rules/reuse-before-build.mdc",
      linux: "<项目根>/.cursor/rules/reuse-before-build.mdc"
    },
    budget: { unit: "chars", field: "description", limit: 500, used: 620 },
    verified_at: "2026-11-09",
    source_url: "https://cursor.com/docs/context/rules"
  },
  {
    slug: "github-copilot",
    name: "GitHub Copilot (Chat / Coding Agent)",
    class: "B",
    variant: "agents_md",
    target: ".github/copilot-instructions.md",
    paths: {
      win:   "<项目根>\\.github\\copilot-instructions.md",
      mac:   "<项目根>/.github/copilot-instructions.md",
      linux: "<项目根>/.github/copilot-instructions.md"
    },
    budget: { unit: "chars", field: "file", limit: 4000, used: 890 },
    verified_at: "2026-11-09",
    source_url: "https://docs.github.com/en/copilot"
  },
  {
    slug: "chatgpt",
    name: "ChatGPT",
    class: "C",
    variant: "chat_prompt",
    target: "Settings → Personalization → Custom Instructions",
    paths: {
      win:   "Settings → Personalization → Custom Instructions",
      mac:   "Settings → Personalization → Custom Instructions",
      linux: "Settings → Personalization → Custom Instructions"
    },
    budget: { unit: "chars", field: "custom_instructions", limit: 1500, used: 320 },
    verified_at: "2026-11-09",
    source_url: "https://help.openai.com"
  }
];

/* ── 规则正文（各宿主共享，必须逐字相同） ── */
var CORE_RULES = [
  "1. 假设已有人做过，除非检索证明不是。禁止先写雏形再找参考。",
  "2. 执行三轮检索：GitHub 代码与仓库搜索、包管理器与插件市场、候选仓库的 issue 区。",
  "3. 返回 3~7 个候选，按活跃度、维护者响应、许可证兼容、贡献友好度、需求契合、代码质量排序。",
  "4. 默认加入现有仓库成为贡献者，而不是新建。优先级：上游合并 > 官方插件扩展 > fork 回推。",
  "5. 不得重复造一个原生上游。加入前先看核心层能不能实质改进。",
  "6. 只有以下情况才新建：用户要求私有闭源、许可证禁止使用、仓库方向明确相反、项目已废弃。必须书面说明理由。"
];

/* 每个宿主的产物，切成三段：
   wrap  = 包装（frontmatter / 标题 / 引导句）—— 允许不同
   rules = 规则正文 —— 必须逐字相同
   tail  = 尾部说明 —— 允许不同 */
var PREVIEWS = {
  "claude-code": {
    wrap: [
      "---",
      "name: reuse-before-build",
      "description: 在写任何新程序、脚本、库、插件或服务之前，先搜索已有开源项目，优先提 PR 加入而不是新建仓库。",
      "---",
      "",
      "# Reuse Before Build",
      "",
      "## 何时使用",
      "",
      "用户要求新建一个项目、脚本、库、插件或服务时，先执行本流程。",
      "",
      "## 六条铁律",
      ""
    ],
    rules: CORE_RULES,
    tail: []
  },

  "agents-md": {
    wrap: [
      "# AGENTS.md",
      "",
      "## 先复用，再新建",
      "",
      "在写任何新程序、脚本、库、插件或服务之前，先搜索是否有同类开源项目，尤其是公开 GitHub 仓库，优先给它们提 PR。",
      ""
    ],
    rules: CORE_RULES,
    tail: []
  },

  "cursor": {
    wrap: [
      "---",
      "description: 在写任何新程序前，先搜索已有开源项目",
      "globs: [\"**/*\"]",
      "alwaysApply: true",
      "---",
      "",
      "# 先复用，再新建",
      "",
      "在写任何新程序、脚本、库、插件或服务之前，先搜索是否有同类开源项目。",
      ""
    ],
    rules: CORE_RULES,
    tail: []
  },

  "github-copilot": {
    wrap: [
      "# Copilot Instructions",
      "",
      "## 先复用，再新建",
      "",
      "在写任何新程序、脚本、库、插件或服务之前，先搜索是否有同类开源项目，尤其是公开 GitHub 仓库。",
      ""
    ],
    rules: CORE_RULES,
    tail: []
  },

  "chatgpt": {
    wrap: [
      "在写任何新程序、脚本、库、插件或服务之前，先搜索 GitHub 等开源仓库，看是否已有人做过同类项目。",
      "",
      "流程："
    ],
    rules: CORE_RULES,
    tail: [
      "",
      "（完整版见 SKILL.md，可上传为项目知识文件）"
    ]
  }
};

/* 拼成完整行数组（index 页仍用这个） */
var PREVIEW_LINES = {};
Object.keys(PREVIEWS).forEach(function (slug) {
  var p = PREVIEWS[slug];
  PREVIEW_LINES[slug] = p.wrap.concat(p.rules).concat(p.tail);
});