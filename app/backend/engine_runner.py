# -*- coding: utf-8 -*-
"""真实引擎调用：扫设备 → 跑 engine/mtk.py → 抓输出 → 解析 GPT。

给 app/probe.py 用（命令行真实连接测试）；之后 bridge 的真实连接也走这里。
"""
from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import time

from .paths import ENGINE_DIR, DEFAULT_DA, DEFAULT_AUTH, PROJECT_DIR

MTK_PY = os.path.join(ENGINE_DIR, "mtk.py")
MTK_VID = 0x0E8D
MTK_VIDS = {0x0E8D, 0x22D9}   # 0e8d = MediaTek；0x22d9 = OPPO/OPLUS Preloader（VID_22D9&PID_0006，mtkclient usb_ids 里有）
FASTBOOT_EXE = os.path.join(PROJECT_DIR, "tools", "platform-tools", "fastboot.exe")


def _mtk_prefix():
    """启动 mtkclient 的解释器前缀：源码运行 = python mtk.py；打包后 = exe --mtk。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mtk"]
    return [sys.executable, MTK_PY]


def fastboot_devices(timeout=2.0):
    """内置 fastboot.exe devices（<=2s）：返回快启模式设备序列号列表；没有/超时返回 []。"""
    if not os.path.exists(FASTBOOT_EXE):
        return []
    try:
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        r = subprocess.run([FASTBOOT_EXE, "devices"], capture_output=True, text=True,
                           timeout=timeout, **kw)
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        devs = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "fastboot":
                devs.append(parts[0])
        return devs
    except Exception:
        return []


def fastboot_reboot(timeout=6.0):
    """fastboot reboot —— 真的把手机重启（配合按住音量键进 MTK 深刷模式）。返回输出文本。"""
    if not os.path.exists(FASTBOOT_EXE):
        return ""
    try:
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000
        r = subprocess.run([FASTBOOT_EXE, "reboot"], capture_output=True, text=True,
                           timeout=timeout, **kw)
        return ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    except Exception as e:
        return "fastboot reboot 失败: %s" % e


FASTBOOT_PIDS = {0x201c}   # 0e8d:201c = Android Bootloader Interface（WinUSB 兼容 ID Class_FF&SubClass_42&Prot_03）


def scan_devices():
    """只读扫描当前设备。返回 {'usb': [...], 'com': [...]}。"""
    usb_list = []
    try:
        import usb.core
        for d in usb.core.find(find_all=True) or []:
            try:
                if int(d.idVendor) in MTK_VIDS:
                    usb_list.append({
                        "vid": "0x%04x" % d.idVendor,
                        "pid": "0x%04x" % d.idProduct,
                        "raw": "%04x:%04x" % (d.idVendor, d.idProduct),
                        "mode": "fastboot" if int(d.idProduct) in FASTBOOT_PIDS else "preloader",
                    })
            except Exception:
                pass
    except Exception:
        pass

    com_list = []
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            desc = p.description or ""
            low = desc.lower()
            if (p.vid == MTK_VID or ("mediatek" in low) or ("preloader" in low)
                    or ("mtk" in low)):
                com_list.append({
                    "device": p.device,
                    "desc": desc,
                    "vid": p.vid,
                    "pid": p.pid,
                })
    except Exception:
        pass

    return {"usb": usb_list, "com": com_list}


def has_fastboot_device(scan) -> bool:
    """0e8d:201c = Fastboot/ADB 接口 —— 不是 MTK 下载模式，不能做 MTK 握手。"""
    return any(u.get("mode") == "fastboot" for u in scan.get("usb", []))


def has_mtk_device(scan) -> bool:
    """可做 MTK 握手的设备。

    注意：0e8d:201c 在 Preloader 和 Fastboot 两种状态下都会出现（接口都是 FF/42/03），
    描述符区分不了 —— 所以它也算 MTK 候选，只能靠“试握手”来判断是不是 Preloader。
    """
    return bool(scan.get("usb")) or bool(scan.get("com"))


def describe_devices(scan) -> str:
    bits = []
    for u in scan.get("usb", []):
        bits.append("USB %s" % u["raw"])
    for c in scan.get("com", []):
        bits.append("%s %s" % (c["device"], c["desc"]))
    return "；".join(bits) if bits else "（没有 MTK 设备）"


def parse_gpt(text: str):
    """解析 printgpt 输出：
      name:                Offset 0x0000000000000000, Length 0x0014e000, Flags 0x...
      Total disk size:0x..., sectors:0x...
    """
    parts = []
    pat = re.compile(
        r"^\s*([^\s:][^:]*?):\s+Offset 0x([0-9a-fA-F]+), Length 0x([0-9a-fA-F]+), Flags 0x([0-9a-fA-F]+)(.*)$")
    for line in text.splitlines():
        m = pat.match(line.rstrip())
        if not m:
            continue
        name = m.group(1).strip()
        off = int(m.group(2), 16)
        length = int(m.group(3), 16)
        rest = m.group(5)
        ptype = ""
        tm = re.search(r"Type\s+(\S+)", rest)
        if tm:
            ptype = tm.group(1)
        parts.append({"name": name, "offset": "0x%X" % off, "offset_int": off,
                      "size": _hsize(length), "size_int": length, "type": ptype})

    total = None
    m = re.search(r"Total disk size:0x([0-9a-fA-F]+), sectors:0x([0-9a-fA-F]+)", text)
    if m:
        total = {"disk_size": int(m.group(1), 16), "sectors": int(m.group(2), 16),
                 "disk": _hsize(int(m.group(1), 16))}
    return {"partitions": parts, "total": total}


def _hsize(n: int) -> str:
    if n >= 1024 ** 3:
        return "%.2f GB" % (n / 1024.0 ** 3)
    if n >= 1024 ** 2:
        return "%.1f MB" % (n / 1024.0 ** 2)
    if n >= 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%d B" % n


def build_cmd(mode="C16", via="preloader", port=None, da=None, auth=None, command=None):
    """拼 mtk.py 的完整命令（含 python 解释器）。

    注意：全局选项必须放在子命令之后！
    mtk.py 的 printgpt 等子 parser 也 parents=[base]，把 --skipmeid/--loader 放在
    子命令前面会被子 parser 的默认值重置（实测 skipmeid=False、loader=None）。
    """
    cmds = list(command or ["printgpt"])
    post = ["--loader", da or DEFAULT_DA]
    if via == "brom":
        post += ["--auth", auth or DEFAULT_AUTH]
    if mode == "C17":
        post += ["--skipmeid"]
    if port:
        post += ["--serialport", port]
    return _mtk_prefix() + cmds + post


_ACTIVE_PROCS = set()


def shutdown_engine():
    """杀掉所有还在跑的引擎子进程（关窗口 / 取消连接时调用，避免残留占用端口）。"""
    for p in list(_ACTIVE_PROCS):
        try:
            p.kill()
        except Exception:
            pass


def _run_once(cmd, timeout=120.0, idle_timeout=18.0, echo=True, logfh=None,
              on_line=None, cancel=None):
    """跑一次子进程，逐行转发输出；idle 超过 idle_timeout 视为卡死（返回 stuck=True）。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    try:
        proc = subprocess.Popen(cmd, cwd=ENGINE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
    except Exception as e:
        return {"code": -1, "text": "", "stuck": False, "error": str(e)}

    _ACTIVE_PROCS.add(proc)
    q: queue.Queue = queue.Queue()

    def reader():
        try:
            for line in proc.stdout:
                q.put(line)
        except Exception:
            pass
        finally:
            q.put(None)

    threading.Thread(target=reader, daemon=True).start()

    lines = []
    started = time.time()
    last = started
    stuck = False

    while True:
        try:
            line = q.get(timeout=0.3)
        except queue.Empty:
            now = time.time()
            if cancel is not None and cancel.is_set():
                stuck = True
                break
            if now - started > timeout:
                stuck = True
                break
            if now - last > idle_timeout:
                stuck = True
                break
            continue
        if line is None:
            break
        last = time.time()
        lines.append(line)
        if logfh:
            try:
                logfh.write(line)
                logfh.flush()
            except Exception:
                pass
        if echo:
            sys.stdout.write(line if line.endswith("\n") else line + "\n")
            sys.stdout.flush()
        if on_line is not None:
            try:
                on_line(line)
            except Exception:
                pass

    if stuck and proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=8)
    except Exception:
        pass
    _ACTIVE_PROCS.discard(proc)

    text = "".join(lines)
    return {"code": proc.returncode, "text": text, "stuck": stuck,
            "elapsed": round(time.time() - started, 1)}


