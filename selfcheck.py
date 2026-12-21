# -*- coding: utf-8 -*-
"""MTK DeepLoader 打包后全量自检。

用法: python selfcheck.py
- 源码/数据：QML 页、跳转索引、功能大全、危险命令清单、保留数据询问
- 命令：mtkclient CLI 子命令对照（不自创命令）
- 内置文件：exe 里打包的文件是否齐全
- exe 实测：--selftest / --screenshot / --mtk --help / --mtk da --help
"""
import os
import re
import shlex
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "app")
ENGINE = os.path.join(ROOT, "engine")
DIST = os.path.join(ROOT, "dist")
EXE = os.path.join(DIST, "MTKDeepLoader.exe")
PY = sys.executable

RESULTS = []


def chk(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + detail) if detail else ""))
    return ok


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def qml_check():
    main = read(os.path.join(APP, "qml", "Main.qml"))
    m = re.search(r"property var pages:\s*\[(.*?)\]", main, re.S)
    pages = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    chk("QML pages list parsed", len(pages) >= 9, "%d pages" % len(pages))
    missing = [p for p in pages if not os.path.exists(os.path.join(APP, "qml", p))]
    chk("QML pages all exist", not missing, str(missing))
    n = len(pages)
    bad = []
    for f in [os.path.join(APP, "qml", "Main.qml")] + [os.path.join(APP, "qml", p) for p in pages]:
        for mm in re.finditer(r"goPage\((\d+)\)", read(f)):
            if int(mm.group(1)) >= n:
                bad.append((os.path.basename(f), mm.group(0)))
    chk("goPage indices in range", not bad, str(bad))
    allq = ""
    for d, _, fs in os.walk(os.path.join(APP, "qml")):
        for f in fs:
            if f.endswith(".qml"):
                allq += read(os.path.join(d, f))
    chk("QML 无「演示」占位", "演示" not in allq)
    # DeepFlashPage 已融合，不再被引用
    chk("DeepFlashPage 不再在 pages 里", "DeepFlashPage" not in main)


def catalog_check():
    sys.path.insert(0, APP)
    from backend import catalog
    chk("功能大全 features 可加载", len(catalog.FEATURES) >= 95, "%d 条" % len(catalog.FEATURES))
    cats = {c["id"] for c in catalog.CATEGORIES}
    bad = [f["id"] for f in catalog.FEATURES if f["cat"] not in cats]
    chk("features 的 cat 都有对应 category", not bad, str(bad[:5]))
    chk("deep.heapbait 条目存在", any(f["id"] == "deep.heapbait" for f in catalog.FEATURES))
    ids = [f["id"] for f in catalog.FEATURES]
    chk("feature id 无重复", len(ids) == len(set(ids)), "%d ids" % len(ids))


