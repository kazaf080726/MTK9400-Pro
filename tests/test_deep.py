#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTK DeepLoader Next — 深度测试（安装后的本地副本也能跑）。

覆盖三层：
  A. 后端 44 个 RPC 方法（mock 盘全流程 + 真实 lk.img / payload.bin / super 合成）
     · 先跑 tests/test_backend.py（66 项）
     · 再补测上次没走成功的：gpt_restore 正向恢复、super_*、payload_*、lk_*、
       restart ×8、cmd 工具命令、fastboot、scan/state/lastgpt/methods、settings
     · 用 server 的 MTKDL_COVERAGE_FILE 汇总「44/44 方法被调用」
  B. 离线工具：tests/test_offline.py（设 MTKDL_TEST_LK → 8/8）
  C. UI 深测（WebView2 · v15 液态玻璃）：
     · 启动 exe（WebView2 宿主）→ MTKDL_WEBVIEW_SHOT 真截图 + MTKDL_HOSTTEST 桥自检
     · tests/test_webui.py：Playwright 驱动 12 页真实点击流程（连接/读写/备份/刷入/GPT/
       super/payload/LK/工具/大全/主题/日志/断开，mock 盘 + 真实 lk/payload fixture）

用法：
  python tests\\test_deep.py
  python tests\\test_deep.py --root <安装目录>\\MTKDeepLoader-Next --exe <...>\\MTKDeepLoaderNext.exe
  （--lk / --payload 不给就自动找本机固件里的真实文件；找不到则写 SKIP 并用合成 fixture。）

退出码 0 = 全过。
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT0 = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

CHECKS = []
SKIPS = []


