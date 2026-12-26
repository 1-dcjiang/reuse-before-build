"""CI 专用：在「PATH 里没有 gh」的环境下跑一遍离线测试。

为什么要这个：若干用例通过打桩替换 ``repo_scan`` 的注入点（``auth_ok`` /
``scan`` / ``which_path_only``）来避免联网。少打一个桩时，用例在装了 gh 的
机器上照样通过，只在本机缺 gh 时才失败（issue #15 / PR #17）。在有 gh 的
runner 上再跑一遍「无 gh」的测试，能把这类环境依赖变成硬错误。

实现要点（见 issue #20）：

* POSIX：不能直接删 ``/usr/bin``——``git`` 与 ``gh`` 常在同一目录，删掉整个
  测试环境都会垮。做法是把每个 PATH 目录镜像进临时目录，只跳过 ``gh``。
* Windows：``gh`` 装在独立目录（``…\\GitHub CLI\\``），创建符号链接又需要
  管理员权限，所以直接滤掉含 ``gh.exe`` 的目录。
* 自证：改完的 PATH 里必须真的搜不到 gh，否则本脚本等于把同样一遍测试跑了
  两次，门禁形同虚设。
"""

from __future__ import annotations

import os
import shutil
import subprocess  # noqa: S603 - 只跑本仓库的解释器与测试
import sys
import tempfile
from pathlib import Path

GH_NAMES = ("gh", "gh.exe", "gh.cmd", "gh.bat")
ROOT = Path(__file__).resolve().parents[2]


def _utf8_streams() -> None:
    """Windows runner 的默认输出编码是 cp1252，中文提示会抛 UnicodeEncodeError。

    GitHub Actions 的日志本身是 UTF-8，所以这里直接把两个流切到 UTF-8；
    个别环境不支持 ``reconfigure``（被替换成只读流时）就保持原样。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            continue


def _path_dirs() -> list[str]:
    raw = os.environ.get("PATH", "")
    return [part for part in raw.split(os.pathsep) if part]


def _has_gh(directory: str) -> bool:
    return any(os.path.exists(os.path.join(directory, name)) for name in GH_NAMES)


def _windows_path_without_gh(dirs: list[str]) -> str:
    return os.pathsep.join(d for d in dirs if not _has_gh(d))


def _posix_path_without_gh(dirs: list[str]) -> str:
    mirror = tempfile.mkdtemp(prefix="no-gh-path-")
    for directory in dirs:
        if not os.path.isdir(directory):
            continue
        try:
            entries = os.listdir(directory)
        except OSError:
            continue
        for entry in entries:
            if entry in ("gh", "gh.exe"):
                continue
            dst = os.path.join(mirror, entry)
            if os.path.lexists(dst):
                continue
            try:
                os.symlink(os.path.join(directory, entry), dst)
            except OSError:
                continue
    return mirror


def build_path() -> str:
    dirs = _path_dirs()
    if os.name == "nt":
        return _windows_path_without_gh(dirs)
    return _posix_path_without_gh(dirs)


def main() -> int:
    _utf8_streams()
    new_path = build_path()
    env = dict(os.environ)
    env["PATH"] = new_path

    if shutil.which("gh", path=new_path):
        print(
            "[fail] 无法在 PATH 中隐藏 gh（仍在 %s 找到）。"
            "本步骤必须真的跑在无 gh 的环境里，否则门禁没有意义。" % shutil.which("gh", path=new_path),
            file=sys.stderr,
        )
        return 1

    print(f"[info] gh 已从 PATH 中移除，PATH={new_path[:120]}…", flush=True)
    proc = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-q", "tests"],
        cwd=str(ROOT),
        env=env,
    )
    if proc.returncode != 0:
        print(
            "[fail] 「无 gh」环境下测试失败。多为用例假设了 gh 存在却漏打桩，"
            "修法是给 repo_scan.which_path_only 也打桩（参见 issues #15 / #20）。",
            file=sys.stderr,
        )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
