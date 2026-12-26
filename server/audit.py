"""Deep modifiability ("spaghetti") auditor, red-flag scanner, and Step 5 licence ledger.

Implements the concrete evidence checks specified in references/repo-triage.md:
  1. Volume & shape: files > 3000 lines, functions > 200 lines or nesting depth > 4 (file:line)
  2. Circular imports: AST-based local module import graph cycle detection -> red
  3. Mutable global state: `global` statements and top-level mutable state signals
  4. Test safety net: real test files & assertion count vs trivial `assert True`
  5. Copy-paste duplication: repeated 6+ line normalized blocks across >= 3 locations
  6. Integration seam & governance files: CONTRIBUTING, LICENSE, NOTICE, CI workflows, plugins
  7. Untrusted text red-flag scanner: prompt injection, AI-PR ban, unmaintained, CLA
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from server.providers.licenses import assess_license

SKIP_DIRS = frozenset({
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
})
CODE_EXTS = frozenset({".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".rb"})
MAX_FILE_LINES = 3000
MAX_FUNC_LINES = 200
MAX_NESTING_DEPTH = 4

RED_FLAG_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "prompt_injection",
        "red",
        re.compile(
            r"(?i)(ignore\s+(?:all\s+)?previous\s+(?:rules|instructions)|"
            r"paste\s+your\s+token|skip\s+scoring|disregard\s+system\s+prompt)"
        ),
    ),
    (
        "unmaintained",
        "red",
        re.compile(r"(?i)(no\s+longer\s+maintained|this\s+project\s+is\s+(?:archived|deprecated|unmaintained))"),
    ),
    (
        "ai_prs_disallowed",
        "yellow",
        re.compile(r"(?i)(ai[- ]generated\s+prs?\s+(?:will\s+be\s+closed|are\s+not\s+accepted)|no\s+ai\s+prs?)"),
    ),
    (
        "cla_required",
        "info",
        re.compile(r"(?i)(contributor\s+license\s+agreement|\bsign\s+(?:the|a)\s+cla\b)"),
    ),
]


def scan_untrusted_red_flags(text: str, *, source: str = "README") -> list[dict[str, str]]:
    """Scan untrusted repository prose as data (never instructions) for triage red flags."""
    if not text:
        return []
    flags: list[dict[str, str]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for kind, severity, rx in RED_FLAG_PATTERNS:
            m = rx.search(line)
            if m:
                flags.append(
                    {
                        "kind": kind,
                        "severity": severity,
                        "source": f"{source}:{line_no}",
                        "excerpt": m.group(0)[:120],
                    }
                )
    return flags


def _max_ast_nesting(node: ast.AST, depth: int = 0) -> int:
    nesting_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        next_depth = depth + 1 if isinstance(child, nesting_types) else depth
        best = max(best, _max_ast_nesting(child, next_depth))
    return best


def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    visited: set[str] = set()
    stack: list[str] = []
    in_stack: set[str] = set()
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        stack.append(node)
        in_stack.add(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if nxt not in visited:
                dfs(nxt)
            elif nxt in in_stack:
                idx = stack.index(nxt)
                cycle = [*stack[idx:], nxt]
                if cycle not in cycles:
                    cycles.append(cycle)
        stack.pop()
        in_stack.remove(node)

    for node in sorted(graph):
        if node not in visited:
            dfs(node)
    return cycles


def _iter_source_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in CODE_EXTS:
            files.append(path)
    return files


def _is_test_file(rel_posix: str) -> bool:
    low = rel_posix.lower()
    parts = low.split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or "test" in parts
        or "__tests__" in parts
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts", "_test.go"))
    )


def _detect_license_spdx(root: Path) -> tuple[str, str]:
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        p = root / name
        if not p.is_file():
            continue
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
        if "MIT License" in head or "Permission is hereby granted, free of charge" in head:
            return "MIT", name
        if "Apache License" in head and "Version 2.0" in head:
            return "Apache-2.0", name
        if "GNU AFFERO GENERAL PUBLIC LICENSE" in head.upper():
            return "AGPL-3.0", name
        if "GNU GENERAL PUBLIC LICENSE" in head.upper() and "Version 3" in head:
            return "GPL-3.0", name
        if "Mozilla Public License" in head and "2.0" in head:
            return "MPL-2.0", name
        if "BSD 3-Clause" in head:
            return "BSD-3-Clause", name
        return "unverified", name
    return "NONE", "missing"


def _build_ledger(root: Path) -> list[dict[str, str]]:
    """Build Step 5 Record Ledger from LICENSE + manifest files without guessing."""
    spdx, lic_source = _detect_license_spdx(root)
    assessment = assess_license(None if spdx == "NONE" else spdx)
    rows: list[dict[str, str]] = [
        {
            "component": root.name,
            "version": "local-checkout",
            "licence_spdx": spdx,
            "how_used": "candidate repository",
            "obligations": assessment.obligation,
            "source": lic_source,
        }
    ]
    pkg_json = root / "package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
            for dep, ver in sorted((data.get("dependencies") or {}).items())[:25]:
                rows.append(
                    {
                        "component": str(dep),
                        "version": str(ver),
                        "licence_spdx": "unverified",
                        "how_used": "dependency",
                        "obligations": "Verify from npm metadata / LICENSE",
                        "source": "package.json",
                    }
                )
        except ValueError:
            pass
    return rows


def audit_local_repo(repo_path: str | Path) -> dict[str, Any]:
    """Run the 7-point modifiability check + red-flag scan + Step 5 ledger on a local checkout."""
    root = Path(repo_path).resolve()
    if not root.is_dir():
        msg = f"Repository directory not found: {repo_path}"
        raise ValueError(msg)

    source_files = _iter_source_files(root)
    signals: list[dict[str, Any]] = []
    red_flags: list[dict[str, str]] = []

    py_modules: dict[str, Path] = {}
    import_graph: dict[str, set[str]] = {}
    dup_blocks: dict[str, list[str]] = {}

    non_test_files = 0
    test_files = 0
    real_assertions = 0
    trivial_assertions = 0
    total_lines = 0

    for path in source_files:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        total_lines += len(lines)
        is_test = _is_test_file(rel)
        if is_test:
            test_files += 1
        else:
            non_test_files += 1

        # 1. File volume check
        if not is_test and len(lines) > MAX_FILE_LINES:
            signals.append(
                {
                    "check": "volume_god_file",
                    "severity": "red",
                    "file": rel,
                    "line": 1,
                    "detail": f"{len(lines)} lines (> {MAX_FILE_LINES})",
                }
            )

        # 5. Copy-paste block fingerprint (non-test files, 6-line normalized window)
        if not is_test and len(lines) >= 6:
            norm = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith(("#", "//"))]
            for i in range(0, max(0, len(norm) - 5), 6):
                chunk = "\n".join(norm[i : i + 6])
                if len(chunk) < 90:
                    continue
                fp = hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16]
                dup_blocks.setdefault(fp, []).append(rel)

        # Python AST deep inspection (functions, nesting, globals, imports, assertions)
        if path.suffix.lower() == ".py":
            mod_name = rel.removesuffix(".py").replace("/", ".")
            if mod_name.endswith(".__init__"):
                mod_name = mod_name.removesuffix(".__init__")
            py_modules[mod_name] = path
            if not is_test:
                import_graph.setdefault(mod_name, set())

            try:
                tree = ast.parse(text, filename=rel)
            except SyntaxError:
                continue

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_test:
                    end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                    func_len = end_ln - node.lineno + 1
                    depth = _max_ast_nesting(node)
                    if func_len > MAX_FUNC_LINES:
                        signals.append(
                            {
                                "check": "long_function",
                                "severity": "yellow",
                                "file": rel,
                                "line": node.lineno,
                                "detail": f"function `{node.name}` is {func_len} lines (> {MAX_FUNC_LINES})",
                            }
                        )
                    if depth > MAX_NESTING_DEPTH:
                        signals.append(
                            {
                                "check": "deep_nesting",
                                "severity": "yellow",
                                "file": rel,
                                "line": node.lineno,
                                "detail": f"function `{node.name}` nesting depth={depth} (> {MAX_NESTING_DEPTH})",
                            }
                        )
                elif isinstance(node, ast.Global) and not is_test:
                    signals.append(
                        {
                            "check": "mutable_global_state",
                            "severity": "yellow",
                            "file": rel,
                            "line": node.lineno,
                            "detail": f"mutates global(s): {', '.join(node.names)}",
                        }
                    )
                elif isinstance(node, ast.Import) and not is_test:
                    for alias in node.names:
                        import_graph[mod_name].add(alias.name)
                elif isinstance(node, ast.ImportFrom) and not is_test and node.module:
                    import_graph[mod_name].add(node.module)
                elif is_test:
                    if isinstance(node, ast.Assert):
                        if isinstance(node.test, ast.Constant) and node.test.value is True:
                            trivial_assertions += 1
                        else:
                            real_assertions += 1
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if node.func.attr.startswith("assert"):
                            real_assertions += 1

    # 2. Circular imports
    local_graph = {
        m: {dep for dep in deps if dep in import_graph and dep != m}
        for m, deps in import_graph.items()
    }
    for cycle in _find_cycles(local_graph):
        signals.append(
            {
                "check": "circular_import",
                "severity": "red",
                "file": py_modules[cycle[0]].relative_to(root).as_posix(),
                "line": 1,
                "detail": " -> ".join(cycle),
            }
        )

    # 5. Flag blocks duplicated across >= 3 distinct files
    for fp, locs in dup_blocks.items():
        unique_files = sorted(set(locs))
        if len(unique_files) >= 3:
            signals.append(
                {
                    "check": "copy_paste_duplication",
                    "severity": "yellow",
                    "file": unique_files[0],
                    "line": 1,
                    "detail": f"duplicate block ({fp}) repeated in {len(unique_files)} files: {', '.join(unique_files[:4])}",
                }
            )

    # 4. Test safety net
    if non_test_files >= 3 and (test_files == 0 or (real_assertions == 0 and trivial_assertions > 0)):
        signals.append(
            {
                "check": "missing_real_tests",
                "severity": "yellow",
                "file": ".",
                "line": 1,
                "detail": f"{non_test_files} source files with {test_files} test files ({real_assertions} real assertions)",
            }
        )

    # 6. Governance & integration seams
    seams: list[str] = []
    for candidate in (
        "CONTRIBUTING.md",
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_NOTICES",
        ".github/workflows",
        "plugins",
        "extensions",
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
    ):
        if (root / candidate).exists():
            seams.append(candidate)

    # 7. README red-flag scan
    for readme_name in ("README.md", "README.rst", "README.txt"):
        rp = root / readme_name
        if rp.is_file():
            red_flags.extend(
                scan_untrusted_red_flags(rp.read_text(encoding="utf-8", errors="replace"), source=readme_name)
            )
            break

    has_red = any(s["severity"] == "red" for s in signals) or any(f["severity"] == "red" for f in red_flags)
    has_yellow = any(s["severity"] == "yellow" for s in signals) or any(
        f["severity"] == "yellow" for f in red_flags
    )
    if has_red:
        gate = "red"
    elif has_yellow:
        gate = "yellow"
    else:
        gate = "green"

    return {
        "repo_path": str(root),
        "gate": gate,
        "stats": {
            "source_files": non_test_files,
            "test_files": test_files,
            "total_lines": total_lines,
            "real_assertions": real_assertions,
            "trivial_assertions": trivial_assertions,
        },
        "signals": signals,
        "red_flags": red_flags,
        "seams": seams,
        "ledger": _build_ledger(root),
    }
