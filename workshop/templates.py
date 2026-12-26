"""Built-in starter templates for universal multi-host AI skills."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SkillTemplate:
    id: str
    title: str
    summary: str
    recommended_hosts: tuple[str, ...]
    includes_script: bool
    default_triggers: str


TEMPLATES: dict[str, SkillTemplate] = {
    "workflow-skill": SkillTemplate(
        id="workflow-skill",
        title="Workflow Skill (流程型技能)",
        summary="Multi-step procedure with clear gates, verification steps, and structured deliverable.",
        recommended_hosts=("deepseek-harness", "claude-code", "codex", "cursor"),
        includes_script=False,
        default_triggers="当用户请求执行标准化多步流程、评审、迁移或交付任务时触发。",
    ),
    "tool-skill": SkillTemplate(
        id="tool-skill",
        title="Tool-Backed Skill (脚本/工具型技能)",
        summary="Agent Skills folder bundle (`SKILL.md` + `scripts/` + `references/` + offline tests) compatible with DSH & Claude Code.",
        recommended_hosts=("deepseek-harness", "claude-code", "agent-skills", "codex"),
        includes_script=True,
        default_triggers="当需要结合本地 Python/CLI 脚本做确定性检查、抓取、转换或打包时触发。",
    ),
    "guardrail-skill": SkillTemplate(
        id="guardrail-skill",
        title="Guardrail & Audit Skill (门禁/审计型技能)",
        summary="Hard constraints, red-flag refusal rules, and verifiable check outputs before code generation.",
        recommended_hosts=("deepseek-harness", "claude-code", "cursor", "github-copilot"),
        includes_script=False,
        default_triggers="当需要在动手写代码或执行外部写操作前强制检查安全、合规或复用边界时触发。",
    ),
    "gpt-instruction": SkillTemplate(
        id="gpt-instruction",
        title="Chat / GPT Custom Skill (聊天指令型技能)",
        summary="Compact bilingual prompt engineered to fit 1500-char ChatGPT/DeepSeek/Doubao/Kimi boxes and GPTs/Gems.",
        recommended_hosts=("chatgpt", "claude-ai", "gemini", "deepseek", "doubao", "kimi"),
        includes_script=False,
        default_triggers="当用户在 ChatGPT / GPTs / Gemini Gems / DeepSeek / 豆包 等对话平台使用自定义指令时触发。",
    ),
}


def list_templates() -> list[dict]:
    return [
        {
            "id": t.id,
            "title": t.title,
            "summary": t.summary,
            "recommended_hosts": list(t.recommended_hosts),
            "includes_script": t.includes_script,
            "default_triggers": t.default_triggers,
        }
        for t in TEMPLATES.values()
    ]


def get_template(template_id: str) -> SkillTemplate:
    tpl = TEMPLATES.get(template_id.strip())
    if tpl is None:
        known = ", ".join(sorted(TEMPLATES))
        msg = f"Unknown template {template_id!r}; choose from: {known}"
        raise ValueError(msg)
    return tpl
