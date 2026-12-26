#!/usr/bin/env python3
"""Local evidence workbench HTTP server (127.0.0.1 only by default).

Security boundaries (v1.3.0 §8):
- Defaults strictly to bind `127.0.0.1`.
- Enabling `--allow-lan` requires an explicit bearer token (`--token` or `RBB_SERVER_TOKEN`).
- GitHub tokens are read only from environment variables, never logged or persisted.
- Rate-limited or unreachable upstreams degrade cleanly to `unavailable` — never guessed.

Endpoints:
    POST /api/discover      {need, lang?, limit=6} -> {queries[], candidates[], packages[]}
    POST /api/score         {repo, need?}          -> {repo, scores{}, gate, evidence{}, candidate}
    POST /api/verdict       {candidates[], need?}  -> {verdict, reason, next_action, record, markdown}
    POST /api/verify        {slug, text}           -> {ok, digest, budget, issues[]}
    GET  /api/pack/{slug}                          -> {entry, content, files}
    POST /api/recheck       {markdown|record}      -> {stale, candidates[]}
"""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import sys
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from compiler.budgets import measure_field
from compiler.canonical import (
    ROOT,
    block_hash,
    extract_invariants_inner,
    load_canonical,
    sha256_text,
)
from compiler.compile import compile_all
from compiler.renderers.cursor_mdc import validate_mdc_frontmatter
from compiler.renderers.skill_dir import validate_skill_frontmatter
from server.audit import audit_local_repo, scan_untrusted_red_flags
from server.cache import DiskCache
from server.providers.github import (
    fetch_repository,
    fetch_repository_deep,
    search_issues,
    search_repositories,
)
from server.providers.packages import lookup_pypi, search_crates, search_npm
from server.research import run_three_round_research, search_hacker_news
from server.scoring import (
    build_verdict_record,
    check_verdict_staleness,
    export_verdict_markdown,
    extract_verdict_from_markdown,
    score_candidate,
)
from workshop.checker import check_skill
from workshop.packager import compile_generic_skill
from workshop.sandbox import run_sandbox
from workshop.scaffold import render_skill_files
from workshop.templates import list_templates

WEB_DIR = ROOT / "web"
MAX_BODY_BYTES = 1_048_576


def verify_host_text(slug: str, text: str, root: Path = ROOT) -> dict[str, Any]:
    """Verify an artifact text against the host's budget, frontmatter, and canonical invariants."""
    sources = load_canonical(root)
    host = next((h for h in sources.registry["hosts"] if h["slug"] == slug), None)
    if host is None:
        return {
            "ok": False,
            "digest": sha256_text(text),
            "budget": None,
            "issues": [f"unknown host slug: {slug}"],
        }

    issues: list[str] = []
    digest = sha256_text(text)

    # 1. Invariants block integrity
    valid_invariants = {sources.en_invariants_sha256, sources.zh_invariants_sha256}
    try:
        inner = extract_invariants_inner(text)
        got_inv = block_hash(inner)
        if got_inv not in valid_invariants:
            issues.append("invariants_hash_mismatch")
    except ValueError:
        issues.append("missing_invariants_block")

    # 2. Frontmatter validity (for variants requiring frontmatter)
    variant = host["variant"]
    if variant == "skill_dir" and not validate_skill_frontmatter(text):
        issues.append("invalid_skill_frontmatter")
    elif variant == "cursor_mdc" and not validate_mdc_frontmatter(text):
        issues.append("invalid_cursor_mdc_frontmatter")

    # 3. Budget check
    budget_cfg = host.get("budget") or {"unit": "chars", "field": "file", "limit": 32000}
    try:
        used = measure_field(text, str(budget_cfg["field"]), str(budget_cfg["unit"]))
    except ValueError as exc:
        used = len(text)
        issues.append(str(exc))
    limit = int(budget_cfg["limit"])
    if used > limit:
        issues.append(f"budget_exceeded({used}>{limit} {budget_cfg['unit']})")

    return {
        "ok": not issues,
        "digest": digest,
        "budget": {
            "unit": str(budget_cfg["unit"]),
            "field": str(budget_cfg["field"]),
            "limit": limit,
            "used": used,
        },
        "issues": issues,
    }


