# -*- coding: utf-8 -*-
"""UI 桥接层：QML ↔ Python。

连接走真实引擎（engine/mtk.py）：
  * connectDevice()  — 后台线程：COM+USB 同时检测 → printgpt 全链路（C16/C17）
  * 每个步骤状态 / 日志流都实时转发给 QML
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shlex
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from . import catalog
from . import engine_runner
from . import gptimg
from . import superparse
from .paths import APP_DIR, DATA_DIR, DEFAULT_DA, DEFAULT_AUTH, PROJECT_DIR
from .session import EngineSession

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

_DANGER_NAMES = {"pgpt", "sgpt", "gpt", "preloader", "preloader_raw", "bootloader", "lk",
                 "otp", "seccfg", "flashinfo"}
_CRITICAL_NAMES = {"nvram", "nvdata", "nvcfg", "persist", "proinfo", "seccfg", "frp",
                   "misc", "sec1", "boot_para", "protect1", "protect2", "md_sec"}


def _risk_of(name: str) -> str:
    n = (name or "").lower()
    base = re.sub(r"_[ab]$", "", n)
    if base in _DANGER_NAMES or n.startswith("preloader"):
        return "危险"
    if base in _CRITICAL_NAMES:
        return "关键"
    return "普通"


def _now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


class Bridge(QObject):
    # ---- page ----
    pageChanged = Signal()
    # ---- connection ----
    connStateChanged = Signal()     # idle | connecting | connected | failed
    connModeChanged = Signal()      # C16 | C17
    connViaChanged = Signal()       # preloader | brom
    stepsChanged = Signal()
    deviceChanged = Signal()
    portsChanged = Signal()
    portIndexChanged = Signal()
    connMiscChanged = Signal()      # reduceMotion / da / auth / mode label etc.
    logChanged = Signal()
    toast = Signal(str, str)
    engineLine = Signal(str)
    engineDone = Signal(object)
    detectChanged = Signal()
    opChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = 0
        self._conn_state = "idle"
        self._conn_mode = "C17"
        self._conn_via = "preloader"
        self._steps = []
        self._device = {}
        self._device_name = ""
        self._ports = []
        self._port_index = 0
        self._logs = []
        self._reduce_motion = False
        self._da = DEFAULT_DA
        self._auth = DEFAULT_AUTH
        self._step_index = -1
        self._demo = False
        self._partitions = []
        self._progress = 0
        self._cancel = threading.Event()
        self._worker = None
        self.engineLine.connect(self._on_engine_line)
        self.engineDone.connect(self._on_engine_done)
        self._device_detected = False
        self._detected_text = ""
        self._fb_only = False
        self._fb_serial = ""
        self._fb_confirmed = False
        self._fb_retry = 0
        self._last_auto = 0.0
        self._auto_suppressed = False
        self._stage = "idle"
        self._fail_msg = ""
        self._session = None
        self._op_busy = False
        self._op_title = ""
        self._op_detail = ""
        self._op_detail_base = ""
        self._op_percent = 0
        self._op_part_percent = 0
        self._op_idx = 0
        self._op_total = 0
        self._backup_root = os.path.join(DATA_DIR, "backups")
        self._path_prompt = False
        self._backup_root_chosen = False
        self._backup_userdata = False
        self._super_parts = []
        self._gpt_total = None
        self._watch = QTimer(self)
        self._watch.timeout.connect(self._poll_devices)
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"}
                       for s in self._build_steps()]

    # ------------------------------------------------------------------ page
    @Property(int, notify=pageChanged)
    def page(self):
        return self._page

    @Slot(int)
    def goPage(self, i: int):
        i = max(0, min(i, 8))
        if i == self._page:
            return
        self._page = i
        self.pageChanged.emit()

    @Slot()
    def startup(self):
        self.refreshPorts()
        self.log("info", "MTK DeepLoader 已启动 · 重构版 UI")
        self.log("info", "提示：连接前先读分区表（只读操作，不会改动设备）")
        self.log("info", "连接走真实引擎：COM + USB 同时检测，哪个先出现走哪个")
        self.log("info", "插上手机（进 Preloader/BROM）会自动检测并连接")
        self._watch.start(1000)

    @Property(bool, notify=detectChanged)
    def deviceDetected(self):
        return self._device_detected

    @Property(str, notify=detectChanged)
    def detectedText(self):
        return self._detected_text

    @Property(bool, notify=detectChanged)
    def fastbootDetected(self):
        """0e8d:201c = Fastboot/ADB 接口 → 不是 MTK 下载模式，不握手。"""
        return self._fb_only

    @Property(str, notify=detectChanged)
    def fastbootSerial(self):
        return self._fb_serial

    @Property(str, notify=stepsChanged)
    def connStage(self):
        """连接阶段：waiting / handshake / chip / da1 / heapbait / da2 / gpt / ready / failed。"""
        return self._stage

    @Property(str, notify=stepsChanged)
    def failMsg(self):
        return self._fail_msg

    def _poll_devices(self):
        """自动检测：空闲/失败时每 1s 扫 COM+USB，发现 0e8d 设备自动连。

        注意：0e8d:201c 在 Preloader 和 Fastboot 两种状态都会出现（接口都是 FF/42/03），
        描述符分不出来 → 只能交给引擎“试握手”：成功=Preloader，12 秒没回=多半是 Fastboot。
        """
        if self._conn_state in ("connecting", "connected", "fastboot"):
            return
        try:
            scan = engine_runner.scan_devices()
        except Exception:
            return
        if not engine_runner.has_mtk_device(scan):
            if self._device_detected or self._detected_text or self._fb_only:
                self._device_detected = False
                self._detected_text = ""
                self._fb_only = False
                self.detectChanged.emit()
            self._auto_suppressed = False
            return
        txt = engine_runner.describe_devices(scan)
        if txt != self._detected_text or not self._device_detected or self._fb_only:
            self._fb_only = False
            self._device_detected = True
            self._detected_text = txt
            self.detectChanged.emit()
            self.log("info", "检测到 MTK 设备：%s" % txt)
        if self._auto_suppressed:
            return
        if time.time() - self._last_auto > 4.0:
            self._last_auto = time.time()
            self.log("info", "设备已就绪 → 自动开始连接…")
            self.connectDevice()

    # ------------------------------------------------------------- conn props
    @Property(str, notify=connStateChanged)
    def connState(self):
        return self._conn_state

    @Property(str, notify=connModeChanged)
    def connMode(self):
        return self._conn_mode

    @Property(str, notify=connViaChanged)
    def connVia(self):
        return self._conn_via

    @Property("QVariantList", notify=stepsChanged)
    def steps(self):
        return self._steps

    @Property("QVariantMap", notify=deviceChanged)
    def device(self):
        return self._device

    @Property(str, notify=deviceChanged)
    def deviceName(self):
        return self._device_name

    @Property("QVariantList", notify=portsChanged)
    def ports(self):
        return self._ports

    @Property(int, notify=portIndexChanged)
    def portIndex(self):
        return self._port_index

    @Property(str, notify=connMiscChanged)
    def portLabel(self):
        if not self._ports or self._port_index >= len(self._ports):
            return "未选择端口"
        return self._ports[self._port_index].get("label", "")

    @Property(str, notify=connMiscChanged)
    def daPath(self):
        return self._da

    @Property(str, notify=connMiscChanged)
    def authPath(self):
        return self._auth

    @Property(bool, notify=connMiscChanged)
    def reduceMotion(self):
        return self._reduce_motion

    @Property(bool, notify=deviceChanged)
    def connected(self):
        return self._conn_state == "connected"

    @Property("QVariantList", notify=deviceChanged)
    def partitions(self):
        if self._conn_state != "connected":
            return []
        return self._partitions

    @Property(int, notify=stepsChanged)
    def progress(self):
        return self._progress

    @Property(bool, notify=opChanged)
    def opBusy(self):
        return self._op_busy

    @Property(str, notify=opChanged)
    def opTitle(self):
        return self._op_title

    @Property(str, notify=opChanged)
    def opDetail(self):
        return self._op_detail

    @Property(int, notify=opChanged)
    def opPercent(self):
        return self._op_percent

    @Property(int, notify=opChanged)
    def opPartPercent(self):
        return self._op_part_percent

    @Property("QVariantList", notify=opChanged)
    def superParts(self):
        return self._super_parts

    @Property(str, notify=opChanged)
    def backupRoot(self):
        return self._backup_root

    @Property(bool, notify=opChanged)
    def pathPrompt(self):
        return self._path_prompt

    @Property(bool, notify=opChanged)
    def backupUserdata(self):
        return self._backup_userdata

    @Slot(bool)
    def setBackupUserdata(self, v):
        self._backup_userdata = bool(v)
        self.opChanged.emit()

    @Slot()
    def pickBackupDir(self):
        """让用户选择备份保存位置（目录）。在弹窗里选完即确认。"""
        try:
            from PySide6.QtWidgets import QFileDialog
            d = QFileDialog.getExistingDirectory(None, "选择备份保存位置", self._backup_root)
            if d:
                self._backup_root = d
                self.log("info", "备份保存位置 → %s" % d)
                if self._path_prompt:
                    self._path_prompt = False
                    self._backup_root_chosen = True
                    self.log("ok", "备份存放位置已确认 → %s" % d)
                self.opChanged.emit()
        except Exception:
            pass

    @Slot()
    def confirmBackupDir(self):
        self._path_prompt = False
        self._backup_root_chosen = True
        self.opChanged.emit()
        self.log("ok", "备份存放位置已确认 → %s" % self._backup_root)

    @Slot()
    def dismissPathPrompt(self):
        self._path_prompt = False
        self.opChanged.emit()

    def _reset_steps_preview(self):
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"}
                       for s in self._build_steps()]
        self._step_index = -1
        self.stepsChanged.emit()

    @Property(int, notify=stepsChanged)
    def stepIndex(self):
        return self._step_index

    # ------------------------------------------------------------------- logs
    @Property("QVariantList", notify=logChanged)
    def logs(self):
        return self._logs

    @Slot(str, str)
    def log(self, kind: str, text: str):
        self._logs.append({"time": _now(), "kind": kind, "text": text})
        if len(self._logs) > 500:
            self._logs = self._logs[-400:]
        self.logChanged.emit()
        try:
            p = os.path.join(DATA_DIR, "logs")
            os.makedirs(p, exist_ok=True)
            with open(os.path.join(p, "ui_%s.log" % time.strftime("%Y%m%d")), "a", encoding="utf-8") as f:
                f.write("%s [%s] %s\n" % (_now(), kind, text))
        except Exception:
            pass

    @Slot()
    def clearLogs(self):
        self._logs = []
        self.logChanged.emit()

    # --------------------------------------------------------------- settings
    @Slot(bool)
    def setReduceMotion(self, v: bool):
        if self._reduce_motion != v:
            self._reduce_motion = v
            self.connMiscChanged.emit()

    @Slot(str)
    def setConnMode(self, mode: str):
        if mode not in ("C16", "C17") or mode == self._conn_mode:
            return
        self._conn_mode = mode
        self.connModeChanged.emit()
        self.log("info", "连接模式切换为 %s — %s" % (
            mode,
            "跳过 0xE1 GET_ME_ID（C17 preloader 已禁用该命令）" if mode == "C17"
            else "先尝试 0xE1 GET_ME_ID，失败/超时自动跳过"))
        if self._conn_state == "idle":
            self._reset_steps_preview()

    @Slot(str)
    def setConnVia(self, via: str):
        if via not in ("preloader", "brom") or via == self._conn_via:
            return
        self._conn_via = via
        self.connViaChanged.emit()

    # ------------------------------------------------------------------ ports
    @Slot()
    def refreshPorts(self):
        ports = []

        # 真实的串口列表（可能为空）
        try:
            from serial.tools import list_ports
            for p in list_ports.comports():
                desc = p.description or ""
                ports.append({
                    "label": "%s · %s" % (p.device, desc) if desc else p.device,
                    "device": p.device,
                    "kind": "com",
                })
        except Exception:
            pass

        ports.append({"label": "WinUSB（不使用 COM）", "device": "", "kind": "usb"})
        # 默认：优先 MediaTek 端口，其次 WinUSB
        sel = len(ports) - 1
        for i, p in enumerate(ports):
            if p["kind"] == "com" and ("MediaTek" in p["label"] or "Preloader" in p["label"]):
                sel = i
                break
        self._ports = ports
        self._port_index = sel
        self.portsChanged.emit()
        self.portIndexChanged.emit()
        self.connMiscChanged.emit()

    @Slot(int)
    def selectPort(self, i: int):
        if 0 <= i < len(self._ports):
            self._port_index = i
            self.portIndexChanged.emit()
            self.connMiscChanged.emit()

    @Slot()
    def pickDA(self):
        self._pickFile("da")

    @Slot()
    def pickAuth(self):
        self._pickFile("auth")

    def _pickFile(self, what: str):
        try:
            from PySide6.QtWidgets import QFileDialog
            f, _ = QFileDialog.getOpenFileName(None, "选择文件", os.path.dirname(self._da),
                                               "所有文件 (*.*)")
            if f:
                if what == "da":
                    self._da = f
                else:
                    self._auth = f
                self.connMiscChanged.emit()
        except Exception:
            pass

    # ------------------------------------------------------------ connection
    def _build_steps(self):
        via = "Preloader" if self._conn_via == "preloader" else "BROM"
        steps = [
            {"title": "发现设备端口（COM / USB）", "detail": "每 0.25 秒同时扫 COM 端口与 USB 0x0e8d 设备，哪个先出现就用哪个。"},
            {"title": "握手 & 确认芯片", "detail": "发送握手包（Port - Device detected）+ 读 HW code，确认芯片是 MT6991（0x1357）。"},
        ]
        if self._conn_mode == "C17":
            steps.append({"title": "跳过 MEID（0xE1）", "detail": "C17 preloader 禁用了 0xE1 GET_ME_ID；这里不发该命令，避免卡死。hwparam 用占位空值。"})
        else:
            steps.append({"title": "读取 MEID（0xE1）", "detail": "C16 先尝试 GET_ME_ID；读不到由旧版 try/except 兜住继续。"})
        steps += [
            {"title": "载入 DA1", "detail": "把 2024-08 版 OPLUS_DA_mt6991.bin 送进 SRAM（DA1 的 ARB 是假函数）。"},
            {"title": "DA1 HeapBait（免授权）", "detail": "用 CMD:DEBUG:DRAM-REPAIR 的堆溢出在 DA1 取到内存读写，再 patch DA2 的 SLA / ARB / 安全策略。"},
            {"title": "载入 DA2", "detail": "启动改过的 DA2（哈希已同步改掉），SLA 与 ARB 校验失效。"},
            {"title": "读取分区表 printgpt", "detail": "向设备请求 GPT，解析出全部真实分区与容量信息。"},
        ]
        return steps

    def _mark_all_done(self):
        for s in self._steps:
            s["state"] = "done"
        self._step_index = len(self._steps) - 1 if self._steps else -1
        self.stepsChanged.emit()

    def _set_step(self, i):
        if not self._steps:
            return
        i = max(0, min(i, len(self._steps) - 1))
        for j, s in enumerate(self._steps):
            if j < i:
                s["state"] = "done"
            elif j == i:
                if s["state"] != "done":
                    s["state"] = "running"
            else:
                s["state"] = "pending"
        self._step_index = i
        self.stepsChanged.emit()

    @Slot()
    def connectDevice(self):
        if self._conn_state == "fastboot":
            return  # 正在显示 Fastboot 弹窗，等用户确认/取消
        if self._conn_state == "connecting":
            # 连接中再点 = 停止监听（之前这里直接 return，点了像没反应）
            self.cancelConnect()
            return
        if self._conn_state == "connected":
            self.disconnectDevice()
            return
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"} for s in self._build_steps()]
        self._step_index = 0
        self._steps[0]["state"] = "running"
        self._conn_state = "connecting"
        self._device = {}
        self._device_name = ""
        self._partitions = []
        self._progress = 0
        self._stage = "waiting"
        self._fail_msg = ""
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.deviceChanged.emit()
        self._cancel.clear()
        self._auto_suppressed = False
        self.log("info", "开始连接（%s · %s）…" % (self._conn_mode, "Preloader" if self._conn_via == "preloader" else "BROM"))
        self.toast.emit("开始监听设备… 请完全关机 → 不按任何键 → 插 USB 数据线", "info")
        self._worker = threading.Thread(target=self._connect_worker, daemon=True)
        self._worker.start()

    @Slot()
    def cancelConnect(self):
        """连接/监听中再点一次按钮 = 取消。"""
        if self._conn_state != "connecting":
            return
        self._cancel.set()
        self._conn_state = "idle"
        self._device = {}
        self._device_name = ""
        self._partitions = []
        self._progress = 0
        self._stage = "idle"
        self._fail_msg = ""
        self._step_index = -1
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"}
                       for s in self._build_steps()]
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.deviceChanged.emit()
        self.log("info", "已停止监听（没连上设备，随时可以再来）")
        self.toast.emit("已停止监听", "info")

    @Slot()
    def confirmFastboot(self):
        """Fastboot 弹窗点「确认」：弹窗立刻消失 → 快速监听 MTK 端口 → 自动握手。"""
        self._fb_confirmed = True
        self._fb_only = False
        self._conn_state = "connecting"
        self._stage = "waiting"
        self._fail_msg = ""
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"} for s in self._build_steps()]
        self._step_index = 0
        self._steps[0]["state"] = "running"
        self._last_auto = 0
        self._auto_suppressed = False
        self._cancel.clear()
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.detectChanged.emit()
        self.log("info", "已确认进入 MTK 深刷模式 —— 弹窗关闭，正在发送 fastboot reboot 并快速监听 MTK 端口…")
        self.toast.emit("弹窗已关闭 · 正在重启并监听 MTK 端口…", "info")
        self._fb_retry = 0
        self._worker = threading.Thread(target=self._confirm_reboot_worker, daemon=True)
        self._worker.start()

    def _confirm_reboot_worker(self):
        """确认后：先真的发 fastboot reboot → 再快速监听 MTK 端口并握手。"""
        try:
            out = engine_runner.fastboot_reboot(timeout=6)
            if out:
                self.engineLine.emit("[fastboot] " + out.splitlines()[-1][:120])
        except Exception:
            pass
        self.engineLine.emit("[fastboot] 已发重启 → 请按住 音量上+音量下+电源键（或 音量上+音量下）…")
        time.sleep(1.5)   # 等设备从 fastboot 掉下去，避免在重枚举瞬间拿不到配置（Couldn't get device configuration）
        self._connect_worker()

    @Slot()
    def cancelFastboot(self):
        self._fb_confirmed = False
        self._fb_serial = ""
        self._fb_only = False
        self._conn_state = "idle"
        self._stage = "idle"
        self._auto_suppressed = True
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"} for s in self._build_steps()]
        self._step_index = -1
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.detectChanged.emit()
        self.log("info", "已取消：不进入 MTK 深刷模式")

    @Slot()
    def shutdown(self):
        """窗口关闭时调用：停表、取消连接、杀掉仍在跑的引擎子进程。"""
        try:
            self._cancel.set()
            self._watch.stop()
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None
            engine_runner.shutdown_engine()
        except Exception:
            pass

    def _connect_worker(self):
        """工作线程：同时检测 COM/USB → 常驻 server 会话连接 → 发 printgpt 读分区表。

        用旧版 MTK9400-Pro 的 server 协议：一次握手 + configure_da 后常驻，
        后续 r/w/e 等命令复用同一个 DA（不用重新进 preloader）。
        """
        try:
            self.engineLine.emit("__STATUS__:等待设备（COM + USB 同时检测）…")
            engine_runner.clear_state()
            t0 = time.time()
            channels = []   # [(kind, port)]  kind: "USB" | "COM"
            found = False
            while time.time() - t0 < 180 and not self._cancel.is_set():
                scan = engine_runner.scan_devices()
                if engine_runner.has_mtk_device(scan):
                    usb = scan.get("usb") or []
                    com = scan.get("com") or []
                    for u in usb:
                        self.engineLine.emit("[端口] 检测到 USB: %s" % u.get("raw", ""))
                    for c in com:
                        self.engineLine.emit("[端口] 检测到 COM: %s | %s" % (c.get("device", ""), c.get("desc", "")))
                    # 谁先出现先用谁；同一次同时出现 → 先 USB（已验证稳定），不行再换 COM
                    if usb:
                        channels.append(("USB", ""))
                    for c in com:
                        channels.append(("COM", c["device"]))
                    found = True
                    break
                time.sleep(0.25)
            if self._cancel.is_set():
                self.engineDone.emit({"ok": False, "cancelled": True, "attempts": [],
                                      "gpt": {"partitions": [], "total": None}, "text": ""})
                return
            if not found:
                self.engineDone.emit({"ok": False,
                                      "error": "180 秒内没有发现 MTK 设备（COM / USB 都没出现）。确认手机已进 Preloader/BROM；Windows 需 WinUSB 或 MediaTek COM 驱动。",
                                      "attempts": [], "gpt": {"partitions": [], "total": None}, "text": ""})
                return
            # 5 秒窗口：先花 <=2s 用内置 fastboot.exe 查 —— 是 fastboot 就弹窗；不是就马上 MTK 握手
            if not self._fb_confirmed:
                fbs = engine_runner.fastboot_devices(timeout=2.0)
                if fbs:
                    self.engineLine.emit("[端口] fastboot devices → %s" % ", ".join(fbs))
                    self.engineDone.emit({"ok": False, "fastboot": True, "serial": fbs[0],
                                          "attempts": [], "gpt": {"partitions": [], "total": None}, "text": ""})
                    return
            os.makedirs(os.path.join(DATA_DIR, "logs"), exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            log_path = os.path.join(DATA_DIR, "logs",
                                    "connect_%s_%s_%s.log" % (stamp, self._conn_mode, self._conn_via))
            self.engineLine.emit("[引擎] 日志 → %s" % log_path)
            self.engineLine.emit("__STAGE__:handshake")
            self.engineLine.emit("[端口] 已发现端口 → 交给引擎握手（请保持插线，不要拔）")
            res = None
            attempts = []
            logfh = open(log_path, "a", encoding="utf-8")

            def _on_line(line, _lf=logfh):
                try:
                    _lf.write(line)
                    _lf.flush()
                except Exception:
                    pass
                self.engineLine.emit(line)

            for kind, port in channels:
                if self._cancel.is_set():
                    break
                self.engineLine.emit("[端口] → 走 %s 通道%s"
                                     % (kind, ("（--serialport %s）" % port) if port else "（WinUSB）"))
                t_att = time.time()
                sess = EngineSession(engine_runner.build_server_cmd(
                    mode=self._conn_mode, via=self._conn_via, port=port or None),
                    cwd=engine_runner.ENGINE_DIR, env=engine_runner.engine_env())
                sess.on_line = _on_line
                sess.start()
                # 0e8d:201c 在 Preloader 和 Fastboot 都会出现（描述符都是 FF/42/03）：
                # fastboot.exe 已经先查过了 → 这里只给 5 秒试 MTK 握手（总窗口 5 秒）。
                # 但 5 秒只该卡“握手前”；握手成功后还要 DA1/DA2 上传 + SLA 认证
                # （OPLUS 22d9:0006 实测 17:52:03 握手成功 → 17:52:05 才刚 DA2 启动，
                # 原 5 秒硬超时在 SLA 阶段把会话 kill 了）→ 看到 Device detected 后放宽。
                ready = sess.wait_ready(timeout=5, cancel=self._cancel, handshake_bonus=120)
                a = {"mode": self._conn_mode, "ok": False, "code": -1, "stuck": not ready,
                     "elapsed": round(time.time() - t_att, 1), "partitions": 0, "channel": kind}
                if ready:
                    rc, text, timed_out = sess.run_cmd("printgpt", timeout=120, cancel=self._cancel)
                    gpt = engine_runner.parse_gpt(text)
                    if rc == 0 and gpt.get("partitions"):
                        self._session = sess
                        a.update({"ok": True, "code": rc, "stuck": False,
                                  "elapsed": round(time.time() - t_att, 1),
                                  "partitions": len(gpt["partitions"])})
                        attempts.append(a)
                        res = {"ok": True, "gpt": gpt, "text": text, "attempts": attempts,
                               "port_used": port, "log": log_path}
                        break
                    self.engineLine.emit("[端口] printgpt 失败（rc=%s）→ 关掉会话，换通道" % rc)
                else:
                    self.engineLine.emit("[端口] %s 通道连接/握手失败" % kind)
                attempts.append(a)
                try:
                    sess.kill()
                except Exception:
                    pass
                if len(channels) > 1 and not self._cancel.is_set():
                    self.engineLine.emit("[端口] %s 通道失败 → 换下一个通道" % kind)
            try:
                logfh.close()
            except Exception:
                pass
            if res is None:
                res = {"ok": False, "attempts": attempts, "text": "",
                       "gpt": {"partitions": [], "total": None}, "log": log_path}
            self.engineDone.emit(res)
        except Exception as e:  # noqa: BLE001
            self.engineDone.emit({"ok": False, "error": "连接线程异常: %s" % e, "attempts": [],
                                  "gpt": {"partitions": [], "total": None}, "text": ""})

    def _on_engine_line(self, line):
        s = _ANSI.sub("", line.rstrip("\n"))
        if not s.strip():
            return
        if s.startswith("__STATUS__:"):
            self.log("info", s.split(":", 1)[1])
            return
        if s.startswith("__STAGE__:"):
            st = s.split(":", 1)[1].strip()
            if st == "handshake":
                self._stage = "handshake"
                self._set_step(1)
            return
        if "Progress:" in s or s.startswith("Done |"):
            m = re.search(r"(\d+(?:\.\d+)?)%", s)
            if m:
                p = float(m.group(1))
                self._progress = int(p)
                if self._op_busy and self._op_total > 0:
                    # 当前分区百分比 + 总进度 = (已完成分区 + 当前分区%) / 总数
                    self._op_part_percent = int(p)
                    self._op_percent = int((self._op_idx + min(p, 100.0) / 100.0) * 100.0 / self._op_total)
                    self._op_detail = (self._op_detail_base + "  %d%%" % int(p)).strip()
                    self.opChanged.emit()
                self.stepsChanged.emit()
            return
        low = s.lower()
        if ("error" in low) or ("failed" in low) or ("couldn't" in low):
            kind = "err"
        elif ("successfully" in low) or ("accepted" in low) or ("device detected" in low):
            kind = "ok"
        else:
            kind = "info"
        self.log(kind, s)
        if "Port - Device detected" in s:
            self._stage = "chip"     # 握手已完成，正在确认芯片
            self._set_step(2)
        elif "HW code:" in s:
            self._stage = "chip"
            self._set_step(2)
        elif "Uploading xflash stage 1" in s:
            self._stage = "da1"
            self._set_step(3)
        elif "DA Stage 1 successfully loaded" in s:
            self._stage = "heapbait"
            self._set_step(4)
        elif "Successfully ran DA1 HeapBait" in s:
            self._stage = "da2"
            self._set_step(5)
        elif "Successfully booted to stage 2" in s:
            self._stage = "gpt"
            self._set_step(6)
        elif "Total disk size" in s:
            self._mark_all_done()

    def _on_engine_done(self, res):
        if not isinstance(res, dict):
            res = {}
        if self._conn_state != "connecting":
            return  # 已被停止/断开：忽略迟到的结果
        if res.get("fastboot"):
            self._fb_serial = res.get("serial", "")
            self._fb_only = True
            self._conn_state = "fastboot"
            self._stage = "fastboot"
            self._auto_suppressed = True
            for s in self._steps:
                if s["state"] == "running":
                    s["state"] = "pending"
            self.stepsChanged.emit()
            self.connStateChanged.emit()
            self.detectChanged.emit()
            self.log("warn", "检测到 Fastboot 设备（%s）—— 弹窗询问是否重启进入 MTK 深刷模式" % self._fb_serial)
            self.toast.emit("检测到 Fastboot 设备 · 是否进入 MTK 深刷模式？", "warn")
            return
        if res.get("ok"):
            gpt = res.get("gpt") or {}
            parts = gpt.get("partitions") or []
            total = gpt.get("total") or {}
            text = res.get("text") or ""
            m = re.search(r"HW code:\s*(0x[0-9a-fA-F]+)", text)
            hwcode = m.group(1) if m else "0x1357"
            disk = total.get("disk") or "—"
            sectors = total.get("sectors") or 0
            disk_size = total.get("disk_size") or 0
            ss = (disk_size // sectors) if sectors else 0
            self._gpt_total = {"disk_size": disk_size, "sectors": sectors}
            self._partitions = []
            for p in parts:
                self._partitions.append({"name": p["name"], "offset": p["offset"],
                                          "size": p["size"], "risk": _risk_of(p["name"]),
                                          "size_int": p.get("size_int", 0)})
            self._device = {
                "chip": "MT6991", "hwcode": hwcode, "name": "天玑 9400 Ultra",
                "vendor": "MediaTek", "mode": "Preloader" if self._conn_via == "preloader" else "BROM",
                "preloader": self._conn_mode,
                "meid": "—（已跳过 0xE1）" if self._conn_mode == "C17"
                        else ("已读取" if "ME_ID" in text else "—（C16 未读到，已跳过）"),
                "socid": "—",
                "disk": disk, "sector": ("%d B" % ss) if ss else "—",
                "partitions": len(parts), "demo": False,
            }
            self._device_name = "MT6991"
            self._conn_state = "connected"
            self._stage = "ready"
            self._fail_msg = ""
            self._fb_confirmed = False
            self._fb_only = False
            self._mark_all_done()
            self.connStateChanged.emit()
            self.deviceChanged.emit()
            self.log("ok", "连接成功 · MT6991 · %d 个分区 · %s" % (len(parts), disk))
            self.toast.emit("连接成功 · %d 个分区" % len(parts), "ok")
            # 连上并读到分区表 → 立刻弹窗让用户选备份存放位置
            self._backup_root_chosen = False
            self._path_prompt = True
            self.opChanged.emit()
            return
        if self._fb_confirmed:
            # 已确认进 MTK 深刷模式：还没按组合键/还没变成 Preloader → 继续快速监听重试
            self._fb_retry += 1
            if self._fb_retry < 3:
                self._conn_state = "idle"
                self._stage = "waiting"
                self._fail_msg = ""
                self._auto_suppressed = False
                self._last_auto = 0
                self.stepsChanged.emit()
                self.connStateChanged.emit()
                self.log("info", "未握手成功 → 继续快速监听 MTK 模式（音量上+音量下+电源键 或 音量上+音量下）…")
                return
            # 连续 3 次没成功 → 退出确认态，回到自动检测（下次会再做 fastboot 探测/弹窗）
            self._fb_confirmed = False
            self._auto_suppressed = False
            self._last_auto = 0
            self._conn_state = "idle"
            self._stage = "waiting"
            self.stepsChanged.emit()
            self.connStateChanged.emit()
            self.log("info", "3 次都没握手成功 → 重新自动检测（会先查 fastboot）…")
            return
        self._conn_state = "failed"
        self._stage = "failed"
        self._auto_suppressed = True     # 失败后先停自动重试；等设备消失/重插或用户点重试
        self._device = {}
        self._device_name = ""
        self._partitions = []
        for s in self._steps:
            if s["state"] == "running":
                s["state"] = "fail"
        attempts = res.get("attempts") or []
        last = attempts[-1] if attempts else None
        if res.get("fastboot"):
            self._fail_msg = "检测到 Fastboot 模式（不是 MTK 下载模式）"
            self._fb_only = True
            self._device_detected = True
            self.detectChanged.emit()
        elif res.get("error"):
            self._fail_msg = str(res["error"]).splitlines()[0][:80]
        elif last and last.get("stuck"):
            # 0e8d:201c 在 Preloader 和 Fastboot 都出现 → 12s 试握手没响应，多半是 Fastboot
            self._fail_msg = "握手无响应（%ss）—— 可能是 Fastboot 模式：请关机后不按任何键插线" % last.get("elapsed")
        elif last:
            self._fail_msg = "引擎未能完成握手（退出码 %s）" % last.get("code")
        else:
            self._fail_msg = "没拿到分区表"
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.deviceChanged.emit()
        msg = res.get("error") or "连接失败：没拿到分区表（详情看日志）"
        self.log("err", msg)
        self.toast.emit("连接失败 · 详情看状态卡与日志", "err")

    @Slot()
    def disconnectDevice(self):
        self._cancel.set()
        sess = self._session
        self._session = None
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        self._auto_suppressed = True     # 用户主动断开：等设备消失/重插再自动连
        self._conn_state = "idle"
        self._stage = "idle"
        self._fail_msg = ""
        self._fb_confirmed = False
        self._fb_serial = ""
        self._fb_only = False
        self._path_prompt = False
        self._backup_root_chosen = False
        self._device = {}
        self._device_name = ""
        self._partitions = []
        self._progress = 0
        self._step_index = -1
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"}
                       for s in self._build_steps()]
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.deviceChanged.emit()
        self.log("info", "已断开连接")
        self.toast.emit("已断开", "info")

    # ------------------------------------------------------- real operations
    CRITICAL_PARTS = ["nvram", "nvdata", "nvcfg", "persist", "sec1", "proinfo",
                      "protect1", "protect2", "seccfg", "ocdt", "md_sec", "otp",
                      "frp", "misc", "boot_para", "dram_para",
                      "cdt_engineering_a", "cdt_engineering_b"]

    def _apply_gpt(self, gpt, text=""):
        """把一份 printgpt 结果写进 device / partitions 状态。"""
        parts = (gpt or {}).get("partitions") or []
        total = (gpt or {}).get("total") or {}
        m = re.search(r"HW code:\s*(0x[0-9a-fA-F]+)", text or "")
        hwcode = m.group(1) if m else (self._device.get("hwcode") or "0x1357")
        disk = total.get("disk") or "—"
        sectors = total.get("sectors") or 0
        disk_size = total.get("disk_size") or 0
        ss = (disk_size // sectors) if sectors else 0
        self._gpt_total = {"disk_size": disk_size, "sectors": sectors}
        self._partitions = []
        for p in parts:
            self._partitions.append({"name": p["name"], "offset": p["offset"],
                                      "size": p["size"], "risk": _risk_of(p["name"]),
                                      "size_int": p.get("size_int", 0)})
        self._device.update({
            "chip": "MT6991", "hwcode": hwcode, "name": "天玑 9400 Ultra",
            "vendor": "MediaTek", "mode": "Preloader" if self._conn_via == "preloader" else "BROM",
            "preloader": self._conn_mode,
            "disk": disk, "sector": ("%d B" % ss) if ss else "—",
            "partitions": len(parts), "demo": False,
        })
        self._device_name = "MT6991"
        self.deviceChanged.emit()

    def _op_worker(self, title, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            self.log("err", "%s 出错: %s" % (title, e))
            self.toast.emit("%s 出错（看日志）" % title, "err")
        finally:
            was_cancelled = self._cancel.is_set()
            self._op_busy = False
            if was_cancelled:
                self._op_detail = "已停止（DA 会话已断开，需要重新连接）"
                try:
                    if self._session is not None:
                        self._session.kill()
                except Exception:
                    pass
                self._session = None
                self.log("warn", "\u23f9 已停止：" + title)
                self.toast.emit("已停止 \u00b7 会话已断开，需重新连接", "info")
            else:
                self._op_percent = 100
            self.opChanged.emit()   # 保留 opTitle/opDetail 结果，供日志弹窗查看；下次操作才会重置

    @Slot()
    def dismissOp(self):
        if not self._op_busy:
            self._op_title = ""
            self._op_detail = ""
            self._op_percent = 0
            self.opChanged.emit()

    @Slot()
    def cancelOp(self):
        """\u300c\u505c\u6b62\u300d\u6309\u94ae\uff1a\u4e2d\u6b62\u5f53\u524d\u64cd\u4f5c\u3002DA \u7684\u6574\u5757 r/w \u65e0\u6cd5\u4e2d\u9014\u6253\u65ad \u2192 \u76f4\u63a5\u6740\u6389\u4f1a\u8bdd\u5b50\u8fdb\u7a0b\u5e76\u65ad\u5f00\u3002"""
        if not self._op_busy:
            self.toast.emit("\u6ca1\u6709\u6b63\u5728\u8fdb\u884c\u7684\u64cd\u4f5c", "info")
            return
        if self._cancel.is_set():
            return
        self._cancel.set()
        self.log("warn", "\u23f9 \u7528\u6237\u70b9\u300c\u505c\u6b62\u300d\u2192 \u4e2d\u6b62\u5f53\u524d\u64cd\u4f5c\uff08DA \u547d\u4ee4\u4e0d\u80fd\u4e2d\u9014\u53d6\u6d88 \u2192 \u65ad\u5f00 DA \u4f1a\u8bdd\uff09")
        self.toast.emit("\u6b63\u5728\u505c\u6b62\u2026", "info")
        self._op_detail = "\u6b63\u5728\u505c\u6b62\u2026"
        self.opChanged.emit()
        try:
            if self._session is not None:
                self._session.kill()
        except Exception:
            pass
        self._auto_suppressed = True
        self._conn_state = "idle"
        self._stage = "idle"
        self._fail_msg = ""
        self._fb_confirmed = False
        self._fb_serial = ""
        self._fb_only = False
        self._path_prompt = False
        self._backup_root_chosen = False
        self._device = {}
        self._device_name = ""
        self._partitions = []
        self._progress = 0
        self._step_index = -1
        self._steps = [{"title": s["title"], "detail": s["detail"], "state": "pending"}
                       for s in self._build_steps()]
        self.stepsChanged.emit()
        self.connStateChanged.emit()
        self.deviceChanged.emit()

    @Slot()
    def rebootDevice(self):
        """重启设备：已连接(DA 会话) → reset；否则试 fastboot reboot。未连接时唯一允许的功能。"""
        def _do():
            try:
                if self._session is not None:
                    rc, text, to = self._session.run_cmd("reset", timeout=30, cancel=self._cancel)
                    self.log("info", "已发送重启命令（reset, rc=%s）" % rc)
                    self.toast.emit("重启命令已发送（设备断开属正常）", "info")
                    self.disconnectDevice()     # 重启后旧会话作废 → 回 idle，等设备重新枚举
                    return
                else:
                    out = engine_runner.fastboot_reboot(timeout=6)
                    self.log("info", "fastboot reboot → %s" % (out.splitlines()[-1] if out else "无输出"))
                self.toast.emit("重启命令已发送（设备断开属正常）", "info")
            except Exception as e:
                self.log("err", "重启失败: %s" % e)
        threading.Thread(target=_do, daemon=True).start()

    def _start_op(self, title, fn):
        """后台执行一个真实操作（走常驻 server 会话）。"""
        if self._op_busy:
            self.toast.emit("有操作正在进行中，请稍候…", "info")
            return
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备（连接页 → 连接设备）", "info")
            return
        self._cancel.clear()
        self._op_busy = True
        self._op_title = title
        self._op_detail = "准备中…"
        self._op_detail_base = ""
        self._op_percent = 0
        self._op_part_percent = 0
        self.opChanged.emit()
        self.log("info", "▶ " + title)
        self.toast.emit(title, "info")
        threading.Thread(target=self._op_worker, args=(title, fn), daemon=True).start()

    @Slot()
    def refreshPartitions(self):
        """重新 printgpt（复用已连接的常驻会话，不用重新进 preloader）。"""
        self._start_op("重新读取分区表（printgpt）", self._do_refresh)

    def _do_refresh(self):
        self._op_detail = "printgpt …"
        self.opChanged.emit()
        rc, text, timed_out = self._session.run_cmd("printgpt", timeout=120, cancel=self._cancel)
        gpt = engine_runner.parse_gpt(text)
        if rc == 0 and gpt.get("partitions"):
            self._apply_gpt(gpt, text)
            self.log("ok", "分区表已刷新：%d 个分区" % len(gpt["partitions"]))
            self.toast.emit("分区表已刷新 · %d 个分区" % len(gpt["partitions"]), "ok")
        else:
            self.log("err", "printgpt 失败 rc=%s timed_out=%s" % (rc, timed_out))
            self.toast.emit("刷新分区表失败（看日志）", "err")

    @Slot()
    def backupCritical(self):
        """一键备份关键分区（旧版清单：nvram/nvdata/persist/...）。"""
        if not self._backup_root_chosen:
            self._path_prompt = True     # 还没确认存放位置 → 先弹窗让用户选
            self.opChanged.emit()
            return
        self._start_op("一键备份关键分区", self._do_backup_critical)

    def _do_backup_critical(self):
        present = {p["name"] for p in self._partitions}
        names = [n for n in self.CRITICAL_PARTS if n in present]
        if not names:
            self.toast.emit("当前分区表里没有可备份的关键分区", "err")
            return
        os.makedirs(self._backup_root, exist_ok=True)
        outdir = os.path.join(self._backup_root, "critical_" + time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(outdir, exist_ok=True)
        manifest = {"time": datetime.datetime.now().isoformat(timespec="seconds"),
                    "dir": outdir, "files": []}
        ok = 0
        for i, name in enumerate(names):
            if self._cancel.is_set():
                self.log("warn", "\u23f9 \u5df2\u505c\u6b62\uff08\u5230\u7b2c %d/%d \u4e2a\u5206\u533a\uff09" % (i, len(names)))
                break
            path = os.path.join(outdir, name + ".bin")
            self.log("info", "备份 %d/%d · %s …" % (i + 1, len(names), name))
            self._op_detail_base = "备份 %d/%d · %s" % (i + 1, len(names), name)
            self._op_detail = self._op_detail_base
            self._op_idx = i
            self._op_total = len(names)
            self._op_part_percent = 0
            self._op_percent = int(i * 100 / max(1, len(names)))
            self.opChanged.emit()
            rc, text, timed_out = self._session.run_cmd(
                shlex.join(["r", name, path]), timeout=900, cancel=self._cancel)
            if rc == 0 and os.path.exists(path) and os.path.getsize(path) > 0:
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                manifest["files"].append({"name": name, "file": name + ".bin",
                                          "size": os.path.getsize(path),
                                          "sha256": h.hexdigest()})
                ok += 1
                self.log("ok", "✓ 已备份 %s（%d bytes）" % (name, os.path.getsize(path)))
            else:
                self.log("err", "✗ 备份 %s 失败（rc=%s）" % (name, rc))
        if self._cancel.is_set():
            self.log("warn", "\u23f9 \u5df2\u505c\u6b62\u5907\u4efd\uff08%d/%d \u5df2\u5b8c\u6210\uff09" % (ok, len(names)))
            self.toast.emit("\u5df2\u505c\u6b62\uff08%d/%d \u5df2\u5b8c\u6210\uff09" % (ok, len(names)), "info")
            return
        try:
            with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        self._write_scatter(outdir, [x["name"] for x in manifest["files"]])
        # 校验：把文件重新读回来算 SHA256，和 manifest 里的对比
        vok = 0
        for m in manifest["files"]:
            try:
                h = hashlib.sha256()
                with open(os.path.join(outdir, m["file"]), "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                if h.hexdigest() == m["sha256"]:
                    vok += 1
            except Exception:
                pass
        self.log("ok" if vok == len(manifest["files"]) else "err",
                 "校验：%d/%d 个文件 SHA256 与 manifest 一致" % (vok, len(manifest["files"])))
        self.log("ok", "关键分区备份完成：%d/%d → %s" % (ok, len(names), outdir))
        self.toast.emit("备份完成 %d/%d → %s" % (ok, len(names), outdir),
                        "ok" if ok == len(names) else "info")

    @Slot()
    def backupAll(self):
        """备份全部分区（逐个 r，带 manifest+SHA256；含 userdata 会非常大）。"""
        if not self._backup_root_chosen:
            self._path_prompt = True
            self.opChanged.emit()
            return
        self._start_op("备份全部分区", self._do_backup_all)

    def _do_backup_all(self):
        names = [p["name"] for p in self._partitions
                 if self._backup_userdata or p["name"] != "userdata"]
        self.log("info", "全量备份：%s userdata" % ("含" if self._backup_userdata else "跳过"))
        outdir = os.path.join(self._backup_root, "full_" + time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(outdir, exist_ok=True)
        manifest = {"time": datetime.datetime.now().isoformat(timespec="seconds"),
                    "dir": outdir, "files": []}
        ok = 0
        for i, name in enumerate(names):
            if self._cancel.is_set():
                self.log("warn", "\u23f9 \u5df2\u505c\u6b62\uff08\u5230\u7b2c %d/%d \u4e2a\u5206\u533a\uff09" % (i, len(names)))
                break
            path = os.path.join(outdir, name + ".bin")
            self.log("info", "备份 %d/%d · %s …" % (i + 1, len(names), name))
            self._op_detail_base = "全部分区 %d/%d · %s" % (i + 1, len(names), name)
            self._op_detail = self._op_detail_base
            self._op_idx = i
            self._op_total = len(names)
            self._op_part_percent = 0
            self._op_percent = int(i * 100 / max(1, len(names)))
            self.opChanged.emit()
            rc, text, timed_out = self._session.run_cmd(
                shlex.join(["r", name, path]), timeout=14400, cancel=self._cancel)
            if rc == 0 and os.path.exists(path) and os.path.getsize(path) > 0:
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                manifest["files"].append({"name": name, "file": name + ".bin",
                                          "size": os.path.getsize(path), "sha256": h.hexdigest()})
                ok += 1
            else:
                self.log("err", "✗ 备份 %s 失败（rc=%s）" % (name, rc))
        if self._cancel.is_set():
            self.log("warn", "\u23f9 \u5df2\u505c\u6b62\u5907\u4efd\uff08%d/%d \u5df2\u5b8c\u6210\uff09" % (ok, len(names)))
            self.toast.emit("\u5df2\u505c\u6b62\uff08%d/%d \u5df2\u5b8c\u6210\uff09" % (ok, len(names)), "info")
            return
        try:
            with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        self._write_scatter(outdir, [x["name"] for x in manifest["files"]])
        spb = os.path.join(outdir, "super.bin")
        if os.path.exists(spb):
            try:
                self._load_super_info(spb)
            except Exception:
                pass
        self.log("ok" if ok == len(names) else "err",
                 "全部分区备份完成：%d/%d → %s" % (ok, len(names), outdir))
        self.toast.emit("全部分区备份 %d/%d → %s" % (ok, len(names), outdir),
                        "ok" if ok == len(names) else "err")

    def _load_super_info(self, path):
        """解析 super.bin 的 LP metadata → 列出 super 里的逻辑分区（只读）。"""
        try:
            spd = superparse.parse_super(path)
        except Exception:
            spd = None
        if not spd:
            self.log("err", "super 解析失败（不是 LP 格式？）：%s" % path)
            return
        self._super_parts = ["%s  %s  (组 %s)" % (p["name"], superparse.human_size(p["size"]), p["group"])
                             for p in spd["partitions"]]
        self.opChanged.emit()
        for p in spd["partitions"]:
            self.log("info", "super 逻辑分区：%-18s %s  (组 %s)"
                     % (p["name"], superparse.human_size(p["size"]), p["group"]))
        self.log("ok", "super 内共 %d 个逻辑分区（组：%s）"
                 % (len(spd["partitions"]), ", ".join(spd["groups"])))

    @Slot()
    def analyzeSuper(self):
        """选一个 super.bin 解析它里面的逻辑分区（不读整个文件，只读头部 LP metadata）。"""
        try:
            from PySide6.QtWidgets import QFileDialog
            f, _ = QFileDialog.getOpenFileName(None, "选择 super 镜像 (super.bin)", self._backup_root,
                                               "super 镜像 (super*.bin);;所有文件 (*.*)")
        except Exception:
            return
        if f:
            self._load_super_info(f)

    def _write_scatter(self, outdir, names):
        """按 GPT 分区表生成 MTK scatter.txt（file_name=<name>.bin）→ 「按 Scatter 刷入」可直接恢复。"""
        by_name = {p["name"]: p for p in self._partitions}
        lines = [
            "############################################################################################################",
            "# MTK scatter generated by MTK DeepLoader (from printgpt / GPT)",
            "############################################################################################################",
            "- general: MTK_PLATFORM_CFG",
            "  info:",
            "    - config_version: V1.1.1",
            "      platform: MT6991",
            "      storage: UFS",
            "      boot_channel: MSDC_0",
            "############################################################################################################",
        ]
        n_written = 0
        for i, n in enumerate(names):
            p = by_name.get(n)
            if not p:
                continue
            lines += [
                "- partition_index: SYS%d" % i,
                "  partition_name: %s" % n,
                "  file_name: %s.bin" % n,
                "  is_download: true",
                "  linear_start_addr: %s" % p["offset"],
                "  physical_start_addr: %s" % p["offset"],
                "  partition_size: 0x%X" % p.get("size_int", 0),
                "  region: EMMC_USER",
                "  storage: HW_STORAGE_UFS",
                "  boundary_check: true",
                "  is_reserved: false",
                "  operation_type: UPDATE",
            ]
            n_written += 1
        path = os.path.join(outdir, "scatter.txt")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            self.log("ok", "已生成 scatter.txt（%d 个分区）→ %s" % (n_written, path))
            return path
        except Exception as e:
            self.log("err", "scatter.txt 生成失败: %s" % e)
            return None

    def _read_manifest(self, d):
        mf = os.path.join(d, "manifest.json")
        if not os.path.exists(mf):
            return None
        try:
            return json.load(open(mf, encoding="utf-8"))
        except Exception:
            return None

    def _verify_dir(self, d):
        """按 manifest.json 重新算 SHA256 校验一个备份目录。"""
        m = self._read_manifest(d)
        if m is None:
            self.log("err", "校验失败：%s 里没有 manifest.json" % d)
            return False
        files = m.get("files") or []
        good = 0
        for f0 in files:
            p = os.path.join(d, f0["file"])
            try:
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                if h.hexdigest() == f0["sha256"] and os.path.getsize(p) == f0.get("size"):
                    good += 1
                else:
                    self.log("err", "✗ 校验失败：%s" % f0["file"])
            except Exception as e:
                self.log("err", "✗ 校验异常 %s: %s" % (f0["file"], e))
        self.log("ok" if good == len(files) else "err",
                 "校验：%d/%d 个文件 SHA256 一致" % (good, len(files)))
        return good == len(files)

    @Slot()
    def verifyBackup(self):
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            d = QFileDialog.getExistingDirectory(None, "选择要校验的备份目录", self._backup_root)
        except Exception:
            return
        if not d:
            return
        self._start_op("校验备份 ← " + os.path.basename(d), lambda: self._verify_dir(d))

    @Slot()
    def restoreBackup(self):
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            d = QFileDialog.getExistingDirectory(None, "选择备份目录（含 manifest.json）", self._backup_root)
        except Exception:
            return
        if not d:
            return
        m = self._read_manifest(d) or {}
        files0 = m.get("files") or []
        data_names = [x.get("name", "") for x in files0 if x.get("name") in ("userdata", "metadata", "cache")]
        plan_txt = "备份目录：%s\n共 %d 个分区" % (os.path.basename(d), len(files0))
        if data_names:
            plan_txt += "\n其中数据分区：%s" % ", ".join(data_names)
        okc, keep = self._flash_confirm(plan_txt)
        if not okc:
            self.log("info", "已取消恢复")
            return
        self._start_op("恢复备份 ← " + os.path.basename(d), lambda: self._do_restore(d, keep))

    def _do_restore(self, d, keep_data=False):
        if not self._verify_dir(d):
            self.log("err", "恢复已中止：备份校验未通过（或没有 manifest.json）")
            return
        m = self._read_manifest(d) or {}
        files = m.get("files") or []
        DATA_NAMES = ("userdata", "metadata", "cache")
        if keep_data:
            skipped = [x["name"] for x in files if x.get("name") in DATA_NAMES]
            files = [x for x in files if x.get("name") not in DATA_NAMES]
            self.log("info", "保留数据 → 跳过 %d 个数据分区：%s" % (len(skipped), ", ".join(skipped) or "无"))
        self.log("info", "开始恢复 %d 个分区 → 设备（w <分区> <文件>）" % len(files))
        ok = 0
        for i, f0 in enumerate(files):
            if self._cancel.is_set():
                self.log("warn", "⏹ 已停止（到第 %d/%d 个分区）" % (i, len(files)))
                break
            self._op_detail_base = "恢复 %d/%d · %s" % (i + 1, len(files), f0["name"])
            self._op_detail = self._op_detail_base
            self._op_idx = i
            self._op_total = len(files)
            self._op_part_percent = 0
            self._op_percent = int(i * 100 / max(1, len(files)))
            self.opChanged.emit()
            self.log("info", "写入 %d/%d · %s" % (i + 1, len(files), f0["name"]))
            rc, text, to = self._session.run_cmd(
                shlex.join(["w", f0["name"], os.path.join(d, f0["file"])]),
                timeout=3600, cancel=self._cancel)
            if rc == 0:
                ok += 1
            else:
                self.log("err", "✗ 写入 %s 失败 rc=%s" % (f0["name"], rc))
        if self._cancel.is_set():
            self.log("warn", "⏹ 已停止恢复（%d/%d 已写入）" % (ok, len(files)))
            self.toast.emit("已停止恢复（%d/%d）" % (ok, len(files)), "info")
            return
        self.log("ok" if ok == len(files) else "err", "恢复完成：%d/%d 个分区" % (ok, len(files)))
        if not keep_data:
            self._clear_data_unavailable()
        self.toast.emit("恢复完成 %d/%d" % (ok, len(files)), "ok" if ok == len(files) else "err")

    # ---- GPT 分区表：备份 / 校验 / 恢复 / 从 Scatter 重建（照旧版 MTK9400-Pro 的 ro/wo 流程）----
    def _gpt_meta(self):
        t = self._gpt_total or {}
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

    def _gpt_tmp(self, name):
        d = os.path.join(DATA_DIR, "gpt_tmp")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, name)

    def _gpt_read_current(self, prefix):
        """ro 0x0 → 主 GPT 区；ro backup_offset → 备份 GPT 区。返回 (meta, pp, bp) 或 None。

        先读主 GPT 头，用头里的 backup_lba（= 磁盘最后 1 个 LBA）纠正总扇区再读尾部：
        mtkclient printgpt 的 totalsectors = last_usable_lba + 34（按 512B 扇区算的），
        对 4096B 扇区的盘会把磁盘算大 28 个扇区 → 直接 ro 尾部会报
        "base address is larger than partition max size"（DA 拒绝）。
        """
        meta = self._gpt_meta()
        if not meta:
            self.log("err", "没有 GPT 参数（先连接 → printgpt）")
            return None
        pp = self._gpt_tmp(prefix + "_pgpt.bin")
        bp = self._gpt_tmp(prefix + "_sgpt.bin")
        rc, text, to = self._session.run_cmd(shlex.join(["ro", "0x0", hex(meta["read_len"]), pp]),
                                             timeout=600, cancel=self._cancel)
        if rc != 0 or ("Error on " in text) or ("Failed to " in text):
            self.log("err", "读取 GPT 失败：ro 0x0 rc=%s" % rc)
            return None
        try:
            with open(pp, "rb") as f:
                pdata = f.read()
            ph = gptimg.GptHeader.parse(pdata, meta["sector_size"], meta["sector_size"])
            real_total = int(ph.backup_lba) + 1
            if real_total > 0 and real_total != meta["total_sectors"]:
                self.log("info", "[GPT] 用主 GPT 头纠正总扇区：%d → %d"
                         "（printgpt 的 last_usable+34 对 4096 扇区偏大）"
                         % (meta["total_sectors"], real_total))
                meta = dict(meta)
                meta["total_sectors"] = real_total
                meta["disk_size"] = real_total * meta["sector_size"]
                meta["backup_offset"] = meta["disk_size"] - meta["read_len"]
                self._gpt_total = {"disk_size": meta["disk_size"], "sectors": real_total}
        except Exception as e:
            self.log("warn", "[GPT] 主 GPT 头解析失败，按 printgpt 参数继续：%s" % e)
        rc, text, to = self._session.run_cmd(
            shlex.join(["ro", hex(meta["backup_offset"]), hex(meta["read_len"]), bp]),
            timeout=600, cancel=self._cancel)
        if rc != 0 or ("Error on " in text) or ("Failed to " in text):
            self.log("err", "读取 GPT 失败：ro %s rc=%s" % (hex(meta["backup_offset"]), rc))
            return None
        return meta, pp, bp

    def _gpt_parse_current(self, meta, pp, bp):
        with open(pp, "rb") as f:
            pdata = f.read()
        with open(bp, "rb") as f:
            bdata = f.read()
        return gptimg.GptImage.from_blocks(
            pdata, bdata, meta["total_sectors"], meta["sector_size"],
            backup_base_lba=meta["backup_offset"] // meta["sector_size"])

    def _gpt_apply(self, img, meta, label):
        """写 GPT：先写备份 GPT → 再写主 GPT → 读回再验（同旧工具顺序）。"""
        try:
            plan = img.restore_plan(meta["total_sectors"], meta["sector_size"])
        except Exception as e:
            self.log("err", "[GPT] %s 参数不符：%s" % (label, e))
            return False
        try:
            self._gpt_read_current("pre_apply")     # 写前先留一份当前 GPT（ASCII 文件名！中文名会被引擎端按 GBK 读成乱码 → unicode 报错）
        except Exception:
            pass
        ppg = self._gpt_tmp("apply_pgpt.bin")
        psg = self._gpt_tmp("apply_sgpt.bin")
        with open(ppg, "wb") as f:
            f.write(plan["primary_data"])
        with open(psg, "wb") as f:
            f.write(plan["backup_data"])
        for argv in (["wo", hex(plan["backup_offset"]), hex(plan["backup_length"]), psg],
                     ["wo", "0x0", hex(plan["primary_length"]), ppg]):
            rc, text, to = self._session.run_cmd(shlex.join(argv), timeout=900, cancel=self._cancel)
            if rc != 0 or ("Error on " in text) or ("Failed to " in text):
                self.log("err", "[GPT] %s 写入失败（%s）" % (label, " ".join(argv[:3])))
                return False
        ready = self._gpt_read_current("verify_after")
        if not ready:
            return False
        try:
            chk = self._gpt_parse_current(*ready)
            errs = chk.validate(strict_mbr=True)
            if errs:
                raise gptimg.GptError("；".join(errs))
            n = len([e for e in chk.entries if e.used])
            self.log("ok", "[GPT] %s 完成，读回校验通过：%d 个分区" % (label, n))
            return True
        except Exception as e:
            self.log("err", "[GPT] 写后校验失败：" + str(e))
            return False

    @Slot()
    def gptVerify(self):
        self._start_op("校验 GPT", self._do_gpt_verify)

    def _do_gpt_verify(self):
        ready = self._gpt_read_current("verify")
        if not ready:
            return
        try:
            img = self._gpt_parse_current(*ready)
            errs = img.validate(strict_mbr=True)
            s = img.summary()
            self.log("info", "[GPT] 扇区=%s 总扇区=%s 分区=%s 磁盘GUID=%s"
                     % (s.get("sector_size"), s.get("total_sectors"), s.get("partitions"), s.get("disk_guid")))
            for e in errs:
                self.log("err", "[GPT] 错误：" + e)
            if errs:
                self.log("err", "GPT 校验失败：%d 个错误" % len(errs))
                self.toast.emit("GPT 校验失败", "err")
            else:
                self.log("ok", "GPT 校验通过")
                self.toast.emit("GPT 校验通过", "ok")
        except Exception as e:
            self.log("err", "[GPT] 校验失败：" + str(e))
            self.toast.emit("GPT 校验失败", "err")

    @Slot()
    def gptBackup(self):
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            base = QFileDialog.getExistingDirectory(None, "选择 GPT 备份保存目录（会在里面建 GPT_时间）",
                                                    DATA_DIR if os.path.isdir(DATA_DIR) else self._backup_root)
        except Exception:
            return
        if not base:
            return
        out = os.path.join(base, "GPT_" + time.strftime("%Y%m%d_%H%M%S"))
        self._start_op("备份 GPT", lambda: self._do_gpt_backup(out))

    def _do_gpt_backup(self, out):
        ready = self._gpt_read_current("backup")
        if not ready:
            return
        meta, pp, bp = ready
        try:
            img = self._gpt_parse_current(meta, pp, bp)
            errs = img.validate(strict_mbr=True)
            if errs:
                raise gptimg.GptError("；".join(errs))
            img.save(out)
            n = len([e for e in img.entries if e.used])
            self.log("ok", "[GPT] 已备份 → %s（%d 个分区，pgpt.bin / sgpt.bin / gpt.json）" % (out, n))
            self.toast.emit("GPT 备份完成", "ok")
        except Exception as e:
            self.log("err", "[GPT] 备份失败：" + str(e))
            self.toast.emit("GPT 备份失败", "err")

    @Slot()
    def gptRestore(self):
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog, QMessageBox
            d = QFileDialog.getExistingDirectory(None, "选择 GPT 备份目录（含 pgpt.bin / sgpt.bin / gpt.json）",
                                                  DATA_DIR if os.path.isdir(DATA_DIR) else self._backup_root)
        except Exception:
            return
        if not d:
            return
        try:
            backup_img = gptimg.GptImage.load(d)
            errs = backup_img.validate(strict_mbr=True)
            if errs:
                raise gptimg.GptError("；".join(errs))
        except Exception as e:
            self.log("err", "[GPT] 备份无效：" + str(e))
            self.toast.emit("GPT 备份无效", "err")
            return
        meta = self._gpt_meta()
        if not meta:
            self.log("err", "[GPT] 没有当前 GPT 参数（先连接 → printgpt）")
            return
        _r0 = self._gpt_read_current("restore_probe")
        if _r0:
            meta = _r0[0]
        r = QMessageBox.question(
            None, "确认刷写 GPT",
            "将按备份恢复 GPT：\n\n扇区 %d · 总扇区 %d\n磁盘 GUID %s\n\n"
            "写前会先用 ro 留一份当前 GPT；写入顺序：备份 GPT → 主 GPT → 读回校验。\n"
            "写错分区表可能导致设备无法开机。确定继续？"
            % (meta["sector_size"], meta["total_sectors"], backup_img.disk_guid),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        self._start_op("恢复 GPT", lambda: self._do_gpt_restore(backup_img, meta))

    def _do_gpt_restore(self, backup_img, meta):
        if self._gpt_apply(backup_img, meta, "恢复 GPT"):
            self.toast.emit("GPT 恢复完成", "ok")
        else:
            self.log("err", "GPT 恢复未完成（看日志；不要重启）")
            self.toast.emit("GPT 恢复失败", "err")

    def _parse_scatter_layout(self, path):
        """scatter → [(name, physical_start_addr, partition_size)]（字节，跟旧工具一致）。"""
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

    @Slot()
    def gptRebuild(self):
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog, QMessageBox
            sp, _ = QFileDialog.getOpenFileName(None, "选择完整 Scatter（必须含 pgpt/sgpt）",
                                                 DATA_DIR if os.path.isdir(DATA_DIR) else self._backup_root,
                                                 "Scatter (*.txt);;所有文件 (*.*)")
            if not sp:
                return
            entries = self._parse_scatter_layout(sp)
            names = {n.lower() for n, _, _ in entries}
            if not ({"pgpt", "sgpt"} & names):
                QMessageBox.critical(None, "拒绝重建 GPT",
                                     "这个 scatter 没有 pgpt/sgpt 条目，无法确认它是完整分区表。\n\n"
                                     "用只包含有镜像分区的简化 scatter 重建 GPT 会漏掉其它分区，"
                                     "可能直接导致设备无法启动。\n\n请使用完整机型的 scatter，或先恢复同机型 GPT 备份。")
                return
            meta = self._gpt_meta()
            if not meta:
                self.log("err", "[GPT] 没有当前 GPT 参数（先连接 → printgpt）")
                return
            _r0 = self._gpt_read_current("rebuild_probe")
            if _r0:
                meta = _r0[0]
            skip = {"pgpt", "sgpt", "preloader", "preloader_backup", "boot1", "boot2"}
            parts = [{"name": n, "start": a, "size": sz} for n, a, sz in entries
                     if n.lower() not in skip and a > 0 and sz > 0]
            if not parts:
                QMessageBox.critical(None, "Scatter 为空", "没有可用分区")
                return
            img = gptimg.build_from_layout(parts, meta["total_sectors"], meta["sector_size"])
            if QMessageBox.question(
                    None, "确认生成并写入 GPT",
                    "【实验性】将根据 Scatter 生成新的 GPT：\n\n分区数：%d\n磁盘容量：%d 字节\n扇区大小：%d\n\n"
                    "Scatter 必须是完整分区表，不能只包含有镜像的分区。\n"
                    "分区类型 GUID 将使用 EFI Basic Data，唯一 GUID 将随机生成。\n\n"
                    "这会覆盖当前 GPT，确定继续？"
                    % (len(parts), meta["disk_size"], meta["sector_size"]),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        except Exception as e:
            self.log("err", "[GPT] 重建准备失败：" + str(e))
            self.toast.emit("GPT 重建失败", "err")
            return
        out = os.path.join(DATA_DIR, "gpt_rebuild")
        self.log("warn", "【实验性】从 Scatter 重建 GPT：还未真机实测过写入")
        self._start_op("【实验性】从 Scatter 重建 GPT",
                       lambda: self._do_gpt_rebuild(img, meta, out))

    def _do_gpt_rebuild(self, img, meta, out):
        try:
            os.makedirs(out, exist_ok=True)
            img.save(out)
            self.log("info", "[GPT] 新 GPT 已保存 → %s" % out)
        except Exception as e:
            self.log("err", "[GPT] 保存新 GPT 失败：" + str(e))
            return
        if self._gpt_apply(img, meta, "重建 GPT"):
            self.toast.emit("GPT 重建完成", "ok")
        else:
            self.toast.emit("GPT 重建失败", "err")

    # ---- 系统包完整刷写（救砖）：images 目录 → GPT A/B 双槽 + super 逻辑分区 ----
    def _read_super_lp(self):
        """从设备读 super 的 LP metadata（前 64KB）→ superparse.parse_super 的结果。"""
        sp = None
        for p in self._partitions:
            if p.get("name") == "super":
                sp = p
                break
        if sp is None:
            self.log("err", "分区表里没有 super 分区")
            return None
        try:
            off = int(sp["offset"], 16) if isinstance(sp.get("offset"), str) else int(sp.get("offset") or 0)
        except Exception:
            off = 0
        tmp = os.path.join(DATA_DIR, "gpt_tmp", "super_lp_meta.bin")
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        rc, text, to = self._session.run_cmd(shlex.join(["ro", hex(off), "0x10000", tmp]),
                                             timeout=300, cancel=self._cancel)
        if rc != 0 or ("Error on " in text) or ("Failed to " in text):
            self.log("err", "读 super LP metadata 失败 rc=%s" % rc)
            return None
        try:
            return superparse.parse_super(tmp)
        except Exception as e:
            self.log("err", "super LP metadata 解析失败: %s" % e)
            return None

    def _plan_system_pkg(self, imgs, gpt_names, spd):
        """系统包镜像 → 目标映射（纯函数，方便离线测）。
        imgs=[(name,path,size)]; gpt_names={name:part}; spd=superparse 结果。
        返回 (gpt_items, log_items, skipped, unmatched)：
          gpt_items: (name,path,size,[targets])  — A/B 两个槽都写
          log_items: (name,path,size,[lp,...])   — 按 LP extent 写进 super
        """
        logical = {}
        if spd:
            for lp in spd.get("partitions", []):
                nm = lp["name"]
                base = nm[:-2] if nm.endswith(("_a", "_b")) else nm
                logical.setdefault(base, []).append(lp)
        gpt_items, log_items, skipped, unmatched = [], [], [], []
        for nm, path, size in imgs:
            if (nm + "_a") in gpt_names or (nm + "_b") in gpt_names:
                tg = [t for t in (nm + "_a", nm + "_b") if t in gpt_names]
                if all(size <= int(gpt_names[t].get("size_int") or 0) for t in tg):
                    gpt_items.append((nm, path, size, tg))
                else:
                    unmatched.append(nm + "（镜像大于分区）")
            elif nm in logical:
                # 有的机器 super 里同时有 _a / _b（未用槽 0 字节，如 system_a 923MB / system_b 0B）。
                # 只选「size>0 且装得下」的逻辑分区，不能要求全部槽都装得下 → 否则会全判未匹配（0 逻辑）。
                lps = [lp for lp in logical[nm]
                       if int(lp.get("size") or 0) > 0 and size <= int(lp["size"])]
                if lps:
                    log_items.append((nm, path, size, lps))
                else:
                    unmatched.append(nm + "（镜像大于逻辑分区/无可用槽）")
            elif nm == "preloader_raw":
                skipped.append(nm)
            else:
                unmatched.append(nm)
        return gpt_items, log_items, skipped, unmatched

    @Slot()
    def flashSystemPackage(self):
        """系统包完整刷写（救砖）：选 images 目录 → 映射全部镜像 → 确认 → 写 GPT 双槽 + super 逻辑分区。"""
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            d = QFileDialog.getExistingDirectory(None, "选择系统包 images 目录（含 boot.img / system.img …）",
                                                   self._backup_root)
        except Exception:
            return
        if not d:
            return
        imgs = sorted([(fn[:-4], os.path.join(d, fn), os.path.getsize(os.path.join(d, fn)))
                       for fn in os.listdir(d)
                       if fn.lower().endswith(".img") and os.path.isfile(os.path.join(d, fn))])
        if not imgs:
            self.log("err", "目录里没有 .img：%s" % d)
            self.toast.emit("没找到 .img 镜像", "err")
            return
        gpt_names = {p["name"]: p for p in self._partitions}
        spd = self._read_super_lp()
        if spd:
            _pl = spd.get("partitions", [])
            _zero = sum(1 for x in _pl if not x.get("size"))
            self.log("info", "super LP：%d 个逻辑分区（%d 个 size=0 的未用槽，忽略）" % (len(_pl), _zero))
        else:
            self.log("warn", "super LP metadata 读不到 → 本次只写 GPT 分区，逻辑分区（system/vendor…）不会写！")
        gpt_items, log_items, skipped, unmatched = self._plan_system_pkg(imgs, gpt_names, spd)
        if not gpt_items and not log_items:
            self.log("err", "没匹配到可刷的镜像（目录对吗？）：%s" % d)
            self.toast.emit("没匹配到可刷分区", "err")
            return
        gpt_writes = sum(len(t[3]) for t in gpt_items)
        plan_lines = ["目录：%s" % os.path.basename(d.rstrip("\\/")),
                      "GPT 分区：%d 个镜像 → 写 A/B 双槽 %d 次；super 逻辑分区：%d 个"
                      % (len(gpt_items), gpt_writes, len(log_items)),
                      "GPT: " + ", ".join(x[0] for x in gpt_items[:40]),
                      "逻辑: " + ", ".join(x[0] for x in log_items)]
        if skipped:
            plan_lines.append("跳过: " + ", ".join(skipped))
        if unmatched:
            plan_lines.append("未匹配（忽略）: " + ", ".join(unmatched))
        if unmatched:
            self.log("warn", "未匹配（忽略，%d 个）：%s" % (len(unmatched), ", ".join(unmatched)))
        okc, keep = self._flash_confirm("\n".join(plan_lines))
        if not okc:
            self.log("info", "已取消系统包刷写")
            return
        self._start_op("系统包完整刷写（%d GPT镜像×槽 + %d 逻辑）" % (len(gpt_items), len(log_items)),
                       lambda: self._do_flash_system_package(gpt_items, log_items, keep))
        self.log("info", "系统包刷写计划：GPT %d 个镜像（双槽 %d 次）+ super 逻辑 %d 个"
                 % (len(gpt_items), gpt_writes, len(log_items)))

    def _do_flash_system_package(self, gpt_items, log_items, keep_data=False):
        super_off = 0
        for p in self._partitions:
            if p.get("name") == "super":
                try:
                    super_off = int(p["offset"], 16)
                except Exception:
                    super_off = int(p.get("offset") or 0)
                break
        total = sum(len(x[3]) for x in gpt_items) + sum(len(x[3]) for x in log_items)
        step = 0
        ok = fail = 0
        aborted = False

        def tick(label):
            self._op_detail_base = label
            self._op_detail = label
            self._op_idx = step
            self._op_total = total
            self._op_part_percent = 0
            self._op_percent = int(step * 100 / max(1, total))
            self.opChanged.emit()

        for nm, path, size, targets in gpt_items:
            for tgt in targets:
                if self._cancel.is_set():
                    self.log("warn", "⏹ 已停止（%d/%d 已完成）" % (step, total))
                    return
                tick("GPT %d/%d · %s ← %s" % (step + 1, total, tgt, nm))
                rc, text, to = self._session.run_cmd(shlex.join(["w", tgt, path]), timeout=3600,
                                                     cancel=self._cancel)
                if rc != 0 or ("Failed to " in text) or ("Error on " in text):
                    fail += 1
                    self.log("err", "✗ %s ← %s 失败 rc=%s" % (tgt, nm, rc))
                    aborted = True
                else:
                    ok += 1
                    self.log("ok", "✓ %s ← %s" % (tgt, nm))
                step += 1
                if aborted:
                    break
            if aborted:
                break
        for nm, path, size, lps in log_items:
            if aborted:
                break
            for lp in lps:
                if self._cancel.is_set():
                    self.log("warn", "⏹ 已停止（%d/%d 已完成）" % (step, total))
                    return
                ex = (lp.get("extents") or [{}])[0]
                abs_off = super_off + int(ex.get("target_data") or 0) * 512
                tick("super %d/%d · %s (0x%X, %s)"
                     % (step + 1, total, lp["name"], abs_off, superparse.human_size(size)))
                rc, text, to = self._session.run_cmd(
                    shlex.join(["wo", hex(abs_off), hex(size), path]), timeout=3600, cancel=self._cancel)
                if rc != 0 or ("Failed to " in text) or ("Error on " in text):
                    fail += 1
                    self.log("err", "✗ super 逻辑 %s 失败 rc=%s" % (lp["name"], rc))
                    aborted = True
                else:
                    ok += 1
                    self.log("ok", "✓ super 逻辑 %s ← %s（0x%X）" % (lp["name"], nm, abs_off))
                step += 1
                if aborted:
                    break
        if self._cancel.is_set():
            self.log("warn", "⏹ 已停止（%d/%d 已完成）" % (step, total))
            return
        if aborted:
            self.log("err", "系统包完整刷写中止：第 %d/%d 步失败 → 后续不再写（已成功 %d）" % (step, total, ok))
            self.log("err", "建议：重连（重进 Preloader）后再试；若反复 xread: Wrong length / Read flash isn't supported → DA 状态坏了")
            self.toast.emit("系统包刷写中止 %d/%d" % (ok, total), "err")
            return
        if not keep_data:
            self._clear_data_unavailable()
        self.log("ok" if fail == 0 else "err",
                 "系统包完整刷写：%d/%d 成功%s" % (ok, total, "" if fail == 0 else "，失败 %d" % fail))
        self.toast.emit("系统包刷写完成 %d/%d" % (ok, total), "ok" if fail == 0 else "err")

    # ---- 只读自检 / 日志复制 ----
    @Slot()
    def copyAllLogs(self):
        try:
            from PySide6.QtGui import QGuiApplication
            txt = "\n".join("[%s] [%s] %s" % (l.get("time", ""), l.get("kind", ""), l.get("text", ""))
                            for l in self._logs)
            QGuiApplication.clipboard().setText(txt)
            self.toast.emit("已复制全部日志（%d 条）" % len(self._logs), "ok")
            self.log("ok", "已复制全部日志到剪贴板")
        except Exception as e:
            self.toast.emit("复制失败: %s" % e, "err")

    @Slot()
    def selfTest(self):
        """只读自检：连接 / 分区表 / 关键分区 / 内置资源 —— 不写设备。"""
        res = [("连接状态", self._conn_state == "connected", self._conn_state)]
        parts = list(self._partitions)
        res.append(("分区数量", len(parts) > 0, "%d 个" % len(parts)))
        if parts:
            bad = [p["name"] for p in parts if not (p.get("size_int") or 0) > 0]
            res.append(("分区大小 > 0", not bad, "异常: %s" % (bad[:3] if bad else "无")))
            try:
                ordered = sorted(parts, key=lambda p: int(str(p.get("offset", "0")), 16))
                ov = 0
                for a, b in zip(ordered, ordered[1:]):
                    if int(a["offset"], 16) + int(a.get("size_int", 0)) > int(b["offset"], 16):
                        ov += 1
            except Exception:
                ov = -1
            res.append(("分区无重叠", ov == 0, "%d 处" % ov))
            names = {p["name"] for p in parts}
            for k in ("boot_a", "init_boot_a", "super", "userdata", "vbmeta_a"):
                res.append(("关键分区 %s" % k, k in names, "有" if k in names else "缺"))
        res.append(("DA 文件", os.path.exists(DEFAULT_DA), os.path.basename(DEFAULT_DA)))
        res.append(("auth 文件", os.path.exists(DEFAULT_AUTH), os.path.basename(DEFAULT_AUTH)))
        fb = os.path.join(PROJECT_DIR, "tools", "platform-tools", "fastboot.exe")
        res.append(("fastboot.exe", os.path.exists(fb), "内置" if os.path.exists(fb) else "缺"))
        res.append(("engine mtk.py", os.path.exists(os.path.join(PROJECT_DIR, "engine", "mtk.py")), "内置"))
        res.append(("数据目录", True, DATA_DIR))
        res.append(("连接模式", self._conn_mode in ("C16", "C17"), self._conn_mode))
        okn = sum(1 for _, ok, _ in res if ok)
        for nm, ok, det in res:
            self.log("ok" if ok else "err", "%s %s — %s" % ("✓" if ok else "✗", nm, det))
        self.log("ok" if okn == len(res) else "err", "只读自检：%d/%d 通过" % (okn, len(res)))
        self.toast.emit("只读自检 %d/%d 通过" % (okn, len(res)), "ok" if okn == len(res) else "err")

    # ---- tools (工具页) ----
    def _pick_partition(self, title="选择分区"):
        names = [p["name"] for p in self._partitions]
        if not names:
            self.toast.emit("没有分区表（先连接）", "info")
            return None
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getItem(None, title, "分区：", names, 0, False)
        return name if ok and name else None

    def _confirm(self, title, text):
        from PySide6.QtWidgets import QMessageBox
        return QMessageBox.question(None, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def _do_simple_cmd(self, argv, title):
        self._op_detail_base = " ".join(argv[:3])[:80]
        self._op_detail = self._op_detail_base
        self.opChanged.emit()
        rc, text, to = self._session.run_cmd(shlex.join(argv), timeout=1800, cancel=self._cancel)
        bad = (rc != 0) or ("Error on " in text) or ("Failed to " in text) or ("xread: Wrong length" in text)
        self.log("err" if bad else "ok", "%s 结束 rc=%s%s" % (title, rc, "（文本里报错）" if bad and rc == 0 else ""))
        self.toast.emit("%s %s" % (title, "失败" if bad else "完成"), "err" if bad else "ok")

    def _do_erase(self, name):
        """擦分区：先 mtkclient `e <分区>`；失败（xread Wrong length / Error on format）→ 用文档里的
        `es <分区> <扇区数>` 重试（es = erase partition with sector count，见 mtkclient README）。"""
        p = next((x for x in self._partitions if x["name"] == name), None)
        sectors = int((p or {}).get("size_int") or 0) // 4096

        def _bad(rc, text):
            return rc != 0 or ("Failed to format" in text) or ("Error on format" in text) or ("xread: Wrong length" in text)

        self._op_detail_base = "e %s" % name
        self._op_detail = self._op_detail_base
        self.opChanged.emit()
        rc, text, to = self._session.run_cmd(shlex.join(["e", name]), timeout=900, cancel=self._cancel)
        if _bad(rc, text) and sectors > 0:
            self.log("warn", "e %s 失败 → 换 `es %s %d`（mtkclient 文档：erase partition + sector count）重试…"
                     % (name, name, sectors))
            rc, text, to = self._session.run_cmd(shlex.join(["es", name, str(sectors)]), timeout=900,
                                                 cancel=self._cancel)
        if _bad(rc, text):
            self.log("err", "✗ 擦除 %s 失败（e / es 都不行）" % name)
            self.toast.emit("擦除 %s 失败" % name, "err")
        else:
            self.log("ok", "✓ 已擦除 %s" % name)
            self.toast.emit("擦除 %s 完成" % name, "ok")

    def _do_factory_reset(self):
        self._clear_data_unavailable()
        self.log("warn", "恢复出厂设置：⚠ 当前工具无法实现（DA erase 不支持）→ 请用 Recovery：清除数据 → 格式化数据分区")
        self.toast.emit("恢复出厂设置：当前工具无法实现（请用 Recovery）", "warn")

    @Slot(str)
    def runTool(self, name):
        """工具页：按 mtkclient 原命令分发（e / da vbmeta / da seccfg / da rpmb / da dumpbrom …）。"""
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QInputDialog, QFileDialog, QMessageBox
            if name == "擦除分区":
                n = self._pick_partition("擦除分区")
                if not n:
                    return
                if n in ("preloader", "preloader_a", "preloader_b", "pgpt", "sgpt",
                         "bootloader", "seccfg", "otp", "flashinfo"):
                    self.toast.emit("受保护分区，拒绝擦除：%s" % n, "err")
                    return
                if not self._confirm("确认擦除", "【实验性】擦除分区 %s？数据不可恢复！\n\n这台 DA 的 erase 实测会失败（xread: Wrong length）。" % n):
                    return
                self.log("warn", "【实验性】擦除分区：这 DA 的 erase（e/es）实测报 xread: Wrong length 失败；可用 w 写零 / 写回备份代替。")
                self._start_op("擦除分区 %s" % n, lambda: self._do_erase(n))
            elif name == "恢复出厂设置":
                QMessageBox.information(
                    None, "恢复出厂设置 · 当前工具无法实现",
                    "当前工具无法实现「清除数据」。\n\n"
                    "这台 DA 的 erase（e / es）不支持：会等 100 多秒后报 xread: Wrong length。\n\n"
                    "请用 Recovery：\n关机 → 按住 电源键 + 音量下 约 5 秒 → 清除数据 → 格式化数据分区 → 输入验证码")
                self.log("warn", "恢复出厂设置：当前工具无法实现（DA erase 不支持）→ 请用 Recovery：清除数据 → 格式化数据分区")
                return
            elif name == "vbmeta 修补":
                mode, ok = QInputDialog.getItem(None, "vbmeta 修补", "模式 0-3：", ["0", "1", "2", "3"], 0, False)
                if ok:
                    self._start_op("vbmeta 修补 %s" % mode,
                                   lambda: self._do_simple_cmd(["da", "vbmeta", mode], "vbmeta 修补"))
            elif name == "清除 FRP":
                if self._confirm("清除 FRP", "【实验性】擦除 frp 分区（清 Google 账户锁，仅限自己的设备）？\n\n走 DA erase（e/es），这台 DA 实测会报 xread: Wrong length。"):
                    self.log("warn", "【实验性】清除 FRP：走 e 擦除路径，这台 DA 实测会失败。")
                    self._start_op("清除 FRP", lambda: self._do_erase("frp"))
            elif name == "BL 解锁 / 上锁":
                flag, ok = QInputDialog.getItem(None, "BL 解锁 / 上锁", "seccfg 操作：",
                                                ["unlock", "lock"], 0, False)
                if ok and self._confirm("警告", "da seccfg %s —— 改 seccfg 有变砖风险，确定？" % flag):
                    self._start_op("BL %s" % flag,
                                   lambda: self._do_simple_cmd(["da", "seccfg", flag], "BL %s" % flag))
            elif name == "RPMB 读 / 写 / 擦":
                act, ok = QInputDialog.getItem(None, "RPMB", "操作：", ["读取", "写入", "擦除"], 0, False)
                if not ok:
                    return
                if act == "擦除":
                    if self._confirm("RPMB 擦除", "擦除 RPMB（安全存储）？不可恢复！"):
                        self._start_op("RPMB 擦除", lambda: self._do_simple_cmd(["da", "rpmb", "e"], "RPMB 擦除"))
                elif act == "读取":
                    f, _ = QFileDialog.getSaveFileName(None, "保存 RPMB 到文件", os.path.join(self._backup_root, "rpmb.bin"))
                    if f:
                        self._start_op("RPMB 读取", lambda: self._do_simple_cmd(["da", "rpmb", "r", f], "RPMB 读取"))
                else:
                    f, _ = QFileDialog.getOpenFileName(None, "选择要写入 RPMB 的文件", self._backup_root)
                    if f:
                        self._start_op("RPMB 写入", lambda: self._do_simple_cmd(["da", "rpmb", "w", f], "RPMB 写入"))
            elif name == "Preloader 读 / 写 / 擦":
                act, ok = QInputDialog.getItem(None, "Preloader", "操作：", ["读取", "写入", "擦除"], 0, False)
                if not ok:
                    return
                if act == "读取":
                    f, _ = QFileDialog.getSaveFileName(None, "保存 Preloader 到文件", os.path.join(self._backup_root, "preloader.bin"))
                    if f:
                        self._start_op("Preloader 读取", lambda: self._do_simple_cmd(["r", "preloader", f], "Preloader 读取"))
                elif act == "写入":
                    f, _ = QFileDialog.getOpenFileName(None, "选择 Preloader 镜像", self._backup_root)
                    if f and self._confirm("危险", "写 preloader 写错会变砖！确定写 %s？" % os.path.basename(f)):
                        self._start_op("Preloader 写入", lambda: self._do_simple_cmd(["w", "preloader", f], "Preloader 写入"))
                else:
                    if self._confirm("危险", "擦除 preloader 会变砖！确定？"):
                        self._start_op("Preloader 擦除", lambda: self._do_simple_cmd(["e", "preloader"], "Preloader 擦除"))
            elif name == "导出 BROM":
                self._start_op("导出 BROM", lambda: self._do_simple_cmd(["da", "dumpbrom"], "导出 BROM"))
            elif name == "生成密钥":
                self._start_op("生成密钥", lambda: self._do_simple_cmd(["da", "generatekeys"], "生成密钥"))
            elif name == "自定义地址读写":
                act, ok = QInputDialog.getItem(None, "自定义地址读写", "操作：", ["读 (ro)", "写 (wo)"], 0, False)
                if not ok:
                    return
                off, ok1 = QInputDialog.getText(None, "自定义地址读写", "起始偏移 (hex，如 0x8000)：", text="0x")
                if not ok1 or not off:
                    return
                ln, ok2 = QInputDialog.getText(None, "自定义地址读写", "长度 (hex，如 0x100000)：", text="0x")
                if not ok2 or not ln:
                    return
                if act.startswith("读"):
                    f, _ = QFileDialog.getSaveFileName(None, "保存到文件", os.path.join(self._backup_root, "read.bin"))
                    if f:
                        self._start_op("ro %s" % off, lambda: self._do_simple_cmd(["ro", off.strip(), ln.strip(), f], "ro 读取"))
                else:
                    f, _ = QFileDialog.getOpenFileName(None, "选择要写入的文件", self._backup_root)
                    if f and self._confirm("危险", "按地址写 wo %s %s（最容易写错）—— 确定？" % (off, ln)):
                        self._start_op("wo %s" % off,
                                       lambda: self._do_simple_cmd(["wo", off.strip(), ln.strip(), f], "wo 写入"))
            elif name == "A/B 槽位":
                act, ok = QInputDialog.getItem(None, "A/B 槽位", "操作：",
                                               ["查看当前槽位", "设为 A", "设为 B"], 0, False)
                if ok:
                    if act == "查看当前槽位":
                        self._start_op("查看当前槽位", self._do_slot_view)
                    else:
                        slot = "_a" if act == "设为 A" else "_b"
                        if self._confirm("修改槽位", "把 misc 的 0x800 两个字节设为 %s？\n改错可能影响启动。" % slot):
                            self._start_op("设为槽位 %s" % slot, lambda: self._do_slot_set(slot))
            elif name == "内存读写（da poke）":
                act, ok = QInputDialog.getItem(None, "内存读写（da poke）", "操作：",
                                               ["peek 读", "poke 写"], 0, False)
                if not ok:
                    return
                addr, ok1 = QInputDialog.getText(None, "da " + act.split()[0], "地址 (hex)：", text="0x")
                if not ok1 or not addr:
                    return
                if act.startswith("peek"):
                    ln, ok2 = QInputDialog.getText(None, "da peek", "长度 (hex)：", text="0x")
                    if not ok2 or not ln:
                        return
                    f = os.path.join(self._backup_root, "peek_%s.bin" % time.strftime("%H%M%S"))
                    self._start_op("da peek %s" % addr,
                                   lambda: self._do_simple_cmd(["da", "peek", addr.strip(), ln.strip(),
                                                                "--filename", f], "da peek"))
                else:
                    dat, ok2 = QInputDialog.getText(None, "da poke", "要写入的 hex 数据（如 0102030a）：", text="")
                    if not ok2 or not dat:
                        return
                    if self._confirm("da poke", "写内存 %s ← %s？写错可能崩溃。" % (addr, dat[:32])):
                        self._start_op("da poke %s" % addr,
                                       lambda: self._do_simple_cmd(["da", "poke", addr.strip(), dat.strip()],
                                                                   "da poke"))
            elif name == "super 解包 / 打包":
                act, ok = QInputDialog.getItem(None, "super 解包 / 打包", "操作：",
                                               ["查看 super 内逻辑分区", "解包 super.bin → 目录"], 0, False)
                if not ok:
                    return
                f, _ = QFileDialog.getOpenFileName(None, "选择 super 镜像", self._backup_root,
                                                   "super 镜像 (super*.bin);;所有文件 (*.*)")
                if not f:
                    return
                if act.startswith("查看"):
                    self._load_super_info(f)
                else:
                    d = QFileDialog.getExistingDirectory(None, "解包到哪个目录", self._backup_root)
                    if d:
                        self._start_op("super 解包", lambda: self._do_super_extract(f, d))
            else:
                self.log("warn", "这个工具还没接：%s" % name)
                self.toast.emit("「%s」还没接（下一批）" % name, "info")
        except Exception as e:
            self.log("err", "工具执行失败: %s" % e)

    def _do_slot_view(self):
        p = os.path.join(self._backup_root, "misc_slot.bin")
        rc, text, to = self._session.run_cmd(shlex.join(["r", "misc", p]), timeout=300, cancel=self._cancel)
        if rc == 0 and os.path.exists(p):
            data = open(p, "rb").read()
            slot = data[0x800:0x802].decode("utf-8", "replace").strip("\x00") if len(data) >= 0x802 else ""
            self.log("ok", "[槽位] 当前槽位：%s" % (slot or "未设置"))
        else:
            self.log("err", "[槽位] 读取 misc 失败 rc=%s" % rc)

    def _do_slot_set(self, slot):
        p = os.path.join(self._backup_root, "misc_slot.bin")
        rc, text, to = self._session.run_cmd(shlex.join(["r", "misc", p]), timeout=300, cancel=self._cancel)
        if rc != 0 or not os.path.exists(p):
            self.log("err", "[槽位] 读取 misc 失败 rc=%s" % rc)
            return
        data = bytearray(open(p, "rb").read())
        if len(data) < 0x802:
            self.log("err", "[槽位] misc 数据长度不足")
            return
        data[0x800:0x802] = slot.encode("ascii")
        with open(p, "wb") as f:
            f.write(data)
        rc2, t2, _ = self._session.run_cmd(shlex.join(["w", "misc", p]), timeout=300, cancel=self._cancel)
        self.log("ok" if rc2 == 0 else "err",
                 "[槽位] 写入 %s %s" % (slot, "完成" if rc2 == 0 else "失败 rc=%s" % rc2))

    def _do_super_extract(self, path, outdir):
        def prog(i, total, name):
            self._op_detail_base = "解包 %d/%d · %s" % (i + 1, total, name)
            self._op_detail = self._op_detail_base
            self._op_idx = i
            self._op_total = total
            self._op_percent = int(i * 100 / max(1, total))
            self._op_part_percent = 0
            self.opChanged.emit()
            self.log("info", "解包 %s …" % name)
        out = superparse.extract_super(path, outdir, progress=prog)
        if out is None:
            self.log("err", "super 解析失败")
            return
        self.log("ok", "super 解包完成：%d 个逻辑分区 → %s" % (len(out), outdir))
        self.toast.emit("super 解包完成 %d 个" % len(out), "ok")

    # ---- flash (刷入) ----
    def _clear_data_unavailable(self):
        """「不保留数据」= 清除数据 → 当前工具无法实现（这台 DA 的 erase 不支持，e 会等 100 多秒后 xread: Wrong length）。
        不执行 e，只提示去 Recovery 格式化数据分区。"""
        self.log("warn", "清除数据：⚠ 当前工具无法实现（这台 DA 的 erase 不支持：xread: Wrong length）")
        self.log("warn", "→ 请刷完后进 Recovery：关机 → 按住 电源键+音量下 约 5 秒 → 清除数据 → 格式化数据分区 → 输入验证码")
        self.toast.emit("清除数据未执行：当前工具无法实现，请用 Recovery 格式化数据分区", "warn")

    def _wipe_data_partitions(self):
        """不保留数据：擦 userdata + metadata（FBE 密钥在 metadata，得一起清才算清干净）。"""
        present = {p["name"] for p in self._partitions}
        for dn in ("userdata", "metadata", "cache"):
            if self._cancel.is_set():
                break
            if dn not in present:
                continue
            self.log("info", "不保留数据 → 擦除 %s（e %s）…" % (dn, dn))
            rc2, t2, _ = self._session.run_cmd(shlex.join(["e", dn]), timeout=1800, cancel=self._cancel)
            bad = (rc2 != 0) or ("xread: Wrong length" in t2) or ("Error on format" in t2) or ("Failed to format" in t2)
            self.log("err" if bad else "info", "擦除 %s: rc=%s%s" % (dn, rc2, " 失败（DA erase 不支持）" if bad else "（若后面出现 xread/Error on format 即实际失败）"))
        self.log("warn", "⚠ 提示：这台 DA 的 erase 实测不支持 → 清除数据请用 Recovery：清除数据 → 格式化数据分区")

    def _flash_confirm(self, plan_txt):
        """刷入前确认（参考 SP Flash Tool 的 Download Only / Format All+Download 思路）：
        询问是否保留用户数据；返回 (ok, keep_data)。"""
        try:
            from PySide6.QtWidgets import QMessageBox, QCheckBox
            box = QMessageBox(None)
            box.setWindowTitle("刷入前确认")
            box.setIcon(QMessageBox.Question)
            box.setText("即将写入以下分区：\n\n%s\n\n是否保留用户数据？" % plan_txt)
            box.setInformativeText("勾选 = 保留用户数据（不擦 userdata）—— 仅镜像与当前系统版本一致时可用\n不勾 = 清除数据 —— ⚠ 当前工具无法实现（这台 DA 的 erase 不支持）\n    → 刷完请进 Recovery：清除数据 → 格式化数据分区")
            cb = QCheckBox("保留数据（不擦 userdata）")
            cb.setChecked(True)
            box.setCheckBox(cb)
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            r = box.exec()
            if r != QMessageBox.Yes:
                return False, False
            return True, bool(cb.isChecked())
        except Exception:
            return False, False

    @Slot()
    def flashFromDir(self):
        """刷入所选分区（老工具习惯）：先选镜像文件 (.img/.bin) → 再选目标分区 → 确认 → w 刷入。"""
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            files, _ = QFileDialog.getOpenFileNames(None, "选择要刷入的镜像文件（.img / .bin）",
                                                     self._backup_root,
                                                     "镜像文件 (*.img *.bin);;所有文件 (*.*)")
        except Exception:
            return
        if not files:
            return
        names = [p["name"] for p in self._partitions]
        if not names:
            self.log("err", "还没有分区表（先连接设备读到 97 个分区）")
            return
        plans = []
        try:
            from PySide6.QtWidgets import QInputDialog, QMessageBox
            for f in files:
                stem = os.path.splitext(os.path.basename(f))[0]
                idx = names.index(stem) if stem in names else 0
                target, ok = QInputDialog.getItem(
                    None, "选择目标分区",
                    "文件：%s\n\n请选择要刷入的分区：" % os.path.basename(f),
                    names, idx, False)
                if not ok or not target:
                    self.log("info", "已取消：%s" % os.path.basename(f))
                    continue
                plans.append((target, f))
            if not plans:
                return
            plan_txt = "\n".join("  %s ← %s (%.1f MB)"
                                 % (nm, os.path.basename(pf), os.path.getsize(pf) / 1048576.0)
                                 for nm, pf in plans)
            okc, keep = self._flash_confirm(plan_txt)
            if not okc:
                self.log("info", "已取消刷入")
                return
        except Exception as e:
            self.log("err", "刷入选择失败: %s" % e)
            return
        self.log("info", "刷入计划：%d 个分区（%s）"
                 % (len(plans), "保留数据" if keep else "不保留数据 → 刷完擦 userdata"))
        for nm, pf in plans:
            self.log("info", "  %s ← %s (%.1f MB)" % (nm, os.path.basename(pf), os.path.getsize(pf) / 1048576.0))
        self._start_op("刷入所选分区（%d 个）" % len(plans), lambda: self._do_flash_plans(plans, keep))

    def _do_flash_plans(self, plans, keep_data=True):
        ok = 0
        n = len(plans)
        for i, (nm, pf) in enumerate(plans):
            if self._cancel.is_set():
                self.log("warn", "⏹ 已停止（到第 %d/%d 个分区）" % (i, n))
                break
            self._op_detail_base = "刷入 %d/%d · %s" % (i + 1, n, nm)
            self._op_detail = self._op_detail_base
            self._op_idx = i
            self._op_total = n
            self._op_part_percent = 0
            self._op_percent = int(i * 100 / max(1, n))
            self.opChanged.emit()
            rc, text, to = self._session.run_cmd(shlex.join(["w", nm, pf]), timeout=3600, cancel=self._cancel)
            if rc == 0:
                ok += 1
                self.log("ok", "✓ 已刷入 %s" % nm)
            else:
                self.log("err", "✗ 刷入 %s 失败 rc=%s" % (nm, rc))
        if self._cancel.is_set():
            self.log("warn", "⏹ 已停止刷入（%d/%d 已写入）" % (ok, n))
            self.toast.emit("已停止刷入（%d/%d）" % (ok, n), "info")
            return
        self.log("ok" if ok == n else "err", "刷入完成：%d/%d 个分区" % (ok, n))
        if not keep_data:
            self._clear_data_unavailable()
        self.toast.emit("刷入完成 %d/%d" % (ok, n), "ok" if ok == n else "err")

    def _parse_scatter(self, path):
        """读 MTK scatter.txt：按 - partition_index 分块，取 partition_name + file_name（文件在 scatter 同目录）。"""
        try:
            t = open(path, encoding="utf-8", errors="ignore").read()
        except Exception:
            return []
        d = os.path.dirname(path)
        out = []
        for b in re.split(r"(?=- partition_index)", t):
            mn = re.search(r"partition_name:\s*(\S+)", b)
            mf = re.search(r"file_name:\s*(\S+)", b)
            if not mn or not mf:
                continue
            fn = mf.group(1).strip()
            if not fn or fn.upper() == "NONE":
                continue
            p = os.path.join(d, fn)
            if os.path.exists(p):
                out.append((mn.group(1).strip(), p))
        return out

    @Slot()
    def flashScatter(self):
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QFileDialog
            f, _ = QFileDialog.getOpenFileName(None, "选择 scatter.txt", self._backup_root,
                                               "scatter / txt (*.txt);;所有文件 (*.*)")
        except Exception:
            return
        if not f:
            return
        plans = self._parse_scatter(f)
        if not plans:
            self.log("err", "scatter 里没解析出可用的 partition_name + file_name（或镜像不存在）: %s" % f)
            self.toast.emit("scatter 解析为空", "err")
            return
        self.log("info", "scatter 解析：%d 个可刷分区" % len(plans))
        for nm, pf in plans[:40]:
            self.log("info", "  %s ← %s" % (nm, os.path.basename(pf)))
        plan_txt = "\n".join("  %s ← %s" % (nm, os.path.basename(pf)) for nm, pf in plans[:20])
        if len(plans) > 20:
            plan_txt += "\n  … 共 %d 个分区" % len(plans)
        okc, keep = self._flash_confirm(plan_txt)
        if not okc:
            self.log("info", "已取消刷入")
            return
        self.log("info", "scatter 计划：%d 个分区（%s）"
                 % (len(plans), "保留数据" if keep else "不保留数据 → 刷完擦 userdata"))
        self._start_op("按 Scatter 刷入（%d 个）" % len(plans), lambda: self._do_flash_plans(plans, keep))

    @Slot()
    def flashCustom(self):
        """自定义地址写入：wo <offset> <length> <filename>（mtkclient 原命令）。"""
        if self._conn_state != "connected" or self._session is None:
            self.toast.emit("请先连接设备", "info")
            return
        if self._op_busy:
            self.toast.emit("有操作正在进行中", "info")
            return
        try:
            from PySide6.QtWidgets import QInputDialog, QFileDialog
            off, ok1 = QInputDialog.getText(None, "自定义地址写入", "起始偏移 (hex，如 0x8000)：", text="0x")
            if not ok1 or not off:
                return
            ln, ok2 = QInputDialog.getText(None, "自定义地址写入", "长度 (hex，如 0x100000)：", text="0x")
            if not ok2 or not ln:
                return
            f, _ = QFileDialog.getOpenFileName(None, "选择要写入的文件", self._backup_root, "所有文件 (*.*)")
        except Exception:
            return
        if not f:
            return
        self.log("info", "自定义地址写入：wo %s %s %s" % (off.strip(), ln.strip(), f))
        self._start_op("自定义地址写入 %s" % off.strip(),
                       lambda: self._do_flash_custom(off.strip(), ln.strip(), f))

    def _do_flash_custom(self, off, ln, path):
        self._op_detail_base = "wo %s %s" % (off, ln)
        self._op_detail = self._op_detail_base
        self.opChanged.emit()
        rc, text, to = self._session.run_cmd(shlex.join(["wo", off, ln, path]), timeout=3600, cancel=self._cancel)
        self.log("ok" if rc == 0 else "err", "自定义地址写入结束 rc=%s" % rc)
        self.toast.emit("自定义地址写入 %s" % ("完成" if rc == 0 else "失败"), "ok" if rc == 0 else "err")

    # ---------------------------------------------------------------- catalog
    @Property("QVariantMap", constant=True)
    def catalogData(self):
        return catalog.as_qml()

    @Slot(str, result="QVariantList")
    def searchFeatures(self, q: str):
        return catalog.search(q)