def run_printgpt(mode="C16", via="preloader", port=None, da=None, auth=None,
                 timeout=120.0, idle_timeout=18.0, echo=True, log_path=None,
                 allow_skipmeid_fallback=True, on_line=None, cancel=None):
    """真实连接并 printgpt。

    C16：先不带 --skipmeid 试（看它能不能读 MEID）；若卡住/超时，自动换 --skipmeid 再试。
    C17：直接带 --skipmeid。
    返回 dict：ok / attempts / text / gpt / log
    """
    attempts = []
    last_text = ""
    os.makedirs(os.path.dirname(log_path), exist_ok=True) if log_path else None
    logfh = open(log_path, "a", encoding="utf-8") if log_path else None

    def _header(msg):
        line = "\n[probe %s] %s\n" % (time.strftime("%H:%M:%S"), msg)
        if echo:
            sys.stdout.write(line)
            sys.stdout.flush()
        if logfh:
            logfh.write(line)
            logfh.flush()

    try:
        modes = [mode]
        if mode == "C16" and allow_skipmeid_fallback:
            modes = ["C16", "C16+skip"]
        for attempt_mode in modes:
            use_mode = "C17" if attempt_mode == "C16+skip" else attempt_mode
            cmd = build_cmd(mode=use_mode, via=via, port=port, da=da, auth=auth, command=["printgpt"])
            _header("尝试 %s（%s）: %s" % (attempt_mode, "preloader" if via == "preloader" else "BROM",
                                            " ".join(cmd[2:])))
            r = _run_once(cmd, timeout=timeout, idle_timeout=idle_timeout, echo=echo,
                          logfh=logfh, on_line=on_line, cancel=cancel)
            last_text = r["text"]
            gpt = parse_gpt(r["text"])
            ok = (r["code"] == 0 and len(gpt["partitions"]) > 0)
            attempts.append({"mode": attempt_mode, "ok": ok, "code": r["code"],
                             "stuck": r["stuck"], "elapsed": r["elapsed"],
                             "partitions": len(gpt["partitions"])})
            _header("=> %s  code=%s stuck=%s 用时=%ss 分区=%d"
                    % ("OK" if ok else "FAIL", r["code"], r["stuck"], r["elapsed"], len(gpt["partitions"])))
            if ok:
                return {"ok": True, "attempts": attempts, "gpt": gpt, "log": log_path,
                        "text": r["text"]}
            if cancel is not None and cancel.is_set():
                break
            if r["stuck"] and attempt_mode == "C16":
                _header("疑似卡在 MEID（0xE1）→ 自动回退：加 --skipmeid 再试一次")
                continue
            if r["stuck"]:
                _header("卡住（%ss 没输出）→ 终止" % idle_timeout)
        return {"ok": False, "attempts": attempts, "gpt": {"partitions": [], "total": None},
                "log": log_path, "text": last_text}
    finally:
        if logfh:
            logfh.close()

def engine_env():
    """子进程环境：UTF-8 + 无缓冲（跟 _run_once 一致）。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def build_server_cmd(mode="C16", via="preloader", port=None, da=None, auth=None):
    """常驻 server 命令。

    注意：`server` 子 parser 没挂 parents=[base]，所以全局选项要放在 `server` 之前
    （printgpt 那边相反：要放子命令之后，否则会被子 parser 默认值重置）。
    """
    args = list(_mtk_prefix())
    args += ["--loader", da or DEFAULT_DA]
    if via == "brom":
        args += ["--auth", auth or DEFAULT_AUTH]
    if mode == "C17":
        args += ["--skipmeid"]
    if port:
        args += ["--serialport", port]
    args += ["server"]
    return args

def clear_state():
    """删掉上一次连接留下的 `.state`。

    否则 mtkclient 的 DaHandler.connect() 会走 “上次已连接” 的快速路径
    （daloader.reinit），不握手、不打印任何 Preloader 信息，就直接返回成功 →
    server 会立刻打印 @@DSH_READY@@（假连接）。
    """
    try:
        p = os.path.join(ENGINE_DIR, ".state")
        if os.path.exists(p):
            os.remove(p)
    except Exception:
        pass
