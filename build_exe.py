# -*- coding: utf-8 -*-
"""把 MTK DeepLoader 打成单个 exe（PyInstaller --onefile，全部依赖内置）。

用法:  python build_exe.py
输出:  dist/MTKDeepLoader.exe

内置：
  app/qml      界面 QML
  engine        mtkclient 引擎 + DA/auth + payloads + Windows 库（只带 OPLUS mt6991 的 DA，别的芯片 DA 不带）
  tools         fastboot.exe + AdbWinApi.dll + AdbWinUsbApi.dll
"""
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "app")
STAGE = os.path.join(ROOT, "_build_stage")
WORK = os.path.join(ROOT, "_build_work")
DIST = os.path.join(ROOT, "dist")
NAME = "MTKDeepLoader"

KEEP_LOADER = {"OPLUS_DA_mt6991.bin", "OPLUS_mt6991.auth"}
TOOLS_NEEDED = ["fastboot.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"]


def _ignore(d, names):
    out = [n for n in names if n in ("__pycache__",)]
    if os.path.basename(d) == "Loader":
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p) and n not in KEEP_LOADER:
                out.append(n)
    return out


def stage():
    if os.path.isdir(STAGE):
        shutil.rmtree(STAGE)
    os.makedirs(STAGE)

    # app/qml
    shutil.copytree(os.path.join(APP, "qml"), os.path.join(STAGE, "app", "qml"),
                    ignore=lambda d, n: [x for x in n if x == "__pycache__"])

    # engine
    eng = os.path.join(STAGE, "engine")
    os.makedirs(eng)
    shutil.copy2(os.path.join(ROOT, "engine", "mtk.py"), os.path.join(eng, "mtk.py"))
    shutil.copytree(os.path.join(ROOT, "engine", "mtkclient"), os.path.join(eng, "mtkclient"),
                    ignore=_ignore)

    # tools/platform-tools（只带 fastboot 和它的两个 DLL）
    tp = os.path.join(STAGE, "tools", "platform-tools")
    os.makedirs(tp)
    for n in TOOLS_NEEDED:
        src = os.path.join(ROOT, "tools", "platform-tools", n)
        if not os.path.exists(src):
            raise SystemExit("missing tool: " + src)
        shutil.copy2(src, os.path.join(tp, n))

    nf = sum(len(f) for _, _, f in os.walk(STAGE))
    sz = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(STAGE) for f in fs)
    print("[stage] %d files, %.1f MB -> %s" % (nf, sz / 1048576.0, STAGE))
    return nf


def build():
    sep = os.pathsep
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--console",
        "--name", NAME,
        "--distpath", DIST,
        "--workpath", WORK,
        "--specpath", WORK,
        "--paths", APP,
        "--add-data", os.path.join(STAGE, "app", "qml") + sep + "app/qml",
        "--add-data", os.path.join(STAGE, "engine") + sep + "engine",
        "--add-data", os.path.join(STAGE, "tools") + sep + "tools",
        os.path.join(APP, "main.py"),
    ]
    print("[build]", " ".join('"%s"' % c if " " in c else c for c in cmd))
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT)
    print("[build] rc=%s, %.0fs" % (r.returncode, time.time() - t0))
    if r.returncode != 0:
        raise SystemExit(r.returncode)
    exe = os.path.join(DIST, NAME + ".exe")
    if not os.path.exists(exe):
        raise SystemExit("exe not produced: " + exe)
    print("[build] %s  %.1f MB" % (exe, os.path.getsize(exe) / 1048576.0))
    return exe


if __name__ == "__main__":
    stage()
    build()