def bridge_check():
    src = read(os.path.join(APP, "backend", "bridge.py"))
    chk("_wipe_data_partitions 清 userdata+metadata", '("userdata", "metadata", "cache")' in src)
    for nm in ("preloader", "pgpt", "sgpt", "bootloader", "seccfg", "otp", "flashinfo"):
        chk("擦除保护名单含 %s" % nm, ('"%s"' % nm) in src)
    chk("保留数据复选框", "保留数据（不擦 userdata）" in src and "setCheckBox" in src)
    chk("恢复备份也问保留数据", "_do_restore(d, keep)" in src)
    chk("擦除失败回退 es", '"es", name, str(sectors)' in src)
    chk("失败判定看文本 xread", "xread: Wrong length" in src)
    chk("写大文件不分块读内存已修 (FileSlice 在 xml_lib)",
        "_FileSlice" in read(os.path.join(ENGINE, "mtkclient", "Library", "DA", "xmlflash", "xml_lib.py")))
    # 所有 shlex.join 的命令都能往返 split
    bad = []
    for m in re.finditer(r"shlex\.join\((\[[^\]]*\])\)", src):
        try:
            argv = eval(m.group(1), {"__builtins__": {}}, {})
            if not isinstance(argv, list) or not all(isinstance(x, str) for x in argv):
                continue
            if shlex.split(shlex.join(argv)) != argv or any(x == "" for x in argv):
                bad.append(argv)
        except Exception:
            pass
    chk("shlex.join → split 往返一致（无空串/空格错位）", not bad, str(bad[:2]))
    chk("自定义地址写入标注实验性", "实验性" in src)
    chk("擦除分区标注实验性", "【实验性】擦除分区" in src)
    chk("GptPage 4 项已接（备份/校验/恢复/重建）",
        all(("def " + f) in src for f in ("gptBackup", "gptVerify", "gptRestore", "gptRebuild")))
    chk("GPT 用到 ro/wo 原命令", '"ro", "0x0"' in src and '"wo", hex(plan["backup_offset"])' in src)
    chk("GPT 用主 GPT 头 backup_lba 纠正总扇区（4096 扇区 +34 偏大）", "ph.backup_lba" in src)
    chk("从 Scatter 重建 GPT 标注实验性",
        "从 Scatter 重建 GPT（实验性）" in read(os.path.join(APP, "qml", "pages", "GptPage.qml"))
        and "【实验性】从 Scatter 重建 GPT" in src)
    qmlmain = read(os.path.join(APP, "qml", "Main.qml"))
    chk("connect 成功后也设置 _gpt_total（GPT 备份依赖）", src.count('self._gpt_total = {"disk_size"') >= 2)
    chk("清除 FRP 标注实验性", "【实验性】清除 FRP" in src)
    chk("清除数据标注【当前工具无法实现】", "当前工具无法实现" in src and "当前工具无法实现" in read(os.path.join(APP, "qml", "pages", "ToolsPage.qml")))
    chk("不保留数据不再调用会失败的 e（改为 _clear_data_unavailable）", src.count("_clear_data_unavailable()") >= 3)
    chk("操作弹窗有「停止」按钮 → cancelOp", "backend.cancelOp()" in qmlmain and "def cancelOp" in src)
    chk("操作循环里检查 _cancel（可中断）", src.count("self._cancel.is_set()") >= 5, "%d 处" % src.count("self._cancel.is_set()"))
    qmlflash = read(os.path.join(APP, "qml", "pages", "FlashPage.qml"))
    chk("系统包完整刷写入口已接（FlashPage → flashSystemPackage）",
        "def flashSystemPackage" in src and "backend.flashSystemPackage()" in qmlflash)
    chk("系统包映射 _plan_system_pkg + 读 super LP metadata",
        "def _plan_system_pkg" in src and "def _read_super_lp" in src)
    chk("系统包逻辑映射容忍 0 字节 _a/_b 槽（其它机器 40 个 LP）", 'int(lp.get("size") or 0) > 0' in src)
    chk("引擎 --mtk 子进程 stdio 强制 UTF-8（中文路径不乱码）",
        "reconfigure(encoding=\"utf-8\"" in read(os.path.join(APP, "main.py")))
    chk("系统包写入 fail-fast（失败即停）", "aborted = True" in src and "系统包完整刷写中止" in src)


