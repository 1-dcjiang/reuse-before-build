#!/usr/bin/env python3
"""生成 web/fixtures/evidence.json 与 web/assets/evidence.js（var EVIDENCE = ...）。

依次执行离线可验证校验（不中断其它检查）：
  1. localized-canonical  `python scripts/verify_localized.py SKILL.md --canonical`
  2. prompt-digests       `python scripts/prompt_digest.py --verify`
  3. offline-tests        `python -m pytest -q tests`（或 --no-tests 时标 unverified）
  4. release-bundle       校验 release zip 与 SHA256SUMS（本地无发布包时标 unverified）
  5. version-sync         核对 SKILL.md / scripts / README / CHANGELOG 版本号一致

退出码：
  0  所有已执行校验均通过（unverified 不算 fail）
  1  至少一项校验为 fail，或输出不符合 evidence.schema.json
  2  参数或环境错误
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

__version__ = "1.2.16"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

SCHEMA_PATH = ROOT / "web" / "fixtures" / "evidence.schema.json"
DEFAULT_JSON_OUT = ROOT / "web" / "fixtures" / "evidence.json"
DEFAULT_JS_OUT = ROOT / "web" / "assets" / "evidence.js"

_SECRET_RX = re.compile(
    r"(?i)(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"bearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"(?:access[_-]?token|api[_-]?key|token|password|secret)\s*[:=]\s*\S+)"
)
_SHA256_RX = re.compile(r"^[0-9a-f]{64}$")


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            continue


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _redact(text: str, limit: int = 240) -> str:
    cleaned = text.replace(os.path.expanduser("~"), "~")
    cleaned = _SECRET_RX.sub("[redacted]", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    joined = " | ".join(lines)
    return joined[:limit]


def _run_cmd(args: list[str], timeout: int = 120) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _git_head_commit() -> str:
    try:
        rc, out, _ = _run_cmd(["git", "rev-parse", "HEAD"], timeout=10)
        if rc == 0 and out.strip():
            return out.strip()
    except OSError:
        pass
    return "unknown"


def collect_versions(root: Path = ROOT) -> dict[str, str]:
    sources: dict[str, str] = {}

    skill_text = (root / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^version:\s*([0-9][0-9A-Za-z._-]*)\s*$", skill_text, re.MULTILINE)
    sources["skill"] = m.group(1) if m else "unverified"

    script_versions: set[str] = set()
    for py in sorted((root / "scripts").glob("*.py")):
        text = py.read_text(encoding="utf-8")
        sm = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
        if sm:
            script_versions.add(sm.group(1))
    if len(script_versions) == 1:
        sources["scripts"] = next(iter(script_versions))
    elif script_versions:
        sources["scripts"] = "mismatch:" + ",".join(sorted(script_versions))
    else:
        sources["scripts"] = "unverified"

    readme_text = (root / "README.md").read_text(encoding="utf-8")
    rm = re.search(r"\*\*Version\s+([0-9][0-9A-Za-z._-]*)\*\*", readme_text)
    sources["readme"] = rm.group(1) if rm else "unverified"

    changelog_text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    cm = re.search(r"^##\s+([0-9][0-9A-Za-z._-]*)\b", changelog_text, re.MULTILINE)
    sources["changelog"] = cm.group(1) if cm else "unverified"

    return sources


def check_version_sync(root: Path = ROOT) -> tuple[dict, dict]:
    sources = collect_versions(root)
    unique = set(sources.values())
    ok = len(unique) == 1 and "unverified" not in unique and not any(
        v.startswith("mismatch:") for v in unique
    )
    status = "pass" if ok else "fail"
    version = sources.get("skill", "unknown")
    summary = (
        f"{version} × {len(sources)} 处一致"
        if ok
        else "版本号不一致：" + ", ".join(f"{k}={v}" for k, v in sources.items())
    )
    check = {
        "id": "version-sync",
        "label": "版本号全文同步",
        "command": "python scripts/build_evidence.py --check-versions",
        "status": status,
        "exit_code": 0 if ok else 1,
        "summary": summary,
        "ran_at": _now_iso(),
        "details": {"sources": sources},
    }
    consistency = {"status": status, "sources": sources}
    return check, consistency


def check_localized_canonical() -> dict:
    cmd = "python scripts/verify_localized.py SKILL.md --canonical"
    rc, out, err = _run_cmd([sys.executable, str(ROOT / "scripts" / "verify_localized.py"), "SKILL.md", "--canonical"])
    contract = json.loads((ROOT / "localization.contract.json").read_text(encoding="utf-8"))
    canonical_sha = (contract.get("block") or {}).get("canonical_sha256", "")
    summary = _redact(out if rc == 0 else (err or out)) or f"exit {rc}"
    return {
        "id": "localized-canonical",
        "label": "正典契约校验",
        "command": cmd,
        "status": "pass" if rc == 0 else "fail",
        "exit_code": rc,
        "summary": summary,
        "ran_at": _now_iso(),
        "details": {
            "mode": "verbatim" if "verbatim" in out else "unknown",
            "canonical_sha256": canonical_sha,
            "block_hash_match": rc == 0,
        },
    }


def check_prompt_digests() -> tuple[dict, list[dict]]:
    cmd = "python scripts/prompt_digest.py --verify"
    rc, out, err = _run_cmd([sys.executable, str(ROOT / "scripts" / "prompt_digest.py"), "--verify"])
    registry = json.loads((ROOT / "prompt-digests.json").read_text(encoding="utf-8"))
    prompts: list[dict] = []
    matched = 0
    for item in registry.get("prompts", []):
        versions = item.get("versions") or []
        if not versions:
            continue
        cur = versions[0]
        pid = item["id"]
        is_match = bool(re.search(rf"^PASS\s+{re.escape(pid)}\b", out, re.MULTILINE))
        if is_match:
            matched += 1
        prompts.append(
            {
                "id": pid,
                "version": str(cur.get("version", "?")),
                "sha256": str(cur.get("sha256", "")),
                "chars": int(cur.get("chars", 0)),
                "match": is_match,
            }
        )
    total = len(prompts)
    summary = f"{matched}/{total} 段一致" if rc == 0 else (_redact(err or out) or f"exit {rc}")
    check = {
        "id": "prompt-digests",
        "label": "提示词指纹核对",
        "command": cmd,
        "status": "pass" if rc == 0 else "fail",
        "exit_code": rc,
        "summary": summary,
        "ran_at": _now_iso(),
        "details": {"checked": total, "matched": matched},
    }
    return check, prompts


def check_offline_tests(*, skip_tests: bool) -> dict:
    cmd = "python -m pytest -q tests"
    if skip_tests or os.environ.get("RBB_BUILDING_EVIDENCE") == "1":
        return {
            "id": "offline-tests",
            "label": "离线测试",
            "command": cmd,
            "status": "unverified",
            "exit_code": None,
            "summary": "已跳过嵌套测试执行（--no-tests），以独立测试步骤为准",
            "ran_at": None,
            "details": {"skipped_execution": True},
        }
    env = dict(os.environ)
    env["RBB_BUILDING_EVIDENCE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=180,
        env=env,
    )
    if proc.returncode != 0 and "No module named pytest" in (proc.stderr or ""):
        return {
            "id": "offline-tests",
            "label": "离线测试",
            "command": cmd,
            "status": "unverified",
            "exit_code": None,
            "summary": "当前 Python 环境未安装 pytest，标为 unverified",
            "ran_at": _now_iso(),
            "details": {"pytest_available": False},
        }
    tail = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    summary = _redact(tail[-1] if tail else (proc.stderr or f"exit {proc.returncode}"))
    return {
        "id": "offline-tests",
        "label": "离线测试",
        "command": cmd,
        "status": "pass" if proc.returncode == 0 else "fail",
        "exit_code": proc.returncode,
        "summary": summary,
        "ran_at": _now_iso(),
        "details": {"python": sys.version.split()[0], "os": sys.platform},
    }


def check_release_bundle(version: str, release_dir: Path | None) -> dict:
    cmd = "sha256sum -c SHA256SUMS"
    if release_dir is None or not (release_dir / "SHA256SUMS").is_file():
        return {
            "id": "release-bundle",
            "label": "发布包校验",
            "command": cmd,
            "status": "unverified",
            "exit_code": None,
            "summary": f"本地未提供 v{version} 发布包目录，标为 unverified",
            "ran_at": None,
            "details": {"tag": f"v{version}", "sums_match": None},
        }

    sums_path = release_dir / "SHA256SUMS"
    mismatches: list[str] = []
    checked = 0
    zip_sha = ""
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            mismatches.append(f"malformed:{line[:40]}")
            continue
        expected, name = parts
        target = release_dir / name
        if not target.is_file():
            mismatches.append(f"missing:{name}")
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        checked += 1
        if name.endswith(".zip") and not zip_sha:
            zip_sha = actual
        if actual != expected:
            mismatches.append(f"mismatch:{name}")

    ok = checked > 0 and not mismatches
    return {
        "id": "release-bundle",
        "label": "发布包校验",
        "command": cmd,
        "status": "pass" if ok else "fail",
        "exit_code": 0 if ok else 1,
        "summary": f"{checked}/{checked} 文件 sha256 一致" if ok else "校验失败：" + ", ".join(mismatches),
        "ran_at": _now_iso(),
        "details": {
            "tag": f"v{version}",
            "zip_sha256": zip_sha,
            "sums_match": ok,
            "checked": checked,
        },
    }


def validate_evidence_payload(payload: dict, schema: dict | None = None) -> list[str]:
    """Offline schema validation against web/fixtures/evidence.schema.json."""
    loaded = schema or json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["payload is not an object"]

    allowed_top = set(loaded["properties"].keys())
    required_top = set(loaded["required"])
    for key in sorted(required_top - set(payload.keys())):
        errors.append(f"missing top-level key: {key}")
    for key in sorted(set(payload.keys()) - allowed_top):
        errors.append(f"unexpected top-level key: {key}")

    if payload.get("version") != 1:
        errors.append("version must be 1")
    if not isinstance(payload.get("sample"), bool):
        errors.append("sample must be boolean")

    checks = payload.get("checks")
    if not isinstance(checks, list) or not checks:
        errors.append("checks must be a non-empty array")
    else:
        item_schema = loaded["properties"]["checks"]["items"]
        allowed_ids = set(item_schema["properties"]["id"]["enum"])
        allowed_status = set(item_schema["properties"]["status"]["enum"])
        req_check = set(item_schema["required"])
        allowed_check = set(item_schema["properties"].keys())
        for idx, chk in enumerate(checks):
            if not isinstance(chk, dict):
                errors.append(f"checks[{idx}] not object")
                continue
            for k in sorted(req_check - set(chk.keys())):
                errors.append(f"checks[{idx}] missing {k}")
            for k in sorted(set(chk.keys()) - allowed_check):
                errors.append(f"checks[{idx}] unexpected {k}")
            if chk.get("id") not in allowed_ids:
                errors.append(f"checks[{idx}] invalid id: {chk.get('id')!r}")
            if chk.get("status") not in allowed_status:
                errors.append(f"checks[{idx}] invalid status: {chk.get('status')!r}")

    prompts = payload.get("prompts", [])
    if not isinstance(prompts, list):
        errors.append("prompts must be array")
    else:
        for idx, p in enumerate(prompts):
            if not isinstance(p, dict):
                errors.append(f"prompts[{idx}] not object")
                continue
            sha = str(p.get("sha256", ""))
            if not _SHA256_RX.match(sha):
                errors.append(f"prompts[{idx}] invalid sha256: {sha!r}")
    return errors


def build_evidence(*, skip_tests: bool = False, release_dir: Path | None = None) -> dict:
    version_check, version_consistency = check_version_sync(ROOT)
    version = version_consistency["sources"].get("skill", "unknown")
    localized_check = check_localized_canonical()
    prompt_check, prompts = check_prompt_digests()
    tests_check = check_offline_tests(skip_tests=skip_tests)
    release_check = check_release_bundle(version, release_dir)

    return {
        "version": 1,
        "generated_at": _now_iso(),
        "sample": False,
        "generator": f"build_evidence.py@{__version__}",
        "repo": {
            "tag": f"v{version}",
            "commit": _git_head_commit(),
            "version": version,
            "version_consistency": version_consistency,
        },
        "checks": [
            localized_check,
            prompt_check,
            tests_check,
            release_check,
            version_check,
        ],
        "prompts": prompts,
    }


def write_evidence(payload: dict, json_out: Path, js_out: Path) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(serialized, encoding="utf-8", newline="\n")

    js_banner = (
        "/* Auto-generated by scripts/build_evidence.py — do not hand-edit. */\n"
        f"var EVIDENCE = {serialized.rstrip()};\n"
    )
    js_out.parent.mkdir(parents=True, exist_ok=True)
    js_out.write_text(js_banner, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(description="生成或校验 reuse-before-build 静态证据数据")
    parser.add_argument("--check", action="store_true", help="只校验不写文件")
    parser.add_argument("--check-versions", action="store_true", help="只检查版本号全文一致性")
    parser.add_argument("--no-tests", action="store_true", help="跳过嵌套 pytest 执行（offline-tests 标 unverified）")
    parser.add_argument("--release-dir", default="", help="本地发布包目录（含 SHA256SUMS）")
    parser.add_argument("--json-out", default=str(DEFAULT_JSON_OUT), help="evidence.json 输出路径")
    parser.add_argument("--js-out", default=str(DEFAULT_JS_OUT), help="evidence.js 输出路径")
    args = parser.parse_args(argv)

    if args.check_versions:
        chk, _ = check_version_sync(ROOT)
        print(f"{chk['status'].upper()}  {chk['summary']}")
        return 0 if chk["status"] == "pass" else 1

    release_dir = Path(args.release_dir) if args.release_dir else None
    payload = build_evidence(skip_tests=args.no_tests, release_dir=release_dir)
    schema_errors = validate_evidence_payload(payload)
    if schema_errors:
        for err in schema_errors:
            print(f"FAIL  schema: {err}", file=sys.stderr)
        return 1

    failed = [c for c in payload["checks"] if c["status"] == "fail"]
    if not args.check:
        write_evidence(payload, Path(args.json_out), Path(args.js_out))

    for chk in payload["checks"]:
        print(f"{chk['status'].upper():<10} {chk['id']:<20} {chk['summary']}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
