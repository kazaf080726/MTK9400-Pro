#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTKPreloader Tools — 后端 JSON-RPC（stdio）。

协议（一行一个 JSON）：
  请求  {"id": 1, "method": "selfcheck", "params": {}}
  响应  {"id": 1, "ok": true, "result": {...}}      或  {"id":1,"ok":false,"error":"..."}
  事件  {"event": "log", "line": "..."}              （无 id，随时可发）

方法一览（12 页 UI 的后端）：
  自检/连接   selfcheck options scan connect disconnect state
  分区        partitions lastgpt cmd read write erase
  备份        backup verify restore
  刷入        flash_plan flash
  GPT         gpt_backup gpt_verify gpt_restore gpt_rebuild gpt_autofill gpt_layout
              gpt_analyze gpt_build gpt_flash
  super       super_info super_extract super_pack
  解包        payload_info payload_extract
  LK          lk_analyze lk_patch
  工具        restart fastboot catalog settings_get settings_set update_check update_download

测试替身：环境变量 MTKDL_MOCK=1 时 connect 用 backend/mock_engine.MockSession
（8MB 虚拟盘 + 真 GPT + LP 逻辑分区），其余代码路径完全一致。
"""
from __future__ import annotations

import concurrent.futures as _cf
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import bridge_env
import perf as _perf      # fix 23：实时性能监测 + 自适应调度
import gptstudio as _gs   # fix 28：GPT 工坊（scatter → PGPT/SGPT、Patch 保留 GUID、分析已有 PGPT）
import firmware as _fw    # fix 29：scatter 固件包按名刷写（is_download / super / 引导区 / sparse）
import rawaddr as _raw    # fix 29：自定义绝对地址读写校验
import restart as _rs     # fix 30：重启独立判定（引擎确认 / 设备端口掉线）
import update as _upd     # 修复 33：应用内更新（GitHub Release / 自定义源、SHA256 校验、下载 Setup）

HERE = bridge_env.HERE
PROJECT = bridge_env.PROJECT
OLD = bridge_env.OLD
DATA = bridge_env.DATA
BACKEND = os.path.join(OLD, "app", "backend")

_sess = None
_cancel_evt = threading.Event()     # 用户点「停止连接」→ method_cancel_connect 置位 → connect 立刻退出
_force_evt = threading.Event()      # 卡死保护「强制断开」→ 杀会话/引擎；下一次 connect 开始时清掉
_payload_cancel = threading.Event() # fix 29：payload 解包协作式中止（cancel_payload 置位）
_last_gpt = ""
_parts = []
_gpt_total = None
_super_lp = None
_called = set()
_state = {"connected": False, "mode": None, "via": None, "da": None, "auth": None}
_det_storage = None      # fix 28：从连接日志 / GPT 几何推断的存储类型（ufs / emmc）
_det_sector = None       # fix 28：对应扇区大小（4096 / 512）
_det_platform = None     # fix 28：从连接日志识别的芯片平台（MT6991 等）
_det_model = None        # fix 29：日志里出现 Device model / Model 时记录（没出现不猜）
_det_boot = {"boot1": 0, "boot2": 0}   # fix 29：DA 上报的 boot1 / boot2 引导区实际容量
_det_port = None         # fix 30：连接日志里识别到的当前下载口（重启时用来观察它掉线）


_RE_UFS_BLOCK = re.compile(r"UFS Blocksize:\s*(0x[0-9A-Fa-f]+)")
_RE_EMMC_MARK = re.compile(r"EMMC (?:Boot1|USER) Size:")
_RE_DSH_STORAGE = re.compile(
    r"@@DSH_STORAGE\s+(\S+)\s+(0x[0-9A-Fa-f]+|\d+)\s+(0x[0-9A-Fa-f]+|\d+)\s+(0x[0-9A-Fa-f]+|\d+)@@")
_RE_MODEL_LINE = re.compile(r"(?:Device model|Model):\s*(.+?)\s*$", re.I)
_RE_DET_DEVICE = re.compile(r"Detected\s+0x([0-9a-fA-F]+):0x([0-9a-fA-F]+)\s+device at:\s*(\S+)")


def _reset_detection():
    """清空本次连接期间探测到的设备信息（重连 / 断开时调用，避免沿用旧值）。"""
    global _det_storage, _det_sector, _det_platform, _det_model, _det_port
    _det_storage = _det_sector = _det_platform = _det_model = _det_port = None
    _det_boot["boot1"] = _det_boot["boot2"] = 0


def _boot_region_cap(boot):
    """引导区容量 (字节, 来源)：DA 上报优先，缺省回退 4MB 并标明 default。"""
    key = str(boot or "").lower()
    v = int(_det_boot.get(key) or 0) if key in ("boot1", "boot2") else 0
    if v > 0:
        return v, "da"
    return PRELOADER_REGION_DEFAULT, "default"


def _boot_sizes_meta():
    """给预检 / UI 用的引导区容量视图。"""
    out = {}
    for b in ("boot1", "boot2"):
        cap, src = _boot_region_cap(b)
        out[b] = cap
        out[b + "_size"] = cap
        out[b + "_source"] = src
    return out


def _note_storage_line(line):
    """连接日志里出现 UFS Blocksize / EMMC Size → 记下存储类型与扇区大小。"""
    global _det_storage, _det_sector, _det_platform, _det_model, _det_port
    s = re.sub(r"\x1b\[[0-9;]*m", "", str(line or ""))
    if not _det_platform:
        pm = re.search(r"\b(MT\d{4})\b", s)
        if pm:
            _det_platform = pm.group(1)
    if not _det_model:
        mm = _RE_MODEL_LINE.search(s)
        if mm and "@@" not in mm.group(1):
            _det_model = mm.group(1).strip()
    dm = _RE_DET_DEVICE.search(s)
    if dm:
        try:
            _det_port = {"vid": int(dm.group(1), 16), "pid": int(dm.group(2), 16),
                         "device": dm.group(3).strip()}
        except Exception:
            pass
    sm = _RE_DSH_STORAGE.search(s)
    if sm:
        ft = sm.group(1).lower()
        if ft in ("ufs", "emmc"):
            _det_storage = ft
            try:
                ps = int(sm.group(2), 0)
            except Exception:
                ps = 0
            _det_sector = ps if ps in (512, 4096) else (4096 if ft == "ufs" else 512)
        try:
            _det_boot["boot1"] = max(0, int(sm.group(3), 0))
            _det_boot["boot2"] = max(0, int(sm.group(4), 0))
        except Exception:
            pass
        return
    m = _RE_UFS_BLOCK.search(s)
    if m:
        try:
            blk = int(m.group(1), 16)
        except Exception:
            blk = 4096
        _det_storage = "ufs"
        _det_sector = blk if blk in (512, 4096) else 4096
        return
    if _RE_EMMC_MARK.search(s):
        _det_storage = "emmc"
        _det_sector = 512


def _storage_autofill():
    """GPT 工坊的存储类型 / 磁盘容量自动回填（设备连接时才有值）。"""
    global _det_storage, _det_sector
    disk = int((_gpt_total or {}).get("disk_size") or 0)
    sectors = int((_gpt_total or {}).get("sectors") or 0)
    got = (disk // sectors) if (disk > 0 and sectors > 0) else 0
    if got not in (512, 4096):
        got = 0
    st = _det_storage or ""
    ss = _det_sector or 0
    src = "log" if st else ""
    if got:
        # 能读出 GPT 说明几何可用；日志与它冲突时以实际 GPT 扇区为准
        if ss and ss != got:
            st, src = "", "gpt"
        if not st:
            st = "ufs" if got == 4096 else "emmc"
            src = src or "gpt"
        ss = got
        _det_storage, _det_sector = st, ss
    if not ss and st:
        ss = 4096 if st == "ufs" else 512
    bs = _boot_sizes_meta()
    return {"ok": True, "connected": _sess is not None, "storage": st,
            "sectorSize": ss or 0, "diskBytes": disk,
            "diskText": _hsize(disk) if disk else "", "source": src,
            "boot1Size": bs["boot1"], "boot2Size": bs["boot2"],
            "boot1Source": bs["boot1_source"], "boot2Source": bs["boot2_source"],
            "platform": _det_platform or "", "model": _det_model or ""}


def _perf_engine_pid():
    """当前 mtk.py 引擎进程 PID（给 perf 采它的 CPU / 设优先级）。"""
    try:
        s = _sess
        p = getattr(s, "proc", None) if s is not None else None
        return int(getattr(p, "pid", 0) or 0) if p is not None else 0
    except Exception:
        return 0


_perf.set_engine_pid_getter(_perf_engine_pid)
_perf.start()                 # 0.5s 采样线程（daemon；空闲时也极轻）


def emit(obj):
    try:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception:
        # 前端 QProcess 已关闭（用户关窗）→ 静默丢弃，不要在日志里刷 traceback
        pass


def log(line):
    emit({"event": "log", "line": str(line)})


def _mock():
    return os.environ.get("MTKDL_MOCK") == "1"


def _hsize(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % n


# --------------------------------------------------------------------- paths
def _loader_dir():
    try:
        er, _sm, _gi = bridge_env.old_backend()
        return os.path.join(er.ENGINE_DIR, "mtkclient", "Loader")
    except Exception:
        return os.path.join(OLD, "engine", "mtkclient", "Loader")


def _listdir(path, exts):
    try:
        return sorted(f for f in os.listdir(path) if f.lower().endswith(exts))
    except Exception:
        return []


def _tmpdir(name="tmp"):
    d = os.path.join(DATA, name)
    os.makedirs(d, exist_ok=True)
    return d


# --------------------------------------------------------------- run helper
def _call_cmd(cmdline, timeout=600):
    """跑一条常驻会话命令 → (rc, text)。兼容 EngineSession 的 3 元组返回。"""
    if _sess is None:
        return -1, "not connected"
    try:
        res = _sess.run_cmd(cmdline, timeout=timeout)
    except Exception as e:
        return 1, str(e)
    if isinstance(res, tuple):
        rc = res[0] if len(res) > 0 else 1
        text = res[1] if len(res) > 1 else ""
    else:
        rc, text = 1, str(res)
    return rc, (text or "")


def _bad(rc, text):
    """mtkclient 有些失败 rc 仍是 0，只在输出里写 Failed to / Error on。"""
    t = text or ""
    return rc != 0 or ("Failed to " in t) or ("Error on " in t)


# ------------------------------------------------------------ selfcheck etc
CHIP_NAMES = []


def _chip_names():
    """从 brom_config.py 里拿 SoC 的 name（多 MTK 支持）。"""
    global CHIP_NAMES
    if CHIP_NAMES:
        return CHIP_NAMES
    p = os.path.join(OLD, "engine", "mtkclient", "config", "brom_config.py")
    try:
        t = open(p, encoding="utf-8", errors="ignore").read()
        CHIP_NAMES = sorted(set(re.findall(r'name="([^"]+)"', t)))
    except Exception:
        CHIP_NAMES = []
    return CHIP_NAMES


def _check(name, ok, detail=""):
    return {"name": name, "ok": bool(ok), "detail": str(detail)}


def method_selfcheck(_params):
    """依赖自检：Python / 引擎 / Loader / Auth / Preloader / 模块 / 离线工具。"""
    checks = []
    checks.append(_check("Python 3.13", sys.version_info[:2] == (3, 13), sys.version.split()[0]))

    eng = os.path.join(OLD, "engine")
    checks.append(_check("engine 目录", os.path.isdir(eng), eng))
    checks.append(_check("engine/mtk.py", os.path.isfile(os.path.join(eng, "mtk.py")), ""))

    ld = _loader_dir()
    das = [f for f in _listdir(ld, (".bin",)) if "da" in f.lower()]
    checks.append(_check("Loader 目录", os.path.isdir(ld), ld))
    checks.append(_check("DA loader（≥1 个）", len(das) > 0, ", ".join(das[:4])))
    checks.append(_check("OPLUS_DA_mt6991.bin", os.path.isfile(os.path.join(ld, "OPLUS_DA_mt6991.bin")), ""))
    auths = _listdir(ld, (".auth",))
    checks.append(_check("Auth 文件", len(auths) > 0, ", ".join(auths[:4])))
    pre = os.path.join(ld, "Preloader")
    checks.append(_check("Preloader 目录", os.path.isdir(pre), pre))
    fb = os.path.join(OLD, "tools", "platform-tools", "fastboot.exe")
    checks.append(_check("fastboot.exe", os.path.isfile(fb), fb))

    for m in ("usb", "serial", "Crypto", "Cryptodome", "colorama"):
        try:
            __import__(m)
            checks.append(_check("模块 " + m, True, ""))
        except Exception as e:
            checks.append(_check("模块 " + m, False, str(e)))

    try:
        er, sm, gi = bridge_env.old_backend()
        checks.append(_check("旧 backend 模块（engine_runner/session/gptimg）",
                             os.path.isdir(BACKEND) and hasattr(gi, "GptImage"), BACKEND))
    except Exception as e:
        checks.append(_check("旧 backend 模块（engine_runner/session/gptimg）", False, str(e)))

    chips = _chip_names()
    checks.append(_check("brom_config SoC 表", len(chips) >= 50, "%d 个 SoC" % len(chips)))

    # 离线工具（payload / LK / super）
    try:
        mod = bridge_env.offline()
        av = mod.available()
        checks.append(_check("payload 解包（protobuf / bsdiff4 / zstd / brotli）",
                             bool(av.get("payload")), av.get("details", "")))
        checks.append(_check("LK 修补（lk_patch）", bool(av.get("lk")), av.get("details", "")))
        checks.append(_check("super 打包（oplus_super_packer + lpmake）",
                             bool(av.get("superpack")), av.get("details", "")))
    except Exception as e:
        checks.append(_check("payload 解包（protobuf / bsdiff4 / zstd / brotli）", False, str(e)))
        checks.append(_check("LK 修补（lk_patch）", False, str(e)))
        checks.append(_check("super 打包（oplus_super_packer + lpmake）", False, str(e)))

    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "checks": checks}


def method_options(_params):
    ld = _loader_dir()
    das = [f for f in _listdir(ld, (".bin",)) if "da" in f.lower()]
    auths = _listdir(ld, (".auth",))
    pre_dir = os.path.join(ld, "Preloader")
    pres = _listdir(pre_dir, (".bin",))
    chips = _chip_names()
    return {
        "modes": [
            {"id": "C17", "label": "C17 · 跳过 0xE1 GET_ME_ID（推荐 · MT6991）"},
            {"id": "C16", "label": "C16 · ColorOS 16 · 读 MEID（旧）"},
        ],
        "vias": [
            {"id": "preloader", "label": "Preloader（默认）"},
            {"id": "brom", "label": "BROM + exploit（救砖）"},
        ],
        "da": das,
        "auth": auths,
        "preloader": pres,
        "chips": chips,
        "defaults": {
            "mode": "C17", "via": "preloader",
            "da": "OPLUS_DA_mt6991.bin" if "OPLUS_DA_mt6991.bin" in das else (das[0] if das else ""),
            "auth": "OPLUS_mt6991.auth" if "OPLUS_mt6991.auth" in auths else (auths[0] if auths else ""),
            "preloader": "",
        },
    }


def method_scan(_params):
    """扫端口：COM（pyserial）+ USB（pyusb）。"""
    ports = []
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            ports.append({"device": p.device, "desc": p.description or "", "hwid": p.hwid or ""})
    except Exception as e:
        log("scan serial: %s" % e)
    usb_list = []
    try:
        import usb.core as _usb
        for d in _usb.find(find_all=True):
            vid, pid = getattr(d, "idVendor", 0), getattr(d, "idProduct", 0)
            if vid in (0x0E8D, 0x22D9, 0x2D95):
                usb_list.append({"vid": "%04x" % vid, "pid": "%04x" % pid})
    except Exception as e:
        log("scan usb: %s" % e)
    return {"ports": ports, "usb": usb_list}


# ------------------------------------------------------------------ connect
def _connect_fail_msg(last_lines):
    """连接失败时给用户看的中文原因（比 @@DSH_READY@@ 好懂）。"""
    lines = [str(x).strip() for x in (last_lines or []) if str(x).strip()]
    tail = lines[-1] if lines else ""
    if "Couldn't find loader" in tail or "Couldn't find loader" in "\n".join(lines):
        return ("连接失败：找不到 DA loader 文件。请在「DA loader」里重选 OPLUS_DA_mt6991.bin，"
                "或检查安装目录 MTK DeepLoader\\engine\\mtkclient\\Loader 是否完整。")
    if "Couldn't get device configuration" in "\n".join(lines):
        return ("连接失败：设备 USB 状态异常（Couldn't get device configuration）。\n"
                "上一次连接被中断后设备常停在这个状态：请拔掉数据线 → 手机长按电源键约 10 秒（或关机）→ "
                "点「连接设备」→ 再插线（不要按任何键）。")
    msg = ("连接失败：没等到设备握手（@@DSH_READY@@）。\n"
           "① 手机先关机 → 点「连接设备」→ 插线（不要按任何键）；\n"
           "② BROM 模式：按住音量键再插线；③ MT6991 默认 C17（跳过 0xE1）；C16 若卡在 MEID 会自动回退 C17。")
    if tail:
        msg += "\n最后输出：" + tail[:180]
    return msg


class _IdleCancel:
    """wait_ready 的取消器：超过 idle 秒没有新输出 → 视为卡住（如 C16 卡在 0xE1 GET_ME_ID）。
    extra：外部事件（用户点「停止连接」）→ 立刻取消。"""
    def __init__(self, idle=20.0, extra=None):
        self.idle = float(idle)
        self.last = time.time()
        self.extra = extra
    def touch(self):
        self.last = time.time()
    def is_set(self):
        return (self.extra is not None and self.extra.is_set()) or (time.time() - self.last) > self.idle


def _is_mtk_com(p):
    """MediaTek / Preloader 的 COM 口（usbser 驱动）：描述或 hwid 带 MediaTek / Preloader / VID_22D9…"""
    s = (str(p.get("desc") or "") + " " + str(p.get("hwid") or "")).lower()
    return any(k in s for k in ("mediatek", "preloader", "vid_22d9", "vid_0e8d", "vid_2d95"))


def _auto_channels_from_scan(scan):
    """自动端口候选：有 MediaTek VCOM 的 COM 口先走（Preloader 实际可用的就是它）；
    没有 COM 时才走 MTK USB（WinUSB / BROM）。USB 放后面兜底。"""
    scan = scan or {}
    chans = []
    for p in (scan.get("ports") or []):
        if _is_mtk_com(p):
            chans.append(("COM " + str(p.get("device") or ""), p.get("device")))
    # ADB / fastboot 的 USB 接口（0e8d:201c、22d9:2769 PLC110）不是 MTK 下载口：
    # 拿它试 MTK 握手只会白等 15 秒（用户刚进 MTK 时 COM12 还没出现也被挡住）→ 不算候选。
    usbs = [u for u in (scan.get("usb") or []) if str(u.get("pid", "")).lower() not in ("201c", "2769")]
    if usbs:
        chans.append(("USB", None))
    return chans


def _wait_mtk_channels(timeout, cancel_evt):
    """自动端口：等 MTK 设备出现（USB / MediaTek COM），最多 timeout 秒。返回 (channels, scan)。"""
    t0 = time.time()
    last = None
    while True:
        if cancel_evt.is_set():
            return [], last
        try:
            last = method_scan({})
        except Exception:
            last = {"ports": [], "usb": []}
        chans = _auto_channels_from_scan(last)
        if chans:
            return chans, last
        if time.time() - t0 >= timeout:
            return [], last
        time.sleep(0.25)


def method_connect(params):
    """启动常驻 mtkclient server 会话，等待 ready，然后跑 printgpt。

    port：'auto'（默认，先等 MTK 设备出现；USB / MediaTek COM 哪个出现走哪个，多通道逐个试）
          ''（仅 USB WinUSB）、'COMx'（只走指定 COM）。
    """
    global _sess, _last_gpt, _parts, _gpt_total, _super_lp
    if _sess is not None:
        # 已有会话（例如页面刷新 / 上次 DSH 会话还在）→ 返回完整的成功响应，
        # 前端按 already 同步为「已连接」，而不是判失败。
        return {"ok": True, "already": True, "state": _state, "gptLines": len((_last_gpt or "").splitlines()),
                "partitions": len(_parts), "modeUsed": _state.get("mode") or "", "fallback": False,
                "device": _device_meta(probe_guid=False)}
    _cancel_evt.clear()
    _force_evt.clear()
    _reset_detection()
    mode = params.get("mode") or "C16"
    via = params.get("via") or "preloader"
    auto_port = (str(params.get("port") or "") == "auto")
    port = None if auto_port else (params.get("port") or None)
    da = params.get("da") or ""
    auth = params.get("auth") or ""
    # UI 传的是 Loader 目录里的文件名（OPLUS_DA_mt6991.bin 等）→ 必须解析成绝对路径再交给
    # mtkclient（--loader 传文件名会报 Couldn't find loader ... :(）—— 老 bridge 用的是
    # paths.DEFAULT_DA 绝对路径，所以没暴露；Next 之前把它 basename 了，真机必失败。
    ld = _loader_dir()
    if da:
        da = da if os.path.isabs(da) else os.path.join(ld, os.path.basename(da))
        if not os.path.isfile(da):
            return {"ok": False, "error": "找不到 DA loader 文件：%s\n请重选 DA 或检查 Loader 目录。" % da}
    if auth:
        auth = auth if os.path.isabs(auth) else os.path.join(ld, os.path.basename(auth))
        if via == "brom" and not os.path.isfile(auth):
            return {"ok": False, "error": "找不到 Auth 文件：%s\n请重选 Auth 或检查 Loader 目录。" % auth}
    da = da or None
    auth = auth or None
    # Preloader：UI 的选项来自 <Loader>/Preloader/*.bin（mtkclient --preloader 只吃绝对路径）
    pre = params.get("preloader") or ""
    if pre:
        pre = pre if os.path.isabs(pre) else os.path.join(ld, "Preloader", os.path.basename(pre))
        if not os.path.isfile(pre):
            return {"ok": False, "error": "找不到 Preloader 文件：%s\n请在「引导文件」里重选，或直接用默认。" % pre}

    last_lines = []
    ctl = {"cancel": None}

    def _on_line(line):
        # 内部协议标记不刷进用户日志（仍保留在 run_cmd 的 text 里供独立判定使用）
        if str(line).strip() != "@@DSH_RESET_SENT@@":
            log(line)
        _note_storage_line(line)
        ss = str(line).strip()
        if ss:
            last_lines.append(ss)
            del last_lines[:-8]
        c = ctl.get("cancel")
        if c is not None:
            c.touch()

    attempt = 0
    fallback = False
    used_mode = mode
    if _mock():
        from mock_engine import MockSession
        s = MockSession(mode=mode, via=via)
        s.on_line = _on_line
        log("[connect] MTKDL_MOCK=1 → 使用模拟设备（8MB 虚拟盘）")
        s.start()
        _sess = s
        _state.update({"connected": False, "mode": mode, "via": via, "da": da, "auth": auth})
        ok = s.wait_ready(timeout=10)
    else:
        try:
            er, sm, _gi = bridge_env.old_backend()
        except Exception as e:
            return {"ok": False, "error": "旧 backend 导入失败: %s" % e}
        try:
            er.clear_state()
        except Exception:
            pass
        # 自动端口（默认）：旧版就是 COM+USB 同时检测；Next 之前只走 USB，手机若是 VCOM 驱动
        # （MediaTek PreLoader USB VCOM → COM12），libusb 枚举不到（USB enumeration error…）→ 永远「没握手」。
        if auto_port:
            log("[connect] 自动端口：等待 MTK 设备（USB / MediaTek COM）…")
            chans, _sc = _wait_mtk_channels(float(params.get("timeout", 180)), _cancel_evt)
            if _cancel_evt.is_set():
                _cancel_evt.clear()
                log("[connect] 用户已停止连接（取消）")
                return {"ok": False, "cancelled": True, "error": "已停止连接"}
            if not chans:
                log("[connect] 自动端口：没等到 MTK 设备（USB / COM 都没有）")
                return {"ok": False, "error": "连接失败：没等到 MTK 设备（USB / MediaTek COM 都没出现）。\n"
                        "① 手机先关机 → 点「连接设备」→ 插线（不要按键）；\n"
                        "② BROM：按住音量键再插线；\n"
                        "③ 数据线 / 驱动：设备管理器里应看到 MediaTek PreLoader USB VCOM 或 0e8d:0003。",
                        "tail": ""}
            channels = chans
            log("[connect] 自动端口：发现 " + " / ".join((k + ("" if not p else " " + str(p))) for k, p in channels))
        else:
            channels = [("USB" if not port else str(port), port)]

        ci = 0
        s = None
        while ci < len(channels):
            kind, chport = channels[ci]
            used_mode = "C17" if (mode == "C16" and attempt == 1) else mode
            ch_to = float(params.get("timeout", 180))
            if len(channels) > 1:
                ch_to = min(ch_to, 8.0)      # 多候选：每个通道最多 8s 握手窗口（旧版 5s 思路）
            # 现场实测：串口通道要 ~几秒才走到 "DeviceClass - Detected ... at: COM12"，
            # 7s 会在刚 Detected 就把引擎杀掉（之后 COM 口还可能变 Code31 打不开）。
            # → COM 通道给 20s 握手；自动模式已看到设备时 USB 也给 15s。
            if chport:
                ch_to = max(ch_to, 20.0)
            elif auto_port:
                ch_to = max(ch_to, 15.0)
            cmd = er.build_server_cmd(mode=used_mode, via=via, port=chport, da=da, auth=auth)
            if pre:
                # --preloader 是全局选项，必须放在 server 子命令之前
                try:
                    k = cmd.index("server")
                    cmd = cmd[:k] + ["--preloader", pre] + cmd[k:]
                except ValueError:
                    pass
            log("[connect] [" + kind + "] " + " ".join(cmd))
            s = sm.EngineSession(cmd, cwd=er.ENGINE_DIR, env=er.engine_env())
            s.on_line = _on_line
            s.start()
            _sess = s
            _state.update({"connected": False, "mode": used_mode, "via": via, "da": da, "auth": auth})
            cancel = _IdleCancel(idle=20.0, extra=_cancel_evt)
            ctl["cancel"] = cancel
            ok = s.wait_ready(timeout=ch_to, cancel=cancel, handshake_bonus=120)
            ctl["cancel"] = None
            if ok:
                break
            if _cancel_evt.is_set():
                break                         # 用户主动停止：不当作 C16 卡 MEID，不回退重试
            # C16 卡在「SW Ver」之后（0xE1 GET_ME_ID 不回）→ 自动换 C17（--skipmeid）再试
            txt = "\n".join(last_lines)
            stuck = cancel.is_set() or ("SW Ver" in txt and "ME_ID" not in txt)
            if mode == "C16" and attempt == 0 and stuck:
                log("[connect] 疑似卡在 MEID（0xE1，GET_ME_ID，20s 无输出）→ 自动回退：加 --skipmeid（C17）再试一次")
                try:
                    if hasattr(s, "kill"):
                        s.kill()        # 卡 MEID 回退：不等 close() 的 3 秒
                    else:
                        s.close()
                except Exception:
                    pass
                _sess = None
                attempt = 1
                fallback = True
                last_lines.clear()
                time.sleep(0.8)
                continue
            # 这个通道握手失败 → 换下一个候选通道（USB 失败 → COM…）
            try:
                if hasattr(s, "kill"):
                    s.kill()
                else:
                    s.close()
            except Exception:
                pass
            _sess = None
            ci += 1
            if ci < len(channels):
                log("[connect] " + kind + " 通道握手失败 → 换下一通道")
                last_lines.clear()
                attempt = 0
                fallback = False
                time.sleep(0.4)
                continue
            break

    if not ok:
        try:
            # 7 秒没握手要马上重检手机状态：直接 kill（EngineSession.close 会发 quit 白等 3 秒）
            if hasattr(s, "kill"):
                s.kill()
            else:
                s.close()
        except Exception:
            pass
        _sess = None
        if _cancel_evt.is_set():
            _cancel_evt.clear()
            log("[connect] 用户已停止连接（取消）")
            return {"ok": False, "cancelled": True, "error": "已停止连接"}
        err = _connect_fail_msg(last_lines)
        if fallback:
            err += "\n（C16 卡在 MEID → 已自动用 C17 重试仍失败：可重新插线，或改用 C16 模式）"
        return {"ok": False, "error": err, "tail": "\n".join(last_lines[-4:])}

    _state["connected"] = True
    _parts, _gpt_total, _super_lp = [], None, None
    # 读一次分区表，顺带验证会话真的能用
    rc, text = _call_cmd("printgpt", timeout=120)
    _last_gpt = text or ""
    try:
        er, _sm, _gi = bridge_env.old_backend()
        g = er.parse_gpt(text or "")
        _parts = g["partitions"]
        _gpt_total = g["total"]
    except Exception:
        pass
    err = ""
    gpt_ok = (rc == 0)
    if not gpt_ok and ("GPT Table:" in (text or "")) and ("Total disk size:" in (text or "")):
        # 现场实测（COM12 真机）：握手 + DA1/DA2 + 完整 GPT 都走完了，printgpt 末尾引擎却抛
        # @@DSH_ERROR@@ Cannot configure port… PermissionError(13, '…设备没有发挥作用', 31) → rc=1。
        # GPT 已经完整输出 & 解析成功（97 分区），不能因此把已连上的会话丢掉 → 按成功处理。
        gpt_ok = True
        log("[connect] printgpt 末尾报错，但 GPT 已完整输出 → 按已连接处理（%s 分区）" % len(_parts))
    if not gpt_ok:
        err = "printgpt 失败 rc=%s：%s" % (rc, (text or "").strip()[-200:])
        # 握手成功但分区表没读出来：把会话收掉、状态置回未连接，避免卡在「already」死循环
        try:
            if _sess is not None:
                _sess.close()
        except Exception:
            pass
        _sess = None
        _state["connected"] = False
    return {"ok": gpt_ok, "rc": rc, "gptLines": len((text or "").splitlines()),
            "partitions": len(_parts), "state": _state, "error": err,
            "fallback": fallback, "modeUsed": used_mode,
            "device": (_device_meta(probe_guid=False) if gpt_ok else None)}


def method_cancel_connect(_params):
    """停止正在等待的 connect：置取消事件 → wait_ready 立刻返回 → connect 返回 {cancelled:true}。
    不加 _rpc_lock（connect 正占着锁）→ web_server 里放 _LOCK_FREE。"""
    _cancel_evt.set()
    log("[connect] 收到停止请求")
    return {"ok": True, "cancelled": True}


def method_force_disconnect(_params):
    """【卡死保护】设备卡死 / 工具还卡在绑定：不排队 _rpc_lock，直接杀会话+引擎进程、清状态。
    正在进行的 connect / 备份 / 刷写会立刻返回失败；UI 调完就回到未连接。"""
    global _sess, _parts, _gpt_total, _super_lp, _last_gpt
    _force_evt.set()
    _cancel_evt.set()
    s = _sess
    _sess = None
    _parts, _gpt_total, _super_lp = [], None, None
    _reset_detection()
    _last_gpt = ""
    _state["connected"] = False
    if s is not None:
        try:
            if hasattr(s, "kill"):
                s.kill()
            else:
                s.close()
        except Exception:
            pass
    log("[force] 强制断开：已杀会话/引擎，清空状态")
    return {"ok": True, "forced": True, "state": _state}


def method_disconnect(_params):
    global _sess, _parts, _gpt_total, _super_lp, _last_gpt
    if _sess is not None:
        try:
            _sess.close()
        except Exception:
            pass
        _sess = None
    _parts, _gpt_total, _super_lp = [], None, None
    _reset_detection()
    _last_gpt = ""
    _state["connected"] = False
    return {"ok": True, "state": _state}


def method_state(_params):
    dev = None
    if _sess is not None:
        try:
            dev = _device_meta(probe_guid=False)
        except Exception:
            dev = None
    return {"state": _state, "partitions": len(_parts), "device": dev}


def _ensure_parts():
    """已连接但还没拉过分区表 → 补拉一次。"""
    global _parts
    if _sess is None:
        return []
    if not _parts:
        method_partitions({})
    return _parts


def method_partitions(_params):
    """printgpt → parse_gpt → 结构化的分区列表。"""
    global _last_gpt, _parts, _gpt_total
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    rc, text = _call_cmd("printgpt", timeout=180)
    if rc != 0 or not (text or "").strip():
        # 端口在 printgpt 之后偶尔报错：回退用 connect 时已经拿到的完整 GPT 缓存（不丢已连接状态）
        if "GPT Table:" in (_last_gpt or "") and "Total disk size:" in (_last_gpt or ""):
            log("[partitions] printgpt 重跑失败（rc=%s）→ 用上次完整 GPT 缓存" % rc)
            text = _last_gpt
            rc = 0
        else:
            _last_gpt = text or _last_gpt
            return {"ok": False, "rc": rc, "error": "printgpt failed"}
    else:
        _last_gpt = text or ""
    er, _sm, _gi = bridge_env.old_backend()
    g = er.parse_gpt(text or "")
    _parts = g["partitions"]
    _gpt_total = g["total"]
    return {"ok": True, "partitions": _parts, "total": g["total"]}


def method_lastgpt(_params):
    return {"text": _last_gpt}


def _run(argv, timeout=600):
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    rc, text = _call_cmd(shlex.join([str(a) for a in argv]), timeout=timeout)
    out = text or ""
    if len(out) > 200000:
        out = out[-200000:]
    return {"ok": not _bad(rc, out), "rc": rc, "text": out}


CMD_WHITELIST = ("printgpt", "r", "w", "e", "es", "ro", "wo", "reset", "da", "meta", "meta2",
                 "logs", "gettargetconfig", "dumpbrom", "dumppreloader", "footer", "payload",
                 "crash", "stage", "plstage", "script")


def method_cmd(params):
    """通用：把 mtkclient 参数直接跑在常驻 server 上（白名单子命令）。"""
    argv = params.get("argv") or []
    if not argv or argv[0] not in CMD_WHITELIST:
        return {"ok": False, "error": "argv not allowed"}
    return _run(argv, timeout=params.get("timeout", 600))


def method_read(params):
    return _run(["r", params.get("name", ""), params.get("path", "")])


def method_write(params):
    """w <分区> <镜像>：先比镜像 ≤ 分区容量，超出直接拒绝（别指望引擎静默截断）。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    nm = str(params.get("name", "") or "")
    path = str(params.get("path", "") or "")
    if not nm:
        return {"ok": False, "error": "分区名为空"}
    if not os.path.isfile(path):
        return {"ok": False, "error": "镜像文件不存在: %s" % path}
    try:
        parts = {p["name"]: p for p in _ensure_parts()}
        part = parts.get(nm)
        if part is not None:
            cap = int(part.get("size_int") or 0)
            sz = os.path.getsize(path)
            if cap > 0 and sz > cap:
                return {"ok": False, "error": "镜像大于分区：%s（%.1f KB）> %s（%.1f KB）——已拒绝写入"
                        % (nm, sz / 1024.0, nm, cap / 1024.0), "rc": -1, "text": ""}
        else:
            return {"ok": False, "error": "分区不存在：%s（先刷新 printgpt）" % nm}
    except Exception as e:
        return {"ok": False, "error": "预检失败：%s" % e}
    return _run(["w", nm, path])