def command_audit():
    """拿 mtkclient CLI 的 --help 对照我们用的所有子命令，确认没有自创命令。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    h = subprocess.run([PY, os.path.join(ENGINE, "mtk.py"), "--help"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    top = h.stdout + h.stderr
    used_top = ["printgpt", "r", "w", "e", "es", "ro", "wo", "reset", "da", "server"]
    miss = [c for c in used_top if (" " + c + " ") not in top and ("\n    " + c) not in top and c not in top]
    # 更稳的判定：整词出现
    miss = [c for c in used_top if not re.search(r"(^|\s)%s(\s|,|$)" % c, top)]
    chk("mtk.py 顶层子命令全存在", not miss, "缺: %s" % miss if miss else "%d 个" % len(used_top))
    d = subprocess.run([PY, os.path.join(ENGINE, "mtk.py"), "da", "--help"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    dt = d.stdout + d.stderr
    used_da = ["vbmeta", "seccfg", "rpmb", "dumpbrom", "generatekeys", "peek", "poke"]
    missd = [c for c in used_da if c not in dt]
    chk("da 子命令全存在", not missd, "缺: %s" % missd if missd else "%d 个" % len(used_da))
    return top


def portability_check():
    """工程化 / 可移植性：不写死绝对路径、有依赖声明、--mtk 也走版本检查。"""
    need = ["pyproject.toml", "requirements.txt", "requirements-dev.txt", "run.cmd", "build_exe.py", "selfcheck.py"]
    miss = [f for f in need if not os.path.exists(os.path.join(ROOT, f))]
    chk("工程/依赖文件齐全 (pyproject + requirements)", not miss, str(miss))
    try:
        import tomllib
        pj = tomllib.loads(read(os.path.join(ROOT, "pyproject.toml")))
        pr = pj.get("project", {})
        chk("pyproject 声明依赖与 Python 版本", len(pr.get("dependencies", [])) >= 5 and "requires-python" in pr,
            "%d deps, %s" % (len(pr.get("dependencies", [])), pr.get("requires-python")))
    except Exception as e:
        chk("pyproject 可解析", False, str(e))
    import re as _re
    _tc = "Tool" + "chains"
    pat = _re.compile(r"[A-Za-z]:[\\/](?:Users|" + _tc + r"|Windows|Program)|" + _tc)
    files = [os.path.join(ROOT, f) for f in ("run.cmd", "build_exe.py", "selfcheck.py")]
    for d, _, fs in os.walk(APP):
        for f in fs:
            if f.endswith((".py", ".qml", ".md")):
                files.append(os.path.join(d, f))
    bad = []
    for f in files:
        for i, line in enumerate(read(f).splitlines(), 1):
            if pat.search(line):
                bad.append("%s:%d" % (os.path.relpath(f, ROOT), i))
    chk("源码/脚本无写死的绝对路径", not bad, str(bad[:5]))
    main_src = read(os.path.join(APP, "main.py"))
    chk("main.py: python_pin.enforce 在 --mtk 分支之前",
        main_src.find("python_pin.enforce(") >= 0 and main_src.find("python_pin.enforce(") < main_src.find('"--mtk" in sys.argv'))
    pin_src = read(os.path.join(APP, "python_pin.py"))
    chk("python_pin 便携（MTKDL_PYTHON / .venv，无固定机器路径）",
        "MTKDL_PYTHON" in pin_src and ".venv" in pin_src and ("Tool" + "chains") not in pin_src)


def archive_check():
    from PyInstaller.archive.readers import CArchiveReader
    a = CArchiveReader(EXE)
    names = [n.replace("\\", "/") for n in a.toc.keys()]
    j = "\n".join(names)
    need = ["app/qml/Main.qml", "app/qml/pages/ConnectPage.qml", "engine/mtk.py",
            "engine/mtkclient/Loader/OPLUS_DA_mt6991.bin", "engine/mtkclient/Loader/OPLUS_mt6991.auth",
            "engine/mtkclient/payloads/heapbait_sram.bin", "engine/mtkclient/Windows/libusb-1.0.dll",
            "engine/mtkclient/Library/DA/xmlflash/xml_lib.py",
            "tools/platform-tools/fastboot.exe", "tools/platform-tools/AdbWinApi.dll"]
    miss = [n for n in need if n not in set(names)]
    chk("exe 内置关键文件齐全", not miss, "缺: %s" % miss if miss else "%d 项核心 asset" % len(need))
    qs = [x for x in names if x.startswith("app/qml/") and x.endswith(".qml")]
    nq = sum(1 for d, _, fs in os.walk(os.path.join(APP, "qml")) for f in fs if f.endswith(".qml"))
    chk("QML 数量一致", len(qs) == nq, "exe %d / 源 %d" % (len(qs), nq))
    es = [x for x in names if x.startswith("engine/")]
    ns = sum(len(fs) for _, _, fs in os.walk(os.path.join(ROOT, "_build_stage", "engine")))
    chk("engine 文件数一致", len(es) == ns, "exe %d / stage %d" % (len(es), ns))
    chk("没打进多余的大 DA", "MTK_DA_V5.bin" not in j and "MTK_DA_V6.bin" not in j)
    return len(names)


def exe_run():
    if not os.path.exists(EXE):
        chk("exe 存在", False, EXE)
        return
    chk("exe 存在", True, "%.1f MB" % (os.path.getsize(EXE) / 1048576.0))
    r = subprocess.run([EXE, "--selftest"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    chk("exe --selftest", r.returncode == 0 and "SELFTEST OK" in (r.stdout or ""),
        ("rc=%s" % r.returncode) + " " + (r.stdout or "").strip().splitlines()[-1][:100])
    shot = os.path.join(ROOT, "_ai-workspace", "shots", "exe_selftest_page6.png")
    os.makedirs(os.path.dirname(shot), exist_ok=True)
    r2 = subprocess.run([EXE, "--screenshot", shot, "--page", "6", "--delay", "1800"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    chk("exe --screenshot 出图", r2.returncode == 0 and os.path.exists(shot) and os.path.getsize(shot) > 20000,
        "rc=%s size=%s" % (r2.returncode, os.path.getsize(shot) if os.path.exists(shot) else 0))
    r3 = subprocess.run([EXE, "--mtk", "--help"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=180)
    chk("exe --mtk --help（内置引擎可跑）", r3.returncode == 0 and "printgpt" in (r3.stdout or ""),
        "rc=%s" % r3.returncode)
    r4 = subprocess.run([EXE, "--mtk", "da", "--help"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=180)
    chk("exe --mtk da --help（da 子命令）", r4.returncode == 0 and "vbmeta" in (r4.stdout or ""),
        "rc=%s" % r4.returncode)
    # 内置 fastboot.exe 也验证一下能跑（--version）
    fb = os.path.join(ROOT, "tools", "platform-tools", "fastboot.exe")
    r5 = subprocess.run([fb, "--version"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=30)
    chk("fastboot.exe 可执行", r5.returncode == 0, (r5.stdout or r5.stderr or "").strip()[:60])


def main():
    portability_check()
    qml_check()
    catalog_check()
    bridge_check()
    command_audit()
    archive_check()
    exe_run()
    bad = [n for n, ok in RESULTS if not ok]
    print("\n==== 自检汇总: %d/%d PASS ====" % (len(RESULTS) - len(bad), len(RESULTS)))
    if bad:
        print("FAIL:", bad)
        return 1
    print("ALL SELF-CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