def chk(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    extra = ""
    if detail and not cond:
        extra = "  :: " + str(detail)[:400]
    print(("PASS " if cond else "FAIL ") + name + extra)
    return bool(cond)


def skip(name, why):
    SKIPS.append((name, why))
    print("SKIP " + name + " :: " + why)


# ------------------------------------------------------------------ real files
def _home():
    return os.path.expanduser("~")


def _desktop_roots():
    """本机 Desktop 可能被重定向到别的盘（如 D:\\Users\\<user>\\Desktop），逐盘找。"""
    roots = [os.path.join(_home(), "Desktop"), os.path.join(_home(), "Downloads")]
    user = os.environ.get("USERNAME") or os.path.basename(_home())
    for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        p = os.path.join(d + ":\\", "Users", user, "Desktop")
        if os.path.isdir(p) and p not in roots:
            roots.append(p)
    return [r for r in roots if os.path.isdir(r)]


def _glob_big(pattern, min_size):
    try:
        return [x for x in glob.glob(pattern, recursive=True)
                if os.path.isfile(x) and os.path.getsize(x) > min_size]
    except Exception:
        return []


def find_real_lk():
    for env in ("MTKDL_TEST_LK", "MTKFLASHER_LK"):
        p = os.environ.get(env)
        if p and os.path.isfile(p):
            return p
    for root in _desktop_roots():
        for base in (os.path.join(root, "All_FlahROM"), root):
            if not os.path.isdir(base):
                continue
            for pat in ("**/images/lk.img", "**/lk.img"):
                g = _glob_big(os.path.join(base, pat), 1_000_000)
                if g:
                    return g[0]
    return ""


def find_real_payload():
    for env in ("MTKDL_TEST_PAYLOAD",):
        p = os.environ.get(env)
        if p and os.path.isfile(p):
            return p
    for root in _desktop_roots():
        for base in (os.path.join(root, "All_FlahROM"), root):
            if not os.path.isdir(base):
                continue
            g = _glob_big(os.path.join(base, "**", "payload.bin"), 100_000_000)
            if g:
                return g[0]
    return ""


# --------------------------------------------------------------------- client
class Client:
    def __init__(self, py, server, env):
        self.p = subprocess.Popen([py, server], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)
        self.n = 0
        self.called = []
        self.logs = []

    def call(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("backend died on " + method + "\n" + self.p.stderr.read())
            j = json.loads(line)
            if j.get("event") == "log":
                self.logs.append(j.get("line", ""))
                continue
            if j.get("id") == self.n:
                self.called.append(method)
                return j

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=15)
        except Exception:
            self.p.kill()
        return self.p.stderr.read()


# ------------------------------------------------------------------- fixtures
def build_fixtures(fix, real_lk):
    """建 UI 深测 + 后端深测共用的小 fixture（全在 fix 目录里）。"""
    import test_offline as to
    os.makedirs(fix, exist_ok=True)
    out = {}

    # 写分区的镜像（32 KiB，0x77）与读回检查
    with open(os.path.join(fix, "write_boot.bin"), "wb") as f:
        f.write(b"\x77" * 32768)
    out["write_boot"] = os.path.join(fix, "write_boot.bin")

    # 合成 payload.bin（boot 4096 B + vendor_boot 8192 B）
    payload = os.path.join(fix, "payload.bin")
    to._build_payload(payload, [("boot", to.BOOT_DATA), ("vendor_boot", to.VENDOR_BOOT_DATA)])
    out["payload"] = payload

    # lpmake 合成极小 super.img（1 个 4 KiB 逻辑 system）→ UI 的「查看 / 解包」
    super_img, sdata = to._build_tiny_super_with_lpmake(fix)
    if not super_img:
        raise SystemExit("lpmake 造 super.img 失败（vendored lpmake 缺失？）")
    out["super_img"] = super_img
    out["super_system_data"] = sdata

    # super_def.json + FULL_OTA → UI 的「合成 super.img」
    fullota = os.path.join(fix, "FULL_OTA")
    os.makedirs(fullota, exist_ok=True)
    pdata = bytes((i * 37 + 5) % 256 for i in range(4096))
    with open(os.path.join(fullota, "system.img"), "wb") as f:
        f.write(pdata)
    defn = {
        "super_meta": {"path": "META/super_meta.raw", "size": 65536},
        "block_devices": [{"block_size": 4096, "size": 4194304, "alignment": 1048576}],
        "groups": [{"name": "default", "maximum_size": 0},
                   {"name": "main_a", "maximum_size": 2097152}],
        "partitions": [{"name": "system_a", "group_name": "main_a",
                        "size": 4096, "path": "IMAGES/system.img"}],
    }
    def_path = os.path.join(fix, "super_def.json")
    with open(def_path, "w", encoding="utf-8") as f:
        json.dump(defn, f)
    out["super_def"] = def_path
    out["fullota"] = fullota
    out["super_pack_data"] = pdata

    # 完整 scatter（与 mock 盘布局一致，含 pgpt/sgpt；preloader 在 rebuild 时被跳过）
    blocks = ["- partition_index: SYS0\n  partition_name: pgpt\n  physical_start_addr: 0x0\n  partition_size: 0x10000\n",
              "- partition_index: SYS1\n  partition_name: sgpt\n  physical_start_addr: 0x7F0000\n  partition_size: 0x10000\n"]
    layout = [("boot_a", 6, 8), ("boot_b", 14, 8), ("nvram", 22, 4), ("persist", 26, 8),
              ("super", 40, 400), ("userdata", 500, 1000), ("preloader", 1500, 8)]
    for i, (n, lba, secs) in enumerate(layout):
        blocks.append("- partition_index: SYS%d\n  partition_name: %s\n  physical_start_addr: 0x%X\n  partition_size: 0x%X\n"
                      % (i + 2, n, lba * 4096, secs * 4096))
    scat = os.path.join(fix, "scatter.txt")
    with open(scat, "w", encoding="utf-8") as f:
        f.write("".join(blocks))
    out["scatter"] = scat

    # fix 28：GPT 工坊用完整 scatter（pgpt 0x6000 = 6 LBA / sgpt 0x5000 = 5 LBA @盘尾，与 mock 4096B 扇区盘一致）
    s28 = ["- partition_index: SYS0\n  partition_name: pgpt\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x0\n  partition_size: 0x6000\n",
           "- partition_index: SYS1\n  partition_name: sgpt\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x7FB000\n  partition_size: 0x5000\n"]
    for i, (n, lba, secs) in enumerate(layout):
        s28.append("- partition_index: SYS%d\n  partition_name: %s\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x%X\n  partition_size: 0x%X\n"
                   % (i + 2, n, lba * 4096, secs * 4096))
    sc28 = os.path.join(fix, "scatter28.txt")
    with open(sc28, "w", encoding="utf-8") as f:
        f.write("".join(s28))
    out["scatter28"] = sc28

    # fix 28：payload 直刷 fixture（boot 可映射 boot_a/b；system 是 super 逻辑分区；userdata 危险；vendor_boot 无目标）
    pfp = os.path.join(fix, "pf_payload.bin")
    to._build_payload(pfp, [("boot", to.BOOT_DATA), ("system", b"\x33" * 4096),
                            ("userdata", b"\x44" * 4096), ("vendor_boot", to.VENDOR_BOOT_DATA)])
    out["pf_payload"] = pfp

    # fix 29：scatter 固件包 fixture（IMAGES/scatter.xml + 镜像）
    #   boot_a（普通）/ persist（sparse）/ userdata（危险）/ nvram（is_download=false，应跳过）
    #   super（is_download=false，单独处理）/ preloader（UFS_LU0 → boot1 硬件区）
    def _make_fw_pkg(name, with_super=False):
        pkg = os.path.join(fix, name)
        imgs = os.path.join(pkg, "IMAGES")
        os.makedirs(imgs, exist_ok=True)
        raw_persist = bytes((i * 7 + 3) % 256 for i in range(0x4000))
        open(os.path.join(imgs, "boot.img"), "wb").write(b"\xA5" * 0x8000)
        open(os.path.join(imgs, "userdata.img"), "wb").write(b"\x55" * 0x1000)
        open(os.path.join(imgs, "nvram.img"), "wb").write(b"\x4E" * 0x1000)
        open(os.path.join(imgs, "preloader.bin"), "wb").write(b"\x50" * 0x1000)
        # sparse：1 个 RAW chunk，raw 0x4000（persist 分区 0x8000，能放下）
        with open(os.path.join(imgs, "persist.img"), "wb") as f:
            f.write(struct.pack("<IHHHHIIII", 0xED26FF3A, 1, 0, 28, 12, 4096, 4, 1, 0))
            f.write(struct.pack("<HHII", 0xCAC1, 0, 4, 12 + len(raw_persist)))
            f.write(raw_persist)
        if with_super:
            open(os.path.join(imgs, "super.img"), "wb").write(b"\x99" * 0x1000)
        rows = [
            ("pgpt", "NONE", "0x6000", False, "UFS_LU2", "INVISIBLE"),
            ("sgpt", "NONE", "0x5000", False, "UFS_LU2", "INVISIBLE"),
            ("boot_a", "boot.img", "0x8000", True, "UFS_LU2", "UPDATE"),
            ("nvram", "nvram.img", "0x4000", False, "UFS_LU2", "UPDATE"),
            ("persist", "persist.img", "0x8000", True, "UFS_LU2", "UPDATE"),
            ("userdata", "userdata.img", "0x400000", True, "UFS_LU2", "UPDATE"),
            ("super", "NONE", "0x190000", False, "UFS_LU2", "UPDATE"),
            ("preloader", "preloader.bin", "0x500000", True, "UFS_LU0", "BOOTLOADER"),
        ]
        xml = ['<?xml version="1.0" encoding="UTF-8"?>', "<scatter>"]
        for i, (nm, fn, sz, dl, region, op) in enumerate(rows):
            xml.append(
                '<partition_index name="SYS%d"><partition_name>%s</partition_name>'
                '<file_name>%s</file_name><is_download>%s</is_download>'
                '<partition_size>%s</partition_size><region>%s</region>'
                '<storage>HW_STORAGE_UFS</storage><operation_type>%s</operation_type></partition_index>'
                % (i, nm, fn, "true" if dl else "false", sz, region, op))
        xml.append("</scatter>")
        with open(os.path.join(imgs, "MT6991_Android_scatter.xml"), "w", encoding="utf-8") as f:
            f.write("\n".join(xml))
        return pkg
    out["fw_pkg"] = _make_fw_pkg("fw_pkg", with_super=False)
    out["fw_pkg_ready"] = _make_fw_pkg("fw_pkg_ready", with_super=True)
    out["fw_persist_raw"] = bytes((i * 7 + 3) % 256 for i in range(0x4000))
    out["fw_boot_data"] = b"\xA5" * 0x8000
    # OTA ZIP（含 stored payload.bin）与不含 payload 的 ZIP（用于固件包来源分流测试）
    import zipfile as _zf
    z1 = os.path.join(fix, "ota_payload.zip")
    with _zf.ZipFile(z1, "w", _zf.ZIP_STORED) as z:
        z.write(payload, "payload.bin")
    z2 = os.path.join(fix, "not_ota.zip")
    with _zf.ZipFile(z2, "w", _zf.ZIP_STORED) as z:
        z.writestr("readme.txt", "no payload here")
    out["fw_zip_payload"] = z1
    out["fw_zip_nopayload"] = z2
    # fix 29：大量小 op 的 payload → 解包可中止（UI 点「中止解包」/ 后端 cancel_event）
    ap = os.path.join(fix, "abort_payload.bin")
    to._build_payload_many_ops(ap, nops=65536, chunk=512)
    out["abort_payload"] = ap

    # 真实 lk.img（10MB）→ UI 的「分析 / 修补」
    if real_lk and os.path.isfile(real_lk):
        lk = os.path.join(fix, "lk.img")
        if os.path.normcase(os.path.abspath(real_lk)) != os.path.normcase(os.path.abspath(lk)):
            shutil.copyfile(real_lk, lk)
        out["lk"] = lk
    return out


# --------------------------------------------------------------- backend deep
def backend_deep(root, py, fix, tmp, fx, cov_path):
    srv = os.path.join(root, "backend", "server.py")
    env = os.environ.copy()
    env.update({"MTKDL_MOCK": "1", "MTKDL_DATA": os.path.join(tmp, "data"),
                "MTKDL_MOCK_BOOT_SIZE": "0x200000",   # fix 29：与默认 4MB 区分，验证容量确实来自 DA 上报
                "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
                "MTKDL_NO_FASTBOOT": "1", "MTKDL_NO_ADB": "1",   # 测试不碰本机真手机（fastboot reboot 会真重启它）
                "MTKDL_COVERAGE_FILE": cov_path})
    c = Client(py, srv, env)

    r = c.call("selfcheck")
    sc = r["result"]
    chk("deep selfcheck 19/19", sc.get("ok") is True and len(sc.get("checks", [])) == 19,
        [x for x in sc.get("checks", []) if not x["ok"]])

    r = c.call("methods")
    mm = r["result"]
    chk("methods 自描述: 63 个", mm.get("count") == 63 and len(mm.get("methods", [])) == 63, mm.get("count"))
    r = c.call("cancel_connect")
    chk("cancel_connect 可调用（没在连接时也安全）",
        r.get("ok") is True and (r.get("result") or {}).get("cancelled") is True, r.get("result"))
    r = c.call("force_disconnect")
    chk("force_disconnect（卡死保护）可调用 · 返回 forced",
        r.get("ok") is True and (r.get("result") or {}).get("forced") is True, r.get("result"))
    r = c.call("cancel_payload")
    chk("cancel_payload 空闲时调用安全（置位后下一次解包会自行清除）",
        r.get("ok") is True and (r.get("result") or {}).get("cancelled") is True, r.get("result"))
    # 修复 33：应用内更新方法覆盖（详细联网 / 下载校验 / UI 流程在 tests/test_update.py）
    c.call("update_check", {"source": "http://127.0.0.1:1/upd"})
    c.call("update_download", {"source": "http://127.0.0.1:1/upd"})
    r = c.call("perf_status", {"mode": "auto"})
    pf = r.get("result") or {}
    chk("perf_status 实时监测：cpu/mem/tier/workers/cores 字段齐",
        r.get("ok") is True and pf.get("ok") is True and "cpu" in pf and "mem" in pf
        and pf.get("tier") in ("boost", "balanced", "eco") and pf.get("workers", 0) >= 1 and pf.get("cores", 0) >= 1,
        {k: pf.get(k) for k in ("cpu", "mem", "tier", "workers", "cores")})
    import perf as _pf
    seq = [_pf.classify(8, 4, 40, 8000, prev="balanced"),
           _pf.classify(95, 90, 40, 8000, prev="boost"),
           _pf.classify(60, 55, 40, 8000, prev="eco"),
           _pf.classify(20, 10, 92, 6000, prev="boost")]
    chk("perf 档位判定：空闲→boost · 高负载→eco · 滞回(eco@55% 仍 eco) · 内存压力→eco",
        seq == ["boost", "eco", "eco", "eco"], seq)
    wk = (_pf.workers_for("boost", 0), _pf.workers_for("balanced", 0), _pf.workers_for("eco", 0), _pf.workers_for("boost", 85))
    chk("perf 并发预算：boost 4 / balanced 2 / eco 1；CPU 85% 时 boost 自降到 2", wk == (4, 2, 1, 2), wk)
    import server as _srv
    p1 = _srv._backup_preflight(["misc", "vb"], ["misc", "vb", "userdata", "metadata", "super"], "custom")
    chk("_backup_preflight 自定义：无未知/重复 → ✓（不要求全量）", p1["ok"] and p1["unknown"] == [] and p1["missing"] == [], p1)
    p2 = _srv._backup_preflight(["misc", "zz"], ["misc", "vb", "userdata"], "all")
    chk("_backup_preflight 全量：未知 zz + 漏 vb → ✗ 并列出", (not p2["ok"]) and p2["unknown"] == ["zz"] and p2["missing"] == ["vb"], p2)
    p3 = _srv._backup_preflight(["misc", "vb", "super"], ["misc", "vb", "super", "userdata", "metadata"], "all")
    chk("_backup_preflight 全量：userdata/metadata 默认不算漏 → ✓", p3["ok"] and p3["missing"] == [], p3)
    chk("is_severe：CPU≥90 / 外部≥80 / 内存≥92 / 可用<500MB → True；健康 → False",
        _pf.is_severe(95, 90, 60, 4000) and _pf.is_severe(20, 85, 50, 4000)
        and _pf.is_severe(20, 10, 93, 3000) and _pf.is_severe(20, 10, 50, 400)
        and not _pf.is_severe(50, 20, 60, 4000), "")
    chk("perf_status 带 severe / severeReasons / os（Windows 10/11 识别）",
        isinstance(pf.get("severe"), bool) and isinstance(pf.get("severeReasons"), list)
        and "Windows" in str(pf.get("os", "")), {k: pf.get(k) for k in ("severe", "severeReasons", "os")})

    # ==== fix 30：重启独立判定（普通命令的 _bad 不再参与；只看复位确认 / 设备掉线 / 引擎 rc=0） ====
    import restart as _rst30
    _err30 = ("@@DSH_ERROR@@ Cannot configure port, something went wrong. Original message: "
              "PermissionError(13, '连到系统上的设备没有发挥作用。', None, 31)")
    _ok_cases = [
        (dict(rc=1, text="@@DSH_RESET_SENT@@\nReset command was sent. Disconnect usb cable to power off."), "engine-ack"),
        (dict(rc=0, text="mock: reset"), "engine-exit"),
        (dict(rc=1, text=_err30, detached=True), "device-detached"),
        (dict(rc=0, text="Error on sending reboot", detached=True), "device-detached"),
        (dict(rc=-1, text="", timed_out=True, detached=True), "device-detached"),
    ]
    _bad30 = [(kw, _rst30.judge(**kw)) for kw, _ev in _ok_cases
              if not (_rst30.judge(**kw)["ok"] and _rst30.judge(**kw)["evidence"] == _ev)]
    chk("restart 独立裁决（成功侧）：复位确认标记 / 干净 rc=0 / 掉线证据，均判成功",
        not _bad30, _bad30)
    _fail_cases = [
        dict(rc=1, text=_err30),                        # 报端口错但设备仍在线 → 不能报成功
        dict(rc=0, text="Error on sending reboot"),     # 引擎没确认、设备也没掉线 → 未确认
        dict(rc=-1, text="", timed_out=True),           # 超时且设备仍在线
        dict(rc=1, text="unknown restart target: x"),
        dict(rc=0, text="", launched=False),
    ]
    _bad30f = [(kw, _rst30.judge(**kw)) for kw in _fail_cases if _rst30.judge(**kw)["ok"]]
    chk("restart 独立裁决（失败侧）：端口报错/无确认/超时/未知目标，均不误报成功",
        not _bad30f, _bad30f)
    chk("restart 等待策略：复位确认或干净 rc=0 不等掉线；报错/超时才等设备掉线",
        _rst30.wait_for_detach("mock: reset", 0) is False
        and _rst30.wait_for_detach("@@DSH_RESET_SENT@@", 1) is False
        and _rst30.wait_for_detach(_err30, 1) is True
        and _rst30.wait_for_detach("Error on sending reboot", 0) is True
        and _rst30.wait_for_detach("", -1, True) is True, "")
    _seq30 = {"n": 0}

    def _probe_seq30(hint=None):
        _seq30["n"] += 1
        return ({"keys": ["com:COM12:22d9:0006"], "supported": True} if _seq30["n"] <= 2
                else {"keys": [], "supported": True})

    _mon30 = _rst30.PortMonitor(_probe_seq30, interval=0.03).start()
    _ev30 = _mon30.finish(1.5)
    chk("PortMonitor：重启前看到 COM12，期间端口消失 → detached + 记录毫秒",
        _ev30["detached"] is True and _ev30["beforeCount"] == 1 and _ev30["afterCount"] == 0
        and _ev30["detachMs"] is not None, _ev30)
    _mon31 = _rst30.PortMonitor(lambda: {"keys": ["com:COM12:22d9:0006"], "supported": True}, interval=0.03).start()
    _ev31 = _mon31.finish(0.15)
    chk("PortMonitor：端口一直在 → detached=False（不会凭空白判成功）",
        _ev31["detached"] is False and _ev31["afterCount"] == 1, _ev31)

    _srv._reset_detection()
    _srv._note_storage_line("DeviceClass - Detected 0x22d9:0x6 device at: COM12")
    chk("_note_storage_line：记录当前下载口（VID/PID/COM，重启时探测掉线用）",
        _srv._det_port == {"vid": 0x22d9, "pid": 6, "device": "COM12"}, _srv._det_port)

    class _FakeSess30:
        def __init__(self, rc, text, timed_out=False):
            self.rc, self.text, self.timed_out = rc, text, timed_out
            self.killed = False
            self.last_cmd = ""

        def run_cmd(self, cmdline, timeout=600.0, cancel=None):
            self.last_cmd = cmdline
            return self.rc, self.text, self.timed_out

        def kill(self):
            self.killed = True

    _old_sess30 = _srv._sess
    _old_conn30 = _srv._state.get("connected")
    # 真机现场：reset 已发出 → 手机重启掉线；引擎等应答时读串口抛 Cannot configure port（rc=1）
    _ps30 = {"n": 0}

    def _probe_detach30(hint=None):
        _ps30["n"] += 1
        return ({"keys": ["com:COM12:22d9:0006"], "supported": True} if _ps30["n"] <= 2
                else {"keys": [], "supported": True})

    _fs30 = _FakeSess30(1, _err30)
    _srv._sess = _fs30
    _srv._state["connected"] = True
    _rr30 = _srv._restart_execute("system", ["reset"], timeout=5, probe_fn=_probe_detach30, grace=2.0)
    chk("restart 独立判定（真机现场模拟）：引擎只抛 Cannot configure port，设备端口 1→0 → 判成功 · 清会话",
        _rr30.get("ok") is True and _rr30.get("rebooted") is True
        and _rr30.get("evidence") == "device-detached" and _rr30.get("disconnected") is True
        and "Cannot configure port" in (_rr30.get("detail") or "")
        and _fs30.killed and _srv._sess is None and _srv._state.get("connected") is False
        and _rr30.get("probe", {}).get("beforeCount") == 1 and _rr30.get("probe", {}).get("afterCount") == 0,
        _rr30)
    # 新引擎通路：REBOOT 写入后立刻给独立标记，不必等设备掉线即可确认
    _srv._reset_detection()
    _fs31 = _FakeSess30(0, "@@DSH_RESET_SENT@@\nReset command was sent. Disconnect usb cable to power off.")
    _srv._sess = _fs31
    _srv._state["connected"] = True
    _rr31 = _srv._restart_execute(
        "system", ["reset"], timeout=5, grace=0.5,
        probe_fn=lambda hint=None: {"keys": ["com:COM12:22d9:0006"], "supported": True})
    chk("restart 新引擎通路：@@DSH_RESET_SENT@@ + Reset command was sent → engine-ack（设备仍在线也判成功）",
        _rr31.get("ok") is True and _rr31.get("evidence") == "engine-ack" and _rr31.get("disconnected") is True
        and _fs31.killed and _srv._sess is None and _srv._state.get("connected") is False, _rr31)
    # 反证：引擎报端口错但设备一直在线 → 不得误报成功；会话保留并返回真实原因
    _srv._reset_detection()
    _fs32 = _FakeSess30(1, _err30)
    _srv._sess = _fs32
    _srv._state["connected"] = True
    _rr32 = _srv._restart_execute(
        "system", ["reset"], timeout=5, grace=0.4,
        probe_fn=lambda hint=None: {"keys": ["com:COM12:22d9:0006"], "supported": True})
    chk("restart 反证：Cannot configure port 且设备端口一直在 → 不误报成功 · 保留会话 · 原因可读",
        _rr32.get("ok") is False and _rr32.get("rebooted") is False and _rr32.get("evidence") == ""
        and not _fs32.killed and _srv._sess is _fs32 and _srv._state.get("connected") is True
        and "Cannot configure port" in (_rr32.get("error") or "")
        and _rr32.get("text", "").count("Cannot configure port") >= 1, _rr32)
    _srv._sess = _old_sess30
    _srv._state["connected"] = bool(_old_conn30)
    _srv._reset_detection()

    # 引擎侧单元验证：XML reset 在 REBOOT 写入后打独立标记；等应答时设备掉线不再当失败
    import io as _io30
    import contextlib as _ctx30
    try:
        _engdir30 = os.path.join(_srv.OLD, "engine")
        if _engdir30 not in sys.path:
            sys.path.insert(0, _engdir30)
        with _ctx30.redirect_stdout(_io30.StringIO()):
            from mtkclient.Library.DA.xmlflash.xml_lib import DAXML as _DAXML30

        class _Port30:
            def __init__(self):
                self.closed = 0

            def close(self, reset=False):
                self.closed += 1

        class _Cmd30:
            def cmd_set_boot_mode(self, mode=None):
                return b"setmode"

            def cmd_reboot(self, disconnect=False):
                return b"reboot"

        class _Obj30:
            pass

        _s30 = _Obj30()
        _s30.cmd = _Cmd30()
        _s30.mtk = _Obj30()
        _s30.mtk.port = _Port30()

        def _send30(xmldata, noack=False, on_sent=None):
            on_sent()
            raise RuntimeError("Cannot configure port, something went wrong. Original message: PermissionError(13, 'x')")

        _s30.send_command = _send30
        _s30.error = lambda *a, **k: None
        _s30.debug = lambda *a, **k: None
        _o30 = _io30.StringIO()
        with _ctx30.redirect_stdout(_o30):
            _ok30 = _DAXML30.shutdown(_s30, bootmode=0)
        _t30 = _o30.getvalue()
        chk("引擎 XML reset：REBOOT 写入后抛 Cannot configure port → 仍输出 @@DSH_RESET_SENT@@ / Reset command was sent / 返回 True",
            _ok30 is True and "@@DSH_RESET_SENT@@" in _t30 and "Reset command was sent" in _t30
            and _s30.mtk.port.closed == 1, _t30)
        _s31 = _Obj30()
        _s31.cmd = _Cmd30()
        _s31.mtk = _Obj30()
        _s31.mtk.port = _Port30()
        _s31.send_command = lambda xmldata, noack=False, on_sent=None: False
        _s31.error = lambda *a, **k: print(*a)
        _s31.debug = lambda *a, **k: None
        _o31 = _io30.StringIO()
        with _ctx30.redirect_stdout(_o31):
            _ok31 = _DAXML30.shutdown(_s31, bootmode=0)
        chk("引擎 XML reset 反证：REBOOT 没写出去 → 不打标记 / Error on sending reboot / 返回 False",
            _ok31 is False and "@@DSH_RESET_SENT@@" not in _o31.getvalue()
            and "Error on sending reboot" in _o31.getvalue() and _s31.mtk.port.closed == 1, _o31.getvalue())
    except Exception as _e30:
        chk("引擎 XML reset 单元验证可导入 xml_lib", False, repr(_e30))

    r = c.call("tools_check")
    tc = r.get("result") or {}
    chk("tools_check：16 项工具全部自检（状态/风险/提示/helper）",
        tc.get("ok") is True and tc.get("total") == 16 and len(tc.get("items", [])) == 16
        and sum(1 for x in tc.get("items", []) if x.get("state") in ("ready", "need_connection", "unavailable")) == 16
        and all(x.get("risk") in ("low", "mid", "high") for x in tc.get("items", [])),
        {k: tc.get(k) for k in ("total", "ready", "needConnect", "unavailable")})
    hf = os.path.join(tmp, "hash_me.bin")
    open(hf, "wb").write(b"abc123")
    r = c.call("hash_file", {"path": hf})
    hres = r.get("result") or {}
    chk("hash_file：SHA256 + size", hres.get("ok") is True and hres.get("size") == 6
        and hres.get("sha256") == hashlib.sha256(b"abc123").hexdigest(), hres)
    spdir = os.path.join(tmp, "pkgdemo"); os.makedirs(spdir, exist_ok=True)
    spp = os.path.join(spdir, "boot.img"); raw16 = b"ABCD" * 4
    with open(spp, "wb") as _f:
        _f.write(struct.pack("<IHHHHIIII", 0xED26FF3A, 1, 0, 28, 12, 4, 4, 1, 0))
        _f.write(struct.pack("<HHII", 0xCAC1, 0, 4, 12 + 16)); _f.write(raw16)
    spo = os.path.join(tmp, "sparse_out.raw")
    ex = _srv._sparse_expand(spp, spo)
    chk("sparse 展开：RAW chunk → raw（魔数/头/长度/内容对）",
        _srv._is_sparse_file(spp) and (_srv._sparse_head(spp) or {}).get("raw_size") == 16
        and ex.get("size") == 16 and open(spo, "rb").read() == raw16, ex)
    open(os.path.join(spdir, "vendor.bin"), "wb").write(b"x" * 100)
    open(os.path.join(spdir, "MT6991_Android_scatter.xml"), "w").write("<x/>")
    r = c.call("pkg_inspect", {"dir": spdir})
    pr = r.get("result") or {}
    chk("pkg_inspect 固件包体检：2 镜像 · 1 sparse · 找到 scatter",
        pr.get("ok") is True and pr.get("count") == 2 and pr.get("sparseCount") == 1
        and pr.get("scatter") == "MT6991_Android_scatter.xml", {k: pr.get(k) for k in ("count", "sparseCount", "scatter")})
    bdd = os.path.join(tmp, "bdiff"); os.makedirs(bdd, exist_ok=True)
    with open(os.path.join(bdd, "manifest.json"), "w", encoding="utf-8") as _f:
        json.dump({"partitions": [{"name": "misc", "size": 10, "sha256": "x"}]}, _f)
    r = c.call("backup_diff", {"dir": bdd})
    bdres = r.get("result") or {}
    chk("backup_diff 备份差异：读 manifest · 未连接如实 connected:false",
        bdres.get("ok") is True and bdres.get("backupCount") == 1 and bdres.get("connected") is False, bdres)
    r = c.call("slot_detect")
    sdres = r.get("result") or {}
    chk("slot_detect（未连接）→ 如实报 not connected", sdres.get("ok") is False and "not connected" in (sdres.get("error") or ""), sdres)
    r = c.call("options")
    chk("deep options 91 SoC", len(r["result"].get("chips", [])) >= 50)
    r = c.call("scan")
    chk("deep scan ok", r["result"].get("ports") is not None)

    r = c.call("connect", {"mode": "C16", "via": "preloader", "preloader": "no_such_preloader.bin"})
    pv = r["result"]
    chk("connect 不存在的 preloader → 明确拒绝（不建会话）",
        pv.get("ok") is False and "Preloader" in (pv.get("error") or ""), pv)
    r = c.call("connect", {"mode": "C16", "via": "preloader"})
    chk("deep connect ok", r["result"].get("ok") is True, r["result"].get("error"))
    r = c.call("state")
    chk("deep state connected", r["result"]["state"].get("connected") is True)
    r = c.call("lastgpt")
    chk("deep lastgpt 有 boot_a", "boot_a" in r["result"].get("text", ""))
    r = c.call("partitions")
    chk("deep partitions 7 个", len(r["result"].get("partitions", [])) == 7)
    r = c.call("device_lp")
    dlp = r["result"]
    chk("deep device_lp: 3 个逻辑分区",
        dlp.get("ok") is True and dlp.get("count") == 3
        and [p["name"] for p in dlp.get("partitions", [])] == ["system_a", "vendor_a", "my_stock_a"], dlp)
    r = c.call("set_slot", {"slot": "a"})
    ss = r["result"]
    chk("deep set_slot（mock 无 misc → 正确报错）",
        ss.get("ok") is False and "misc" in (ss.get("error") or ""), ss)

    # ---- 单分区写：后端大小预检
    over = os.path.join(tmp, "over_boot.bin")
    with open(over, "wb") as f:
        f.write(b"\x55" * 40000)
    r = c.call("write", {"name": "boot_a", "path": over})
    chk("write 大镜像 > 分区 → 后端拒绝",
        r["result"].get("ok") is False and "大于" in (r["result"].get("error") or ""), r["result"])
    r = c.call("write", {"name": "no_such_part", "path": over})
    chk("write 不存在分区 → 后端拒绝",
        r["result"].get("ok") is False and "不存在" in (r["result"].get("error") or ""), r["result"])

    # ---- flash only 子集：日志/进度重编号 + images[].targets 是字符串
    imgd = os.path.join(tmp, "imgs_only")
    os.makedirs(imgd, exist_ok=True)
    with open(os.path.join(imgd, "system.img"), "wb") as f:
        f.write(b"\x22" * 51200)
    r = c.call("flash_plan", {"dir": imgd})
    fp2 = r["result"]
    _limg = [im for im in fp2.get("images", []) if im.get("kind") == "logical"]
    chk("flash_plan images[].targets 是名字字符串（不再 [object Object]）",
        bool(_limg) and _limg[0].get("targets") == ["system_a"], _limg[:1])
    n0 = len(c.logs)
    r = c.call("flash", {"dir": imgd, "only": ["system"]})
    fo = r["result"]
    flog = [l for l in c.logs[n0:] if l.startswith("[flash] ")]
    chk("flash only=[system] → 1/1 步、日志重编号（无 4/1）",
        fo.get("ok") is True and fo.get("done") == 1 and fo.get("total") == 1
        and any(l.startswith("[flash] 1/1 ") for l in flog)
        and not any("/1 " in l and not l.startswith("[flash] 1/1 ") for l in flog), (fo, flog[-3:]))

    # ---- fastboot
    r = c.call("fastboot", {"action": "devices"})
    chk("fastboot devices ok", r["result"].get("ok") is True, r["result"].get("error"))
    r = c.call("fastboot", {"action": "reboot"})
    frb = r["result"]
    chk("fastboot reboot 无设备/超时 → 如实 ok:false（不再假成功）",
        frb.get("ok") is False and ("失败" in (frb.get("error") or "") or "timed out" in (frb.get("error") or "").lower()), frb)
    r = c.call("fastboot", {"action": "detect"})
    dd = r["result"]
    chk("fastboot detect：fastboot+adb 并行，<2500ms",
        dd.get("ok") is True and isinstance(dd.get("fastboot"), list) and isinstance(dd.get("adb"), list)
        and dd.get("ms", 99999) < 2500 and dd.get("found") == bool(dd.get("fastboot") or dd.get("adb")), dd)
    r = c.call("fastboot", {"action": "adb_reboot", "serial": "MTKDL_NO_SUCH_SERIAL"})
    ar = r["result"]
    chk("adb_reboot 不存在的序列号 → 拒绝（不会误重启）",
        ar.get("ok") is False and ("不在线" in (ar.get("error") or "") or "没有检测到" in (ar.get("error") or "")), ar)

    # ---- GPT 正向恢复：备份 → scatter 重建（GUID 变）→ 恢复（GUID 回原值）
    gdir = os.path.join(tmp, "gpt_original")
    r = c.call("gpt_backup", {"dir": gdir})
    gb = r["result"]
    chk("gpt_backup → gpt_original", gb.get("ok") is True, gb)
    guid1 = (gb.get("summary") or {}).get("disk_guid", "")
    r = c.call("gpt_rebuild", {"scatter": fx["scatter"]})
    chk("gpt_rebuild (write) ok", r["result"].get("ok") is True, r["result"])
    r = c.call("gpt_verify")
    gv = r["result"]
    guid2 = (gv.get("summary") or {}).get("disk_guid", "")
    chk("gpt_rebuild 后 GPT 合法且 GUID 改变",
        gv.get("ok") is True and guid2 != "" and guid2 != guid1, (guid1, guid2, gv.get("errors")))
    r = c.call("gpt_restore", {"dir": gdir})
    chk("gpt_restore 正向恢复 ok", r["result"].get("ok") is True, r["result"])
    r = c.call("gpt_verify")
    gv = r["result"]
    chk("gpt_restore 后 GUID 回到备份值",
        gv.get("ok") is True and (gv.get("summary") or {}).get("disk_guid") == guid1,
        (gv.get("summary") or {}).get("disk_guid"))
    r = c.call("partitions")
    chk("gpt_restore 后分区回到 7 个", len(r["result"].get("partitions", [])) == 7)

    # ---- super（RPC）
    r = c.call("super_info", {"path": fx["super_img"]})
    si = r["result"]
    chk("super_info ok: 1 逻辑分区 system",
        si.get("ok") is True and si.get("count") == 1 and si["partitions"][0]["name"] == "system", si)
    sout = os.path.join(tmp, "super_out")
    r = c.call("super_extract", {"path": fx["super_img"], "outdir": sout})
    se = r["result"]
    chk("super_extract ok", se.get("ok") is True and len(se.get("files", [])) == 1, se)
    p0 = os.path.join(sout, "system.img")
    chk("super_extract 字节一致", os.path.isfile(p0) and open(p0, "rb").read() == fx["super_system_data"])
    r = c.call("super_pack", {"path": fx["super_def"], "fullota": fx["fullota"]})
    sp = r["result"]
    chk("super_pack ok", sp.get("ok") is True and os.path.isfile(sp.get("out", "")), sp)
    r = c.call("super_info", {"path": sp.get("out", "")})
    chk("super_pack 产物可解析 (system_a)",
        r["result"].get("ok") is True and r["result"]["partitions"][0]["name"] == "system_a", r["result"])

    # ---- payload（合成）
    r = c.call("payload_info", {"path": fx["payload"]})
    pi = r["result"]
    chk("payload_info ok: boot/vendor_boot",
        pi.get("ok") is True and [p["name"] for p in pi.get("partitions", [])] == ["boot", "vendor_boot"], pi)
    pout = os.path.join(tmp, "payload_out")
    r = c.call("payload_extract", {"path": fx["payload"], "outdir": pout, "names": ["boot"]})
    pe = r["result"]
    chk("payload_extract ok", pe.get("ok") is True and len(pe.get("files", [])) == 1, pe)
    pfile = os.path.join(pout, "boot.img")
    chk("payload_extract 字节一致", os.path.isfile(pfile) and open(pfile, "rb").read() ==
        __import__("test_offline").BOOT_DATA)

    # fix 29：清单 SHA256 / 默认输出目录 / headers 解析（仅 URL 生效）
    pinfo29 = c.call("payload_info", {"path": fx["payload"]})["result"]
    pim = {p["name"]: p for p in pinfo29.get("partitions", [])}
    chk("payload_info 清单带 SHA256 + 可读大小（manifest PartitionInfo.hash）",
        pinfo29.get("ok") is True and pim.get("boot", {}).get("sha256") == hashlib.sha256(
            __import__("test_offline").BOOT_DATA).hexdigest()
        and bool(pim.get("boot", {}).get("sizeText")), pim.get("boot"))
    r = c.call("payload_extract", {"path": fx["payload"], "names": ["boot"]})
    pdf = r["result"]
    chk("payload_extract 省略 outdir → 默认落盘 data/payload_out/boot.img",
        pdf.get("ok") is True and os.path.basename(os.path.normpath(pdf.get("out", ""))) == "payload_out"
        and os.path.isfile(os.path.join(pdf.get("out", ""), "boot.img")), pdf.get("out"))
    import threading as _th29
    _ev29 = _th29.Event()
    _ev29.set()
    _co29 = os.path.join(tmp, "payload_cancel_out")
    _rc29 = __import__("offline").payload_extract(fx["payload"], _co29, names=["boot"], cancel_event=_ev29)
    chk("payload_extract 预取消（cancel_event 已置位）→ cancelled=True · 不写镜像",
        _rc29.get("ok") is False and _rc29.get("cancelled") is True and _rc29.get("error") == "已中止"
        and not os.path.isfile(os.path.join(_co29, "boot.img")), _rc29)
    _h1, _e1 = _srv._payload_headers("http://x/y", {"headers": "Authorization: Bearer x\n\nUser-Agent: test"})
    _h2, _e2 = _srv._payload_headers("C:/local.bin", {"headers": "this line has no colon"})
    _h3, _e3 = _srv._payload_headers("https://x/y", {"headers": "this line has no colon"})
    chk("payload headers：合法多行解析 / 本地文件忽略 headers / URL 非法行明确报错",
        _h1 == {"Authorization": "Bearer x", "User-Agent": "test"}
        and _h2 == {} and _e2 == "" and _e3.startswith("请求头有误"), (_h1, _e2, _e3))

    # 真实 HTTP 服务：URL + 自定义鉴权头 / headers 进缓存键 / 401 不泄露 token
    import http.server
    import threading
    _payload_bytes = open(fx["payload"], "rb").read()
    served = []

    class _H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            served.append({k.lower(): v for k, v in self.headers.items()})
            if self.headers.get("Authorization") != "Bearer deep-token":
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(_payload_bytes)))
            self.end_headers()
            self.wfile.write(_payload_bytes)

        def log_message(self, *a):
            pass

    hsrv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=hsrv.serve_forever, daemon=True).start()
    _url = "http://127.0.0.1:%d/ota/payload.bin" % hsrv.server_address[1]
    try:
        u1 = c.call("payload_info", {"path": _url, "headers": "Authorization: Bearer deep-token\nX-Deep: yes"})["result"]
        s1 = served[-1] if served else {}
        u2 = c.call("payload_info", {"path": _url, "headers": "Authorization: Bearer deep-token\nX-Deep: no"})["result"]
        s2 = served[-1] if served else {}
        chk("payload URL + 自定义 headers：鉴权生效 · 2 分区 · 下载缓存键随 headers 区分",
            u1.get("ok") is True and u1.get("count") == 2 and u1.get("headerCount") == 2
            and s1.get("authorization") == "Bearer deep-token" and s1.get("x-deep") == "yes"
            and u2.get("ok") is True and s2.get("x-deep") == "no", (s1, s2, u1.get("error"), u2.get("error")))
        u3 = c.call("payload_info", {"path": _url})["result"]
        chk("payload URL 缺鉴权头 → 401 失败且日志不含 token",
            u3.get("ok") is False and "401" in (u3.get("error") or "")
            and not any("deep-token" in str(l) for l in c.logs), (u3.get("error"), c.logs[-3:]))
        u4 = c.call("payload_extract", {"path": _url, "outdir": os.path.join(tmp, "url_payload_out"),
                                        "names": ["boot"], "headers": "Authorization: Bearer deep-token\nX-Deep: yes"})["result"]
        uf = os.path.join(tmp, "url_payload_out", "boot.img")
        chk("payload URL 解包（带 headers，命中首轮缓存）字节一致",
            u4.get("ok") is True and os.path.isfile(uf) and open(uf, "rb").read() == __import__("test_offline").BOOT_DATA,
            u4.get("error") or u4.get("files"))
        u5 = c.call("payload_info", {"path": _url, "headers": "Authorization Bearer\tbad"})["result"]
        chk("payload URL 非法请求头 → 明确报错且不发请求",
            u5.get("ok") is False and "请求头有误" in (u5.get("error") or "") and len(served) == 3,
            (u5.get("error"), len(served)))
    finally:
        hsrv.shutdown()
        hsrv.server_close()

    # ---- payload（真实 8.4GB 固件包，只读 metadata + 解最小分区）
    if fx.get("real_payload"):
        t0 = time.time()
        r = c.call("payload_info", {"path": fx["real_payload"]})
        rp = r["result"]
        ok = rp.get("ok") is True and len(rp.get("partitions", [])) >= 3
        chk("payload_info(真实固件包) ok · %.1fs" % (time.time() - t0), ok,
            rp.get("error") or rp.get("count"))
        if ok:
            rp_sorted = sorted(rp["partitions"], key=lambda x: x["size"])
            small = rp_sorted[0]
            rout = os.path.join(tmp, "real_payload_out")
            r2 = c.call("payload_extract", {"path": fx["real_payload"], "outdir": rout,
                                             "names": [small["name"]], "workers": 2})
            re_ = r2["result"]
            fp = os.path.join(rout, small["name"] + ".img")
            chk("payload_extract(真实固件包 %s %d B) 字节数一致" % (small["name"], small["size"]),
                re_.get("ok") is True and os.path.isfile(fp) and os.path.getsize(fp) == small["size"],
                re_.get("error") or re_.get("files"))
    else:
        skip("真实 payload.bin", "本机未找到（MTKDL_TEST_PAYLOAD 未设）")

    # ==== fix 28：完整擦除（es 写零）/ 恢复出厂 / preloader 引导区 / 备份 preloader / 恢复前增强预检 ====
    def _rd(nm):
        fp = os.path.join(tmp, "rd_" + nm + ".bin")
        c.call("cmd", {"argv": ["r", nm, fp]})
        return open(fp, "rb").read() if os.path.isfile(fp) else b""

    r = c.call("erase", {"name": "nvram", "mode": "full"}); ef = r["result"]
    chk("erase full（es 逐扇区写零）：nvram 16KB → 全 0x00",
        ef.get("ok") is True and ef.get("mode") == "full" and ef.get("sectors") == 4
        and _rd("nvram") == b"\x00" * 16384, ef.get("error") or ef.get("sectors"))
    r = c.call("erase", {"name": "nvram", "mode": "quick"}); eq = r["result"]
    chk("erase quick（e FORMAT）：nvram → 全 0xFF", eq.get("ok") is True and _rd("nvram") == b"\xff" * 16384, eq.get("error"))
    r = c.call("factory_reset", {"names": ["nvram"]})
    chk("factory_reset 拒绝非出厂清单分区（nvram）",
        r["result"].get("ok") is False and "只允许" in (r["result"].get("error") or ""), r["result"].get("error"))
    r = c.call("factory_reset", {"names": ["userdata"], "mode": "quick"}); fq = r["result"]
    chk("factory_reset quick：userdata → 0xFF（只擦所选）",
        fq.get("ok") is True and fq.get("names") == ["userdata"] and set(_rd("userdata")) == {0xFF},
        fq.get("error") or fq.get("total"))
    r = c.call("factory_reset", {"mode": "full"}); ff = r["result"]
    chk("factory_reset full（写零）：userdata → 0x00",
        ff.get("ok") is True and ff.get("done") == 1 and set(_rd("userdata")) == {0x00},
        ff.get("error") or ff.get("names"))

    # preloader 写激活槽（手动 boot1）/ 超容量拒绝 / 无槽不瞎猜
    plp = os.path.join(tmp, "pre28.bin")
    pdata = bytes((i * 13 + 7) % 256 for i in range(0x1234))
    open(plp, "wb").write(pdata)
    r = c.call("preloader_write", {"path": plp, "boot": "boot1"}); pw = r["result"]
    pb1 = os.path.join(tmp, "pb1_rd.bin")
    c.call("cmd", {"argv": ["ro", "0x0", hex(len(pdata)), pb1, "--parttype", "boot1"]})
    chk("preloader_write boot1：w preloader <img> --parttype boot1 + 回读一致",
        pw.get("ok") is True and pw.get("boot") == "boot1"
        and os.path.isfile(pb1) and open(pb1, "rb").read() == pdata, pw.get("error") or pw.get("rc"))
    bigp = os.path.join(tmp, "pre_big.bin")
    open(bigp, "wb").write(b"\x11" * 0x400001)
    r = c.call("preloader_write", {"path": bigp, "boot": "boot1"})
    chk("preloader_write >4MB → 硬拒绝",
        r["result"].get("ok") is False and "超过引导区容量" in (r["result"].get("error") or ""), r["result"].get("error"))
    midp = os.path.join(tmp, "pre_3mb.bin")
    open(midp, "wb").write(b"\x12" * 0x300000)
    r = c.call("preloader_write", {"path": midp, "boot": "boot1"})
    chk("preloader_write 3MB > DA 上报的 boot1 2MB → 硬拒绝（不是写死 4MB）",
        r["result"].get("ok") is False and "超过引导区容量" in (r["result"].get("error") or "")
        and r["result"].get("capacity") == 0x200000 and r["result"].get("capacitySource") == "da",
        r["result"].get("error"))
    r = c.call("preloader_write", {"path": plp})
    chk("preloader_write 无激活槽且未手动指定 → 拒绝（不瞎猜槽）",
        r["result"].get("ok") is False and "尚未判定激活槽" in (r["result"].get("error") or ""), r["result"].get("error"))

    # backup + preloader 引导区 + manifest 几何/GUID/平台
    bk28 = os.path.join(tmp, "backup28")
    c.call("gpt_backup", {"dir": bk28})
    oboot = _rd("boot_a")
    r = c.call("backup", {"names": ["boot_a", "nvram"], "dir": bk28, "scope": "custom", "preloader": True}); b28 = r["result"]
    man28 = json.load(open(os.path.join(bk28, "manifest.json"), encoding="utf-8"))
    pre_items = [x["name"] for x in man28["partitions"] if x["name"].startswith("preloader_raw_")]
    chk("backup 同时备份 preloader 引导区：boot1/boot2 两槽 + 进 manifest",
        b28.get("ok") is True and b28.get("preloaderCount") == 2
        and pre_items == ["preloader_raw_boot1", "preloader_raw_boot2"]
        and os.path.isfile(os.path.join(bk28, "preloader_raw_boot1.bin")), pre_items)
    prem = {x["name"]: x for x in man28["partitions"] if x["name"].startswith("preloader_raw_")}
    chk("preloader 引导区备份按 DA 上报的 2MB 读取（非默认 4MB）",
        os.path.getsize(os.path.join(bk28, "preloader_raw_boot1.bin")) == 0x200000
        and os.path.getsize(os.path.join(bk28, "preloader_raw_boot2.bin")) == 0x200000
        and prem["preloader_raw_boot1"].get("regionSize") == 0x200000
        and prem["preloader_raw_boot1"].get("regionSource") == "da",
        {k: (v.get("size"), v.get("regionSize"), v.get("regionSource")) for k, v in prem.items()})
    chk("manifest 记录设备几何 / 磁盘 GUID / 平台（供恢复前预检）",
        man28.get("sector_size") == 4096 and man28.get("total_sectors") == 2048
        and bool(man28.get("disk_guid")) and man28.get("platform") == "MT6991",
        {k: man28.get(k) for k in ("sector_size", "total_sectors", "platform")})
    vv = c.call("verify", {"dir": bk28})["result"]
    chk("verify 含 preloader 引导区文件：4 项全过", vv.get("ok") is True and vv.get("total") == 4, vv)
    bd28 = c.call("backup_diff", {"dir": bk28})["result"]
    chk("backup_diff 忽略 preloader 引导区项（backupCount=2）",
        bd28.get("backupCount") == 2 and "preloader_raw_boot1" not in bd28.get("extra", []), bd28.get("extra"))
    bn = c.call("backup_names", {"dir": bk28})["result"]
    chk("backup_names 供 Flash 备份联动：boot_a / nvram", bn.get("names") == ["boot_a", "nvram"], bn)
    pf = c.call("restore_preflight", {"dir": bk28})["result"]
    pstate = {x["key"]: x["state"] for x in pf.get("checks", [])}
    chk("restore_preflight：扇区/容量/GUID/目标分区 pass + preloader warn + 机型 warn",
        pf.get("ok") is True and pf.get("pass") is True and pstate.get("sector") == "pass"
        and pstate.get("capacity") == "pass" and pstate.get("guid") == "pass" and pstate.get("targets") == "pass"
        and pstate.get("preloader") == "warn" and pstate.get("model") == "warn",
        (pf.get("errors"), pstate))
    pf2 = c.call("restore_preflight", {"dir": bk28, "withGpt": True})["result"]
    pstate2 = {x["key"]: x["state"] for x in pf2.get("checks", [])}
    chk("restore_preflight(withGpt)：备份 GPT 校验 + 几何一致性 pass",
        pf2.get("pass") is True and pstate2.get("gpt") == "pass" and pstate2.get("gpt_geom") == "pass",
        [(x["key"], x["state"]) for x in pf2.get("checks", []) if x["state"] != "pass"])

    def _tamper(tag, fn):
        d = os.path.join(tmp, "bk28_" + tag)
        if os.path.isdir(d):
            shutil.rmtree(d)
        shutil.copytree(bk28, d)
        m = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))
        fn(m)
        json.dump(m, open(os.path.join(d, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False)
        return c.call("restore_preflight", {"dir": d})["result"]

    t = _tamper("sector", lambda m: m.__setitem__("sector_size", 512))
    chk("restore_preflight 拦截：扇区大小不一致（512 vs 4096）",
        t.get("pass") is False and any("扇区" in e for e in t.get("errors", [])), t.get("errors"))
    t = _tamper("total", lambda m: m.__setitem__("total_sectors", 1024))
    chk("restore_preflight 拦截：整盘容量不一致（1024 vs 2048 扇区）",
        t.get("pass") is False and any("磁盘容量" in e for e in t.get("errors", [])), t.get("errors"))
    t = _tamper("guid", lambda m: m.__setitem__("disk_guid", "11111111-2222-3333-4444-555555555555"))
    chk("restore_preflight 拦截：磁盘 GUID 不一致",
        t.get("pass") is False and any("GUID" in e for e in t.get("errors", [])), t.get("errors"))
    t = _tamper("platform", lambda m: m.__setitem__("platform", "MT9999"))
    chk("restore_preflight 拦截：平台/芯片不一致",
        t.get("pass") is False and any("平台" in e for e in t.get("errors", [])), t.get("errors"))
    t = _tamper("offset", lambda m: m["partitions"][0].__setitem__("offset", "0x0"))
    chk("restore_preflight 起始扇区不一致 → 只提醒不硬拒",
        t.get("pass") is True and any("起始扇区" in w for w in t.get("warnings", [])),
        (t.get("errors"), t.get("warnings")))
    t = _tamper("zeroguid", lambda m: m.__setitem__("disk_guid", "00000000-0000-0000-0000-000000000000"))
    chk("restore_preflight 磁盘 GUID 全 0（不可比）→ pass 不误拒", t.get("pass") is True, t.get("errors"))
    gd = os.path.join(tmp, "bk28_gptgeom")
    if os.path.isdir(gd):
        shutil.rmtree(gd)
    shutil.copytree(bk28, gd)
    gj = json.load(open(os.path.join(gd, "gpt.json"), encoding="utf-8"))
    gj["total_sectors"] = 1024
    json.dump(gj, open(os.path.join(gd, "gpt.json"), "w", encoding="utf-8"))
    t = c.call("restore_preflight", {"dir": gd, "withGpt": True})["result"]
    chk("restore_preflight(withGpt) 拦截：gpt.json 几何与 manifest/设备不一致",
        t.get("pass") is False and any("GPT" in e for e in t.get("errors", [])), t.get("errors"))
    r = c.call("restore", {"dir": os.path.join(tmp, "bk28_sector")})
    chk("restore 内部再预检：扇区不符 → 拒绝（preflightFailed）",
        r["result"].get("ok") is False and r["result"].get("preflightFailed") is True, r["result"].get("error"))
    c.call("erase", {"name": "boot_a", "mode": "full"})
    chk("boot_a 完整擦除（写零）→ 0x00", set(_rd("boot_a")) == {0x00})
    r = c.call("restore", {"dir": bk28}); rs = r["result"]
    chk("restore：恢复 boot_a/nvram（跨完整擦除）+ 跳过 preloader 引导区并提示",
        rs.get("ok") is True and rs.get("okCount") == 2
        and rs.get("preloaderSkipped") == ["preloader_raw_boot1", "preloader_raw_boot2"]
        and _rd("boot_a") == oboot, rs.get("error") or rs.get("preloaderSkipped"))

    # ==== fix 28：payload 直刷（计划 / 目标槽 / 逻辑拒绝 / 危险默认 / 实际写入） ====
    r = c.call("payload_plan", {"path": fx["pf_payload"], "slot": "a"}); pp = r["result"]
    prm = {x["name"]: x for x in pp.get("partitions", [])}
    chk("payload_plan：boot→boot_a · system 逻辑 · userdata 危险默认不勾 · vendor_boot 未匹配",
        pp.get("ok") is True and prm.get("boot", {}).get("target") == "boot_a"
        and prm.get("system", {}).get("logical") is True
        and prm.get("userdata", {}).get("danger") and prm.get("userdata", {}).get("selected") is False
        and prm.get("vendor_boot", {}).get("resolved") is False,
        {k: (v.get("target"), v.get("logical"), v.get("danger")) for k, v in prm.items()})
    r = c.call("payload_plan", {"path": fx["pf_payload"], "slot": "b"}); pbm = {x["name"]: x for x in r["result"].get("partitions", [])}
    chk("payload_plan 槽 B：boot → boot_b", pbm.get("boot", {}).get("target") == "boot_b", pbm.get("boot"))
    r = c.call("payload_flash", {"path": fx["pf_payload"], "names": ["system"], "slot": "a"})
    chk("payload_flash 逻辑分区 → 硬拒绝（不按名 w）",
        r["result"].get("ok") is False and "逻辑分区" in (r["result"].get("error") or ""), r["result"].get("error"))
    r = c.call("payload_flash", {"path": fx["pf_payload"], "names": ["vendor_boot"], "slot": "a"})
    chk("payload_flash 未匹配目标 → 拒绝并点名",
        r["result"].get("ok") is False and "vendor_boot" in (r["result"].get("error") or ""), r["result"].get("error"))
    r = c.call("payload_flash", {"path": fx["pf_payload"], "names": ["boot"], "slot": "a"}); pfA = r["result"]
    chk("payload_flash 直刷槽 A：仅解 boot → boot_a 写入 payload 数据",
        pfA.get("ok") is True and pfA.get("targets") == {"boot": "boot_a"}
        and _rd("boot_a")[:4096] == __import__("test_offline").BOOT_DATA, pfA.get("error"))
    r = c.call("payload_flash", {"path": fx["pf_payload"], "names": ["boot"], "slot": "b"}); pfB = r["result"]
    chk("payload_flash 直刷槽 B：仅解 boot → boot_b 写入 payload 数据",
        pfB.get("ok") is True and pfB.get("targets") == {"boot": "boot_b"}
        and _rd("boot_b")[:4096] == __import__("test_offline").BOOT_DATA, pfB.get("error"))

    # ==== fix 28：GPT 工坊（scatter → 预览 / 128 槽生成 / 分析 / Patch 保留 GUID / 双模式写回） ====
    af = c.call("gpt_autofill")["result"]
    chk("gpt_autofill：UFS / 扇区 4096 / 磁盘 8MB + boot1/boot2 各 2MB（DA 上报）",
        af.get("ok") is True and af.get("storage") == "ufs" and af.get("sectorSize") == 4096
        and af.get("diskBytes") == 8388608 and af.get("boot1Size") == 0x200000
        and af.get("boot2Size") == 0x200000 and af.get("boot1Source") == "da"
        and af.get("boot2Source") == "da" and af.get("platform") == "MT6991", af)
    _dm = _srv._RE_DSH_STORAGE.search("@@DSH_STORAGE ufs 0x1000 0x200000 0x300000@@")
    _mm = _srv._RE_MODEL_LINE.search("Device model: Foo Bar 5G")
    chk("DA marker / 机型日志解析：STORAGE 四字段 + Device model 行；无 model 不猜",
        bool(_dm) and _dm.group(1) == "ufs" and _dm.group(2) == "0x1000"
        and _dm.group(3) == "0x200000" and _dm.group(4) == "0x300000"
        and bool(_mm) and _mm.group(1) == "Foo Bar 5G"
        and _srv._RE_MODEL_LINE.search("no model line here") is None, "")
    sc28 = fx["scatter28"]
    lay28 = c.call("gpt_layout", {"scatter": sc28, "storage": "ufs", "diskSize": "8388608"})["result"]
    laymap = {e["name"]: e for e in lay28.get("entries", [])}
    chk("gpt_layout：7 分区 · boot_a 6..13 / preloader 1500..1507 · 保留区 6/5 LBA",
        lay28.get("ok") is True and len(lay28.get("entries", [])) == 7
        and laymap.get("boot_a", {}).get("firstLba") == 6 and laymap.get("boot_a", {}).get("lastLba") == 13
        and laymap.get("preloader", {}).get("firstLba") == 1500
        and lay28.get("pgptRegionLba") == 6 and lay28.get("sgptRegionLba") == 5, lay28.get("error"))
    laybad = c.call("gpt_layout", {"scatter": sc28, "storage": "emmc", "diskSize": "8388608"})["result"]
    chk("gpt_layout：存储类型选错（emmc）→ 拒绝（scatter 无 emmc 段）", laybad.get("ok") is False, laybad.get("error"))
    gbdir = os.path.join(tmp, "gpt_studio_gen")
    gb = c.call("gpt_build", {"scatter": sc28, "storage": "ufs", "diskSize": "8388608", "out": gbdir})["result"]
    chk("gpt_build 生成：128 表项 · PGPT 0x6000 / SGPT 0x5000 落盘",
        gb.get("ok") is True and gb.get("mode") == "generate" and gb.get("numEntries") == 128
        and gb.get("pgptSize") == 0x6000 and gb.get("sgptSize") == 0x5000
        and os.path.getsize(gb.get("pgptPath", "")) == 0x6000, {k: gb.get(k) for k in ("mode", "numEntries", "pgptSize", "sgptSize")})
    ga = c.call("gpt_analyze", {"path": gb.get("pgptPath", "")})["result"]
    chk("gpt_analyze：回读 7 分区 + GUID + 几何合法 + 磁盘 GUID 一致",
        ga.get("ok") is True and ga.get("valid") is True and len(ga.get("entries", [])) == 7
        and ga.get("totalLba") == 2048 and ga.get("diskGuid") == gb.get("diskGuid"), ga.get("error") or ga.get("errors"))
    gp = c.call("gpt_build", {"scatter": sc28, "storage": "ufs", "diskSize": "8388608",
                              "out": os.path.join(tmp, "gpt_studio_patch"), "existing": gb.get("pgptPath")})["result"]
    ug0 = {e["name"]: e["uniqueGuid"] for e in ga.get("entries", [])}
    ug1 = {e["name"]: e["uniqueGuid"] for e in gp.get("entries", []) if e.get("preservedGuid")}
    chk("gpt_build Patch：保留 7 个原 unique GUID + 原磁盘 GUID · 7 表项",
        gp.get("ok") is True and gp.get("mode") == "patch" and gp.get("preservedCount") == 7
        and gp.get("numEntries") == 7 and gp.get("diskGuid") == gb.get("diskGuid") and ug1 == ug0,
        gp.get("error") or gp.get("preservedCount"))
    gfl = c.call("gpt_flash", {"pgpt": gb.get("pgptPath"), "sgpt": gb.get("sgptPath"), "mode": "name", "storage": "ufs"})["result"]
    chk("gpt_flash 规范写法 w gpt：2 步成功 + 写前自动备份 + 读回校验通过",
        gfl.get("ok") is True and gfl.get("done") == 2 and bool(gfl.get("autoBackup"))
        and (gfl.get("verify") or {}).get("ok") is True
        and any("w gpt" in " ".join(x.get("argv", [])) for x in gfl.get("steps", [])),
        gfl.get("error") or gfl.get("steps"))
    gfr = c.call("gpt_flash", {"pgpt": gp.get("pgptPath"), "sgpt": gp.get("sgptPath"), "mode": "raw", "storage": "ufs"})["result"]
    chk("gpt_flash 按地址：wo 0x0 … --parttype user + SGPT 盘尾 0x7FB000 · 读回校验通过",
        gfr.get("ok") is True and (gfr.get("verify") or {}).get("ok") is True
        and any("--parttype" in " ".join(x.get("argv", [])) and "user" in " ".join(x.get("argv", []))
                for x in gfr.get("steps", []))
        and gfr.get("sgptOffset") == 0x7FB000, gfr.get("error") or gfr.get("steps"))
    r = c.call("gpt_flash", {"pgpt": gb.get("pgptPath"), "mode": "raw", "storage": "ufs"})
    chk("gpt_flash 按地址缺 SGPT → 拒绝",
        r["result"].get("ok") is False and "SGPT" in (r["result"].get("error") or ""), r["result"].get("error"))
    gv3 = c.call("gpt_verify")["result"]
    chk("GPT 工坊写回后 gpt_verify：7 分区合法（含 preloader）",
        gv3.get("ok") is True and (gv3.get("summary") or {}).get("partitions") == 7, gv3.get("errors"))

    # ==== fix 29：scatter 固件包（is_download / 引导区 / sparse / super / 容量） ====
    fscan = c.call("firmware_scan", {"source": fx["fw_pkg"]})["result"]
    fit = {x["name"]: x for x in fscan.get("items", [])}
    chk("firmware_scan：5 项 · nvram(is_download=false) 跳过 · 默认只勾 boot_a",
        fscan.get("ok") is True and list(fit) == ["boot_a", "persist", "userdata", "super", "preloader"]
        and fit["boot_a"]["selected"] is True
        and not fit["persist"]["selected"] and not fit["userdata"]["selected"]
        and not fit["super"]["selected"] and not fit["preloader"]["selected"]
        and fscan.get("counts", {}).get("total") == 5 and fscan.get("counts", {}).get("selected") == 1,
        fscan.get("counts"))
    chk("firmware_scan：persist=sparse · userdata=危险 · preloader=boot1/引导区 · super=需合成且 blocked",
        fit["persist"]["sparse"] is True and bool(fit["persist"]["rawSize"])
        and bool(fit["userdata"]["danger"]) and fit["preloader"]["parttype"] == "boot1"
        and fit["preloader"]["danger"] and fit["preloader"]["targetExists"] is None
        and fit["super"]["needsSynth"] is True and "尚未合成" in fit["super"]["blocked"]
        and fit["boot_a"]["targetExists"] is True and fit["boot_a"]["blocked"] == "",
        {k: (v.get("sparse"), v.get("danger"), v.get("parttype"), v.get("blocked")) for k, v in fit.items()})
    chk("firmware_scan：存储类型/引导区容量来自 DA（UFS · boot1/2 2MB · source=da）",
        fscan.get("storage") == "ufs" and fscan.get("storageSource") == "device"
        and fscan.get("boot1Cap") == 0x200000 and fscan.get("boot2Cap") == 0x200000
        and fscan.get("boot1Source") == "da" and fscan.get("boot2Source") == "da"
        and fscan.get("gptReady") is True, fscan.get("storage"))
    fsr = c.call("firmware_scan", {"source": fx["fw_pkg_ready"]})["result"]
    fitr = {x["name"]: x for x in fsr.get("items", [])}
    chk("firmware_scan（已有 IMAGES/super.img）：super 不再 needsSynth / blocked，默认仍不勾",
        fsr.get("ok") is True and fitr["super"]["needsSynth"] is False
        and fitr["super"]["selected"] is False and fitr["super"]["blocked"] == ""
        and fitr["super"]["targetExists"] is True, fitr["super"].get("blocked"))
    r = c.call("firmware_scan", {"source": fx["fw_pkg"], "storage": "emmc"})["result"]
    chk("firmware_scan：存储类型选 emmc（scatter 无 EMMC 段）→ 拒绝",
        r.get("ok") is False and "EMMC" in (r.get("error") or "").upper(), r.get("error"))
    scfile = os.path.join(fx["fw_pkg"], "IMAGES", "MT6991_Android_scatter.xml")
    r = c.call("firmware_scan", {"source": scfile})["result"]
    chk("firmware_scan：直接传 IMAGES 下的 scatter 文件 → 自动定位固件包",
        r.get("ok") is True and os.path.normcase(os.path.abspath(r.get("pkg", ""))) ==
        os.path.normcase(os.path.abspath(fx["fw_pkg"])), r.get("pkg"))
    r = c.call("firmware_scan", {"source": fx["fw_zip_payload"]})["result"]
    chk("firmware_scan：含 payload.bin 的 OTA ZIP → kind=payload（转 payload 直刷）",
        r.get("ok") is True and r.get("kind") == "payload" and r.get("zip") is True, r)
    r = c.call("firmware_scan", {"source": fx["fw_zip_nopayload"]})["result"]
    chk("firmware_scan：不含 payload 的 ZIP → 拒绝并提示解压（不处理 scatter-in-zip）",
        r.get("ok") is False and "没有 payload.bin" in (r.get("error") or ""), r.get("error"))
    for _tag, _pr in (("空选", {"source": fx["fw_pkg_ready"], "names": []}),
                      ("重复", {"source": fx["fw_pkg_ready"], "names": ["boot_a", "boot_a"]}),
                      ("清单外", {"source": fx["fw_pkg_ready"], "names": ["nvram"]})):
        r = c.call("firmware_flash", _pr)["result"]
        chk("firmware_flash 参数校验：%s → 拒绝" % _tag, r.get("ok") is False, r.get("error"))
    _ba0 = _rd("boot_a")
    r = c.call("firmware_flash", {"source": fx["fw_pkg"], "names": ["boot_a", "super"]})["result"]
    chk("firmware_flash 勾选未合成的 super → preflightFailed、点明 super、boot_a 未写",
        r.get("ok") is False and r.get("preflightFailed") is True
        and "super" in (r.get("error") or "") and "合成" in (r.get("error") or "")
        and _rd("boot_a") == _ba0, r.get("error"))
    # 3MB preloader > DA 上报的 2MB → 扫描 blocked + 刷写预检拒绝（若写死 4MB 则会误放行）
    bigpkg = os.path.join(tmp, "fw_pkg_bigpre")
    if os.path.isdir(bigpkg):
        shutil.rmtree(bigpkg)
    shutil.copytree(fx["fw_pkg"], bigpkg)
    open(os.path.join(bigpkg, "IMAGES", "preloader.bin"), "wb").write(b"\x33" * 0x300000)
    r = c.call("firmware_scan", {"source": bigpkg})["result"]
    bigpre = {x["name"]: x for x in r.get("items", [])}["preloader"]
    chk("firmware_scan：preloader 3MB > 引导区 2MB（DA）→ blocked 点名容量",
        "超过 boot1 引导区容量" in (bigpre.get("blocked") or "") and "2.0 MB" in (bigpre.get("blocked") or ""),
        bigpre.get("blocked"))
    r = c.call("firmware_flash", {"source": bigpkg, "names": ["preloader"]})["result"]
    chk("firmware_flash：preloader 3MB > DA 上报 2MB → preflightFailed（未写引导区）",
        r.get("ok") is False and r.get("preflightFailed") is True
        and "引导区容量" in (r.get("error") or ""), r.get("error"))
    # 实际刷写：boot_a（普通 w）+ persist（sparse 展开）+ preloader（wo 0x0 --parttype boot1）
    fwres = c.call("firmware_flash", {"source": fx["fw_pkg_ready"],
                                       "names": ["boot_a", "persist", "preloader"]})["result"]
    fwsteps = fwres.get("steps", [])
    chk("firmware_flash：3/3（boot_a w · persist sparse 展开后 w · preloader wo --parttype boot1）· 临时目录清理",
        fwres.get("ok") is True and fwres.get("done") == 3 and fwres.get("total") == 3
        and fwres.get("expanded") == 1 and fwres.get("cleaned") is True
        and any(s["name"] == "persist" and s["args"][0] == "w" and s["args"][2].endswith(".raw") for s in fwsteps)
        and any(s["name"] == "preloader" and s["args"][:2] == ["wo", "0x0"]
                and s["args"][-2:] == ["--parttype", "boot1"] for s in fwsteps),
        fwres.get("error") or [(s["name"], s["args"][:2]) for s in fwsteps])
    _b1rd = os.path.join(tmp, "fw_boot1_rd.bin")
    c.call("cmd", {"argv": ["ro", "0x0", "0x1000", _b1rd, "--parttype", "boot1"]})
    chk("固件包读回：boot_a=镜像 · persist 前 16KB=sparse 展开 raw · boot1=preloader 镜像",
        _rd("boot_a") == fx["fw_boot_data"]
        and _rd("persist")[:0x4000] == fx["fw_persist_raw"]
        and os.path.isfile(_b1rd) and open(_b1rd, "rb").read() == b"\x50" * 0x1000,
        (len(_rd("boot_a")), len(_rd("persist"))))
    r = c.call("firmware_flash", {"source": fx["fw_pkg_ready"], "names": ["super"]})["result"]
    chk("firmware_flash：已有 super.img → w super 整体写入 4KB",
        r.get("ok") is True and r.get("done") == 1
        and r.get("steps", [{}])[0].get("args", [])[:2] == ["w", "super"]
        and _rd("super")[:0x1000] == b"\x99" * 0x1000, r.get("error"))
    r = c.call("firmware_flash", {"source": fx["fw_pkg_ready"], "names": ["userdata"]})["result"]
    chk("firmware_flash：危险项 userdata 仅显式勾选时允许刷写",
        r.get("ok") is True and _rd("userdata")[:0x1000] == b"\x55" * 0x1000, r.get("error"))

    # ==== fix 29：super 页直接刷写（sparse 拒 / 容量拒 / raw w super） ====
    r = c.call("super_flash", {"path": os.path.join(fx["fw_pkg"], "IMAGES", "persist.img")})["result"]
    chk("super_flash：sparse super.img → 直接拒绝（不把稀疏元数据写进 super）",
        r.get("ok") is False and r.get("sparse") is True and "sparse" in (r.get("error") or ""), r.get("error"))
    sfo = os.path.join(tmp, "super_overcap.img")
    open(sfo, "wb").write(b"\x00" * 0x190001)     # super 分区 400*4096 = 0x190000
    r = c.call("super_flash", {"path": sfo})["result"]
    chk("super_flash：镜像 0x190001 > super 分区 0x190000 → 拒绝（防静默截断）",
        r.get("ok") is False and "超过 super 分区容量" in (r.get("error") or ""), r.get("error"))
    sfi = os.path.join(tmp, "super_ok.img")
    open(sfi, "wb").write(b"\xAB" * 0x4000)
    r = c.call("super_flash", {"path": sfi})["result"]
    chk("super_flash：raw super.img → w super 写入，读回一致",
        r.get("ok") is True and _rd("super")[:0x4000] == b"\xAB" * 0x4000, r.get("error") or r.get("rc"))

    # ==== fix 29：自定义绝对地址 rawaddr（容量 / 参数 / ro / wo） ====
    ra = _srv._raw
    rsrc = os.path.join(tmp, "rawaddr_src.bin")
    open(rsrc, "wb").write(b"\x77" * 0x1000)
    rbig = os.path.join(tmp, "rawaddr_big.bin")
    open(rbig, "wb").write(b"\x77" * 0x2001)

    def _ra_err(fn):
        try:
            fn()
            return ""
        except Exception as e:
            return str(e)

    _p_user = ra.prepare("user", "0x1000", "0x1000", rsrc, write=True)
    _p_b1 = ra.prepare("BOOT_1", 0, 0x1000, os.path.join(tmp, "rawaddr_o.bin"))
    chk("rawaddr.prepare：USER → wo 无 --parttype；BOOT_1 → ro + --parttype boot1",
        _p_user["args"] == ["wo", "0x1000", "0x1000", os.path.abspath(rsrc)]
        and _p_b1["args"][0] == "ro" and _p_b1["args"][-2:] == ["--parttype", "boot1"], _p_b1["args"])
    chk("rawaddr.prepare：写 boot 区超容量 / 源文件大于指定长度 / 未知单元 / 零长度 → 均拒绝",
        "引导区容量" in _ra_err(lambda: ra.prepare("BOOT_2", 0, 0x300000, rsrc, write=True, region_size=0x200000))
        and "大于指定写入长度" in _ra_err(lambda: ra.prepare("USER", 0, 0x1000, rbig, write=True))
        and "未知单元" in _ra_err(lambda: ra.prepare("BAD", 0, 0x10, rsrc))
        and "大于 0" in _ra_err(lambda: ra.prepare("USER", 0, 0, rsrc)),
        "")
    rp1 = c.call("rawaddr_plan", {"unit": "BOOT_1", "start": "0x0", "size": "0x1000",
                                   "file": os.path.join(tmp, "rawaddr_b1.bin"), "mode": "read"})["result"]
    chk("rawaddr_plan：BOOT_1 读取 → 命令 ro 0x0 0x1000 … --parttype boot1 · 容量 2MB（DA 上报）",
        rp1.get("ok") is True and rp1.get("args", [])[:3] == ["ro", "0x0", "0x1000"]
        and rp1.get("args", [])[-2:] == ["--parttype", "boot1"]
        and rp1.get("capacity") == 0x200000 and rp1.get("capacitySource") == "da", rp1.get("error"))
    rp2 = c.call("rawaddr_plan", {"unit": "BOOT_1", "start": "0x0", "size": "0x300000",
                                   "file": rsrc, "mode": "write"})["result"]
    chk("rawaddr_plan：写 BOOT_1 3MB > 2MB（DA 上报）→ 拒绝（证明不是写死 4MB）",
        rp2.get("ok") is False and "超过 boot1 引导区容量" in (rp2.get("error") or "")
        and "2097152" in (rp2.get("error") or ""), rp2.get("error"))
    rb1 = os.path.join(tmp, "rawaddr_b1_rd.bin")
    rr1 = c.call("rawaddr_run", {"unit": "BOOT_1", "start": "0x0", "size": "0x1000", "file": rb1, "mode": "read"})["result"]
    chk("rawaddr_run：BOOT_1 读取成功且内容 = 引导区（ro --parttype boot1）",
        rr1.get("ok") is True and os.path.isfile(rb1) and open(rb1, "rb").read() == b"\x50" * 0x1000,
        rr1.get("error") or rr1.get("rc"))
    rr2 = c.call("rawaddr_run", {"unit": "USER", "start": "0x60000", "size": "0x1000", "file": rsrc, "mode": "write"})["result"]
    rb2 = os.path.join(tmp, "rawaddr_readback.bin")
    rr3 = c.call("rawaddr_run", {"unit": "USER", "start": "0x60000", "size": "0x1000", "file": rb2, "mode": "read"})["result"]
    chk("rawaddr_run：USER @0x60000 写入 0x1000 → 读回一致",
        rr2.get("ok") is True and rr3.get("ok") is True
        and os.path.isfile(rb2) and open(rb2, "rb").read() == b"\x77" * 0x1000, rr2.get("error") or rr3.get("error"))
    rr4 = c.call("rawaddr_run", {"unit": "USER", "start": "0x0", "size": "0x1000",
                                "file": os.path.join(tmp, "rawaddr_missing.bin"), "mode": "write"})["result"]
    rr5 = c.call("rawaddr_plan", {"unit": "USER", "start": "0x0", "size": "0x2000000",
                                  "file": os.path.join(tmp, "rawaddr_large.bin"), "mode": "read"})["result"]
    chk("rawaddr：源文件不存在 → 拒绝；≥16MB 读取只标 large（不阻止）",
        rr4.get("ok") is False and "不存在" in (rr4.get("error") or "")
        and rr5.get("ok") is True and rr5.get("large") is True and rr5.get("args", [])[0] == "ro",
        (rr4.get("error"), rr5.get("large")))

    # ---- LK（真实 lk.img）
    if fx.get("lk"):
        original = open(fx["lk"], "rb").read()
        r = c.call("lk_analyze", {"path": fx["lk"]})
        la = r["result"]
        chk("lk_analyze 真实 lk.img: 命中 %d" % len(la.get("hits", [])),
            la.get("ok") is True and len(la.get("hits", [])) > 0, la.get("error"))
        lout = os.path.join(tmp, "lk_patched.img")
        r = c.call("lk_patch", {"path": fx["lk"], "cats": 11, "out": lout})
        lp = r["result"]
        good = (lp.get("ok") is True and os.path.isfile(lout) and os.path.getsize(lout) == len(original)
                and open(lout, "rb").read() != original)
        chk("lk_patch 真实 lk.img → lk_patched.img（同大小、有改写）", good,
            lp.get("error") or lp.get("stats"))
        chk("lk_patch 有 ok 命中", (lp.get("stats") or {}).get("ok", 0) > 0, lp.get("stats"))
    else:
        skip("真实 lk.img", "本机未找到（MTKDL_TEST_LK 未设）")

    # ---- 工具页 cmd 白名单：每一条都成功
    pre = os.path.join(tmp, "preloader.bin")
    with open(pre, "wb") as f:
        f.write(b"\x5a" * 32768)
    robin = os.path.join(tmp, "ro.bin")
    tool_cmds = [
        ("gettargetconfig", ["gettargetconfig"]), ("logs", ["logs"]), ("footer", ["footer"]),
        ("dumpbrom", ["dumpbrom"]), ("dumppreloader", ["dumppreloader"]), ("crash", ["crash"]),
        ("da vbmeta 0", ["da", "vbmeta", "0"]), ("da vbmeta 1", ["da", "vbmeta", "1"]),
        ("da vbmeta 2", ["da", "vbmeta", "2"]), ("da vbmeta 3", ["da", "vbmeta", "3"]),
        ("da seccfg unlock", ["da", "seccfg", "unlock"]),
        ("da seccfg lock", ["da", "seccfg", "lock"]),
        ("da generatekeys", ["da", "generatekeys"]),
        ("r preloader", ["r", "preloader", os.path.join(tmp, "preloader_rd.bin")]),
        ("w preloader", ["w", "preloader", pre]),
        ("e preloader", ["e", "preloader"]),
        ("ro 0x0 0x1000", ["ro", "0x0", "0x1000", robin]),
        ("wo 0x60000 0x1000", ["wo", "0x60000", "0x1000", robin]),
        ("da rpmb r", ["da", "rpmb", "r", os.path.join(tmp, "rpmb.bin")]),
        ("da rpmb w", ["da", "rpmb", "w", os.path.join(tmp, "rpmb.bin")]),
        ("da rpmb e", ["da", "rpmb", "e"]),
        ("e persist", ["e", "persist"]),
    ]
    for name, argv in tool_cmds:
        rr = c.call("cmd", {"argv": argv})
        res = rr["result"]
        chk("cmd · " + name, res.get("ok") is True, res.get("text", "")[-160:] or res.get("error"))
    chk("cmd · r preloader 生成文件", os.path.isfile(os.path.join(tmp, "preloader_rd.bin")))
    chk("cmd · ro 生成文件 4096B", os.path.isfile(robin) and os.path.getsize(robin) == 4096)

    # ---- 重启目标 ×8（成功后会话释放 → 每个目标先重连再重启）
    for t in ("system", "fastboot", "factfact", "metameta", "factorym", "advemeta", "at+nboot", "meta2"):
        c.call("connect", {"mode": "C17", "via": "preloader"})
        r = c.call("restart", {"target": t})
        okr = r["result"].get("ok") is True and r["result"].get("disconnected") is True
        stc = c.call("state")["result"]["state"].get("connected") is False
        chk("restart · " + t + "（成功后 state 断开）", okr and stc,
            (r["result"].get("text", "")[-100:], r["result"].get("disconnected"), stc))

    # ---- catalog / settings / 断开
    r = c.call("catalog")
    chk("catalog 95 条", r["result"].get("count") == 95)
    r = c.call("settings_set", {"settings": {"deep": 1, "backupDir": os.path.join(tmp, "bk")}})
    r = c.call("settings_get")
    chk("settings 写入并读回", r["result"].get("settings", {}).get("deep") == 1)
    r = c.call("disconnect")
    chk("deep disconnect", r["result"].get("ok") is True)
    r = c.call("partitions")
    chk("断开后 partitions 被拒", r["result"].get("ok") is False)

    err = c.close()
    chk("deep 后端 stderr 无 Traceback", "Traceback" not in err, err[-400:])
    return set(c.called)


# -------------------------------------------------------------------- UI deep
def _cleanup_stale_webview():
    """清掉上一次失败测试残留的 MTKDeepLoader WebView2 进程（只杀命令行含 MTKDeepLoaderNext + mtkdl_ 的）。"""
    try:
        ps = ('Get-CimInstance Win32_Process -Filter "Name=\'msedgewebview2.exe\'" | '
              "Where-Object { $_.CommandLine -match 'MTKDeepLoaderNext' -and $_.CommandLine -match 'mtkdl_' } | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30)
    except Exception:
        pass


def ui_deep(root, exe, fix, out, py, expect_lk=True, expect_payload=True):
    """WebView2 版 v15 液态玻璃 UI 测试。

    旧的 Qt Widgets 自测（MTKDL_UISELFTEST）已换成 WebView2 宿主，所以这里测三层：
      1. exe 起后端 + WebView2 渲染 v15 页面 → MTKDL_WEBVIEW_SHOT 截真图；
      2. MTKDL_HOSTTEST_*：window.chrome.webview 桥（复制剪贴板 / 读本地文件）往返；
      3. tests/test_webui.py：Playwright 驱动 12 页真实点击流程（47 步）。
    """
    os.makedirs(out, exist_ok=True)
    _cleanup_stale_webview()
    shot = os.path.join(out, "ui_connect.png")
    htfile = os.path.join(out, "hosttest.txt")
    htout = os.path.join(out, "hosttest_out.json")
    with open(htfile, "w", encoding="utf-8") as f:
        f.write("mtkdl-host-bridge-selfcheck-0123456789")
    for f in (shot, htout):
        if os.path.isfile(f):
            os.remove(f)
    base_env = os.environ.copy()
    for k in ("MTKDL_ROOT", "MTKDL_OLD", "MTKDL_DATA", "MTKDL_WEBVIEW_DATA", "MTKDL_WEBVIEW_SHOT",
              "MTKDL_HOSTTEST_OUT", "MTKDL_HOSTTEST_FILE", "MTKDL_AUTOCLOSE_MS"):
        base_env.pop(k, None)
    base_env.update({
        "MTKDL_MOCK": "1", "MTKDL_PYTHON": py,
        "MTKDL_NO_ADB": "1",          # 测试里别去碰本机真手机 / 别启动 adb server
        "MTKDL_NO_FASTBOOT": "1",     # 也别碰本机真实 fastboot 设备
        "MTKDL_DATA": os.path.join(out, "data"),
        "MTKDL_WEBVIEW_DATA": os.path.join(out, "webview2"),
    })

    # 1) 截图（只设 SHOT：导航完成后截一张图就自动退出）
    env = dict(base_env)
    env.update({"MTKDL_WEBVIEW_SHOT": shot, "MTKDL_AUTOCLOSE_MS": "40000"})
    t0 = time.time()
    rc = -9
    try:
        rc = subprocess.run([exe], env=env, cwd=os.path.dirname(exe), timeout=150).returncode
    except subprocess.TimeoutExpired:
        pass
    chk("UI exe WebView2 启动/退出=0（%.0fs）" % (time.time() - t0), rc == 0, rc)
    ok = os.path.isfile(shot) and os.path.getsize(shot) > 100000
    dims = (0, 0)
    if ok:
        b = open(shot, "rb").read(24)
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            dims = struct.unpack(">II", b[16:24])
    chk("UI exe 截图 ui_connect.png（%dx%d）" % dims,
        ok and dims[0] >= 1000 and dims[1] >= 700, dims)

    # 2) host bridge（只设 HOSTTEST：JS 调 copy / readText → host 回包 → 写 out 后退出）
    env = dict(base_env)
    env.update({"MTKDL_HOSTTEST_OUT": htout, "MTKDL_HOSTTEST_FILE": htfile, "MTKDL_AUTOCLOSE_MS": "30000"})
    t0 = time.time()
    rc2 = -9
    try:
        rc2 = subprocess.run([exe], env=env, cwd=os.path.dirname(exe), timeout=120).returncode
    except subprocess.TimeoutExpired:
        pass
    chk("UI host bridge 自检退出=0（%.0fs）" % (time.time() - t0), rc2 == 0, rc2)
    htok = False
    detail = "no hosttest out"
    if os.path.isfile(htout):
        try:
            detail = open(htout, encoding="utf-8").read()[:240]
            ho = json.loads(detail)
            res = json.loads(json.loads(ho.get("result", "\"\"")) or "{}") if ho.get("result") else {}
            htok = ho.get("clipboard") == "MTKDL-HOSTTEST" and res.get("copy") is True and int(res.get("text") or 0) >= 30
        except Exception as e:
            detail += " :: " + str(e)
    chk("UI host bridge（window.chrome.webview → Qt：复制 / 读文件）", htok, detail)

    tw = os.path.join(root, "tests", "test_webui.py")
    if not os.path.isfile(tw):
        chk("tests/test_webui.py 存在", False, tw)
        return
    wout = os.path.join(out, "ui_webui.log")
    try:
        pw = subprocess.run([py, tw, "--root", root, "--out", os.path.join(out, "webui_shots")],
                            capture_output=True, text=True, encoding="utf-8", timeout=900)
        open(wout, "w", encoding="utf-8").write((pw.stdout or "") + "\n" + (pw.stderr or ""))
        tail = [l.strip() for l in (pw.stdout or "").splitlines() if "PASS" in l and "/" in l]
        chk("test_webui.py 全流程: " + (tail[-1] if tail else "no output"),
            pw.returncode == 0 and bool(tail), ((pw.stdout or "")[-500:] + (pw.stderr or "")[-300:]))
    except subprocess.TimeoutExpired:
        chk("test_webui.py 全流程（<900s）", False, "timeout")

    # ---- D. 全量 UI 按钮自检：每页每个控件逐一点击（含 16 工具卡 / 8 重启目标 / 诊断 / 95 条目）
    ba_out = os.path.join(out, "ui_buttons")
    ba_log = os.path.join(out, "ui_buttons.log")
    try:
        pb = subprocess.run([py, os.path.join(root, "tests", "test_ui_buttons.py"), "--root", root, "--out", ba_out],
                            capture_output=True, text=True, encoding="utf-8", timeout=1500)
        open(ba_log, "w", encoding="utf-8").write((pb.stdout or "") + "\n" + (pb.stderr or ""))
        tail_b = [l.strip() for l in (pb.stdout or "").splitlines() if l.startswith("==== UI BUTTONS")]
        chk("test_ui_buttons.py 全流程: " + (tail_b[-1] if tail_b else "no output"),
            pb.returncode == 0 and bool(tail_b), ((pb.stdout or "")[-700:] + (pb.stderr or "")[-300:]))
    except subprocess.TimeoutExpired:
        chk("test_ui_buttons.py 全流程（<1500s）", False, "timeout")

    # ---- E. 应用内更新专项：检查更新 / 已是最新 / 是-否确认 / 下载校验 / 后台更新启动（mock host）
    up_out = os.path.join(out, "update_test")
    up_log = os.path.join(out, "update_test.log")
    try:
        pu = subprocess.run([py, os.path.join(root, "tests", "test_update.py"), "--root", root, "--out", up_out],
                            capture_output=True, text=True, encoding="utf-8", timeout=600)
        open(up_log, "w", encoding="utf-8").write((pu.stdout or "") + "\n" + (pu.stderr or ""))
        tail_u = [l.strip() for l in (pu.stdout or "").splitlines() if l.startswith("==== UPDATE TEST")]
        chk("test_update.py 全流程: " + (tail_u[-1] if tail_u else "no output"),
            pu.returncode == 0 and bool(tail_u), ((pu.stdout or "")[-700:] + (pu.stderr or "")[-300:]))
    except subprocess.TimeoutExpired:
        chk("test_update.py 全流程（<600s）", False, "timeout")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT0)
    ap.add_argument("--py", default=sys.executable)
    ap.add_argument("--exe", default="")
    ap.add_argument("--lk", default="")
    ap.add_argument("--payload", default="")
    ap.add_argument("--fix", default="")
    ap.add_argument("--keep-fix", action="store_true")
    ap.add_argument("--skip-ui", action="store_true")
    ap.add_argument("--skip-backend", action="store_true")
    ap.add_argument("--skip-offline", action="store_true")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    exe = args.exe or os.path.join(root, "ui", "release", "MTKDeepLoaderNext.exe")
    real_lk = args.lk or find_real_lk()
    real_payload = args.payload or find_real_payload()
    # WebView2 在系统 %TEMP%（8.3 短路径 / 高噪声目录）下启动不稳定 → 测试临时目录放项目 dist 下。
    # 注意不要用 tempfile.mkdtemp：它在 Windows 上把目录 ACL 设为仅当前用户（OWNER RIGHTS，无 Users）；
    # 新版 WebView2 沙箱进程读不到这种 profile → 控制器约 30s 后报 0x80004004（E_ABORT）。
    # 用普通 os.makedirs 继承父目录（dist / %TEMP%）的 ACL（含 Users）即可稳定启动。
    _root_dist = os.path.join(root, "dist")
    _base_tmp = _root_dist if os.path.isdir(_root_dist) else tempfile.gettempdir()
    own_tmp = None
    for _ in range(20):
        _cand = os.path.join(_base_tmp, "mtkdl_deep_%d_%d" % (os.getpid(), time.time_ns()))
        try:
            os.makedirs(_cand)
            own_tmp = _cand
            break
        except FileExistsError:
            continue
    if own_tmp is None:
        own_tmp = tempfile.mkdtemp(prefix="mtkdl_deep_", dir=_base_tmp)
    fix = args.fix or os.path.join(own_tmp, "fix")
    out = os.path.join(own_tmp, "ui_out")

    print("== root       : %s" % root)
    print("== python     : %s" % args.py)
    print("== exe        : %s" % exe)
    print("== real lk    : %s" % (real_lk or "(none)"))
    print("== real payload: %s" % (real_payload or "(none)"))
    print("== fixtures   : %s" % fix)

    fx = build_fixtures(fix, real_lk)
    fx["real_payload"] = real_payload
    print("== fixtures built")

    # ---- B. offline test (real lk → 8/8)
    if not args.skip_offline:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        if real_lk:
            env["MTKDL_TEST_LK"] = real_lk
        p = subprocess.run([args.py, os.path.join(root, "tests", "test_offline.py")],
                           env=env, capture_output=True, text=True, encoding="utf-8")
        last = [l for l in (p.stdout or "").splitlines() if "passed" in l]
        chk("test_offline.py: " + (last[-1] if last else "no output"),
            p.returncode == 0 and "0 failed" in (p.stdout or ""), (p.stdout or "")[-600:] + p.stderr[-400:])

    # ---- A. backend: test_backend + deep extras + 34/34 coverage
    cov_files = []
    if not args.skip_backend:
        cenv = os.environ.copy()
        cenv.update({"MTKDL_COVERAGE_FILE": os.path.join(own_tmp, "cov_tb.json"),
                     "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        p = subprocess.run([args.py, os.path.join(root, "tests", "test_backend.py")],
                           env=cenv, capture_output=True, text=True, encoding="utf-8")
        tail = [l for l in (p.stdout or "").splitlines() if l.strip()]
        chk("test_backend.py: " + (tail[-1] if tail else "no output"),
            p.returncode == 0 and "68/68 PASS" in (p.stdout or ""),
            (p.stdout or "")[-800:] + (p.stderr or "")[-300:])
        cov_files.append(cenv["MTKDL_COVERAGE_FILE"])
        called = backend_deep(root, args.py, fix, own_tmp, fx, os.path.join(own_tmp, "cov_deep.json"))
        cov_files.append(os.path.join(own_tmp, "cov_deep.json"))
        allcalled = set(called)
        for cf in cov_files[:1]:
            if os.path.isfile(cf):
                allcalled |= set(json.load(open(cf, encoding="utf-8")))
        expected = {"backup", "catalog", "cmd", "connect", "disconnect", "erase", "fastboot", "flash",
                    "flash_plan", "gpt_backup", "gpt_rebuild", "gpt_restore", "gpt_verify", "lastgpt",
                    "lk_analyze", "lk_patch", "methods", "options", "partitions", "payload_extract",
                    "payload_info", "read", "restart", "restore", "scan", "selfcheck", "settings_get",
                    "settings_set", "state", "super_extract", "super_info", "super_pack", "verify", "write",
                    "device_lp", "set_slot", "cancel_connect", "force_disconnect", "perf_status", "tools_check", "pkg_inspect", "backup_diff", "hash_file", "slot_detect",
                    "factory_reset", "preloader_write", "restore_preflight", "backup_names", "payload_plan", "payload_flash",
                    "gpt_autofill", "gpt_layout", "gpt_analyze", "gpt_build", "gpt_flash",
                    "firmware_scan", "firmware_flash", "rawaddr_plan", "rawaddr_run", "super_flash",
                    "cancel_payload", "update_check", "update_download"}
        miss = sorted(expected - allcalled)
        chk("后端方法覆盖 63/63", not miss, miss)
        extra = sorted(allcalled - expected)
        if extra:
            print("  (called extra: %s)" % extra)

    # ---- C. UI deep
    if not args.skip_ui:
        if not os.path.isfile(exe):
            chk("UI exe 存在", False, exe)
        else:
            ui_deep(root, exe, fix, out, args.py, expect_lk=bool(real_lk))

    # ---- summary
    fails = [n for n, ok in CHECKS if not ok]
    print("\n%d/%d PASS, %d skipped, %d failed" % (len(CHECKS) - len(fails), len(CHECKS), len(SKIPS), len(fails)))
    if SKIPS:
        print("SKIPPED: " + "; ".join("%s (%s)" % s for s in SKIPS))
    if fails:
        print("FAILED: " + ", ".join(fails))
    print("fixtures: %s" % fix)
    print("ui_out  : %s" % out)
    if not args.keep_fix and not args.fix and not fails:
        pass  # 保留（安装后测试证据在 --fix / 默认 temp 里）——这里不删，方便复查
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