# --------------------------------------------------- fix 28：擦除 / 恢复出厂 / preloader
PRELOADER_REGION_DEFAULT = 0x400000          # 引导区默认 4MB（真机实测；DA 未上报时按此校验）
PRELOADER_RAW_PREFIX = "preloader_raw_"
FACTORY_RESET_NAMES = ("userdata", "cache", "metadata")
# 参考的 Flash 危险名单（精确名）；payload 路径没有 scatter is_download 保护，其余一机一码只做提醒
FLASH_DANGEROUS = {
    "userdata": "刷写会清空用户数据（等同恢复出厂），不可恢复",
    "oplusreserve2": "一机一码防回滚计数分区，刷错可能导致系统锁死",
}
LOGICAL_PAYLOAD_NAMES = {"system", "system_ext", "vendor", "product", "odm",
                         "system_dlkm", "vendor_dlkm", "odm_dlkm"}


def _gpt_sector_size():
    """从 printgpt 的 Total disk size / sectors 推扇区大小（只认 512 / 4096）。"""
    t = _gpt_total or {}
    try:
        ds = int(t.get("disk_size") or 0)
        sec = int(t.get("sectors") or 0)
        if ds > 0 and sec > 0 and ds % sec == 0 and (ds // sec) in (512, 4096):
            return ds // sec
    except Exception:
        pass
    return 0


def _guid_comparable(g):
    """磁盘 GUID 能否拿来比对：空 / 全 0 都不能（MTK 实测磁盘 GUID 常为全 0）。"""
    s = str(g or "").replace("-", "").replace(" ", "").strip()
    return bool(s) and set(s) != {"0"}


def _device_meta(probe_guid=True):
    """当前设备几何 + 标识：扇区 / 总扇区 / 容量 / GUID / 平台 / 机型 / 引导区容量。"""
    ss = _gpt_sector_size()
    total = int((_gpt_total or {}).get("sectors") or 0)
    disk = int((_gpt_total or {}).get("disk_size") or 0)
    guid = ""
    if probe_guid and _sess is not None and _gpt_total:
        try:
            ready = _gpt_read_current("meta")
            if ready:
                _er, _sm, gi = bridge_env.old_backend()
                guid = _gpt_parse_current(*ready).disk_guid
        except Exception:
            pass
    bs = _boot_sizes_meta()
    return {"sector_size": ss, "total_sectors": total, "disk_size": disk,
            "disk_guid": guid, "platform": _det_platform or "", "model": _det_model or "",
            "flashtype": _det_storage or "",
            "boot1_size": int(_det_boot.get("boot1") or 0),
            "boot2_size": int(_det_boot.get("boot2") or 0),
            "boot1_cap": bs["boot1"], "boot2_cap": bs["boot2"],
            "boot1_source": bs["boot1_source"], "boot2_source": bs["boot2_source"]}


def method_erase(params):
    """擦除分区。mode=quick → e（DA FORMAT，秒级）；mode=full → es（逐扇区写零）。

    完整擦除用扇区数 = 分区字节数 ÷ 设备扇区大小（必须整除，否则整体中止，不冒越界风险）。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    name = str(params.get("name") or "")
    if not name:
        return {"ok": False, "error": "分区名为空"}
    mode = "full" if params.get("mode") == "full" else "quick"
    if mode == "quick":
        r = _run(["e", name])
        r["mode"] = "quick"
        r["argv"] = ["e", name]
        return r
    parts = {p["name"]: p for p in _ensure_parts()}
    part = parts.get(name)
    ss = _gpt_sector_size()
    if not part:
        return {"ok": False, "error": "分区不存在：%s（先刷新 printgpt）" % name}
    if not ss:
        return {"ok": False, "error": "缺少设备扇区大小（先读取 printgpt）；完整擦除已中止"}
    size = int(part.get("size_int") or 0)
    if size <= 0:
        return {"ok": False, "error": "分区 %s 大小未知；完整擦除已中止" % name}
    if size % ss:
        return {"ok": False, "error": "扇区参数不一致：分区 %s 大小 %d 不是扇区 %d 的整数倍，"
                                      "完整擦除已中止（请先刷新 printgpt）" % (name, size, ss)}
    sectors = max(1, size // ss)
    r = _run(["es", name, str(sectors)], timeout=params.get("timeout", 14400) or 14400)
    r["mode"] = "full"
    r["argv"] = ["es", name, str(sectors)]
    r["sectors"] = sectors
    return r


def method_factory_reset(params):
    """恢复出厂设置：按 userdata → cache → metadata 固定顺序擦（可选其中几项）。

    与擦除共用同一模式：quick=e（FORMAT）/ full=es（逐扇区写零）。
    先对全部所选做硬预检（存在 / 扇区整除），任一不满足就整体中止；执行时失败即停。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    parts = {p["name"]: p for p in _ensure_parts()}
    raw_names = params.get("names")
    if isinstance(raw_names, list) and raw_names:
        picked = [str(n) for n in raw_names]
        bad = [n for n in picked if n not in FACTORY_RESET_NAMES]
        if bad:
            return {"ok": False, "error": "恢复出厂只允许擦 %s；收到不允许的分区：%s"
                    % (" / ".join(FACTORY_RESET_NAMES), "、".join(bad))}
        nothere = [n for n in picked if n not in parts]
        if nothere:
            return {"ok": False, "error": "设备分区表里没有：%s" % "、".join(nothere)}
    else:
        picked = list(FACTORY_RESET_NAMES)
    names = [n for n in FACTORY_RESET_NAMES if n in picked and n in parts]
    if not names:
        return {"ok": False, "error": "分区表里没有 userdata / cache / metadata，无法恢复出厂"}
    mode = "full" if params.get("mode") == "full" else "quick"
    ss = _gpt_sector_size()
    steps = []
    for n in names:
        if mode == "full":
            size = int(parts[n].get("size_int") or 0)
            if not ss:
                return {"ok": False, "error": "缺少设备扇区大小（先读取 printgpt），完整擦除已中止"}
            if size <= 0 or size % ss:
                return {"ok": False, "error": "扇区参数不一致：分区 %s 大小 %d 不是扇区 %d 的整数倍，"
                                              "完整擦除已中止" % (n, size, ss)}
            steps.append(["es", n, str(max(1, size // ss))])
        else:
            steps.append(["e", n])
    results, failed = [], None
    for argv in steps:
        log("[factory] %s  %s" % ("完整擦除（写零）" if mode == "full" else "快速擦除", " ".join(argv)))
        rc, text = _call_cmd(shlex.join(argv), timeout=params.get("timeout", 14400) or 14400)
        bad = _bad(rc, text)
        results.append({"name": argv[1], "argv": argv, "ok": not bad, "rc": rc,
                        "text": (text or "").strip()[-400:]})
        if bad:
            failed = results[-1]
            break
    ok = failed is None and len(results) == len(steps)
    ret = {"ok": ok, "mode": mode, "done": sum(1 for x in results if x["ok"]),
           "total": len(steps), "names": names, "results": results}
    if not ok:
        ret["failed"] = failed
        ret["error"] = ("第 %d 步 %s 失败 rc=%s" % (results.index(failed) + 1, failed["name"], failed["rc"])
                        if failed else "恢复出厂失败")
    return ret


def _detect_slot_now():
    """读 misc（0x800，回退 para）判激活槽。返回 (slot "a"/"b"/"", source, note)。"""
    if _sess is None:
        return "", "", "not connected"
    tmp = os.path.join(_tmpdir(), "slot_detect.bin")
    for part in ("misc", "para"):
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except Exception:
            pass
        rc, text = _call_cmd(shlex.join(["r", part, tmp]), timeout=300)
        if _bad(rc, text) or not os.path.isfile(tmp):
            continue
        try:
            data = open(tmp, "rb").read()
        except Exception:
            continue
        if len(data) >= 0x802:
            raw = data[0x800:0x802].decode("utf-8", "replace").rstrip("\x00")
            if raw in ("_a", "a"):
                return "a", part, "0x800"
            if raw in ("_b", "b"):
                return "b", part, "0x800"
        s2 = _parse_slot_suffix(data)
        if s2:
            return s2, part, "auto"
    return "", "", "misc/para 0x800 未读到 _a/_b"


def method_preloader_write(params):
    """写 preloader 到激活槽（boot1=A / boot2=B）。cmd：w preloader <img> --parttype bootN。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    path = str(params.get("path") or "")
    if not os.path.isfile(path):
        return {"ok": False, "error": "preloader 镜像不存在：%s" % (path or "（空）")}
    manual = str(params.get("boot") or "").lower()
    if manual not in ("boot1", "boot2"):
        manual = ""
    slot, src_slot, note = _detect_slot_now()
    detected = ("boot1" if slot == "a" else "boot2") if slot else ""
    boot = manual or detected
    if not boot:
        return {"ok": False, "error": "尚未判定激活槽（%s）。请先「检测当前槽」，或手动选择 boot1（A 槽）/ boot2（B 槽）" % note}
    size = os.path.getsize(path)
    cap, cap_src = _boot_region_cap(boot)
    if size > cap:
        return {"ok": False, "capacity": cap, "capacitySource": cap_src,
                "error": "镜像超过引导区容量，已拒绝写入：%s 为 %d 字节 > %s（%d 字节，%s）。"
                         "裸写会溢出覆盖相邻存储导致硬砖"
                % (os.path.basename(path), size, boot, cap,
                   "DA 上报容量" if cap_src == "da" else "默认 4MB 回退")}
    argv = ["w", "preloader", path, "--parttype", boot]
    log("[preloader] 写入引导区 %s（%s，%s 字节）" % (boot, "手动选择" if manual else ("激活槽 _%s" % slot), size))
    rc, text = _call_cmd(shlex.join(argv), timeout=params.get("timeout", 1800) or 1800)
    ok = not _bad(rc, text)
    return {"ok": ok, "boot": boot, "source": "manual" if manual else "slot",
            "detected": detected, "slot": ("_%s" % slot) if slot else "", "note": note,
            "size": size, "capacity": cap, "capacitySource": cap_src,
            "rc": rc, "text": (text or "")[-1200:],
            "error": "" if ok else ("写入 %s 失败（rc=%s）：%s" % (boot, rc, (text or "").strip()[-200:]))}


# ------------------------------------------------------------------- backup
def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_part_name(n):
    """分区名 / 备份文件名白名单：禁止路径分隔符、.. 与盘符（防越界写到备份目录外）。"""
    s = str(n or "")
    return bool(s) and s not in (".", "..") and ".." not in s and "/" not in s \
        and "\\" not in s and ":" not in s and "\x00" not in s


def _manifest_file_ok(f):
    s = str(f or "")
    return _safe_part_name(s) and os.path.basename(s) == s


def _write_backup_scatter(outdir, items):
    """生成与备份同目录的 scatter.txt（可按「按 Scatter 刷入」用 wo 写回）。"""
    lines = []
    for it in items:
        if "sha256" not in it:
            continue
        off = it.get("offset")
        try:
            offv = int(str(off), 0)
        except Exception:
            continue
        sizev = int(it.get("partSize") or it.get("size") or 0)
        if sizev <= 0:
            continue
        lines.append("- partition_index: SYS%d\n  partition_name: %s\n  file_name: %s\n"
                     "  is_download: true\n  type: NORMAL_ROM\n"
                     "  physical_start_addr: 0x%X\n  partition_size: 0x%X\n"
                     % (len(lines), it["name"], it["file"], offv, sizev))
    try:
        with open(os.path.join(outdir, "scatter.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception:
        pass
    return len(lines)


# fix 24：全量备份默认跳过的分区 —— userdata（几十 GB 用户数据）与 metadata（加密元数据）
BACKUP_SKIP_DEFAULT = ("userdata", "metadata")


def _backup_preflight(names, all_names, scope="custom"):
    """备份前核对：勾选(=工具收到的 names) vs 设备分区表 → 未知分区 / 重复 / 全量漏选。"""
    got = [str(n) for n in (names or [])]
    allset = set(all_names or [])
    dup = sorted({n for n in got if got.count(n) > 1})
    unknown = [n for n in got if n not in allset]
    expected = [n for n in (all_names or []) if n not in BACKUP_SKIP_DEFAULT]
    missing = [n for n in expected if n not in set(got)] if scope == "all" else []
    return {"received": len(got), "unique": len(set(got)), "deviceTotal": len(allset),
            "scope": scope, "duplicates": dup, "unknown": unknown, "missing": missing,
            "extra": unknown, "ok": not dup and not unknown and not missing}


def _backup_preloader_regions(outdir):
    """同时备份 preloader 引导区 boot1 / boot2（独立硬件区，不在 GPT 里）。

    读法：ro 0x0 <引导区容量> <outdir>/preloader_raw_bootN.bin --parttype bootN（裸读，非 GPT 分区）。
    引导区容量优先用 DA 上报的 boot1/boot2；未上报才回退 4MB（日志会标明）。
    单个槽读失败只记日志、不毁整次备份；成功的条目带 sha256 进 manifest。
    """
    out = []
    for boot in ("boot1", "boot2"):
        cap, cap_src = _boot_region_cap(boot)
        p = os.path.join(outdir, PRELOADER_RAW_PREFIX + boot + ".bin")
        try:
            if os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass
        if cap_src != "da":
            log("[backup] 引导区 %s 未获取到 DA 上报容量，按默认 4MB 读取校验" % boot)
        argv = ["ro", "0x0", hex(cap), p, "--parttype", boot]
        try:
            rc, text = _call_cmd(shlex.join(argv), timeout=1200)
        except Exception as e:
            rc, text = -1, str(e)
        ok = (not _bad(rc, text)) and os.path.isfile(p) and os.path.getsize(p) > 0
        if ok:
            size = os.path.getsize(p)
            out.append({"name": PRELOADER_RAW_PREFIX + boot, "file": os.path.basename(p),
                        "size": size, "sha256": _sha256_file(p), "group": boot,
                        "parttype": boot, "regionSize": cap, "regionSource": cap_src})
            log("[backup] ✓ preloader 引导区 %s（%s，容量 %s / %s）"
                % (boot, _hsize(size), _hsize(cap), "DA 上报" if cap_src == "da" else "默认 4MB"))
        else:
            log("[backup] ✗ preloader 引导区 %s 读取失败（可选步骤，继续）rc=%s：%s"
                % (boot, rc, (text or "").strip()[:120]))
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
    return out


def method_backup(params):
    """按分区名列表逐个 r → <dir>/<name>.bin；写 manifest.json（size + sha256 + 分区大小）+ scatter.txt。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    names = [str(n) for n in (params.get("names") or []) if str(n).strip()]
    outdir = params.get("dir") or ""
    if not outdir:
        return {"ok": False, "error": "dir required"}
    if not names:
        return {"ok": False, "error": "names required"}
    os.makedirs(outdir, exist_ok=True)
    _plist = _ensure_parts()
    parts = {p["name"]: p for p in _plist}
    all_names = [p["name"] for p in _plist]
    # fix 24：备份前预检 —— 勾选(=收到的 names) vs 设备分区表；scope='all' 时还应覆盖「全部分区 − userdata/metadata」
    pre = _backup_preflight(names, all_names, str(params.get("scope") or "custom"))
    _sel = params.get("selected")
    if isinstance(_sel, list):
        _seln = [str(x) for x in _sel]
        pre["selected"] = len(_seln)
        pre["selectionMatches"] = (_seln == names)
        if not pre["selectionMatches"]:
            pre["ok"] = False
    log("[backup] 预检：勾选/收到 %d 个（唯一 %d）· 设备分区 %d · 未知 %d · 重复 %d · 漏 %d %s"
        % (pre["received"], pre["unique"], pre["deviceTotal"], len(pre["unknown"]), len(pre["duplicates"]),
           len(pre["missing"]), "✓" if pre["ok"] else "✗"))
    if not pre["ok"]:
        why = []
        if pre.get("selectionMatches") is False:
            why.append("勾选 %d 个 与 工具收到 %d 个 不一致" % (pre.get("selected", -1), pre["received"]))
        if pre["unknown"]:
            why.append("设备上没有：" + "、".join(pre["unknown"][:8]))
        if pre["duplicates"]:
            why.append("重复：" + "、".join(pre["duplicates"][:8]))
        if pre["missing"]:
            why.append("漏选：" + "、".join(pre["missing"][:8]))
        _err = "备份前校验失败：" + "；".join(why)
        log("[backup] ✗ " + _err)
        return {"ok": False, "error": _err, "preflight": pre, "preflightFailed": True}
    items = []
    failed = []
    okn = 0
    # fix 23：SHA256 交给线程池，和「读下一个分区」重叠；并发数随实时负载档位变（空闲 4 / 高负载 1）。
    _hash_pending = {}
    _hash_pool = None

    def _hash_collect(block=False):
        if not _hash_pending:
            return
        done, _ = _cf.wait(list(_hash_pending.keys()),
                           return_when=_cf.ALL_COMPLETED if block else _cf.FIRST_COMPLETED)
        for f in done:
            it0, nm0 = _hash_pending.pop(f)
            try:
                it0["sha256"] = f.result()
            except Exception as e:
                it0["error"] = "sha256 失败: %s" % e
                failed.append("%s（sha256 失败）" % nm0)
                log("[backup] ✗ %s sha256 失败: %s" % (nm0, e))

    for nm in names:
        if _force_evt.is_set():
            log("[backup] 已强制断开 → 停止后续分区")
            failed.append("已强制停止")
            break
        if not _safe_part_name(nm):
            items.append({"name": nm, "error": "非法分区名"})
            failed.append("%s（非法分区名）" % nm)
            log("[backup] ✗ 非法分区名：%r" % nm)
            continue
        path = os.path.join(outdir, nm + ".bin")
        # 超时不能写死 600s：super 14.6GB @ ~22MB/s 实测要 ~11 分钟 → 600s 会在读完前超时，
        # 引擎还在 dump → 下一条命令与旧 @DSH_END 串位 → mrdump/flashinfo 也误判失败（文件其实完整）。
        _sz = int((parts.get(nm) or {}).get("size_int", 0) or 0)
        _to = float(params.get("timeout", 0) or 0)
        if _to <= 0:
            _to = max(600.0, 180.0 + _sz / (4.0 * 1024 * 1024))
        rc, text = _call_cmd(shlex.join(["r", str(nm), path]), timeout=_to)
        if not _bad(rc, text) and os.path.isfile(path):
            size = os.path.getsize(path)
            it = {"name": nm, "file": nm + ".bin", "size": size}
            if nm in parts:
                it["partSize"] = parts[nm].get("size_int", 0)
                it["offset"] = parts[nm].get("offset", "")
            items.append(it)
            if _hash_pool is None:
                _hash_pool = _cf.ThreadPoolExecutor(max_workers=max(2, min(_perf.NCORES, 6)),
                                                    thread_name_prefix="mtkdl-hash", initializer=_perf.worker_init)
            _hash_pending[_hash_pool.submit(_sha256_file, path)] = (it, nm)
            okn += 1
            log("[backup] ✓ %s (%s)" % (nm, _hsize(size)))
            while len(_hash_pending) >= max(1, _perf.workers()):
                _hash_collect()
        else:
            tail = (text or "").strip().replace("\n", " ")[-140:]
            items.append({"name": nm, "error": "rc=%s" % rc})
            failed.append("%s%s" % (nm, ("：" + tail) if tail else "（rc=%s）" % rc))
            log("[backup] ✗ %s rc=%s %s" % (nm, rc, (text or "").strip()[:160]))
    _hash_collect(block=True)          # 等所有后台 SHA256 完成
    if _hash_pool is not None:
        _hash_pool.shutdown(wait=False)
    okn = sum(1 for it0 in items if "sha256" in it0)   # 以真正拿到 sha256 的条数为准
    # fix 24：备份后复核 —— manifest 里真正落盘的条目 vs 请求的分区列表：有没有漏 / 多了？
    _gotnames = [it0.get("name") for it0 in items if "sha256" in it0]
    _rec_missing = [n for n in names if n not in set(_gotnames)]
    _rec_extra = [n for n in _gotnames if n not in set(names)]
    recon = {"requested": len(names), "backedUp": len(_gotnames), "missing": _rec_missing,
             "extra": _rec_extra, "ok": not _rec_missing and not _rec_extra}
    log("[backup] 复核：请求 %d · manifest 有 sha256 的 %d · 漏 %d · 多 %d %s"
        % (len(names), len(_gotnames), len(_rec_missing), len(_rec_extra), "✓" if recon["ok"] else "✗"))
    # fix 28：可选同时备份 preloader 引导区（boot1 / boot2 独立硬件区，不在 GPT 里）
    pre_items = []
    if params.get("preloader"):
        _bs = _boot_sizes_meta()
        log("[backup] 同时备份 preloader 引导区 boot1 / boot2（boot1 %s / boot2 %s，--parttype 裸读）…"
            % (_hsize(_bs["boot1"]), _hsize(_bs["boot2"])))
        pre_items = _backup_preloader_regions(outdir)
    # fix 28：写设备几何 / 平台 / 磁盘 GUID 进 manifest，供恢复前增强预检比对
    dev_meta = {}
    try:
        dev_meta = _device_meta() if _sess is not None else {}
    except Exception:
        dev_meta = {}
    man = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "count": okn,
           "total": len(names), "partitions": items + pre_items,
           "sector_size": int(dev_meta.get("sector_size") or 0),
           "total_sectors": int(dev_meta.get("total_sectors") or 0),
           "disk_size": int(dev_meta.get("disk_size") or 0),
           "disk_guid": str(dev_meta.get("disk_guid") or ""),
           "platform": str(dev_meta.get("platform") or ""),
           "model": str(dev_meta.get("model") or ""),
           "preloader": bool(params.get("preloader")),
           "preloaderItems": [x["name"] for x in pre_items]}
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    _write_backup_scatter(outdir, items)
    ret = {"ok": okn == len(names) and len(names) > 0 and recon["ok"], "okCount": okn,
           "total": len(names), "dir": outdir, "preflight": pre, "reconcile": recon,
           "preloaderCount": len(pre_items),
           "preloader": {x["name"][len(PRELOADER_RAW_PREFIX):]: x["size"] for x in pre_items},
           "meta": {"sector_size": man["sector_size"], "total_sectors": man["total_sectors"],
                    "disk_size": man["disk_size"], "disk_guid": man["disk_guid"],
                    "platform": man["platform"],
                    "boot1_size": int(dev_meta.get("boot1_size") or 0),
                    "boot2_size": int(dev_meta.get("boot2_size") or 0)}}
    if failed:
        ret["failed"] = failed
        ret["error"] = "失败 %d/%d：%s" % (len(failed), len(names), "；".join(failed[:5]))
    return ret


def _load_manifest(outdir):
    mp = os.path.join(outdir, "manifest.json")
    if not os.path.isfile(mp):
        return None, "manifest.json not found"
    try:
        return json.load(open(mp, encoding="utf-8")), ""
    except Exception as e:
        return None, "manifest.json 解析失败: %s" % e


def method_verify(params):
    """校验 manifest.json 里每个文件的 sha256 / size（fix 23：多线程并行哈希，并发数随负载档位）。"""
    outdir = params.get("dir") or ""
    man, err = _load_manifest(outdir)
    if man is None:
        return {"ok": False, "error": err}
    entries = man.get("partitions", [])

    def _check(it):
        if "sha256" not in it:
            return it.get("name", "?") + ": 无 sha256（备份不完整）", False
        if not _manifest_file_ok(it.get("file")):
            return str(it.get("name", "?")) + ": 非法文件名（必须是目录内的 .bin）", True
        fp = os.path.join(outdir, it["file"])
        if not os.path.isfile(fp):
            return it["name"] + ": missing", True
        if os.path.getsize(fp) != it.get("size") or _sha256_file(fp) != it["sha256"]:
            return it["name"] + ": mismatch", True
        return None, True

    w = _perf.workers()
    if w > 1 and len(entries) > 1:
        with _cf.ThreadPoolExecutor(max_workers=w, thread_name_prefix="mtkdl-verify",
                                    initializer=_perf.worker_init) as ex:
            results = list(ex.map(_check, entries))
    else:
        results = [_check(it) for it in entries]
    bad = []
    total = 0
    for msg, counted in results:
        if counted:
            total += 1
        if msg:
            bad.append(msg)
    if total == 0 and not bad:
        bad.append("manifest 里没有可校验的分区（备份不完整）")
    return {"ok": not bad and total > 0, "bad": bad, "total": total}


def _manifest_meta(man):
    """读 manifest 里的设备几何（fix 28 写顶层；兼容旧 manifest / 嵌套 meta）。"""
    m = man.get("meta") if isinstance(man.get("meta"), dict) else {}

    def _int(k):
        try:
            return int(m.get(k) or man.get(k) or 0)
        except Exception:
            return 0

    return {"sector_size": _int("sector_size"), "total_sectors": _int("total_sectors"),
            "disk_size": _int("disk_size"),
            "disk_guid": str(m.get("disk_guid") or man.get("disk_guid") or ""),
            "model": str(m.get("model") or man.get("model") or ""),
            "platform": str(m.get("platform") or man.get("platform") or "")}


def method_restore_preflight(params):
    """恢复前增强预检（只读）：文件 / 几何 / GUID / 平台 / 偏移 / 容量 / GPT 备份可用性。

    checks[] 每项 {key,label,state,detail}；errors 硬拒绝，warnings 仅提示。
    返回 {"ok": True, "pass": bool, ...} —— ok 仅表示 RPC 成功，pass 才是能否恢复。
    """
    outdir = str(params.get("dir") or "")
    with_gpt = bool(params.get("withGpt"))
    checks, errors, warnings = [], [], []

    def ck(key, label, state, detail=""):
        checks.append({"key": key, "label": label, "state": state, "detail": detail})
        if state == "fail":
            errors.append(label + ("：" + detail if detail else ""))
        elif state == "warn":
            warnings.append(label + ("：" + detail if detail else ""))

    man, err = _load_manifest(outdir)
    if man is None:
        ck("manifest", "manifest.json", "fail", err)
        return {"ok": True, "pass": False, "errors": errors, "warnings": warnings, "checks": checks}
    raw_items = man.get("partitions") or []
    norm = [it for it in raw_items if not str(it.get("name", "")).startswith(PRELOADER_RAW_PREFIX)]
    pre = [it for it in raw_items if str(it.get("name", "")).startswith(PRELOADER_RAW_PREFIX)]
    ck("manifest", "manifest.json", "pass",
       "%d 项（普通分区 %d · preloader 引导区 %d）" % (len(raw_items), len(norm), len(pre)))
    if not norm:
        ck("items", "分区清单", "fail", "没有可恢复的普通分区")

    # 1) 文件存在 / 文件名安全 / 大小与 manifest 一致
    bad_files, bad_sizes = [], []
    for it in norm:
        nm = str(it.get("name") or "")
        fn = str(it.get("file") or "")
        if not nm or not _manifest_file_ok(fn):
            bad_files.append("%s（非法文件名）" % (nm or "?"))
            continue
        fp = os.path.join(outdir, fn)
        if not os.path.isfile(fp):
            bad_files.append(nm)
            continue
        if it.get("size") and os.path.getsize(fp) != int(it.get("size") or 0):
            bad_sizes.append("%s（文件 %d ≠ manifest %d）"
                             % (nm, os.path.getsize(fp), int(it.get("size") or 0)))
    if bad_files:
        ck("files", "备份文件", "fail", "缺少 / 非法：" + "、".join(bad_files[:8]))
    else:
        ck("files", "备份文件", "pass", "%d 个都在" % len(norm))
    if bad_sizes:
        ck("sizes", "文件大小", "fail", "与 manifest 不一致：" + "、".join(bad_sizes[:6]))
    elif not bad_files:
        ck("sizes", "文件大小", "pass", "与 manifest 一致")

    if _sess is None:
        ck("device", "设备连接", "warn", "未连接：跳过目标匹配（仅离线校验）")
        return {"ok": True, "pass": not errors, "errors": errors, "warnings": warnings,
                "checks": checks, "count": len(norm), "meta": _manifest_meta(man),
                "device": None, "preloader": [str(x.get("name")) for x in pre]}

    try:
        _ensure_parts()
    except Exception:
        pass
    dev = _device_meta()
    mm = _manifest_meta(man)
    parts = {p["name"]: p for p in _parts}

    # 2) 扇区大小
    if not dev["sector_size"]:
        ck("device", "设备几何", "fail", "没读到设备扇区 / GPT —— 请先连接并刷新 printgpt")
    elif mm["sector_size"]:
        if mm["sector_size"] != dev["sector_size"]:
            ck("sector", "扇区大小", "fail", "备份 %d B / 设备 %d B" % (mm["sector_size"], dev["sector_size"]))
        else:
            ck("sector", "扇区大小", "pass", "%d B 一致" % dev["sector_size"])
    else:
        ck("sector", "扇区大小", "warn", "备份未记录扇区大小（旧格式清单），跳过")

    # 3) 总扇区 / 整盘容量
    if mm["total_sectors"] and dev["total_sectors"]:
        same = mm["total_sectors"] == dev["total_sectors"]
        ck("capacity", "磁盘容量", "pass" if same else "fail",
           ("%d 扇区一致" % dev["total_sectors"]) if same
           else "备份 %d 扇区 / 设备 %d 扇区" % (mm["total_sectors"], dev["total_sectors"]))
    elif mm["disk_size"] and dev["disk_size"]:
        same = mm["disk_size"] == dev["disk_size"]
        ck("capacity", "磁盘容量", "pass" if same else "fail",
           ("%d 字节一致" % dev["disk_size"]) if same
           else "备份 %d / 设备 %d 字节" % (mm["disk_size"], dev["disk_size"]))
    else:
        ck("capacity", "磁盘容量", "warn", "备份 / 设备缺容量记录，跳过")

    # 4) 磁盘 GUID 三态（可比才比；MTK 全 0 = 不可比，不算错）
    bg, dg = mm["disk_guid"], dev["disk_guid"]
    if not _guid_comparable(bg) and not _guid_comparable(dg):
        ck("guid", "磁盘 GUID", "pass", "双方均不可比（MTK 设备全 0 属常态），无法校验是否原机")
    elif bg and _guid_comparable(bg) and not _guid_comparable(dg):
        ck("guid", "磁盘 GUID", "warn", "备份记录了 GUID（%s），但读不到当前设备 GPT 的 GUID，无法确认原机" % bg[:18])
    elif _guid_comparable(bg) and _guid_comparable(dg) and bg.upper() != dg.upper():
        ck("guid", "磁盘 GUID", "fail", "不一致（备份 %s / 设备 %s）—— 换卡 / 非原机，恢复会破坏数据"
           % (bg, dg))
    else:
        ck("guid", "磁盘 GUID", "pass", "一致" if _guid_comparable(bg) else "备份未记录 GUID，跳过")

    # 5) 机型 / 平台
    if mm["platform"] and dev["platform"]:
        same = mm["platform"].upper() == dev["platform"].upper()
        ck("platform", "平台 / 芯片", "pass" if same else "fail",
           ("%s 一致" % dev["platform"]) if same else "备份 %s / 设备 %s" % (mm["platform"], dev["platform"]))
    elif mm["platform"]:
        ck("platform", "平台 / 芯片", "warn", "备份记录 %s，当前设备未识别，跳过" % mm["platform"])
    if mm["model"] and dev["model"]:
        same = mm["model"].upper() == dev["model"].upper()
        ck("model", "机型", "pass" if same else "fail",
           ("%s 一致" % dev["model"]) if same else "备份 %s / 设备 %s" % (mm["model"], dev["model"]))
    else:
        ck("model", "机型", "warn", "未记录 / 未识别机型，跳过机型校验")

    # 6) 分区起始扇区（证据，不硬拒）+ 缺失 + 镜像容量
    moved, missing, oversize, partsize_diff = [], [], [], []
    for it in norm:
        nm = str(it.get("name") or "")
        part = parts.get(nm)
        if not part:
            missing.append(nm)
            continue
        try:
            boff = int(str(it.get("offset") or ""), 0)
        except Exception:
            boff = -1
        doff = int(part.get("offset_int") or 0)
        if boff >= 0 and doff and boff != doff:
            moved.append("%s（备份 0x%X / 设备 0x%X）" % (nm, boff, doff))
        cap = int(part.get("size_int") or 0)
        sz = int(it.get("size") or 0)
        if cap and sz > cap:
            oversize.append("%s（镜像 %d > 分区 %d）" % (nm, sz, cap))
        bp = int(it.get("partSize") or 0)
        if cap and bp and bp != cap:
            partsize_diff.append("%s（清单 %d / 设备 %d）" % (nm, bp, cap))
    if moved:
        ck("offset", "分区起始扇区", "warn", "与当前设备不一致：" + "、".join(moved[:6])
           + " —— 当前 GPT 被改过或备份非本机；按名字恢复仍会写同名分区")
    else:
        ck("offset", "分区起始扇区", "pass", "与当前 GPT 一致" if not missing else "可比对的分区起始扇区一致")
    if partsize_diff:
        ck("partsize", "分区容量记录", "warn", "与当前 GPT 不一致：" + "、".join(partsize_diff[:6]))
    if oversize:
        ck("size", "镜像 ≤ 分区容量", "fail", "、".join(oversize[:6]))
    else:
        ck("size", "镜像 ≤ 分区容量", "pass", "可校验的分区全部在容量内" if not missing else "可校验的分区都在容量内")
    if missing:
        if with_gpt:
            ck("targets", "目标分区", "warn",
               "当前 GPT 缺少：%s（将先用备份 GPT 重建分区表）" % "、".join(missing[:8]))
        else:
            ck("targets", "目标分区", "fail",
               "当前 GPT 缺少：%s —— 勾选「先用备份 GPT 重建分区表」，或确认备份来自本机"
               % "、".join(missing[:8]))
    else:
        ck("targets", "目标分区", "pass", "全部存在")

    # 7) 备份 GPT 可用性 / 几何一致性
    if with_gpt:
        try:
            _er, _sm, gi = bridge_env.old_backend()
            gimg = gi.GptImage.load(outdir)
            gerrs = gimg.validate(strict_mbr=True)
            if gerrs:
                ck("gpt", "备份 GPT", "fail", "；".join(gerrs[:4]))
            else:
                gs = gimg.summary()
                ck("gpt", "备份 GPT", "pass", "%d 个分区 · 扇区 %d · 总扇区 %d"
                   % (gs.get("partitions", 0), gs.get("sector_size", 0), gs.get("total_sectors", 0)))
                gfail = []
                if dev["sector_size"] and gs.get("sector_size") != dev["sector_size"]:
                    gfail.append("扇区 备份 %s / 设备 %s" % (gs.get("sector_size"), dev["sector_size"]))
                if dev["total_sectors"] and gs.get("total_sectors") != dev["total_sectors"]:
                    gfail.append("总扇区 备份 %s / 设备 %s" % (gs.get("total_sectors"), dev["total_sectors"]))
                if mm["total_sectors"] and gs.get("total_sectors") != mm["total_sectors"]:
                    gfail.append("总扇区 GPT %s / manifest %s" % (gs.get("total_sectors"), mm["total_sectors"]))
                if _guid_comparable(gs.get("disk_guid")) and _guid_comparable(mm["disk_guid"]) \
                        and str(gs.get("disk_guid")).upper() != mm["disk_guid"].upper():
                    gfail.append("磁盘 GUID GPT 与 manifest 不一致")
                if gfail:
                    ck("gpt_geom", "GPT 几何一致性", "fail", "；".join(gfail))
                else:
                    ck("gpt_geom", "GPT 几何一致性", "pass", "与 manifest / 当前设备一致")
        except Exception as e:
            ck("gpt", "备份 GPT", "fail", "无法读取 / 校验失败：%s" % e)
    else:
        ck("gpt", "备份 GPT", "warn", "未选择先恢复 GPT（设备 GPT 正常时可忽略）")

    if pre:
        ck("preloader", "preloader 引导区", "warn",
           "备份含 %s；恢复不会自动写 preloader —— 请到分区页「写入 preloader 到激活槽」手动刷"
           % "、".join(str(x.get("name")) for x in pre))
    return {"ok": True, "pass": not errors, "errors": errors, "warnings": warnings,
            "checks": checks, "count": len(norm), "meta": mm, "device": dev,
            "preloader": [str(x.get("name")) for x in pre]}


def method_restore(params):
    """恢复：强校验 manifest → 增强预检（几何/GUID/平台/容量）→ 逐分区 w；失败即停。

    preloader 引导区条目（preloader_raw_bootN）不自动按名 w（GPT 里没有这个分区），
    跳过并单独返回 preloaderSkipped，提示到分区页写激活槽。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    outdir = params.get("dir") or ""
    if not outdir:
        return {"ok": False, "error": "dir required"}
    man, err = _load_manifest(outdir)
    if man is None:
        return {"ok": False, "error": err}
    v = method_verify({"dir": outdir})
    if not v.get("ok"):
        return {"ok": False, "error": "备份校验失败，拒绝恢复：" + "; ".join(v.get("bad", [])[:6]),
                "bad": v.get("bad")}
    pre = method_restore_preflight({"dir": outdir, "withGpt": False})
    if pre.get("errors"):
        return {"ok": False, "preflightFailed": True, "preflight": pre,
                "error": "恢复前校验未通过：" + "；".join(pre["errors"][:5])}
    parts = {p["name"]: p for p in _ensure_parts()}
    only = set(params.get("names") or [])
    norm = [it for it in man.get("partitions", [])
            if "sha256" in it and not str(it.get("name", "")).startswith(PRELOADER_RAW_PREFIX)
            and (not only or it["name"] in only)]
    pre_skipped = [it["name"] for it in man.get("partitions", [])
                   if str(it.get("name", "")).startswith(PRELOADER_RAW_PREFIX)]
    if not norm:
        return {"ok": False, "error": "没有可恢复的分区"}
    okn = 0
    errors = []
    for it in norm:
        nm = it["name"]
        if not _manifest_file_ok(it.get("file")) or not _safe_part_name(nm):
            errors.append(str(nm) + ": 非法文件名/分区名")
            break
        fp = os.path.join(outdir, it["file"])
        if nm not in parts:
            errors.append(nm + ": 设备分区表中没有这个分区")
            break
        psize = int(parts[nm].get("size_int") or 0)
        if psize and it.get("size", 0) > psize:
            errors.append("%s: 文件 %d B > 分区 %d B" % (nm, it.get("size", 0), psize))
            break
        rc, text = _call_cmd(shlex.join(["w", nm, fp]), timeout=params.get("timeout", 600))
        if _bad(rc, text):
            errors.append("%s: w 失败 rc=%s" % (nm, rc))
            log("[restore] ✗ %s rc=%s %s" % (nm, rc, (text or "").strip()[:160]))
            break
        okn += 1
        log("[restore] ✓ %s (%s)" % (nm, _hsize(it.get("size", 0))))
    if pre_skipped:
        log("[restore] 备份含 preloader 引导区（%s），未自动刷写 → 请到分区页「写入 preloader 到激活槽」"
            % "、".join(pre_skipped))
    ret = {"ok": okn == len(norm) and not errors, "okCount": okn,
           "total": len(norm), "errors": errors, "preloaderSkipped": pre_skipped,
           "preflight": {"pass": pre.get("pass"), "warnings": pre.get("warnings", [])}}
    if errors:
        ret["error"] = "；".join(errors[:4])
    return ret


# -------------------------------------------------------------------- flash
def _plan_flash(imgs, gpt_names, lp):
    """系统包镜像 → 目标映射（纯函数）。

    imgs: [{"name","path","size"}]; gpt_names: {name: part}; lp: superparse 结果。
    返回 {"steps": [...], "unmatched": [...], "skipped": [...], "images": [...]}。
      step = {"i":n, "kind":"gpt"|"logical", "name":镜像基名, "path", "size",
              "target":分区名, "offset":仅 logical 用到}
    """
    logical = {}
    if lp:
        for p in lp.get("partitions", []):
            nm = p["name"]
            base = nm[:-2] if nm.endswith(("_a", "_b")) else nm
            logical.setdefault(base, []).append(p)
    steps, unmatched, skipped, images = [], [], [], []
    super_part = gpt_names.get("super")
    super_off = int(super_part.get("offset_int") or 0) if super_part else 0

    def add_img(im, kind, targets):
        _tnames = [(t.get("name") if isinstance(t, dict) else t) for t in targets]
        _dng = ""
        for _tn in _tnames:
            if _tn in FLASH_DANGEROUS:
                _dng = FLASH_DANGEROUS[_tn]
                break
        images.append({"name": im["name"], "path": im["path"], "size": im["size"],
                       "kind": kind, "danger": _dng, "targets": _tnames})
        for t in targets:
            if kind == "gpt":
                steps.append({"i": len(steps) + 1, "kind": "gpt", "name": im["name"],
                              "path": im["path"], "size": im["size"], "target": t})
            else:
                ex = (t.get("extents") or [{}])[0]
                off = super_off + int(ex.get("target_data") or 0) * 512
                steps.append({"i": len(steps) + 1, "kind": "logical", "name": im["name"],
                              "path": im["path"], "size": im["size"], "target": t["name"],
                              "offset": off, "offsetHex": hex(off)})

    for im in imgs:
        nm, size = im["name"], im["size"]
        if (nm + "_a") in gpt_names or (nm + "_b") in gpt_names:
            tg = [t for t in (nm + "_a", nm + "_b") if t in gpt_names]
            if all(size <= int(gpt_names[t].get("size_int") or 0) for t in tg):
                add_img(im, "gpt", tg)
            else:
                unmatched.append(nm + "（镜像大于分区）")
        elif nm in gpt_names:
            if size <= int(gpt_names[nm].get("size_int") or 0):
                add_img(im, "gpt", [nm])
            else:
                unmatched.append(nm + "（镜像大于分区）")
        elif nm in logical:
            lps = [p for p in logical[nm]
                   if int(p.get("size") or 0) > 0 and size <= int(p["size"])]
            if lps and super_part:
                add_img(im, "logical", lps)
            else:
                unmatched.append(nm + "（镜像大于逻辑分区/无可用槽）")
        elif nm == "preloader_raw":
            skipped.append(nm)
        else:
            unmatched.append(nm)
    return {"steps": steps, "unmatched": unmatched, "skipped": skipped,
            "images": images,
            "totals": {"steps": len(steps),
                       "gpt": sum(1 for s in steps if s["kind"] == "gpt"),
                       "logical": sum(1 for s in steps if s["kind"] == "logical")}}


def _scan_images(d):
    out = []
    try:
        for fn in sorted(os.listdir(d)):
            p = os.path.join(d, fn)
            if fn.lower().endswith(".img") and os.path.isfile(p):
                out.append({"name": fn[:-4], "path": p, "size": os.path.getsize(p)})
    except Exception:
        pass
    return out


def _read_super_lp(force=False):
    """从设备读 super 的 LP metadata（前 64KB）→ superparse 结果；读不到返回 None。"""
    global _super_lp
    if _sess is None:
        return None
    if getattr(_sess, "lp", None):
        return _sess.lp
    if _super_lp is not None and not force:
        return _super_lp
    parts = _ensure_parts()
    sup = next((p for p in parts if p.get("name") == "super"), None)
    if not sup:
        return None
    tmp = os.path.join(_tmpdir(), "super_lp_meta.bin")
    try:
        rc, text = _call_cmd(shlex.join(["ro", hex(sup["offset_int"]), "0x10000", tmp]), timeout=300)
        if _bad(rc, text) or not os.path.isfile(tmp):
            log("[super] 读取 LP metadata 失败 rc=%s" % rc)
            return None
        mod = bridge_env.offline()
        r = mod.super_parse(tmp)
    except Exception as e:
        log("[super] LP metadata 解析失败: %s" % e)
        return None
    _super_lp = r
    return r


def method_device_lp(_params):
    """从设备 super 读 LP metadata → 逻辑分区列表（不写设备）。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    lp = _read_super_lp(force=True)
    if not lp:
        return {"ok": False, "error": "读不到 super 的 LP metadata（设备可能没有 super 分区）"}
    parts = [{"name": p.get("name", ""), "size": p.get("size", 0),
              "sizeText": _hsize(p.get("size", 0)), "sectors": p.get("sectors", 0),
              "group": p.get("group", ""), "extents": p.get("extents", [])}
             for p in lp.get("partitions", []) if p.get("size", 0) > 0]
    return {"ok": True, "logical_block_size": lp.get("logical_block_size"),
            "groups": lp.get("groups", []), "partitions": parts, "count": len(parts)}


def method_flash_plan(params):
    """扫 images 目录 → 映射到 GPT 分区（A/B 双槽）+ super 逻辑分区 → 步骤列表。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    d = params.get("dir") or ""
    if not os.path.isdir(d):
        return {"ok": False, "error": "images 目录不存在: %s" % d}
    imgs = _scan_images(d)
    if not imgs:
        return {"ok": False, "error": "目录里没有 .img 文件"}
    gpt_names = {p["name"]: p for p in _ensure_parts()}
    lp = _read_super_lp() if "super" in gpt_names else None
    plan = _plan_flash(imgs, gpt_names, lp)
    for s in plan.get("steps", []):
        try:
            if s.get("path") and _is_sparse_file(s["path"]):
                s["sparse"] = True
                h = _sparse_head(s["path"]) or {}
                if h.get("raw_size"):
                    s["size"] = h["raw_size"]
        except Exception:
            pass
    plan.update({"ok": True, "dir": d, "lpFound": bool(lp),
                 "logicalCount": len((lp or {}).get("partitions", []))})
    return plan


def method_flash(params):
    """执行刷入：按 flash_plan 的步骤写（w 分区 / wo 逻辑偏移）；失败即停。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    d = params.get("dir") or ""
    if not os.path.isdir(d):
        return {"ok": False, "error": "images 目录不存在: %s" % d}
    imgs = _scan_images(d)
    if not imgs:
        return {"ok": False, "error": "目录里没有 .img 文件"}
    only = set(params.get("only") or [])
    gpt_names = {p["name"]: p for p in _ensure_parts()}
    lp = _read_super_lp() if "super" in gpt_names else None
    plan = _plan_flash(imgs, gpt_names, lp)
    steps = [s for s in plan["steps"] if not only or s["name"] in only]
    # only 过滤后要重新编号：否则日志是「[flash] 4/1」、failed.i 与 total 对不上
    steps = [dict(s, i=k + 1) for k, s in enumerate(steps)]
    if not steps:
        return {"ok": False, "error": "没有可执行的刷写步骤（only 过滤后为空）"}
    # fix 28：刷写前目标存在性 / 容量 / 镜像存在 预检（计划生成后 GPT 变了 → 不盲写）
    _lpnames = {p["name"] for p in (lp or {}).get("partitions", [])}
    pre_errors = []
    for s in steps:
        sp0 = s.get("path") or ""
        if not os.path.isfile(sp0):
            pre_errors.append("镜像不存在：%s" % s.get("name"))
            continue
        chk_sz = int(s.get("size") or 0)
        try:
            if _is_sparse_file(sp0):
                chk_sz = int((_sparse_head(sp0) or {}).get("raw_size") or chk_sz)
        except Exception:
            pass
        if s["kind"] == "gpt":
            part = gpt_names.get(s["target"])
            if not part:
                pre_errors.append("目标分区不存在：%s（GPT 可能已变，请刷新 printgpt 重新生成计划）" % s["target"])
            else:
                cap = int(part.get("size_int") or 0)
                if cap and chk_sz > cap:
                    pre_errors.append("%s：镜像 %s > 分区 %s" % (s["name"], _hsize(chk_sz), _hsize(cap)))
        elif s["target"] not in _lpnames:
            pre_errors.append("super 逻辑分区不存在：%s（请刷新设备 LP）" % s["target"])
    if pre_errors:
        log("[flash] ✗ 刷写前预检未通过：" + "；".join(pre_errors[:4]))
        return {"ok": False, "preflightFailed": True,
                "error": "刷写前预检未通过：" + "；".join(pre_errors[:6]), "errors": pre_errors}
    if params.get("dryRun"):
        return {"ok": True, "dryRun": True, "steps": steps, "total": len(steps)}
    done, failed = 0, None
    for s in steps:
        src_path = s["path"]
        if _is_sparse_file(src_path):
            raw = os.path.join(_tmpdir("sparse"), os.path.basename(src_path) + ".raw")
            try:
                _h = _sparse_head(src_path) or {}
                if not (os.path.isfile(raw) and os.path.getsize(raw) == int(_h.get("raw_size") or -1)):
                    log("[flash] sparse 展开 %s → raw …" % os.path.basename(src_path))
                    _sparse_expand(src_path, raw)
                src_path = raw
                s["size"] = os.path.getsize(raw)
            except Exception as e:
                failed = {"i": s["i"], "target": s["target"], "rc": -1,
                          "text": "sparse 展开失败: %s" % e}
                log("[flash] ✗ sparse 展开失败：%s" % e)
                break
        if s["kind"] == "gpt":
            cap = int((gpt_names.get(s["target"]) or {}).get("size_int") or 0)
            if cap and int(s.get("size") or 0) > cap:
                failed = {"i": s["i"], "target": s["target"], "rc": -1,
                          "text": "镜像 %d > 分区容量 %d，已拒绝写入" % (int(s.get("size") or 0), cap)}
                log("[flash] ✗ %s：%s" % (s["target"], failed["text"]))
                break
            argv = ["w", s["target"], src_path]
        else:
            argv = ["wo", hex(s["offset"]), hex(s["size"]), src_path]
        log("[flash] %d/%d %s %s" % (s["i"], len(steps), " ".join(argv[:3]), os.path.basename(src_path)))
        rc, text = _call_cmd(shlex.join(argv), timeout=params.get("timeout", 3600))
        if _bad(rc, text):
            failed = {"i": s["i"], "target": s["target"], "rc": rc,
                      "text": (text or "").strip()[:300]}
            log("[flash] ✗ 第 %d 步失败 → 停止（后续不写）" % s["i"])
            break
        done += 1
        log("[flash] ✓ %s ← %s" % (s["target"], s["name"]))
    return {"ok": failed is None and done == len(steps), "done": done,
            "total": len(steps), "failed": failed}


# ---------------------------------------------------------------------- GPT
def _gpt_meta():
    t = _gpt_total or {}
    disk_size = int(t.get("disk_size") or 0)
    total = int(t.get("sectors") or 0)
    if disk_size <= 0 or total <= 0:
        return None
    ss = disk_size // total
    if ss not in (512, 4096):
        return None
    read_len = max(0x10000, 128 * 128 + 4 * ss)
    read_len = min(disk_size, read_len)
    read_len = (read_len // ss) * ss
    if read_len < ss * 2:
        read_len = disk_size
    return {"sector_size": ss, "total_sectors": total, "disk_size": disk_size,
            "read_len": read_len, "backup_offset": disk_size - read_len}


def _gpt_tmp(name):
    return os.path.join(_tmpdir("gpt_tmp"), name)


def _gpt_read_current(prefix):
    """ro 0x0 → 主 GPT 区；ro backup_offset → 备份 GPT 区。返回 (meta, pp, bp) 或 None。"""
    global _gpt_total
    meta = _gpt_meta()
    if not meta:
        log("[gpt] 没有 GPT 参数（先连接 → printgpt）")
        return None
    pp = _gpt_tmp(prefix + "_pgpt.bin")
    bp = _gpt_tmp(prefix + "_sgpt.bin")
    rc, text = _call_cmd(shlex.join(["ro", "0x0", hex(meta["read_len"]), pp]), timeout=600)
    if _bad(rc, text):
        log("[gpt] 读取主 GPT 失败：ro 0x0 rc=%s" % rc)
        return None
    try:
        er, _sm, gi = bridge_env.old_backend()
        pdata = open(pp, "rb").read()
        ph = gi.GptHeader.parse(pdata, meta["sector_size"], meta["sector_size"])
        real_total = int(ph.backup_lba) + 1
        if real_total > 0 and real_total != meta["total_sectors"]:
            log("[gpt] 用主 GPT 头纠正总扇区：%d → %d" % (meta["total_sectors"], real_total))
            meta = dict(meta)
            meta["total_sectors"] = real_total
            meta["disk_size"] = real_total * meta["sector_size"]
            meta["backup_offset"] = meta["disk_size"] - meta["read_len"]
            _gpt_total = {"disk_size": meta["disk_size"], "sectors": real_total,
                          "disk": _hsize(meta["disk_size"])}
    except Exception as e:
        log("[gpt] 主 GPT 头解析失败，按 printgpt 参数继续：%s" % e)
    rc, text = _call_cmd(shlex.join(["ro", hex(meta["backup_offset"]), hex(meta["read_len"]), bp]),
                         timeout=600)
    if _bad(rc, text):
        log("[gpt] 读取备份 GPT 失败：ro %s rc=%s" % (hex(meta["backup_offset"]), rc))
        return None
    return meta, pp, bp


def _gpt_parse_current(meta, pp, bp):
    _er, _sm, gi = bridge_env.old_backend()
    pdata = open(pp, "rb").read()
    bdata = open(bp, "rb").read()
    return gi.GptImage.from_blocks(pdata, bdata, meta["total_sectors"], meta["sector_size"],
                                   backup_base_lba=meta["backup_offset"] // meta["sector_size"])


def _gpt_apply(img, meta, label):
    """写 GPT：先备份 GPT，再主 GPT，最后读回校验。"""
    _er, _sm, gi = bridge_env.old_backend()
    try:
        plan = img.restore_plan(meta["total_sectors"], meta["sector_size"])
    except Exception as e:
        log("[gpt] %s 参数不符：%s" % (label, e))
        return False, str(e)
    try:
        _gpt_read_current("pre_apply")
    except Exception:
        pass
    ppg = _gpt_tmp("apply_pgpt.bin")
    psg = _gpt_tmp("apply_sgpt.bin")
    with open(ppg, "wb") as f:
        f.write(plan["primary_data"])
    with open(psg, "wb") as f:
        f.write(plan["backup_data"])
    for argv in (["wo", hex(plan["backup_offset"]), hex(plan["backup_length"]), psg],
                 ["wo", "0x0", hex(plan["primary_length"]), ppg]):
        rc, text = _call_cmd(shlex.join(argv), timeout=900)
        if _bad(rc, text):
            log("[gpt] %s 写入失败（%s）" % (label, " ".join(argv[:3])))
            return False, "写入失败"
    ready = _gpt_read_current("verify_after")
    if not ready:
        return False, "写后读回失败"
    try:
        chk = _gpt_parse_current(*ready)
        errs = chk.validate(strict_mbr=True)
        if errs:
            raise gi.GptError("；".join(errs))
        n = len([e for e in chk.entries if e.used])
        log("[gpt] %s 完成，读回校验通过：%d 个分区" % (label, n))
        return True, ""
    except Exception as e:
        log("[gpt] 写后校验失败：" + str(e))
        return False, str(e)


def method_gpt_backup(params):
    """读当前主+备份 GPT → 校验 → 存 pgpt.bin / sgpt.bin / gpt.json。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    _ensure_parts()
    out = params.get("dir") or os.path.join(DATA, "gpt_backup", "GPT_" + time.strftime("%Y%m%d_%H%M%S"))
    ready = _gpt_read_current("backup")
    if not ready:
        return {"ok": False, "error": "读取 GPT 失败（ro 0x0 / 尾部）"}
    meta, pp, bp = ready
    try:
        _er, _sm, gi = bridge_env.old_backend()
        img = _gpt_parse_current(meta, pp, bp)
        errs = img.validate(strict_mbr=True)
        if errs:
            raise gi.GptError("；".join(errs))
        os.makedirs(out, exist_ok=True)
        img.save(out)
        n = len([e for e in img.entries if e.used])
        log("[gpt] 已备份 → %s（%d 个分区）" % (out, n))
        return {"ok": True, "out": out, "partitions": n, "summary": img.summary()}
    except Exception as e:
        return {"ok": False, "error": "GPT 备份失败：%s" % e}


def method_gpt_verify(params):
    """校验 GPT：给了 dir 就校验备份目录，否则读设备当前 GPT 校验。"""
    d = params.get("dir") or ""
    try:
        _er, _sm, gi = bridge_env.old_backend()
        if d:
            img = gi.GptImage.load(d)
        else:
            if _sess is None:
                return {"ok": False, "error": "not connected"}
            _ensure_parts()
            ready = _gpt_read_current("verify")
            if not ready:
                return {"ok": False, "error": "读取 GPT 失败"}
            img = _gpt_parse_current(*ready)
        errs = img.validate(strict_mbr=True)
        s = img.summary()
        return {"ok": not errs, "errors": errs, "summary": s, "source": d or "device"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def method_gpt_restore(params):
    """按备份恢复 GPT（先校验备份 → 写备份 GPT → 写主 GPT → 读回校验）。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    d = params.get("dir") or ""
    try:
        _er, _sm, gi = bridge_env.old_backend()
        img = gi.GptImage.load(d)
        errs = img.validate(strict_mbr=True)
        if errs:
            return {"ok": False, "error": "备份 GPT 无效：" + "；".join(errs)}
    except Exception as e:
        return {"ok": False, "error": "备份 GPT 无效：%s" % e}
    _ensure_parts()
    meta = _gpt_meta()
    if not meta:
        return {"ok": False, "error": "没有当前 GPT 参数"}
    probe = _gpt_read_current("restore_probe")
    if probe:
        meta = probe[0]
    ok, err = _gpt_apply(img, meta, "恢复 GPT")
    if ok:
        # 恢复 GPT 后分区表已变 → 刷新缓存，供恢复前预检 / 后续按名写使用
        try:
            method_partitions({})
        except Exception:
            pass
    return {"ok": ok, "error": err, "out": d}


def _parse_scatter_layout(path):
    """scatter → [(name, physical_start_addr, partition_size)]（字节）。"""
    try:
        t = open(path, encoding="utf-8", errors="ignore").read()
    except Exception:
        return []
    out = []
    for b in re.split(r"(?=- partition_index)", t):
        mn = re.search(r"partition_name:\s*(\S+)", b)
        ma = re.search(r"physical_start_addr:\s*(0x[0-9a-fA-F]+|\d+)", b)
        ms = re.search(r"partition_size:\s*(0x[0-9a-fA-F]+|\d+)", b)
        if mn and ma and ms:
            out.append((mn.group(1), int(ma.group(1), 0), int(ms.group(1), 0)))
    return out


def method_gpt_rebuild(params):
    """从完整 Scatter 重建 GPT（实验性）；write=false 时只生成不写设备。"""
    sp = params.get("scatter") or ""
    if not os.path.isfile(sp):
        return {"ok": False, "error": "scatter 文件不存在"}
    entries = _parse_scatter_layout(sp)
    names = {n.lower() for n, _a, _s in entries}
    if not ({"pgpt", "sgpt"} & names):
        return {"ok": False, "error": "这个 scatter 没有 pgpt/sgpt 条目，不是完整分区表，拒绝重建"}
    if _sess is None and params.get("write", True):
        return {"ok": False, "error": "not connected"}
    _ensure_parts() if _sess is not None else None
    meta = _gpt_meta()
    if not meta:
        return {"ok": False, "error": "没有当前 GPT 参数（先连接 → printgpt）"}
    if _sess is not None:
        probe = _gpt_read_current("rebuild_probe")
        if probe:
            meta = probe[0]
    skip = {"pgpt", "sgpt", "preloader", "preloader_backup", "boot1", "boot2"}
    parts = [{"name": n, "start": a, "size": sz} for n, a, sz in entries
             if n.lower() not in skip and a > 0 and sz > 0]
    if not parts:
        return {"ok": False, "error": "scatter 里没有可用分区"}
    try:
        _er, _sm, gi = bridge_env.old_backend()
        img = gi.build_from_layout(parts, meta["total_sectors"], meta["sector_size"])
        out = params.get("dir") or os.path.join(DATA, "gpt_rebuild",
                                                 "GPT_" + time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(out, exist_ok=True)
        img.save(out)
        log("[gpt] 新 GPT 已保存 → %s（%d 个分区）" % (out, len(parts)))
    except Exception as e:
        return {"ok": False, "error": "重建 GPT 失败：%s" % e}
    if not params.get("write", True):
        return {"ok": True, "out": out, "partitions": len(parts), "written": False}
    ok, err = _gpt_apply(img, meta, "重建 GPT")
    return {"ok": ok, "error": err, "out": out, "partitions": len(parts), "written": ok}


# --------------------------------------------------------------- GPT 工坊
def _gpt_row_text(rows):
    for e in rows or []:
        if "size" in e and "sizeText" not in e:
            e["sizeText"] = _hsize(e.get("size"))
    return rows


def method_gpt_autofill(_params):
    """GPT 工坊自动回填：设备已连接时给出存储类型 / 扇区大小 / 磁盘容量。"""
    return _storage_autofill()


def method_gpt_layout(params):
    """只解析 scatter + 校验布局并返回预览（不写文件、不碰设备）。"""
    scatter = params.get("scatter") or ""
    storage = (params.get("storage") or "ufs").lower()
    disk = params.get("diskSize")
    if not disk:
        af = _storage_autofill()
        if af.get("diskBytes"):
            disk = af["diskBytes"]
        else:
            return {"ok": False, "error": "请先填写磁盘容量（如 512GiB），或连接设备自动回填"}
    try:
        r = _gs.layout_preview(scatter, storage, disk, sector_size=params.get("sectorSize") or None)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    _gpt_row_text(r.get("entries"))
    r["diskText"] = _hsize(r.get("diskSize"))
    log("[gpt] scatter 预览：%d 个分区 · %s · %d B 扇区 · 磁盘 %s"
        % (len(r.get("entries") or []), r.get("storage"), r.get("sectorSize"), r.get("diskText")))
    return r


def method_gpt_analyze(params):
    """分析已有 PGPT.img：读出布局 / GUID / 几何并校验（自动识别 4096 或 512 扇区）。"""
    path = params.get("path") or ""
    try:
        a = _gs.analyze_pgpt(path, params.get("sectorSize") or None)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    _gpt_row_text(a.get("entries"))
    a.pop("diskGuidRaw", None)          # bytes 不能进 JSON-RPC
    a["valid"] = bool(a.get("ok"))
    a["ok"] = True
    a["size"] = os.path.getsize(path) if os.path.isfile(path) else 0
    a["diskText"] = _hsize(a.get("diskSize"))
    log("[gpt] 分析 PGPT：%s · %d 个分区 · 扇区 %d · 磁盘 %s%s"
        % (os.path.basename(path), len(a.get("entries") or []), a.get("sectorSize", 0),
           a.get("diskText", ""), " · 有几何问题" if a.get("errors") else ""))
    return a


def method_gpt_build(params):
    """生成 / Patch GPT 并落盘（PGPT.img + SGPT.img）；existing 给定时保留原 GUID。"""
    scatter = params.get("scatter") or ""
    storage = (params.get("storage") or "ufs").lower()
    disk = params.get("diskSize")
    if not disk:
        af = _storage_autofill()
        disk = af.get("diskBytes") or ""
    if not disk:
        return {"ok": False, "error": "请先填写磁盘容量（如 512GiB），或连接设备自动回填"}
    out = params.get("out") or os.path.join(DATA, "gpt_studio",
                                             "GPT_" + time.strftime("%Y%m%d_%H%M%S"))
    try:
        r = _gs.build_gpt(scatter, storage, disk, out, existing=params.get("existing") or None,
                          sector_size=params.get("sectorSize") or None)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    _gpt_row_text(r.get("entries"))
    r["diskText"] = _hsize(r.get("diskSize"))
    log("[gpt] %s 完成：%d 个分区 · %s · %d 表项 · → %s%s"
        % ("Patch" if r.get("mode") == "patch" else "生成", len(r.get("entries") or []),
           r.get("diskText"), r.get("numEntries", 0), out,
           ("（保留 %d 个原 GUID）" % r["preservedCount"]) if r.get("mode") == "patch" else ""))
    return r


def method_gpt_flash(params):
    """刷写 GPT 工坊产物。mode=name → 规范 w gpt（推荐）；mode=raw → 按地址 wo（兜底）。

    写前自动备份当前 GPT；写后读回校验（不过即判失败）。raw 模式要求 PGPT + SGPT。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    pgpt = params.get("pgpt") or ""
    sgpt = params.get("sgpt") or ""
    mode = "raw" if params.get("mode") == "raw" else "name"
    storage = (params.get("storage") or "ufs").lower()
    if not os.path.isfile(pgpt):
        return {"ok": False, "error": "PGPT 镜像不存在：%s" % (pgpt or "（空）")}
    if sgpt and not os.path.isfile(sgpt):
        return {"ok": False, "error": "SGPT 镜像不存在：%s" % sgpt}
    try:
        a = _gs.analyze_pgpt(pgpt)
    except Exception as e:
        return {"ok": False, "error": "GPT 校验失败：" + str(e)}
    if a.get("errors"):
        return {"ok": False, "error": "GPT 校验未通过，已拒绝刷写：" + "；".join(a["errors"][:6])}
    ss = a["sectorSize"]
    total = a["totalLba"]
    psize = os.path.getsize(pgpt)
    ssize = os.path.getsize(sgpt) if sgpt else 0
    sgpt_off = _gs.sgpt_offset(total, ssize, ss) if sgpt else 0
    if mode == "raw":
        if not sgpt:
            return {"ok": False, "error": "按地址模式需要 PGPT.img 和 SGPT.img（缺少备份 GPT）"}
        if sgpt_off <= 0:
            return {"ok": False, "error": "SGPT 尺寸超过磁盘容量，无法定位盘尾偏移"}

    steps = []
    if mode == "raw":
        # 按地址 raw 写：用 parttype=user 让引擎按当前 DA 类型自行映射 user 区
        # （XML-DA UFS → UFS-LUA2；legacy UFS → USER）。参考写死 lu2 在 legacy UFS
        # 会落到 BOOT2，属危险偏差，这里用引擎的 user 语义避免写错区。
        parttype = "user"
        steps.append({"argv": ["wo", "0x0", hex(psize), pgpt, "--parttype", parttype],
                      "label": "PGPT 按地址写到 0x0（--parttype %s）" % parttype})
    else:
        steps.append({"argv": ["w", "gpt", pgpt],
                      "label": "PGPT 规范写法 w gpt（裸写 user 0x0，不依赖现有分区表）"})
    if sgpt and sgpt_off > 0:
        steps.append({"argv": ["wo", hex(sgpt_off), hex(ssize), sgpt],
                      "label": "SGPT 备份表写到盘尾 0x%X" % sgpt_off})

    auto = ""
    try:
        bdir = os.path.join(DATA, "gpt_auto_backup", "GPT_" + time.strftime("%Y%m%d_%H%M%S"))
        bk = method_gpt_backup({"dir": bdir})
        if bk.get("ok"):
            auto = bk.get("out") or bdir
            log("[gpt_flash] 写前已自动备份当前 GPT → %s" % auto)
    except Exception:
        pass

    results = []
    failed = None
    for st in steps:
        log("[gpt_flash] " + st["label"])
        rc, text = _call_cmd(shlex.join(st["argv"]), timeout=1200)
        bad = _bad(rc, text)
        results.append({"label": st["label"], "argv": st["argv"], "ok": not bad,
                        "rc": rc, "text": (text or "").strip()[-300:]})
        if bad:
            failed = {"i": len(results), "label": st["label"], "rc": rc,
                      "text": (text or "").strip()[-200:]}
            log("[gpt_flash] ✗ 第 %d 步失败 → 停止（后续不写）" % len(results))
            break
    ok = failed is None and len(results) == len(steps)
    verify = None
    if ok:
        try:
            verify = method_gpt_verify({})
        except Exception as e:
            verify = {"ok": False, "errors": [str(e)]}
        if verify and verify.get("ok"):
            try:
                method_partitions({})          # 让分区表 / 容量缓存与刚写入的 GPT 对齐
            except Exception:
                pass
        else:
            ok = False
            errs = (verify or {}).get("errors") or [(verify or {}).get("error") or "写后校验失败"]
            log("[gpt_flash] 写后校验失败：" + "；".join(str(x) for x in errs[:4]))
    ret = {"ok": ok, "mode": mode, "done": sum(1 for x in results if x["ok"]),
           "total": len(steps), "steps": results, "failed": failed,
           "autoBackup": auto, "verify": verify,
           "sgptOffset": sgpt_off if sgpt else 0, "sectorSize": ss, "totalLba": total}
    if not ok:
        ret["error"] = (("第 %d 步失败：%s" % (failed["i"], failed["text"] or failed["label"]))
                        if failed else "写后读回校验失败")
    return ret


# -------------------------------------------------------------------- super
def method_super_info(params):
    path = params.get("path") or ""
    if not os.path.isfile(path):
        return {"ok": False, "error": "文件不存在: %s" % path}
    try:
        mod = bridge_env.offline()
        r = mod.super_parse(path)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if not r:
        return {"ok": False, "error": "不是 LP metadata（super）镜像"}
    parts = [{"name": p["name"], "size": p["size"], "sizeText": _hsize(p["size"]),
              "sectors": p.get("sectors", 0), "group": p.get("group", ""),
              "extents": p.get("extents", [])} for p in r.get("partitions", [])]
    return {"ok": True, "path": path, "logical_block_size": r.get("logical_block_size"),
            "groups": r.get("groups", []), "partitions": parts, "count": len(parts)}


def method_super_extract(params):
    path = params.get("path") or ""
    outdir = params.get("outdir") or ""
    if not os.path.isfile(path):
        return {"ok": False, "error": "文件不存在: %s" % path}
    if not outdir:
        return {"ok": False, "error": "outdir required"}
    try:
        mod = bridge_env.offline()
        r = mod.super_extract(path, outdir)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if r is None:
        return {"ok": False, "error": "不是 LP metadata（super）镜像"}
    r.setdefault("ok", True)
    r["out"] = outdir
    return r


def method_super_pack(params):
    p = params.get("path") or ""
    if not os.path.exists(p):
        return {"ok": False, "error": "路径不存在: %s" % p}
    try:
        mod = bridge_env.offline()
        r = mod.super_pack(p, out_dir=params.get("outdir") or None,
                           fullota=params.get("fullota") or None,
                           extra_args=params.get("extra") or None)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return r


def method_super_flash(params):
    """把 super.img 整体写入设备 super 分区（参考 super 页的直接刷写入口）。

    两道硬拦：
      * sparse 镜像直接拒（写进去的是稀疏元数据，不是真实数据 → super 内容必坏）；
      * 镜像大小 > 设备 super 分区容量直接拒（引擎会静默截断 → 逻辑分区全部错位）。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    path = str(params.get("path") or "")
    if not path or not os.path.isfile(path):
        return {"ok": False, "error": "super.img 不存在：%s" % (path or "（空）")}
    if _is_sparse_file(path):
        return {"ok": False, "sparse": True,
                "error": "super.img 是 Android sparse 格式，不能直接写 super 分区："
                         "写进去的会是稀疏元数据而不是真实数据。请取消「输出 sparse」重新合成 raw，"
                         "或用「固件包刷写」入口（会自动展开 sparse 后再校验容量）。"}
    gpt = {p["name"]: p for p in _ensure_parts()}
    part = gpt.get("super")
    if not part:
        return {"ok": False, "error": "设备 GPT 里没有 super 分区，无法按名写入"}
    cap = int(part.get("size_int") or 0)
    size = os.path.getsize(path)
    if size <= 0:
        return {"ok": False, "error": "super.img 是空文件，拒绝写入"}
    if cap and size > cap:
        return {"ok": False, "size": size, "capacity": cap,
                "error": "镜像超过 super 分区容量，已拒绝：%s 为 %s，设备 super 为 %s。"
                         "超出部分会被静默截断，super 内逻辑分区将全部错位。"
                         % (os.path.basename(path), _hsize(size), _hsize(cap))}
    log("[super_flash] w super ← %s（%s / 分区容量 %s）"
        % (os.path.basename(path), _hsize(size), _hsize(cap) if cap else "未知"))
    rc, text = _call_cmd(shlex.join(["w", "super", path]),
                         timeout=params.get("timeout", 3600) or 3600)
    ok = not _bad(rc, text)
    log("[super_flash] %s %s ← %s"
        % ("✓" if ok else "✗", "super", os.path.basename(path)))
    return {"ok": ok, "size": size, "capacity": cap, "rc": rc,
            "text": (text or "")[-1200:],
            "error": "" if ok else ("写入 super 失败（rc=%s）：%s" % (rc, (text or "").strip()[-200:]))}


# ------------------------------------------------------------------ payload
def _payload_headers(raw, params):
    """URL 模式下解析自定义请求头；本地文件忽略 headers（参考：仅 URL 生效）。
    返回 (dict, error)。错误信息不回显 header 值，避免把 token 写进日志/界面。"""
    if not re.match(r"^https?://", str(raw or "").strip(), re.I):
        return {}, ""
    try:
        h = bridge_env.offline().parse_headers((params or {}).get("headers") or "")
        return h, ""
    except Exception as e:
        return None, "请求头有误：%s" % e


def method_payload_info(params):
    raw = params.get("path") or ""
    hdrs, herr = _payload_headers(raw, params)
    if herr:
        return {"ok": False, "error": herr}
    path, perr = _resolve_payload_path(raw, headers=hdrs)
    if perr:
        return {"ok": False, "error": perr}
    try:
        mod = bridge_env.offline()
        parts = mod.payload_scan(path, with_meta=True)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    out = []
    for p in parts:
        sz = int(p.get("size_in_bytes") or p.get("size") or 0)
        out.append({"name": p.get("partition_name") or p.get("name"),
                    "size": sz,
                    "sizeText": p.get("size_readable") or p.get("sizeReadable") or _hsize(sz),
                    "sha256": str(p.get("hash") or p.get("sha256") or "").lower()})
    return {"ok": True, "path": path, "source": raw, "partitions": out, "count": len(out),
            "headerCount": len(hdrs or {})}


def method_payload_extract(params):
    raw = params.get("path") or ""
    hdrs, herr = _payload_headers(raw, params)
    if herr:
        return {"ok": False, "error": herr}
    path, perr = _resolve_payload_path(raw, headers=hdrs)
    if perr:
        return {"ok": False, "error": perr}
    outdir = params.get("outdir") or os.path.join(DATA, "payload_out")
    last_pct = {"v": -1}
    _payload_cancel.clear()

    def _on_progress(done, total, name):
        # 进度只走日志（SSE 实时刷新忙等弹窗）；按 1% 节流，避免上千个 op 刷屏。
        try:
            pct = int(done * 100 / total) if total else 0
        except Exception:
            pct = 0
        if pct == last_pct["v"]:
            return
        last_pct["v"] = pct
        log("[payload] 解包 %s %d/%d (%d%%)" % (name, done, total, pct))

    try:
        mod = bridge_env.offline()
        r = mod.payload_extract(path, outdir, names=params.get("names") or None,
                                workers=int(params.get("workers") or 2), progress=_on_progress,
                                cancel_event=_payload_cancel)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if r.get("cancelled"):
        log("[payload] 已中止解包（已写出的未完成文件保留在输出目录，请勿用于刷入）")
        return {"ok": False, "cancelled": True, "error": "已中止", "files": [],
                "out": r.get("out") or outdir}
    return r


def method_cancel_payload(_params):
    """中止正在进行的 payload 解包（协作式）：置事件 → Dumper 在下一个 op 前停。
    与 cancel_connect 一样放在 web_server 的 _LOCK_FREE 中，避免被解包 RPC 的锁挡住。"""
    _payload_cancel.set()
    log("[payload] 收到中止请求（等待当前操作结束）")
    return {"ok": True, "cancelled": True}


# ------------------------------------------ fix 28：payload 直刷 / 目标槽 / 危险分区
def _logical_payload_names():
    """payload 里的 super 逻辑分区基名（不能按名 w）——用设备 LP 元数据 + 通用名单。"""
    names = set(LOGICAL_PAYLOAD_NAMES)
    lp = _super_lp
    if lp is None and _sess is not None:
        try:
            if any(p["name"] == "super" for p in _ensure_parts()):
                lp = _read_super_lp()
        except Exception:
            lp = None
    for p in (lp or {}).get("partitions", []):
        nm = str(p.get("name") or "").lower()
        if nm:
            names.add(nm)
            names.add(re.sub(r"_[ab]$", "", nm))
    return names


def _resolve_slot_target(name, gpt_names, slot):
    """payload 无后缀分区名 → 设备 GPT 实际名：精确名优先，其次 name_<slot>；否则 None。"""
    s = "b" if str(slot or "").lower().startswith("b") else "a"
    if name in gpt_names:
        return name
    cand = "%s_%s" % (name, s)
    if cand in gpt_names:
        return cand
    return None


def _payload_plan_rows(path, slot, gpt, logical):
    """把 payload 扫描结果 → 每分区计划行（logical / danger / target / selected）。"""
    try:
        parts = bridge_env.offline().payload_scan(path)
    except Exception as e:
        return None, str(e)
    gnames = set(gpt.keys())
    rows = []
    for p in parts:
        name = str(p.get("name") or p.get("partition_name") or "")
        size = int(p.get("size") or p.get("size_in_bytes") or 0)
        low = name.lower()
        is_log = low in logical or low.startswith("my_")
        if is_log:
            danger = "super 逻辑分区，不能按名 w（会毁 super 容器）—— 请走 super 重组页或 fastbootd"
        else:
            danger = FLASH_DANGEROUS.get(name, "")
        target = "" if is_log else (_resolve_slot_target(name, gnames, slot) or "")
        rows.append({"name": name, "size": size, "sizeText": _hsize(size),
                     "logical": bool(is_log), "danger": danger, "target": target,
                     "resolved": (bool(target) if not is_log else False),
                     "selected": bool((not is_log) and (not danger))})
    return rows, ""


def method_payload_plan(params):
    """payload（payload.bin / OTA ZIP / URL）→ 可刷分区清单 + A/B 目标槽映射（不落盘不刷写）。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    raw = params.get("path") or ""
    hdrs, herr = _payload_headers(raw, params)
    if herr:
        return {"ok": False, "error": herr}
    path, perr = _resolve_payload_path(raw, headers=hdrs)
    if perr:
        return {"ok": False, "error": perr}
    slot = "b" if str(params.get("slot") or "").lower().startswith("b") else "a"
    gpt = {p["name"]: p for p in _ensure_parts()}
    if not gpt:
        return {"ok": False, "error": "没读到设备 GPT 分区表（先连接并刷新 printgpt）"}
    rows, err = _payload_plan_rows(path, slot, gpt, _logical_payload_names())
    if rows is None:
        return {"ok": False, "error": err}
    unresolved = [r["name"] for r in rows if not r["logical"] and not r["resolved"]]
    log("[payload_plan] %s · 槽 %s · %d 个分区（可刷 %d · 逻辑 %d · 未匹配 %d）"
        % (os.path.basename(path), slot.upper(), len(rows),
           len([r for r in rows if r["resolved"]]), len([r for r in rows if r["logical"]]), len(unresolved)))
    return {"ok": True, "path": path, "slot": slot, "partitions": rows, "count": len(rows),
            "unresolved": unresolved, "logicalCount": len([r for r in rows if r["logical"]]),
            "resolvedCount": len([r for r in rows if r["resolved"]]),
            "dangerCount": len([r for r in rows if r["danger"]])}


def method_payload_flash(params):
    """payload 直刷：只解勾选项 → sparse 展开 → 按目标槽 w；失败即停、结束清理临时目录。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    raw = params.get("path") or ""
    hdrs, herr = _payload_headers(raw, params)
    if herr:
        return {"ok": False, "error": herr}
    path, perr = _resolve_payload_path(raw, headers=hdrs)
    if perr:
        return {"ok": False, "error": perr}
    want = [str(x) for x in (params.get("names") or []) if str(x)]
    if not want:
        return {"ok": False, "error": "没有选中任何 payload 分区"}
    dups = sorted({n for n in want if want.count(n) > 1})
    if dups:
        return {"ok": False, "error": "重复分区：" + "、".join(dups)}
    gpt = {p["name"]: p for p in _ensure_parts()}
    if not gpt:
        return {"ok": False, "error": "没读到设备 GPT 分区表（先连接并刷新 printgpt）"}
    slot = "b" if str(params.get("slot") or "").lower().startswith("b") else "a"
    rows, err = _payload_plan_rows(path, slot, gpt, _logical_payload_names())
    if rows is None:
        return {"ok": False, "error": err}
    by_name = {r["name"]: r for r in rows}
    unknown = [n for n in want if n not in by_name]
    if unknown:
        return {"ok": False, "error": "payload 里没有这些分区：" + "、".join(unknown)}
    logical_hit = [n for n in want if by_name[n]["logical"]]
    if logical_hit:
        return {"ok": False, "error": "不能按名刷 super 逻辑分区：" + "、".join(logical_hit)
                + "（会毁 super 容器）—— 请走 super 重组页或 fastbootd"}
    unresolved = [n for n in want if not by_name[n]["target"]]
    if unresolved:
        return {"ok": False, "error": "以下分区在设备 GPT 里找不到（目标槽 %s）：%s —— 请确认槽位或先核对当前 GPT"
                % (slot.upper(), "、".join(unresolved))}
    targets = {n: by_name[n]["target"] for n in want}
    dup_t = sorted({t for t in targets.values() if list(targets.values()).count(t) > 1})
    if dup_t:
        return {"ok": False, "error": "多个源分区映射到同一个目标分区：" + "、".join(dup_t)}
    oversize = []
    for n in want:
        cap = int(gpt[targets[n]].get("size_int") or 0)
        sz = int(by_name[n].get("size") or 0)
        if cap and sz and sz > cap:
            oversize.append("%s→%s（payload %d > 分区 %d）" % (n, targets[n], sz, cap))
    if oversize:
        return {"ok": False, "error": "镜像大于目标分区容量，已拒绝：" + "；".join(oversize[:6])}

    outdir = os.path.join(_tmpdir("payload_flash"), "P_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(outdir, exist_ok=True)
    try:
        log("[payload_flash] 解包所选 %d 个分区（%s）→ %s"
            % (len(want), "、".join(want), outdir))
        try:
            ex = bridge_env.offline().payload_extract(path, outdir, names=want,
                                                       workers=int(params.get("workers") or 2))
        except Exception as e:
            ex = {"ok": False, "error": str(e), "files": []}
        if not ex.get("ok"):
            return {"ok": False, "error": "解包失败：" + (ex.get("error") or "未知错误")}
        files = {f["name"]: f for f in (ex.get("files") or [])}
        missing_files = [n for n in want if n not in files or not os.path.isfile(files[n]["path"])]
        if missing_files:
            return {"ok": False, "error": "解包后缺少：" + "、".join(missing_files)}
        results, failed, done = [], None, 0
        for n in want:
            t = targets[n]
            fp = files[n]["path"]
            cap = int(gpt[t].get("size_int") or 0)
            try:
                if _is_sparse_file(fp):
                    rawp = os.path.join(outdir, n + ".raw")
                    log("[payload_flash] sparse 展开 %s → raw …" % os.path.basename(fp))
                    _sparse_expand(fp, rawp)
                    fp = rawp
                sz = os.path.getsize(fp)
                if cap and sz > cap:
                    failed = {"name": n, "target": t, "rc": -1,
                              "text": "镜像 %d > 分区容量 %d" % (sz, cap)}
                    results.append({"name": n, "target": t, "ok": False, "size": sz,
                                    "rc": -1, "text": failed["text"]})
                    log("[payload_flash] ✗ %s → %s %s；停止" % (n, t, failed["text"]))
                    break
                log("[payload_flash] w %s ← %s（%s）" % (t, os.path.basename(fp), _hsize(sz)))
                rc, text = _call_cmd(shlex.join(["w", t, fp]),
                                     timeout=params.get("timeout", 3600) or 3600)
                bad = _bad(rc, text)
                results.append({"name": n, "target": t, "ok": not bad, "size": sz,
                                "rc": rc, "text": (text or "").strip()[-300:]})
                if bad:
                    failed = {"name": n, "target": t, "rc": rc,
                              "text": (text or "").strip()[-200:]}
                    log("[payload_flash] ✗ %s → %s 失败 rc=%s → 停止（后续不写）" % (n, t, rc))
                    break
                done += 1
                log("[payload_flash] ✓ %s → %s" % (n, t))
            except Exception as e:
                failed = {"name": n, "target": t, "rc": -1, "text": str(e)}
                results.append({"name": n, "target": t, "ok": False, "size": 0,
                                "rc": -1, "text": str(e)})
                log("[payload_flash] ✗ %s 异常：%s" % (n, e))
                break
        ret = {"ok": failed is None and done == len(want), "done": done, "total": len(want),
               "slot": slot, "targets": targets, "results": results, "failed": failed,
               "out": outdir}
        if not ret["ok"]:
            ret["error"] = (("%s → %s 失败：%s" % (failed["name"], failed["target"], failed["text"]))
                            if failed else "刷写未完成")
        return ret
    finally:
        if not params.get("keep"):
            try:
                shutil.rmtree(outdir, ignore_errors=True)
            except Exception:
                pass


# --------------------------------------------------- fix 29：scatter 固件包刷写
def _fw_pkg_from_source(source):
    """来源规范化：固件包目录，或 IMAGES 下的 scatter 文件 → (pkg_dir, error)。"""
    s = str(source or "").strip()
    if not s:
        return "", "请先选择固件包目录（含 IMAGES/scatter*.xml / .txt）"
    if not os.path.exists(s):
        return "", "路径不存在：%s" % s
    if os.path.isdir(s):
        return s, ""
    low = s.lower()
    if low.endswith((".xml", ".txt")):
        d = os.path.dirname(os.path.abspath(s))
        if os.path.basename(d).upper() == "IMAGES":
            return os.path.dirname(d), ""
        return d, ""
    return "", "固件包来源必须是目录（含 IMAGES/scatter 文件）；OTA ZIP 请走 payload 直刷"


def _fw_storage(params):
    """本次解析用哪种存储介质：显式参数优先，其次 DA/日志检测，最后默认 UFS。"""
    s = str((params or {}).get("storage") or "").strip().lower()
    if s in ("ufs", "emmc"):
        return s, "param"
    if _det_storage in ("ufs", "emmc"):
        return _det_storage, "device"
    return "ufs", "default"


def _fw_raw_size(it):
    """待写镜像的 raw 字节数（sparse 读头里的 raw_size，不展开）。返回 (size, error)。"""
    p = str(it.get("image") or "")
    if not p or not os.path.isfile(p):
        return 0, "镜像不存在：%s" % (p or it.get("name"))
    if it.get("sparse"):
        h = _sparse_head(p)
        if not h or int(h.get("raw_size") or 0) <= 0:
            return 0, "%s 的 sparse 头无法解析" % it.get("name")
        return int(h["raw_size"]), ""
    try:
        return os.path.getsize(p), ""
    except OSError as e:
        return 0, "%s 读取失败：%s" % (it.get("name"), e)


def _fw_probe_items(items, gpt, capmap):
    """给每条计划补上目标 / 容量 / 阻塞原因（只读，不改设备）。"""
    for it in items:
        name = it["name"]
        raw_size, rerr = _fw_raw_size(it) if not it.get("needsSynth") else (0, "")
        it["rawSize"] = raw_size
        it["rawSizeText"] = _hsize(raw_size) if raw_size else ""
        target = "" if it.get("parttype") else name
        it["target"] = target
        blocked = []
        if it.get("needsSynth"):
            blocked.append("super 尚未合成：请先到「super 重组」页生成 IMAGES/super.img")
            it["targetExists"] = False if gpt else None
            it["targetCap"] = 0
        elif rerr:
            blocked.append(rerr)
            it["targetExists"] = None
            it["targetCap"] = 0
        elif it.get("parttype"):
            cap = int(capmap.get(it["parttype"]) or 0)
            it["targetExists"] = None
            it["targetCap"] = cap
            if raw_size > cap:
                blocked.append("镜像 %s 超过 %s 引导区容量 %s"
                               % (_hsize(raw_size), it["parttype"], _hsize(cap)))
        elif gpt:
            part = gpt.get(name)
            cap = int((part or {}).get("size_int") or 0)
            it["targetExists"] = bool(part)
            it["targetCap"] = cap
            if not part:
                blocked.append("设备 GPT 里没有分区 %s" % name)
            elif cap and raw_size > cap:
                blocked.append("镜像 %s 大于设备分区容量 %s（%s）"
                               % (_hsize(raw_size), _hsize(cap), name))
        else:
            it["targetExists"] = None
            it["targetCap"] = 0
        it["blocked"] = "；".join(blocked)
    return items


def _fw_scan(source, params=None):
    params = params or {}
    pkg, perr = _fw_pkg_from_source(source)
    if perr:
        return {"ok": False, "error": perr}
    storage, ssrc = _fw_storage(params)
    try:
        items, warns = _fw.build_plan(pkg, storage)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    for it in items:
        it["sizeText"] = _hsize(it.get("size") or 0)
    gpt = {}
    if _sess is not None:
        try:
            gpt = {p["name"]: p for p in _ensure_parts()}
        except Exception:
            gpt = {}
    bs = _boot_sizes_meta()
    _fw_probe_items(items, gpt, bs)
    counts = {
        "total": len(items),
        "selected": sum(1 for it in items if it.get("selected")),
        "danger": sum(1 for it in items if it.get("danger")),
        "sparse": sum(1 for it in items if it.get("sparse")),
        "preloader": sum(1 for it in items if it.get("parttype")),
        "needsSynth": sum(1 for it in items if it.get("needsSynth")),
        "blocked": sum(1 for it in items if it.get("blocked")),
    }
    return {"ok": True, "kind": "scatter", "source": source, "pkg": pkg,
            "scatter": _fw.find_scatter(pkg) or "", "storage": storage,
            "storageSource": ssrc, "items": items, "warnings": warns, "counts": counts,
            "gptReady": bool(gpt), "connected": _sess is not None,
            "boot1Cap": bs["boot1"], "boot2Cap": bs["boot2"],
            "boot1Source": bs["boot1_source"], "boot2Source": bs["boot2_source"]}


def method_firmware_scan(params):
    """解析 scatter 固件包（目录 / scatter 文件）；OTA ZIP 只判断是否含 payload.bin 并转 payload 直刷。"""
    source = str(params.get("source") or params.get("path") or "").strip()
    if source.lower().endswith(".zip"):
        if not os.path.isfile(source):
            return {"ok": False, "error": "ZIP 不存在：%s" % source}
        try:
            has = _fw.zip_has_payload(source)
        except Exception as e:
            return {"ok": False, "error": "读取 ZIP 失败：%s" % e}
        if not has:
            return {"ok": False, "error": "这个 ZIP 里没有 payload.bin。本工具不解压 scatter-in-zip；"
                                          "请先自行解压，再选择含 IMAGES/scatter*.xml 的固件包目录"}
        return {"ok": True, "kind": "payload", "source": source, "zip": True,
                "message": "检测到含 payload.bin 的 OTA ZIP → 转入 payload 直刷流程（需连接设备映射目标槽）"}
    return _fw_scan(source, params)


def _fw_static_errors(selected, gpt, capmap):
    """不展开 sparse 前的硬校验：super 已合成 / 镜像存在 / 目标存在 / 容量。"""
    errs = []
    for it in selected:
        name = it["name"]
        if it.get("needsSynth"):
            errs.append("super 尚未合成：请先在「super 重组」页生成 IMAGES/super.img")
            continue
        raw_size, rerr = _fw_raw_size(it)
        if rerr:
            errs.append(rerr)
            continue
        if it.get("parttype"):
            cap = int(capmap.get(it["parttype"]) or 0)
            if raw_size > cap:
                errs.append("%s 镜像（%d 字节）超过引导区容量（%d 字节，%s）；已拒绝"
                            % (name, raw_size, cap,
                               "DA 上报" if capmap.get(it["parttype"] + "_source") == "da" else "默认 4MB"))
        else:
            part = gpt.get(name)
            if not part:
                errs.append("设备 GPT 里没有分区 %s（请确认固件包与设备匹配）" % name)
                continue
            cap = int(part.get("size_int") or 0)
            if cap and raw_size > cap:
                errs.append("%s 镜像（%d 字节）大于设备分区容量（%d 字节）；已拒绝" % (name, raw_size, cap))
    return errs


def method_firmware_flash(params):
    """按 scatter 固件包刷写：选中的分区 →（sparse 展开）→ preflight → 逐条 w / wo --parttype。

    服务端重新解析固件包（不信任客户端传来的大小 / 路径 / 危险标识）；preflight 失败
    不写任何分区；解包/展开临时目录在 finally 清理；失败即停、已写的不回滚。
    """
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    source = str(params.get("source") or params.get("path") or "").strip()
    if source.lower().endswith(".zip"):
        return {"ok": False, "error": "OTA ZIP 请走 payload 直刷流程（本接口只处理 scatter 固件包）"}
    pkg, perr = _fw_pkg_from_source(source)
    if perr:
        return {"ok": False, "error": perr}
    storage, ssrc = _fw_storage(params)
    try:
        items, warns = _fw.build_plan(pkg, storage)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    by_name = {it["name"]: it for it in items}
    names = [str(n) for n in (params.get("names") or []) if str(n)]
    if not names:
        return {"ok": False, "error": "没有选中任何分区"}
    dups = sorted({n for n in names if names.count(n) > 1})
    if dups:
        return {"ok": False, "error": "重复分区：" + "、".join(dups)}
    unknown = [n for n in names if n not in by_name]
    if unknown:
        return {"ok": False, "error": "固件包清单里没有这些分区：" + "、".join(unknown)}
    gpt = {p["name"]: p for p in _ensure_parts()}
    if not gpt:
        return {"ok": False, "error": "没读到设备 GPT 分区表（请先连接并刷新 printgpt）"}
    selected = [by_name[n] for n in names]
    capmap = _boot_sizes_meta()
    pre_errors = _fw_static_errors(selected, gpt, capmap)
    if pre_errors:
        log("[fw] ✗ 刷写前预检未通过：" + "；".join(pre_errors[:4]))
        return {"ok": False, "preflightFailed": True,
                "error": "刷写前预检未通过：" + "；".join(pre_errors[:6]),
                "errors": pre_errors, "warnings": warns, "cleaned": True}

    tmp_dir, expanded = None, {}
    try:
        sparse_items = [it for it in selected if it.get("sparse")]
        if sparse_items:
            tmp_dir = tempfile.mkdtemp(prefix="fw_", dir=_tmpdir("tmp"))
            for it in sparse_items:
                dst = os.path.join(tmp_dir, it["name"] + ".raw")
                log("[fw] sparse 展开 %s → raw …" % it["name"])
                _sparse_expand(it["image"], dst)
                expanded[it["name"]] = dst
        errors, warns2 = _fw.preflight(items, names, expanded=expanded, boot_sizes=capmap)
        # 展开后按设备 GPT 实际容量再核对一遍（scatter 的 partition_size 可能不准确）
        for it in selected:
            if it.get("parttype"):
                continue
            part = gpt.get(it["name"])
            if not part:
                continue
            cap = int(part.get("size_int") or 0)
            img = expanded.get(it["name"]) or it.get("image") or ""
            if cap and img and os.path.isfile(img) and os.path.getsize(img) > cap:
                msg = "%s 镜像（%d 字节）大于设备分区容量（%d 字节）" % (
                    it["name"], os.path.getsize(img), cap)
                if msg not in errors:
                    errors.append(msg)
        if errors:
            log("[fw] ✗ preflight 未通过：" + "；".join(errors[:4]))
            return {"ok": False, "preflightFailed": True,
                    "error": "刷写前预检未通过：" + "；".join(errors[:6]),
                    "errors": errors, "warnings": warns2, "cleaned": True}
        for w in warns2:
            log("[fw] 提示：%s" % w)
        steps = _fw.build_commands(items, names, expanded=expanded)
        if not steps:
            return {"ok": False, "error": "没有可执行的刷写步骤", "cleaned": True}
        log("[fw] 开始刷写 %d 个分区（%s，存储 %s，来源 %s）"
            % (len(steps), "、".join(it["name"] for it in selected), storage.upper(), ssrc))
        done, failed, results = 0, None, []
        timeout = params.get("timeout", 3600) or 3600
        for i, st in enumerate(steps, 1):
            args = st["args"]
            log("[fw] %d/%d %s %s" % (i, len(steps), args[0], " ".join(args[1:4])))
            rc, text = _call_cmd(shlex.join(args), timeout=timeout)
            bad = _bad(rc, text)
            results.append({"i": i, "name": st["name"], "target": st["target"],
                            "ok": not bad, "rc": rc, "size": st["size"],
                            "text": (text or "").strip()[-300:]})
            if bad:
                failed = {"i": i, "name": st["name"], "target": st["target"], "rc": rc,
                          "text": (text or "").strip()[-200:]}
                log("[fw] ✗ %s 失败 rc=%s → 停止（后续不写）" % (st["name"], rc))
                break
            done += 1
            log("[fw] ✓ %s ← %s" % (st["target"], st["name"]))
        ret = {"ok": failed is None and done == len(steps), "done": done,
               "total": len(steps), "failed": failed, "results": results,
               "steps": [{"name": s["name"], "target": s["target"], "args": s["args"]} for s in steps],
               "targets": {s["name"]: s["target"] for s in steps},
               "preflight": {"errors": [], "warnings": warns2},
               "cleaned": True, "storage": storage, "expanded": len(expanded)}
        if failed:
            ret["error"] = "%s 失败 rc=%s：%s" % (failed["name"], failed["rc"], failed["text"])
        return ret
    except Exception as e:
        log("[fw] ✗ 刷写流程异常：%s" % e)
        return {"ok": False, "error": "固件包刷写失败：%s" % e, "cleaned": True}
    finally:
        if tmp_dir and not params.get("keep"):
            try:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except Exception:
                pass


# ------------------------------------------------- fix 29：自定义绝对地址读写
def _raw_prepare(params):
    """校验 rawaddr 参数并生成计划 → (result, error)。"""
    unit = str(params.get("unit") or "USER").upper()
    write = str(params.get("mode") or "").lower() in ("write", "wo") or bool(params.get("write"))
    pt = _raw.UNITS.get(unit)
    region_size, cap_src = (0, "")
    if pt:
        region_size, cap_src = _boot_region_cap(pt)
    try:
        plan = _raw.prepare(unit, params.get("start"), params.get("size"),
                            params.get("file") or "", write=write,
                            region_size=region_size)
    except Exception as e:
        return None, str(e)
    plan["write"] = write
    plan["regionSize"] = region_size
    plan["regionSource"] = cap_src
    plan["capacityText"] = _hsize(region_size) if region_size else ""
    return plan, ""


def method_rawaddr_plan(params):
    """自定义绝对地址读写：校验 + 生成 ro/wo 命令（不执行）。"""
    plan, err = _raw_prepare(params or {})
    if err:
        return {"ok": False, "error": err}
    return {"ok": True, "plan": plan, "desc": plan["desc"], "args": plan["args"],
            "large": plan["large"], "softLimit": plan["softLimit"],
            "capacity": plan["regionSize"], "capacitySource": plan["regionSource"],
            "capacityText": plan["capacityText"], "write": plan["write"],
            "unit": plan["unit"], "parttype": plan["parttype"]}


def method_rawaddr_run(params):
    """执行一条自定义绝对地址 ro/wo（服务端重新校验，失败不写）。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    plan, err = _raw_prepare(params or {})
    if err:
        return {"ok": False, "error": err}
    unit, write = plan["unit"], plan["write"]
    log("[rawaddr] %s → %s" % (plan["desc"], plan["file"]))
    res = _run(plan["args"], timeout=params.get("timeout", 3600) or 3600)
    ok = bool(res.get("ok"))
    err2 = ""
    if ok and not write and (not os.path.isfile(plan["file"]) or os.path.getsize(plan["file"]) <= 0):
        ok, err2 = False, "读取结束但未生成有效文件：%s" % plan["file"]
    if ok:
        log("[rawaddr] ✓ %s %s → %s" % ("写入" if write else "读取", plan["desc"], plan["file"]))
    else:
        err2 = err2 or ("rc=%s：%s" % (res.get("rc"), (res.get("text") or "").strip()[-200:]))
        log("[rawaddr] ✗ %s 失败：%s" % (plan["desc"], err2))
    return {"ok": ok, "write": write, "unit": unit, "parttype": plan["parttype"],
            "desc": plan["desc"], "file": plan["file"], "size": plan["size"],
            "capacity": plan["regionSize"], "capacitySource": plan["regionSource"],
            "rc": res.get("rc"), "text": (res.get("text") or "")[-4000:],
            "error": "" if ok else err2}


# ----------------------------------------------------------------------- LK
def method_lk_analyze(params):
    path = params.get("path") or ""
    if not os.path.isfile(path):
        return {"ok": False, "error": "文件不存在: %s" % path}
    try:
        mod = bridge_env.offline()
        return mod.lk_analyze(path)
    except Exception as e:
        return {"ok": False, "error": str(e)}


def method_lk_patch(params):
    path = params.get("path") or ""
    if not os.path.isfile(path):
        return {"ok": False, "error": "文件不存在: %s" % path}
    try:
        mod = bridge_env.offline()
        return mod.lk_patch(path, cats=int(params.get("cats") or 15),
                            out_path=params.get("out") or None)
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ------------------------------------------------------------- tools / misc
_RESTART = {
    "system": ["reset"],
    "fastboot": ["meta", "FASTBOOT"],
    "factfact": ["meta", "FACTFACT"],
    "metameta": ["meta", "METAMETA"],
    "factorym": ["meta", "FACTORYM"],
    "advemeta": ["meta", "ADVEMETA"],
    "at+nboot": ["meta", "AT+NBOOT"],
    "meta2": ["meta2"],
}


_RESTART_DEFAULT_TIMEOUT = {"system": 25}


def _restart_execute(target, argv, timeout=60.0, probe_fn=None, grace=None):
    """fix 30：独立的「重启 / 切模式」执行 + 判定（不套普通命令的 _bad 规则）。

    流程：先拍下载口快照并在后台监控（观察重启前端口是否从 USB/COM 消失）→ 向常驻
    引擎发复位/切模式命令 → 按三类独立证据裁决（引擎确认标记 / 设备端口掉线 / 引擎 rc=0）。
    判成功才释放会话与缓存；失败保留会话并返回明确原因（设备仍在线 / 超时）。
    """
    global _sess, _parts, _gpt_total, _super_lp, _last_gpt
    t0 = time.time()
    if _sess is None:
        return {"ok": False, "error": "not connected", "target": target, "rebooted": False}
    log("[restart] %s → 发送 %s（独立判定：复位确认 / 设备端口掉线）"
        % (target, " ".join(str(a) for a in argv)))
    hint = dict(_det_port) if _det_port else None
    if probe_fn is None:
        probe_fn = lambda: _rs.snapshot(hint)  # noqa: E731
    mon = _rs.PortMonitor(probe_fn)
    try:
        mon.start()
    except Exception as e:
        mon = None
        log("[restart] 端口探测不可用（降级为只看引擎证据）：%s" % e)
    before_n = 0
    if mon is not None:
        try:
            before_n = len((mon.before or {}).get("keys") or [])
        except Exception:
            before_n = 0
        if not before_n:
            log("[restart] 端口探测未发现下载口（降级：仅凭引擎证据判定）")
    launched = False
    rc, timed_out, text = 1, False, ""
    try:
        cmdline = shlex.join([str(a) for a in argv])
        launched = True
        r = _sess.run_cmd(cmdline, timeout=float(timeout))
        if isinstance(r, tuple) and len(r) >= 3:
            rc, text, timed_out = r[0], r[1], bool(r[2])
        elif isinstance(r, tuple) and len(r) == 2:
            rc, text = r[0], r[1]
        else:
            rc, text = 1, str(r)
    except Exception as e:
        rc, text, timed_out = 1, str(e), False
    try:
        rc = int(rc)
    except Exception:
        rc = 1
    text = str(text or "")
    # 引擎已明确确认 / 干净地 rc=0 → 不必再等；否则给设备最多 6 秒从总线上掉线
    if grace is None:
        grace = _rs.GRACE
    wait_s = grace if (_rs.wait_for_detach(text, rc, timed_out) and before_n > 0) else 0.0
    if mon is not None:
        try:
            ev = mon.finish(wait_s)
        except Exception as e:
            ev = {"before": [], "after": [], "beforeCount": 0, "afterCount": 0,
                  "detached": False, "detachMs": None, "probeSupported": False, "error": str(e)}
    else:
        ev = {"before": [], "after": [], "beforeCount": 0, "afterCount": 0,
              "detached": False, "detachMs": None, "probeSupported": False}
    verdict = _rs.judge(rc=rc, text=text, timed_out=timed_out,
                        detached=bool(ev.get("detached")), launched=launched)
    elapsed = round(time.time() - t0, 2)
    out = {"target": target, "ok": bool(verdict.get("ok")), "rebooted": bool(verdict.get("ok")),
           "evidence": verdict.get("evidence") or "", "verdict": verdict.get("verdict") or "",
           "detail": _rs._last_error_line(text) if verdict.get("evidence") == "device-detached" else "",
           "rc": rc, "timedOut": bool(timed_out), "text": text[-4000:],
           "probe": ev, "elapsed": elapsed, "argv": [str(a) for a in argv]}
    if not verdict.get("ok"):
        out["error"] = verdict.get("error") or "重启未确认"
        log("[restart] ✗ %s 未确认重启：%s（端口 %s→%s）"
            % (target, out["error"], ev.get("beforeCount"), ev.get("afterCount")))
        return out
    try:
        if _sess is not None:
            _sess.kill() if hasattr(_sess, "kill") else _sess.close()
    except Exception:
        pass
    _sess = None
    _parts, _gpt_total, _super_lp = [], None, None
    _reset_detection()
    _last_gpt = ""
    _state["connected"] = False
    out["disconnected"] = True
    out.pop("error", None)
    if ev.get("detached"):
        extra = "设备已从 USB/COM 掉线"
        port_txt = " · 端口 %s→%s" % (ev.get("beforeCount"), ev.get("afterCount"))
    elif verdict.get("evidence") == "engine-ack":
        extra = "引擎已确认复位指令发出"
        port_txt = ""
    else:
        extra = "引擎返回成功"
        port_txt = ""
    log("[restart] ✓ %s · %s%s · 用时 %.2fs · 会话已释放" % (target, extra, port_txt, elapsed))
    return out


def method_restart(params):
    """重启 / 切模式：走独立判定（_restart_execute），成功后会话释放、前端回未连接。"""
    t = str(params.get("target") or "").lower()
    argv = _RESTART.get(t)
    if not argv:
        return {"ok": False, "error": "unknown restart target: %s" % t}
    if _sess is None:
        return {"ok": False, "error": "not connected", "target": t, "rebooted": False}
    timeout = params.get("timeout")
    if timeout is None:
        timeout = _RESTART_DEFAULT_TIMEOUT.get(t, 90)
    return _restart_execute(t, argv, timeout=timeout)


def method_set_slot(params):
    """A/B 槽位：读 misc → 把 0x800 的 slot_suffix 写成 _a / _b → 写回 misc。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    raw = str(params.get("slot") or "").lower().lstrip("_")
    if raw not in ("a", "b"):
        return {"ok": False, "error": "slot 必须是 a 或 b"}
    suffix = ("_" + raw).encode("ascii")
    tmp = os.path.join(_tmpdir(), "misc_slot.bin")
    rc, text = _call_cmd(shlex.join(["r", "misc", tmp]), timeout=300)
    if _bad(rc, text) or not os.path.isfile(tmp):
        return {"ok": False, "error": "读取 misc 失败（rc=%s）：%s" % (rc, (text or "").strip()[-160:])}
    try:
        data = bytearray(open(tmp, "rb").read())
        if len(data) < 0x820:
            data.extend(b"\x00" * (0x820 - len(data)))
        data[0x800:0x820] = b"\x00" * 32
        data[0x800:0x800 + len(suffix)] = suffix
        open(tmp, "wb").write(data)
    except Exception as e:
        return {"ok": False, "error": "修改 misc 失败：%s" % e}
    rc, text = _call_cmd(shlex.join(["w", "misc", tmp]), timeout=300)
    ok = not _bad(rc, text)
    log("[slot] 写 misc 0x800 → %s：%s" % (suffix.decode(), "成功" if ok else "失败"))
    return {"ok": ok, "slot": suffix.decode(), "rc": rc, "text": (text or "")[-2000:],
            "error": "" if ok else "写 misc 失败（rc=%s）" % rc}


# ------------------------------------------------------------ fastboot / adb
def _adb_exe():
    """ADB 可执行文件：与 fastboot 同目录（旧 repo tools/platform-tools/adb.exe），否则退回 PATH。"""
    try:
        er, _sm, _gi = bridge_env.old_backend()
        fb = str(getattr(er, "FASTBOOT_EXE", "") or "")
        if fb:
            p = os.path.join(os.path.dirname(fb), "adb.exe")
            if os.path.isfile(p):
                return p
    except Exception:
        pass
    p = os.path.join(OLD, "tools", "platform-tools", "adb.exe")
    return p if os.path.isfile(p) else "adb"


def _run_quiet(argv, timeout):
    try:
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000    # CREATE_NO_WINDOW
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, **kw)
        return r.returncode, ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return -9, "timeout"
    except Exception as e:                      # noqa: BLE001
        return -1, str(e)


_ADB_LOCK = threading.Lock()


def _adb_devices(timeout=1.3):
    """adb devices → [(serial, state)]；state: device / unauthorized / offline / recovery …

    注意：adb server 冷启动实测要 ~5.4s，预热后 ~22ms —— 所以默认超时给 8s（detect 用），
    并且 web_server 启动时会后台 warm_adb() 预热。
    """
    if os.environ.get("MTKDL_NO_ADB") == "1":
        return [], -1, "MTKDL_NO_ADB"
    exe = _adb_exe()
    if exe != "adb" and not os.path.isfile(exe):
        return [], -1, "找不到 adb.exe"
    with _ADB_LOCK:
        rc, out = _run_quiet([exe, "devices"], timeout)
    devs = []
    for line in (out or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices", "*", "adb server", "adb: ")):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] in ("device", "unauthorized", "offline", "recovery", "sideload", "bootloader"):
            devs.append({"serial": parts[0], "state": parts[1]})
    return devs, rc, out


def warm_adb(timeout=10.0):
    """预热 adb server（冷启动 ~5.4s，预热后 devices ~22ms）。web_server 启动时后台调一次。"""
    if os.environ.get("MTKDL_NO_ADB") == "1":
        return {"ok": False, "error": "MTKDL_NO_ADB"}
    devs, rc, out = _adb_devices(timeout)
    return {"ok": rc == 0 or bool(devs), "adb": devs, "rc": rc, "text": (out or "")[-200:]}


def method_fastboot(params):
    """fastboot devices / reboot / detect（并行查 fastboot+adb） / adb_reboot（adb reboot 普通重启）。

    MTK 进深刷不是靠 EDL 命令：弹窗只发普通重启（adb reboot / fastboot reboot），
    用户在黑屏/5 秒后手动按住 音量上+音量下（或 +电源键）进 Preloader / BROM。
    所有结果按真实输出判定 —— 超时 / 失败不再当成功。
    """
    try:
        er, _sm, _gi = bridge_env.old_backend()
        act = params.get("action") or "devices"
        fb = str(getattr(er, "FASTBOOT_EXE", "") or "")

        if act == "detect":
            # 「一定要快」：fastboot devices + adb devices 并行；adb 常驻预热后 ~30~50ms。
            # 但 adb server 冷启动实测 ~5.4s → adb 超时给 8s（超时会带 adbTimedOut 让 UI 提示再点一次），
            # 不会像 1.3s 那样把「其实有 ADB 设备」误判成没有。
            t0 = time.time()
            box = {"fb": [], "adb": ([], -1, "")}

            def _do_fb():
                if os.environ.get("MTKDL_NO_FASTBOOT") == "1":   # 测试隔离：别去碰本机真实 fastboot 设备
                    box["fb"] = []
                    return
                try:
                    box["fb"] = er.fastboot_devices(timeout=float(params.get("fb_timeout", 1.2))) or []
                except Exception:
                    box["fb"] = []

            def _do_adb():
                try:
                    box["adb"] = _adb_devices(float(params.get("adb_timeout", 8.0)))
                except Exception as e:          # noqa: BLE001
                    box["adb"] = ([], -1, str(e))

            th1 = threading.Thread(target=_do_fb, daemon=True)
            th2 = threading.Thread(target=_do_adb, daemon=True)
            th1.start(); th2.start()
            th1.join(2.0); th2.join(8.5)
            adb_info = box.get("adb") or ([], -1, "")
            fbs = list(box.get("fb") or [])
            adbs = list(adb_info[0] or [])
            return {"ok": True, "fastboot": fbs, "adb": adbs, "found": bool(fbs or adbs),
                    "adbTimedOut": adb_info[1] == -9,
                    "ms": int((time.time() - t0) * 1000),
                    "fastbootExe": fb, "adbExe": _adb_exe()}

        if act == "adb_reboot":
            # ADB 在线（系统已开机）→ 只发普通 adb reboot；进深刷靠用户黑屏后手动按住音量上下键
            serial = str(params.get("serial") or "")
            devs, _rc, _out = _adb_devices(float(params.get("probe_timeout", 1.3)))
            if not devs:
                return {"ok": False, "error": "没有检测到 ADB 设备（可能已经重启 / 拔线了）"}
            target = None
            if serial:
                target = next((d for d in devs if d["serial"] == serial), None)
                if target is None:
                    return {"ok": False, "error": "ADB 设备不在线：%s" % serial}
            else:
                cand = [d for d in devs if d["state"] == "device"]
                if len(cand) != 1:
                    return {"ok": False, "error": "ADB 设备不唯一（%d 个已授权），请指定序列号" % len(cand)}
                target = cand[0]
            if target["state"] == "unauthorized":
                return {"ok": False, "serial": target["serial"],
                        "error": "ADB 未授权：请在手机上点「允许 USB 调试」后重新检测"}
            if target["state"] != "device":
                return {"ok": False, "serial": target["serial"],
                        "error": "ADB 状态是 %s，不能执行 adb reboot" % target["state"]}
            exe = _adb_exe()
            rc, out = _run_quiet([exe, "-s", target["serial"], "reboot"],
                                 timeout=float(params.get("timeout", 5.0)))
            low = (out or "").lower()
            bad = rc != 0 or any(x in low for x in ("error:", "failed", "unauthorized", "no devices", "not found"))
            if bad:
                return {"ok": False, "serial": target["serial"], "text": (out or "")[-400:],
                        "error": "adb reboot 失败：" + ((out or "")[-300:] or "rc=%s" % rc)}
            return {"ok": True, "serial": target["serial"], "mode": "adb", "text": (out or "")[-400:]}

        if fb and not os.path.exists(fb):
            return {"ok": False, "error": "找不到 fastboot.exe：%s" % fb}
        _no_fb = os.environ.get("MTKDL_NO_FASTBOOT") == "1"   # 测试隔离：绝不碰本机真实 fastboot 设备
        if act == "devices":
            if _no_fb:
                return {"ok": True, "devices": [], "text": ""}
            devs = er.fastboot_devices(timeout=params.get("timeout", 2.0))
            return {"ok": True, "devices": devs, "text": "\n".join(devs)}
        if act == "reboot":
            if _no_fb:
                return {"ok": False, "text": "", "error": "fastboot reboot 失败：没有输出（设备不在 fastboot？）"}
            out = str(er.fastboot_reboot(timeout=params.get("timeout", 6.0)) or "").strip()
            low = out.lower()
            bad = (not out) or ("失败" in out) or ("timed out" in low) or ("error" in low) \
                or ("failed" in low) or ("< waiting for any device >" in low)
            if bad:
                return {"ok": False, "text": out,
                        "error": "fastboot reboot 失败：" + (out[-300:] if out else "没有输出（设备不在 fastboot？）")}
            return {"ok": True, "text": out}
        return {"ok": False, "error": "unknown fastboot action"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def method_catalog(_params):
    try:
        if OLD not in sys.path:
            sys.path.insert(0, OLD)
        cat = __import__("app.backend.catalog", fromlist=["FEATURES"])
        return {"ok": True, "categories": cat.CATEGORIES, "features": cat.FEATURES,
                "count": len(cat.FEATURES)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _settings_path():
    return os.path.join(DATA, "settings.json")


def method_settings_get(_params):
    try:
        s = json.load(open(_settings_path(), encoding="utf-8"))
        if not isinstance(s, dict):
            s = {}
    except Exception:
        s = {}
    return {"ok": True, "settings": s}


def method_settings_set(params):
    try:
        incoming = params.get("settings") or {}
        if not isinstance(incoming, dict):
            return {"ok": False, "error": "settings 必须是 JSON 对象"}
        cur = method_settings_get({}).get("settings", {})
        cur.update(incoming)
        os.makedirs(DATA, exist_ok=True)
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=1)
        return {"ok": True, "settings": cur}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _update_source(params):
    src = (params or {}).get("source")
    if src is not None and str(src).strip():
        return str(src).strip()
    try:
        s = method_settings_get({}).get("settings", {}) or {}
        v = str(s.get("updateSource") or "").strip()
        if v:
            return v
    except Exception:
        pass
    return _upd.DEFAULT_SOURCE


def method_update_check(params):
    """检查更新：默认 GitHub Release（旧产品 Release 自动忽略）；只返回信息，不下载。"""
    src = _update_source(params)
    try:
        res = _upd.check_update(src)
    except Exception as e:
        return {"ok": False, "error": "检查更新失败：" + str(e)}
    if isinstance(res, dict):
        if res.get("ok") and res.get("available"):
            log("[update] 发现新版本 v%s（当前 v%s）" % (res.get("latest"), res.get("current")))
        elif res.get("ok"):
            log("[update] 当前已是最新版本 v%s" % res.get("current"))
        else:
            log("[update] 检查更新失败：" + str(res.get("error") or ""))
    return res


def method_update_download(params):
    """下载更新 Setup 到临时目录并校验 SHA256；随后由设置页调用宿主启动后台 /UPDATE。"""
    src = _update_source(params)
    last_logged = -1

    def _prog(pct, got, total):
        nonlocal last_logged
        if pct == last_logged:
            return
        last_logged = pct
        if total:
            log("[update] 下载进度 %d%%（%.1f / %.1f MB）" % (pct, got / 1048576.0, total / 1048576.0))
        else:
            log("[update] 下载进度 %d%%（%.1f MB）" % (pct, got / 1048576.0))

    try:
        res = _upd.download_update(src, progress=_prog)
    except Exception as e:
        return {"ok": False, "error": "下载更新包失败：" + str(e)}
    if isinstance(res, dict):
        if res.get("ok"):
            log("[update] 下载并校验通过：v%s · SHA256 %s · %s" % (
                res.get("version"), res.get("sha256"), res.get("setup_path")))
        else:
            log("[update] 下载失败：" + str(res.get("error") or ""))
    return res


def method_perf_status(params):
    """fix 23：实时性能快照 + 自适应档位。params.mode = auto|boost|balanced|eco。"""
    m = str(params.get("mode") or "").strip().lower()
    if m in ("auto", "boost", "balanced", "eco"):
        _perf.set_mode(m)
    return _perf.status()


def method_methods(_params):
    """自描述：所有已注册的 JSON-RPC 方法名（深度测试用来核对覆盖率）。"""
    return {"ok": True, "methods": sorted(METHODS.keys()), "count": len(METHODS)}



# ============================================================ fix 27：自检 / 增强 / sparse / URL
_SPARSE_MAGIC = 0xED26FF3A
_SPARSE_CHUNK_RAW = 0xCAC1
_SPARSE_CHUNK_FILL = 0xCAC2
_SPARSE_CHUNK_DONT_CARE = 0xCAC3
_SPARSE_CHUNK_CRC32 = 0xCAC4


def _is_sparse_file(path):
    """Android sparse image 魔数 0xED26FF3A 判定。"""
    try:
        with open(path, "rb") as f:
            return struct.unpack("<I", f.read(4))[0] == _SPARSE_MAGIC
    except Exception:
        return False


def _sparse_head(path):
    """读 sparse 头 → dict 或 None。"""
    try:
        with open(path, "rb") as f:
            b = f.read(28)
        if len(b) < 28:
            return None
        magic, major, minor, fhs, chs, blk, tblk, tch, csum = struct.unpack("<IHHHHIIII", b)
        if magic != _SPARSE_MAGIC or blk <= 0:
            return None
        return {"major": major, "minor": minor, "file_hdr_sz": fhs, "chunk_hdr_sz": chs,
                "blk": blk, "total_blks": tblk, "total_chunks": tch, "checksum": csum,
                "raw_size": blk * tblk}
    except Exception:
        return None


def _sparse_expand(src, dst):
    """Android sparse → raw。失败抛 ValueError。"""
    h = _sparse_head(src)
    if not h:
        raise ValueError("不是 sparse 镜像（magic 不符）")
    blk = h["blk"]
    with open(src, "rb") as f, open(dst, "wb") as o:
        f.seek(h["file_hdr_sz"] or 28)
        written = 0
        for _ in range(h["total_chunks"]):
            hdr = f.read(12)
            if len(hdr) < 12:
                raise ValueError("sparse chunk 头不完整")
            ctype, _rsv, csz, tsz = struct.unpack("<HHII", hdr)
            body = tsz - 12
            if body < 0:
                raise ValueError("sparse chunk 长度非法")
            if ctype == _SPARSE_CHUNK_RAW:
                need = csz * blk
                left = need
                while left > 0:
                    b = f.read(min(1 << 20, left))
                    if not b:
                        raise ValueError("sparse RAW 数据提前结束")
                    o.write(b); left -= len(b); written += len(b)
                if body > need:
                    f.read(body - need)
            elif ctype == _SPARSE_CHUNK_FILL:
                pat = f.read(4)
                if len(pat) < 4:
                    raise ValueError("sparse FILL 数据不完整")
                need = csz * blk
                unit = (pat * ((min(need, 1 << 20) + 3) // 4))
                chunk = unit[:min(need, 1 << 20)]
                left = need
                while left > 0:
                    n = min(len(chunk), left)
                    o.write(chunk[:n]); left -= n; written += n
                if body > 4:
                    f.read(body - 4)
            elif ctype == _SPARSE_CHUNK_DONT_CARE:
                left = csz * blk
                z = b"\0" * min(left, 1 << 20)
                while left > 0:
                    n = min(len(z), left)
                    o.write(z[:n]); left -= n; written += n
                if body > 0:
                    f.read(body)
            elif ctype == _SPARSE_CHUNK_CRC32:
                f.read(body)
            else:
                raise ValueError("未知 sparse chunk 类型 0x%X" % ctype)
        o.truncate(written)
    return {"ok": True, "out": dst, "size": written, "blocks": h["total_blks"]}


def _download_url(url, prefix="payload", headers=None):
    """http(s) 文件下载到 data/tmp（缓存按 URL + 请求头哈希）。返回本地路径；失败抛异常。

    自定义请求头用于鉴权直链；只进本地缓存键与本次请求，不写日志。
    """
    import urllib.request
    import hashlib as _hl
    tmp = _tmpdir()
    ext = ".zip" if url.lower().split("?")[0].endswith(".zip") else ".bin"
    req_headers = {"User-Agent": "MTKPreloaderTools/15.1"}
    for k, v in (headers or {}).items():
        req_headers[str(k)] = str(v)
    cache_src = url + "\n" + json.dumps(req_headers, sort_keys=True, ensure_ascii=False)
    dst = os.path.join(tmp, prefix + "_" + _hl.sha1(cache_src.encode("utf-8")).hexdigest()[:12] + ext)
    if os.path.isfile(dst) and os.path.getsize(dst) > 0:
        return dst
    log("[payload] 下载 %s …%s" % (url, ("（自定义请求头 %d 个）" % len(headers)) if headers else ""))
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=60) as r, open(dst + ".part", "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(dst + ".part", dst)
    log("[payload] 下载完成 → %s (%s)" % (dst, _hsize(os.path.getsize(dst))))
    return dst


def _resolve_payload_path(raw, headers=None):
    """payload 路径：本地文件 或 http(s) URL。返回 (本地路径, 错误)。"""
    raw = str(raw or "").strip()
    if re.match(r"^https?://", raw, re.I):
        try:
            return _download_url(raw, headers=headers or {}), ""
        except Exception as e:
            return "", "URL 下载失败：%s" % e
    if not os.path.isfile(raw):
        return "", "文件不存在: %s" % raw
    return raw, ""


# ---- 工具 16 项：全部自检元数据 --------------------------------------------------
_TOOLS_META = [
    ("erase", "擦除分区", True, "high", "e 分区名；这台 DA 的 erase 常回 xread: Wrong length"),
    ("factory", "恢复出厂设置", True, "high", "清 userdata / metadata；本机 DA 不支持 erase 时引导走 Recovery"),
    ("restart", "重启设备", True, "low", "reset；重启后会话释放，需要重连"),
    ("slot", "A/B 槽位", True, "mid", "读写 misc 0x800 的 slot_suffix（_a/_b）"),
    ("vbmeta", "vbmeta 修补", True, "mid", "da vbmeta 0..3 改 verity / verification 标志"),
    ("frp", "清除 FRP", True, "mid", "e frp；本机 DA 可能失败"),
    ("bl", "BL 解锁 / 上锁", True, "high", "da seccfg unlock/lock；有变砖风险"),
    ("rpmb", "RPMB 读 / 写 / 擦", True, "mid", "da rpmb r/w/e；RPMB key 错误会失败"),
    ("preloader", "Preloader 读 / 写 / 擦", True, "high", "r / w / e preloader；写错可能变砖"),
    ("brom", "导出 BROM", True, "low", "da dumpbrom"),
    ("keys", "生成密钥", True, "low", "da generatekeys"),
    ("address", "自定义地址读写", True, "high", "USER / BOOT_1 / BOOT_2；ro / wo 偏移+长度；boot 区按 DA 容量校验"),
    ("poke", "内存读写 da poke", True, "high", "da peek / poke 读写 DA 内存（调试）"),
    ("superout", "super 解包", False, "low", "本地解析 super.img 的 LP metadata"),
    ("superpack", "super 打包", False, "low", "跳「super 重组」页按 super_def.json 本地合成"),
    ("printgpt", "读取分区信息", True, "low", "printgpt → 分区表"),
]


def method_tools_check(_params):
    """工具页 16 项全部自检：每项 → 就绪 / 需连接 / 不可用，附风险与提示。
    深一层：检查 helper（payload / lk / superpack）是否可用；已连接时检查分区表是否已读。"""
    conn = bool(_state.get("connected"))
    try:
        av = bridge_env.offline().available()
    except Exception:
        av = {}
    parts_ready = bool(_parts)
    items = []
    for key, name, needs, risk, note in _TOOLS_META:
        state = "ready"
        hint = note
        if needs and not conn:
            state = "need_connection"
        if key in ("superout", "superpack") and not av.get("superpack", True):
            state = "unavailable"
            hint = "super 打包组件不可用（oplus_super_packer / lpmake）"
        if key == "superout" and not av.get("superpack", True):
            state = "unavailable"
        if key == "printgpt" and conn and not parts_ready:
            hint = "已连接但分区表尚未读取 —— 执行后会 printgpt"
        items.append({"key": key, "name": name, "state": state, "needsConnection": needs,
                      "risk": risk, "hint": hint})
    ready = sum(1 for x in items if x["state"] == "ready")
    need = sum(1 for x in items if x["state"] == "need_connection")
    unav = sum(1 for x in items if x["state"] == "unavailable")
    return {"ok": True, "connected": conn, "total": len(items), "ready": ready,
            "needConnect": need, "unavailable": unav,
            "helpers": {"payload": bool(av.get("payload")), "lk": bool(av.get("lk")),
                        "superpack": bool(av.get("superpack"))},
            "items": items}


# ---- 增强功能（本工具独有，超出参考工具箱） --------------------------------------
def method_pkg_inspect(params):
    """固件包体检：扫目录里的镜像 / sparse / scatter / super_def / ZIP，统计体积。"""
    d = params.get("dir") or ""
    if not os.path.isdir(d):
        return {"ok": False, "error": "目录不存在: %s" % d}
    imgs = []
    total = 0
    sparse = 0
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        if not os.path.isfile(p):
            continue
        low = fn.lower()
        if low.endswith((".img", ".bin")):
            sz = os.path.getsize(p)
            sp = _is_sparse_file(p)
            total += sz
            if sp:
                sparse += 1
                h = _sparse_head(p) or {}
                raw = int(h.get("raw_size") or 0)
            else:
                raw = sz
            imgs.append({"name": fn, "size": sz, "sparse": sp, "rawSize": raw})
    files = os.listdir(d)
    scatter = next((x for x in files if "scatter" in x.lower() and x.lower().endswith((".xml", ".txt"))), "")
    superdef = next((x for x in files if "super_def" in x.lower() and x.lower().endswith(".json")), "")
    zips = [x for x in files if x.lower().endswith(".zip")]
    return {"ok": True, "dir": d, "count": len(imgs), "total": total,
            "sparseCount": sparse, "scatter": scatter, "superDef": superdef,
            "zips": zips[:10], "images": imgs}


def method_backup_diff(params):
    """备份目录 vs 当前设备：对比 manifest 分区名单与当前 GPT（多/少/大小变化）。"""
    outdir = params.get("dir") or ""
    man, err = _load_manifest(outdir)
    if man is None:
        return {"ok": False, "error": err}
    # preloader 引导区（preloader_raw_bootN）不在 GPT 里，不参与与设备分区表的对比
    inman = {it.get("name"): it for it in man.get("partitions", [])
             if it.get("name") and not str(it.get("name")).startswith(PRELOADER_RAW_PREFIX)}
    dev = {}
    if _sess is not None:
        try:
            dev = {p["name"]: p for p in _ensure_parts()}
        except Exception:
            dev = {}
    extra = sorted(n for n in inman if dev and n not in dev)
    missing = sorted(n for n in dev if n not in inman)
    sizediff = []
    for n, it in inman.items():
        if n in dev:
            a = int(it.get("size") or 0)
            b = int(dev[n].get("size_int") or 0)
            if a and b and a != b:
                sizediff.append(n)
    return {"ok": True, "connected": bool(_sess), "backupCount": len(inman),
            "deviceCount": len(dev), "extra": extra, "missing": missing,
            "sizeDiff": sizediff,
            "same": bool(dev) and not extra and not missing and not sizediff}


def method_backup_names(params):
    """读取备份 manifest 里的分区名（供 Flash「备份联动」取消勾选已备份分区）。

    兼容 Next 自己的 partitions[] 与参考风格的 items[]；preloader 引导区项不算普通分区。
    """
    d = params.get("dir") or ""
    man, err = _load_manifest(d)
    if man is None:
        return {"ok": False, "error": err}
    names = []
    for it in list(man.get("partitions") or []) + list(man.get("items") or []):
        if not isinstance(it, dict):
            continue
        n = it.get("name")
        if n and not str(n).startswith(PRELOADER_RAW_PREFIX) and n not in names:
            names.append(str(n))
    return {"ok": True, "dir": d, "names": names, "count": len(names)}


def method_hash_file(params):
    """SHA256 文件校验器（本地）：返回 size + sha256。"""
    path = params.get("path") or ""
    if not os.path.isfile(path):
        return {"ok": False, "error": "文件不存在: %s" % path}
    try:
        return {"ok": True, "path": path, "size": os.path.getsize(path),
                "sha256": _sha256_file(path)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _parse_slot_suffix(data):
    """从 misc/para 数据里找 slot_suffix：优先 0x800，再试 0x1000 / 0x0。"""
    for off in (0x800, 0x1000, 0x0):
        if off >= len(data):
            continue
        seg = bytes(data[off:off + 32])
        m = re.search(rb"(_a|_b)(?:\x00|$)", seg)
        if m:
            return m.group(1).decode("ascii")[1]
    # 兜底：全数据里找零散的 _a / _b（排除太长范围）
    for tag in (b"_a", b"_b"):
        if tag in data[:0x2000]:
            return tag.decode("ascii")[1]
    return None


def method_slot_detect(_params):
    """检测当前 A/B 激活槽：读 misc 0x800 的 slot_suffix，失败回退 para。"""
    if _sess is None:
        return {"ok": False, "error": "not connected"}
    tmp = os.path.join(_tmpdir(), "slot_detect.bin")
    for part, src in (("misc", "misc"), ("para", "para")):
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except Exception:
            pass
        rc, text = _call_cmd(shlex.join(["r", part, tmp]), timeout=300)
        if _bad(rc, text) or not os.path.isfile(tmp):
            continue
        try:
            data = open(tmp, "rb").read()
        except Exception:
            continue
        slot = _parse_slot_suffix(data)
        if slot:
            return {"ok": True, "detected": True, "slot": slot, "source": src,
                    "note": "当前激活槽 %s（%s 0x800）" % (slot.upper(), src)}
    return {"ok": True, "detected": False, "slot": None, "source": "",
            "note": "misc / para 里没读到 A/B 槽标志（可能非 A/B 机型，或标志在其它偏移）"}



METHODS = {
    "selfcheck": method_selfcheck,
    "options": method_options,
    "scan": method_scan,
    "connect": method_connect,
    "cancel_connect": method_cancel_connect,
    "force_disconnect": method_force_disconnect,
    "disconnect": method_disconnect,
    "state": method_state,
    "perf_status": method_perf_status,
    "partitions": method_partitions,
    "lastgpt": method_lastgpt,
    "cmd": method_cmd,
    "read": method_read,
    "write": method_write,
    "erase": method_erase,
    "factory_reset": method_factory_reset,
    "preloader_write": method_preloader_write,
    "backup": method_backup,
    "verify": method_verify,
    "restore": method_restore,
    "restore_preflight": method_restore_preflight,
    "backup_names": method_backup_names,
    "flash_plan": method_flash_plan,
    "flash": method_flash,
    "gpt_backup": method_gpt_backup,
    "gpt_verify": method_gpt_verify,
    "gpt_restore": method_gpt_restore,
    "gpt_rebuild": method_gpt_rebuild,
    "gpt_autofill": method_gpt_autofill,
    "gpt_layout": method_gpt_layout,
    "gpt_analyze": method_gpt_analyze,
    "gpt_build": method_gpt_build,
    "gpt_flash": method_gpt_flash,
    "super_info": method_super_info,
    "device_lp": method_device_lp,
    "super_extract": method_super_extract,
    "super_pack": method_super_pack,
    "super_flash": method_super_flash,
    "payload_info": method_payload_info,
    "payload_extract": method_payload_extract,
    "cancel_payload": method_cancel_payload,
    "payload_plan": method_payload_plan,
    "payload_flash": method_payload_flash,
    "firmware_scan": method_firmware_scan,
    "firmware_flash": method_firmware_flash,
    "rawaddr_plan": method_rawaddr_plan,
    "rawaddr_run": method_rawaddr_run,
    "lk_analyze": method_lk_analyze,
    "lk_patch": method_lk_patch,
    "restart": method_restart,
    "set_slot": method_set_slot,
    "fastboot": method_fastboot,
    "catalog": method_catalog,
    "settings_get": method_settings_get,
    "settings_set": method_settings_set,
    "update_check": method_update_check,
    "update_download": method_update_download,
    "methods": method_methods,
    "tools_check": method_tools_check,
    "pkg_inspect": method_pkg_inspect,
    "backup_diff": method_backup_diff,
    "hash_file": method_hash_file,
    "slot_detect": method_slot_detect,
}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if "--selftest" in sys.argv[1:]:
        sc = method_selfcheck({})
        print(json.dumps({"ok": sc["ok"], "checks": sc["checks"]}, ensure_ascii=False))
        print(json.dumps(method_options({}), ensure_ascii=False)[:300])
        return 0 if sc["ok"] else 1
    log("MTKPreloader Tools backend ready (JSON-RPC over stdio)")
    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            req = {}
            try:
                req = json.loads(raw)
                mid = req.get("id")
                method = req.get("method") or ""
                fn = METHODS.get(method)
                if fn is None:
                    emit({"id": mid, "ok": False, "error": "unknown method: " + method})
                    continue
                _called.add(method)
                res = fn(req.get("params") or {})
                emit({"id": mid, "ok": True, "result": res})
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                try:
                    emit({"id": req.get("id") if isinstance(req, dict) else None,
                          "ok": False, "error": str(e)})
                except Exception:
                    pass
    except (OSError, ValueError):
        # 前端被关掉（管道断开）→ 安静退出
        pass
    # UI 关窗（stdin EOF）→ 收尾：关闭引擎会话，别把 mtk.py 留成孤儿占着 USB
    try:
        if _sess is not None:
            _sess.close()
    except Exception:
        pass
    cf = os.environ.get("MTKDL_COVERAGE_FILE")
    if cf:
        try:
            with open(cf, "w", encoding="utf-8") as f:
                json.dump(sorted(_called), f)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
