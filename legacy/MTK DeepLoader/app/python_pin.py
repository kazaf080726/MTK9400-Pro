# -*- coding: utf-8 -*-
"""Python 运行环境检查 / 自动切换（不写死任何绝对路径）。

源码模式要求 Python 3.13.x；打包后的 exe 用内置解释器，不经过这里。
如果当前解释器不是 3.13，会按顺序尝试：
  1. 环境变量 MTKDL_PYTHON 指向的 python
  2. <项目根>/.venv/... （uv sync / python -m venv .venv 建的）
  3. <项目根>/venv/...
找到就自动用那个解释器重跑本脚本；找不到就打印准备环境的指引并退出。
"""
from __future__ import annotations

import os
import subprocess
import sys

# ---- 唯一要求：3.13.x（与打包用的运行时一致）----
SERIES = (3, 13)

_GUARD = "MTKDL_PINNED_REEXEC"


def current_info() -> str:
    return "%s (%s)" % (sys.version.split()[0], sys.executable)


def _project_root() -> str:
    # 本文件在 <root>/app/python_pin.py
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _venv_pythons():
    root = _project_root()
    if os.name == "nt":
        for d in (".venv", "venv"):
            yield os.path.join(root, d, "Scripts", "python.exe")
    else:
        for d in (".venv", "venv"):
            yield os.path.join(root, d, "bin", "python")


def is_pinned() -> bool:
    """当前进程是否已是可用的 Python 3.13 环境（或打包后的内置解释器）。"""
    try:
        if getattr(sys, "frozen", False):
            return True
        return sys.version_info[:2] == SERIES
    except Exception:
        return False


def enforce(main_file: str):
    """在 import PySide6 之前调用。

    返回 None  → 当前已经是 3.13，继续运行；
    返回 int   → 需要 sys.exit(该返回值)：已切换（返回子进程退出码）或失败。
    """
    if is_pinned():
        return None

    if os.environ.get(_GUARD):
        sys.stderr.write(
            "[python_pin] 当前 Python %s 不是 3.13，且已经自动切换过一次。\n"
            "           请安装 Python 3.13.x，或执行 uv sync 后用 uv run。\n" % current_info())
        return 3

    cands = []
    env_py = os.environ.get("MTKDL_PYTHON")
    if env_py:
        cands.append(env_py)
    cands.extend(_venv_pythons())

    for p in cands:
        if not p or not os.path.isfile(p):
            continue
        env = os.environ.copy()
        env[_GUARD] = "1"
        sys.stderr.write("[python_pin] 当前 Python %s 不是 3.13，切换到 %s …\n" % (current_info(), p))
        sys.stderr.flush()
        try:
            return subprocess.run([p, main_file] + sys.argv[1:], env=env).returncode
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[python_pin] 切换失败: %s\n" % e)

    sys.stderr.write(
        "[python_pin] 当前 Python %s 不是 3.13。\n"
        "  请任选一种方式准备环境（在项目根目录执行）：\n"
        "    uv sync                          然后  uv run python app/main.py\n"
        "    python -m venv .venv             .venv\\Scripts\\python -m pip install -r requirements.txt\n"
        "    pip install -r requirements.txt  （用你自己的 Python 3.13）\n"
        "  也可以设置环境变量 MTKDL_PYTHON 指向一个 Python 3.13 的 python.exe。\n"
        % current_info())
    return 2