def get_host_pack(slug: str, root: Path = ROOT) -> dict[str, Any] | None:
    """Compile and return the primary content + manifest entry for one host slug."""
    try:
        compiled = compile_all(root, only_slugs={slug})
    except ValueError:
        return None
    if not compiled.manifest["entries"]:
        return None
    entry = compiled.manifest["entries"][0]
    rel = entry["path"].removeprefix("dist/")
    content = compiled.files[rel].decode("utf-8")
    return {
        "entry": entry,
        "content": content,
        "files": {k: v.decode("utf-8") for k, v in compiled.files.items() if k != "manifest.json"},
    }


class EvidenceService:
    """Injectable service layer used by both the HTTP server and tests."""

    def __init__(
        self,
        *,
        root: Path = ROOT,
        cache: DiskCache | None = None,
        gh_search=search_repositories,
        gh_repo=fetch_repository,
        gh_repo_deep=fetch_repository_deep,
        gh_issues=search_issues,
        npm_search=search_npm,
        crates_search=search_crates,
        pypi_lookup=lookup_pypi,
        hn_search=search_hacker_news,
    ) -> None:
        self.root = root
        self.cache = cache if cache is not None else DiskCache()
        self._gh_search = gh_search
        self._gh_repo = gh_repo
        self._gh_repo_deep = gh_repo_deep
        self._gh_issues = gh_issues
        self._npm_search = npm_search
        self._crates_search = crates_search
        self._pypi_lookup = pypi_lookup
        self._hn_search = hn_search

    def discover(self, need: str, lang: str = "", limit: int = 6) -> dict[str, Any]:
        return run_three_round_research(
            need,
            lang=lang,
            limit=limit,
            cache=self.cache,
            gh_search=self._gh_search,
            gh_issues=self._gh_issues,
            npm_search=self._npm_search,
            crates_search=self._crates_search,
            pypi_lookup=self._pypi_lookup,
            hn_search=self._hn_search,
        )

    def score(self, repo: str, need: str = "") -> dict[str, Any]:
        raw, err = self._gh_repo(repo, cache=self.cache)
        scored = score_candidate(raw, need=need)
        return {
            "repo": scored["repo"],
            "scores": scored["scores"],
            "gate": scored["gate"],
            "evidence": scored["evidence"],
            "candidate": scored,
            "warning": err,
        }

    def verdict(
        self,
        candidates: list[dict[str, Any]],
        need: str = "",
        queries: list[str] | None = None,
    ) -> dict[str, Any]:
        record = build_verdict_record(need=need, queries=queries or [], candidates=candidates)
        return {
            "verdict": record["verdict"],
            "reason": record["reason"],
            "next_action": record["next_action"],
            "record": record,
            "markdown": export_verdict_markdown(record),
        }

    def verify(self, slug: str, text: str) -> dict[str, Any]:
        return verify_host_text(slug, text, root=self.root)

    def pack(self, slug: str) -> dict[str, Any] | None:
        return get_host_pack(slug, root=self.root)

    def recheck(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = payload.get("record")
        if record is None and isinstance(payload.get("markdown"), str):
            record = extract_verdict_from_markdown(payload["markdown"])
        if not isinstance(record, dict):
            msg = "Provide a valid `record` object or `markdown` containing an RBB verdict JSON block"
            raise ValueError(msg)
        fresh: dict[str, dict[str, Any]] = {}
        for cand in record.get("candidates") or []:
            repo = str(cand.get("repo") or "").strip()
            if not repo:
                continue
            try:
                meta, _ = self._gh_repo(repo, cache=self.cache)
                fresh[repo] = meta
            except ValueError:
                continue
        return check_verdict_staleness(record, fresh)

    def audit(
        self,
        *,
        repo: str = "",
        path: str = "",
        readme: str = "",
        need: str = "",
    ) -> dict[str, Any]:
        """Run deep remote inspection and/or local 7-point modifiability audit + red-flag scan."""
        if not any((repo.strip(), path.strip(), readme.strip())):
            msg = "Provide at least one of `repo`, `path`, or `readme`"
            raise ValueError(msg)

        report: dict[str, Any] = {"red_flags": [], "gate": "unavailable"}
        if readme.strip():
            report["red_flags"].extend(scan_untrusted_red_flags(readme, source="provided_readme"))

        if repo.strip():
            deep, err = self._gh_repo_deep(repo.strip(), cache=self.cache)
            readme_flags = scan_untrusted_red_flags(str(deep.get("readme_text") or ""), source=f"{repo}/README")
            report["red_flags"].extend(readme_flags)
            gate_override = "red" if any(f["severity"] == "red" for f in readme_flags) else None
            scored = score_candidate(deep, need=need, gate_override=gate_override)
            report["remote"] = {
                "repo": scored["repo"],
                "releases_count": deep.get("releases_count", "unavailable"),
                "latest_release": deep.get("latest_release", "unavailable"),
                "recent_merged_prs": deep.get("recent_merged_prs", "unavailable"),
                "ci_status": deep.get("ci_status", "unavailable"),
                "root_entries": deep.get("root_entries", []),
                "candidate": scored,
                "warning": err,
            }
            report["gate"] = scored["gate"]

        if path.strip():
            local = audit_local_repo(path.strip())
            report["local"] = local
            report["red_flags"].extend(local["red_flags"])
            report["gate"] = local["gate"]

        if any(f["severity"] == "red" for f in report["red_flags"]):
            report["gate"] = "red"
        return report

    def workshop_templates(self) -> dict[str, Any]:
        return {"templates": list_templates()}

    def workshop_scaffold(
        self,
        *,
        name: str,
        goal: str,
        template: str = "workflow-skill",
        license_spdx: str = "MIT",
    ) -> dict[str, Any]:
        slug, files = render_skill_files(
            name=name,
            goal=goal,
            template_id=template,
            license_spdx=license_spdx,
        )
        return {"slug": slug, "files": files}

    def _run_with_skill_target(self, path: str, skill_md: str, fn):
        if path.strip():
            return fn(Path(path.strip()))
        if not skill_md.strip():
            msg = "Provide either `path` (skill directory) or `skill_md` (SKILL.md content)"
            raise ValueError(msg)
        with tempfile.TemporaryDirectory(prefix="rbb_ws_api_") as tmp:
            root_dir = Path(tmp)
            (root_dir / "SKILL.md").write_text(skill_md, encoding="utf-8", newline="\n")
            return fn(root_dir)

    def workshop_check(self, *, path: str = "", skill_md: str = "", strict: bool = False) -> dict[str, Any]:
        return self._run_with_skill_target(path, skill_md, lambda p: check_skill(p, strict=strict))

    def workshop_sandbox(
        self,
        *,
        path: str = "",
        skill_md: str = "",
        strict: bool = False,
        hosts: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._run_with_skill_target(
            path,
            skill_md,
            lambda p: run_sandbox(p, strict=strict, hosts=hosts),
        )

    def workshop_pack(
        self,
        *,
        path: str = "",
        skill_md: str = "",
        hosts: list[str] | None = None,
    ) -> dict[str, Any]:
        def _do(p: Path) -> dict[str, Any]:
            compiled = compile_generic_skill(p, hosts=hosts, root=self.root)
            return {
                "manifest": compiled["manifest"],
                "files": {
                    k: v.decode("utf-8", errors="replace")
                    for k, v in compiled["files"].items()
                },
            }

        return self._run_with_skill_target(path, skill_md, _do)


class EvidenceHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        service: EvidenceService,
        *,
        auth_token: str = "",
    ) -> None:
        self.service = service
        self.auth_token = auth_token
        super().__init__(server_address, EvidenceRequestHandler)


class EvidenceRequestHandler(BaseHTTPRequestHandler):
    server: EvidenceHTTPServer

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Never log Authorization headers or query secrets.
        return

    def _send_json(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _check_auth(self) -> bool:
        expected = self.server.auth_token
        if not expected:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return False
        provided = header[len("Bearer ") :].strip()
        if not hmac.compare_digest(provided, expected):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return False
        return True

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid Content-Length"})
            return None
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "payload too large"})
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            return None
        if not isinstance(parsed, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object"})
            return None
        return parsed

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_auth():
            return
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/workshop/templates":
            self._send_json(HTTPStatus.OK, self.server.service.workshop_templates())
            return
        if path.startswith("/api/pack/"):
            slug = path[len("/api/pack/") :].strip("/")
            pack = self.server.service.pack(slug)
            if pack is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown host: {slug}"})
                return
            self._send_json(HTTPStatus.OK, pack)
            return

        # Serve static web/ files safely (preventing path traversal).
        rel = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        if not self._check_auth():
            return
        path = urlparse(self.path).path
        body = self._read_json_body()
        if body is None:
            return
        svc = self.server.service
        try:
            if path in {"/api/discover", "/api/research"}:
                out = svc.discover(
                    str(body.get("need") or ""),
                    lang=str(body.get("lang") or ""),
                    limit=int(body.get("limit", 6)),
                )
            elif path == "/api/score":
                out = svc.score(str(body.get("repo") or ""), need=str(body.get("need") or ""))
            elif path == "/api/verdict":
                cands = body.get("candidates")
                if not isinstance(cands, list):
                    msg = "`candidates` must be a list"
                    raise ValueError(msg)
                out = svc.verdict(
                    cands,
                    need=str(body.get("need") or ""),
                    queries=body.get("queries") if isinstance(body.get("queries"), list) else None,
                )
            elif path == "/api/verify":
                out = svc.verify(str(body.get("slug") or ""), str(body.get("text") or ""))
            elif path == "/api/recheck":
                out = svc.recheck(body)
            elif path == "/api/audit":
                out = svc.audit(
                    repo=str(body.get("repo") or ""),
                    path=str(body.get("path") or ""),
                    readme=str(body.get("readme") or ""),
                    need=str(body.get("need") or ""),
                )
            elif path == "/api/workshop/scaffold":
                out = svc.workshop_scaffold(
                    name=str(body.get("name") or ""),
                    goal=str(body.get("goal") or ""),
                    template=str(body.get("template") or "workflow-skill"),
                    license_spdx=str(body.get("license") or "MIT"),
                )
            elif path == "/api/workshop/check":
                out = svc.workshop_check(
                    path=str(body.get("path") or ""),
                    skill_md=str(body.get("skill_md") or ""),
                    strict=bool(body.get("strict", False)),
                )
            elif path == "/api/workshop/sandbox":
                hosts_arg = body.get("hosts")
                out = svc.workshop_sandbox(
                    path=str(body.get("path") or ""),
                    skill_md=str(body.get("skill_md") or ""),
                    strict=bool(body.get("strict", False)),
                    hosts=hosts_arg if isinstance(hosts_arg, list) else None,
                )
            elif path == "/api/workshop/pack":
                hosts_arg = body.get("hosts")
                out = svc.workshop_pack(
                    path=str(body.get("path") or ""),
                    skill_md=str(body.get("skill_md") or ""),
                    hosts=hosts_arg if isinstance(hosts_arg, list) else None,
                )
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
                return
        except (TypeError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, out)


def resolve_bind_config(*, allow_lan: bool, port: int, token: str) -> tuple[str, int, str]:
    effective_token = token.strip() or os.environ.get("RBB_SERVER_TOKEN", "").strip()
    if allow_lan:
        if not effective_token:
            msg = "--allow-lan requires an explicit --token or RBB_SERVER_TOKEN"
            raise ValueError(msg)
        return "0.0.0.0", port, effective_token
    return "127.0.0.1", port, effective_token


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="reuse-before-build local evidence server")
    parser.add_argument("--port", type=int, default=8787, help="Port to bind (default: 8787)")
    parser.add_argument("--allow-lan", action="store_true", help="Bind 0.0.0.0 (requires --token)")
    parser.add_argument("--token", default="", help="Bearer token (required with --allow-lan)")
    args = parser.parse_args(argv)

    try:
        host, port, token = resolve_bind_config(
            allow_lan=args.allow_lan,
            port=args.port,
            token=args.token,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    httpd = EvidenceHTTPServer((host, port), EvidenceService(), auth_token=token)
    print(f"reuse-before-build evidence server listening on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
