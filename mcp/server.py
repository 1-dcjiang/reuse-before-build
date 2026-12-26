#!/usr/bin/env python3
"""Zero-dependency MCP JSON-RPC 2.0 stdio server exposing the four RBB tools (v1.3.0 §9).

Tools:
    rbb_candidates(need: str, lang?: str, limit?: int)
    rbb_verdict(candidates: list, need?: str, queries?: list)
    rbb_pack(host: str, variant?: str)
    rbb_check(host: str, text: str)

Run:
    python -m mcp.server
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from compiler.canonical import ROOT, load_canonical
from compiler.compile import compile_host
from server.app import EvidenceService

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "reuse-before-build", "version": "1.3.0-dev"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "rbb_candidates",
        "description": "Search GitHub & package ecosystems for existing projects matching a need and return scored candidates with evidence.",
        "inputSchema": {
            "type": "object",
            "required": ["need"],
            "properties": {
                "need": {"type": "string", "description": "User requirement description"},
                "lang": {"type": "string", "description": "Optional programming language filter"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 6},
            },
        },
    },
    {
        "name": "rbb_verdict",
        "description": "Compute Join/Extend/Fork/Build verdict, reason, next concrete action, and auditable verdict.md from candidates.",
        "inputSchema": {
            "type": "object",
            "required": ["candidates"],
            "properties": {
                "candidates": {"type": "array", "items": {"type": "object"}},
                "need": {"type": "string"},
                "queries": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "rbb_pack",
        "description": "Compile and return writable rule file content and target path for a registered host (e.g. claude-code, codex, cursor, chatgpt).",
        "inputSchema": {
            "type": "object",
            "required": ["host"],
            "properties": {
                "host": {"type": "string", "description": "Host slug from hosts.registry.json"},
                "variant": {
                    "type": "string",
                    "description": "Optional variant override (skill_dir, agents_md, claude_md, cursor_mdc, chat_prompt, system_prompt)",
                },
            },
        },
    },
    {
        "name": "rbb_check",
        "description": "Verify an artifact text for a given host against canonical invariants digest, budget, and frontmatter rules.",
        "inputSchema": {
            "type": "object",
            "required": ["host", "text"],
            "properties": {
                "host": {"type": "string", "description": "Host slug from hosts.registry.json"},
                "text": {"type": "string", "description": "Artifact text to verify"},
            },
        },
    },
    {
        "name": "rbb_audit",
        "description": "Run deep modifiability (7-point spaghetti check), untrusted README red-flag/prompt-injection scan, and Step 5 licence ledger on a GitHub repo or local checkout.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "GitHub owner/name for remote deep inspection"},
                "path": {"type": "string", "description": "Local repository checkout path for 7-point AST modifiability audit"},
                "readme": {"type": "string", "description": "Optional raw README text to scan for red flags"},
                "need": {"type": "string", "description": "Optional requirement text for fit scoring"},
            },
        },
    },
    {
        "name": "rbb_workshop_check",
        "description": "Run structured multi-host AI skill verification (DSH/Claude/Cursor/ChatGPT budgets, strict mode, and AI-fix brief) on any skill directory or SKILL.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Local skill directory or SKILL.md path"},
                "skill_md": {"type": "string", "description": "Inline SKILL.md text if no local path is provided"},
                "strict": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "rbb_workshop_sandbox",
        "description": "Run the 7-step dry-run verification sandbox for any AI skill across DSH, Claude Code, Codex, Cursor, ChatGPT, and Dify.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Local skill directory or SKILL.md path"},
                "skill_md": {"type": "string", "description": "Inline SKILL.md text"},
                "strict": {"type": "boolean", "default": False},
                "hosts": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "rbb_workshop_pack",
        "description": "Compile any custom AI skill to one or more of the 54 registered AI host formats (DSH, Claude Code, Codex, Cursor, ChatGPT, Gemini, DeepSeek, Doubao, Dify, etc.).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Local skill directory or SKILL.md path"},
                "skill_md": {"type": "string", "description": "Inline SKILL.md text"},
                "hosts": {"type": "array", "items": {"type": "string"}, "description": "Target host slugs (omit for all 54 hosts)"},
            },
        },
    },
]


class RbbMcpServer:
    def __init__(self, service: EvidenceService | None = None) -> None:
        self.service = service or EvidenceService()

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "rbb_candidates":
            need = str(arguments.get("need") or "").strip()
            if not need:
                msg = "`need` is required"
                raise ValueError(msg)
            return self.service.discover(
                need,
                lang=str(arguments.get("lang") or ""),
                limit=int(arguments.get("limit", 6)),
            )

        if name == "rbb_verdict":
            cands = arguments.get("candidates")
            if not isinstance(cands, list):
                msg = "`candidates` must be a list"
                raise ValueError(msg)
            return self.service.verdict(
                cands,
                need=str(arguments.get("need") or ""),
                queries=arguments.get("queries") if isinstance(arguments.get("queries"), list) else None,
            )

        if name == "rbb_pack":
            host_slug = str(arguments.get("host") or "").strip()
            variant = str(arguments.get("variant") or "").strip()
            sources = load_canonical(self.service.root)
            host = next((h for h in sources.registry["hosts"] if h["slug"] == host_slug), None)
            if host is None:
                msg = f"Unknown host slug: {host_slug!r}"
                raise ValueError(msg)
            effective = {**host, "variant": variant} if variant else host
            compiled = compile_host(effective, sources)
            rel = compiled.entry["path"].removeprefix("dist/")
            content = compiled.files[rel].decode("utf-8")
            return {
                "host": host_slug,
                "variant": compiled.entry["variant"],
                "target": host["target"],
                "paths": host.get("paths"),
                "content": content,
                "entry": compiled.entry,
                "degraded": compiled.degraded,
                "files": {k: v.decode("utf-8") for k, v in compiled.files.items()},
            }

        if name == "rbb_check":
            host_slug = str(arguments.get("host") or "").strip()
            text = str(arguments.get("text") or "")
            return self.service.verify(host_slug, text)

        if name == "rbb_audit":
            return self.service.audit(
                repo=str(arguments.get("repo") or ""),
                path=str(arguments.get("path") or ""),
                readme=str(arguments.get("readme") or ""),
                need=str(arguments.get("need") or ""),
            )

        if name == "rbb_workshop_check":
            return self.service.workshop_check(
                path=str(arguments.get("path") or ""),
                skill_md=str(arguments.get("skill_md") or ""),
                strict=bool(arguments.get("strict", False)),
            )

        if name == "rbb_workshop_sandbox":
            hosts_arg = arguments.get("hosts")
            return self.service.workshop_sandbox(
                path=str(arguments.get("path") or ""),
                skill_md=str(arguments.get("skill_md") or ""),
                strict=bool(arguments.get("strict", False)),
                hosts=hosts_arg if isinstance(hosts_arg, list) else None,
            )

        if name == "rbb_workshop_pack":
            hosts_arg = arguments.get("hosts")
            return self.service.workshop_pack(
                path=str(arguments.get("path") or ""),
                skill_md=str(arguments.get("skill_md") or ""),
                hosts=hosts_arg if isinstance(hosts_arg, list) else None,
            )

        msg = f"Unknown tool: {name}"
        raise KeyError(msg)

    def handle_request(self, message: dict[str, Any]) -> dict[str, Any] | None:
        msg_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # JSON-RPC notifications (no `id`) receive no response.
        if msg_id is None and method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return self._error(msg_id, -32602, "`arguments` must be an object")
            try:
                result = self._call_tool(tool_name, arguments)
            except KeyError as exc:
                return self._error(msg_id, -32601, str(exc))
            except (TypeError, ValueError) as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                        "isError": True,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "structuredContent": result,
                    "isError": False,
                },
            }

        return self._error(msg_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": message},
        }

    def serve_stdio(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
        inp = stdin or sys.stdin
        out = stdout or sys.stdout
        for raw_line in inp:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                resp = self._error(None, -32700, "Parse error")
            else:
                if not isinstance(msg, dict):
                    resp = self._error(None, -32600, "Invalid Request")
                else:
                    resp = self.handle_request(msg)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()
        return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            continue
    return RbbMcpServer(EvidenceService(root=ROOT)).serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
