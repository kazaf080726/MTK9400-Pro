# -*- coding: utf-8 -*-
"""Python 版本锁：本工具固定使用 D:\\Toolchains 里的 Python 3.13.14。

系统里可能装有更新的 Python（本机是 3.15.3）—— 不要用它。
无论从哪个 Python 启动 main.py，都会自动重定向到固定版本；用 run.cmd 最省事。
"""
from __future__ import annotations

import os
import subprocess
import sys

# ---- 固定版本（唯一真源）----
SERIES = (3, 13)                      # 只认 3.13.x
PINNED_VERSION = "3.13.14"            # 我们装的那一版
PINNED_HOME = r"D:\Toolchains\Python313"
VENV_DIR = r"D:\Toolchains\venvs\mtk9400"
VENV_PYTHON = os.path.join(VENV_DIR, "Scripts", "python.exe")
BASE_PYTHON = os.path.join(PINNED_HOME, "python.exe")

_GUARD = "MTKDL_PINNED_REEXEC"


def current_info() -> str:
    return "%s (%s)" % (sys.version.split()[0], sys.executable)


def is_pinned() -> bool:
    """当前进程是否已经在固定 venv（D:\\Toolchains\\venvs\\mtk9400）里运行。"""
    try:
        if getattr(sys, "frozen", False):
            return True        # 打包后解释器内置（3.13.14），无需 pin
        if sys.version_info[:2] != SERIES:
            return False
        if not os.path.normcase(sys.executable).endswith("python.exe"):
            return False
        return os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(VENV_DIR)
    except Exception:
        return False


def enforce(main_file: str):
    """在 import PySide6 之前调用。

    返回 None  → 当前已经是固定版本，继续运行；
    返回 int   → 需要 sys.exit(该返回值)：已切换（返回子进程退出码）或失败。
    """
    if getattr(sys, "frozen", False):
        return None            # 打包后：解释器已内置在 exe 里，不做重定向
    if is_pinned():
        return None

    if os.environ.get(_GUARD):
        sys.stderr.write(
            "[python_pin] 切换后仍不是固定环境：%s\n"
            "           期望: Python %s @ %s\n"
            "           请用 run.cmd 启动，或检查 D:\\Toolchains\\README.md\n"
            % (current_info(), PINNED_VERSION, VENV_PYTHON))
        return 3

    if not os.path.isfile(VENV_PYTHON):
        sys.stderr.write(
            "[python_pin] 找不到固定 Python 环境：\n"
            "           %s\n"
            "           本工具只支持 Python %s（D:\\Toolchains）。\n"
            "           请先按 D:\\Toolchains\\README.md 重建；或运行 run.cmd。\n"
            % (VENV_PYTHON, PINNED_VERSION))
        return 2

    env = os.environ.copy()
    env[_GUARD] = "1"
    sys.stderr.write(
        "[python_pin] 当前 Python %s 不是固定版本，自动切换到 %s …\n"
        % (current_info(), VENV_PYTHON))
    sys.stderr.flush()
    try:
        p = subprocess.run([VENV_PYTHON, main_file] + sys.argv[1:], env=env)
        return p.returncode
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[python_pin] 切换到固定 Python 失败: %s\n" % e)
        return 4
