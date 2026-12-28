# -*- coding: utf-8 -*-
"""fix 30：重启 / 切模式的独立判定。

普通命令的成败靠 rc + 输出关键字（server._bad）。重启不能套这套：
设备收到复位后会立刻从 USB / COM 上消失，引擎等应答时必然读不到；旧版
mtkclient 甚至会因 pyserial 重配已经消失的串口而抛
    Cannot configure port, something went wrong. Original message: PermissionError(13, ...)
这并不代表复位没发出去。

所以这里把重启判定单独拆出来，只看三类证据：
  1. 引擎明确标记「复位指令已写入」（@@DSH_RESET_SENT@@ / Reset command was sent）；
  2. 重启期间，重启前看到的下载口从总线上消失（PortMonitor 实测掉线）；
  3. 引擎 rc=0 且输出没有错误文本（mock / 其它引擎路径）。
三者都不成立才判失败。端口探测不可用（无 pyserial/pyusb、无权限）时自动降级为
只看引擎证据，不会因为探测不到而误判成功或失败。
"""
from __future__ import annotations

import threading
import time

# MediaTek / OPPO(22d9) / vivo(2d95)：MTK 下载口的 VID
DL_VIDS = (0x0E8D, 0x22D9, 0x2D95)
# ADB / fastboot 复合接口不是 DA 下载口：重启前不应把它们算成「待掉线」的端口
NON_DL_PIDS = {0x201C, 0x2769}

# 引擎确认复位指令已写入（新引擎标记 + 旧引擎原文）
ACK_CUES = ("@@DSH_RESET_SENT@@", "Reset command was sent")
# 引擎/传输层报错线索
ERROR_CUES = ("@@DSH_ERROR@@", "Failed to ", "Error on ", "Error sending")
# 复位轮询期间引擎常见的「设备已掉线」错误文本（pyserial / pyusb / xread）
TRANSPORT_CUES = (
    "Cannot configure port", "PermissionError", "USBError", "Pipe error",
    "Wrong length", "xread:", "ClearCommError", "device disconnected",
    "semaphore timeout", "设备没有发挥作用", "拒绝访问", "Access is denied",
    "No such device", "The device is not connected", "usb.core", "Broken pipe",
    "ReadFile failed", "WriteFile failed", "device not configured",
)

INTERVAL = 0.12          # 后台端口轮询间隔（秒）
GRACE = 6.0              # 等设备掉线的最长时间（秒）


# ------------------------------------------------------------------ 端口快照
def _hint_dev(hint):
    try:
        return str((hint or {}).get("device") or "").strip().upper()
    except Exception:
        return ""


def _com_entries(hint):
    """当前可见的 MTK 下载 COM 口（已连接端口 / VID 匹配 / 描述匹配）。"""
    out = []
    try:
        from serial.tools import list_ports
    except Exception:
        return out, False
    hdev = _hint_dev(hint)
    try:
        ports = list(list_ports.comports())
    except Exception:
        return out, False
    for p in ports:
        dev = str(getattr(p, "device", "") or "")
        try:
            vid = int(getattr(p, "vid", 0) or 0)
            pid = int(getattr(p, "pid", 0) or 0)
        except Exception:
            vid = pid = 0
        desc = " ".join(str(getattr(p, "description", "") or "").split())
        hwid = str(getattr(p, "hwid", "") or "")
        low = (desc + " " + hwid).lower()
        is_hint = bool(hdev and dev.upper() == hdev)
        is_dl = (vid in DL_VIDS) or any(k in low for k in ("mediatek", "preloader", "vid_22d9", "vid_0e8d", "vid_2d95"))
        if not (is_hint or is_dl):
            continue
        if pid in NON_DL_PIDS and not is_hint:
            continue
        out.append({"key": "com:%s:%04x:%04x" % (dev.upper(), vid, pid),
                    "device": dev, "vid": "%04x" % vid, "pid": "%04x" % pid, "desc": desc})
    return out, True


def _usb_entries(hint):
    """当前可见的 MTK 下载 USB 口（DA / preloader / BROM；排除 ADB/fastboot 复合口）。"""
    out = []
    try:
        import usb.core as _usb
    except Exception:
        return out, False
    try:
        devs = list(_usb.find(find_all=True))
    except Exception:
        return out, False
    for d in devs:
        try:
            vid = int(getattr(d, "idVendor", 0) or 0)
            pid = int(getattr(d, "idProduct", 0) or 0)
        except Exception:
            continue
        if vid not in DL_VIDS:
            continue
        if pid in NON_DL_PIDS:
            continue
        # bus/address 写入 key：重枚举后地址变化也会被识别成「原设备消失」
        out.append({"key": "usb:%04x:%04x@%s:%s" % (vid, pid, getattr(d, "bus", "?"), getattr(d, "address", "?")),
                    "vid": "%04x" % vid, "pid": "%04x" % pid})
    return out, True


def snapshot(hint=None):
    """重启前/后的下载口快照。

    hint: 连接日志里识别到的当前端口 {"device": "COM12", "vid": ..., "pid": ...}；
          提供后会强制把这个端口纳入观察（即使 pyserial 没给出 VID/PID）。
    返回 {"keys": [...], "entries": [...], "supported": bool}。
    """
    com, ok_com = _com_entries(hint)
    usb, ok_usb = _usb_entries(hint)
    entries = com + usb
    keys = sorted({e["key"] for e in entries})
    return {"keys": keys, "entries": entries, "supported": bool(ok_com or ok_usb),
            "comSupported": ok_com, "usbSupported": ok_usb}


class PortMonitor:
    """在重启命令执行期间后台轮询端口快照，捕捉「重启前端口消失」的瞬间。

    snapshot_fn: 无参可调用，返回 snapshot() 的结果（注入用，便于测试）。
    """

    def __init__(self, snapshot_fn=None, interval=INTERVAL):
        self.snapshot_fn = snapshot_fn or snapshot
        self.interval = float(interval)
        self.before = None
        self.after = None
        self.detached = False
        self.detachMs = None
        self._stop = threading.Event()
        self._seen = threading.Event()
        self._thread = None
        self._t0 = None
        self._last = None

    def _snap(self):
        try:
            s = self.snapshot_fn() or {}
        except Exception:
            s = {}
        if not isinstance(s, dict):
            s = {}
        keys = s.get("keys")
        if keys is None:
            keys = []
        try:
            keys = [str(k) for k in keys]
        except Exception:
            keys = []
        return {"keys": keys, "supported": bool(s.get("supported", True)),
                "entries": s.get("entries") or []}

    def start(self):
        b = self._snap()
        if not b["keys"]:
            # 个别机器上端口枚举比命令返回慢半拍：再取一次
            time.sleep(0.08)
            b = self._snap()
        self.before = b
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="mtkdl-restart-probe", daemon=True)
        self._thread.start()
        return self

    def _run(self):
        before = set(self.before.get("keys") or [])
        while not self._stop.is_set():
            if self._stop.wait(self.interval):
                break
            s = self._snap()
            self._last = s
            if before and (before - set(s["keys"])):
                self.detached = True
                self.after = s
                self.detachMs = int((time.monotonic() - self._t0) * 1000)
                self._seen.set()
                break

    def finish(self, wait_s=0.0):
        """结束监控并返回证据；wait_s>0 时最多等这么久看设备掉不掉线。"""
        if wait_s and wait_s > 0 and not self.detached:
            self._seen.wait(float(wait_s))
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=1.0)
        before = self.before or {"keys": [], "supported": True}
        bkeys = list(before.get("keys") or [])
        if self.detached:
            after = self.after or {"keys": [], "supported": True}
        else:
            after = self._last or self._snap()
        akeys = list(after.get("keys") or [])
        # 轮询间隔内错过掉线瞬间也没关系：结束时的快照同样能对比出「原端口不见了」
        if not self.detached and bkeys and (set(bkeys) - set(akeys)):
            self.detached = True
            self.detachMs = int((time.monotonic() - (self._t0 or time.monotonic())) * 1000)
        return {"before": bkeys, "after": akeys, "beforeCount": len(bkeys), "afterCount": len(akeys),
                "detached": bool(self.detached), "detachMs": self.detachMs,
                "probeSupported": bool(before.get("supported", False))}


# ------------------------------------------------------------------ 判定
def is_transport(text):
    t = str(text or "")
    return any(c in t for c in TRANSPORT_CUES)


def is_errorish(text, timed_out=False):
    t = str(text or "")
    return bool(timed_out) or is_transport(t) or any(c in t for c in ERROR_CUES)


def wait_for_detach(text, rc, timed_out=False):
    """引擎没有明确成功时，是否值得再等设备掉线（最多 GRACE 秒）。"""
    t = str(text or "")
    if any(c in t for c in ACK_CUES):
        return False
    if int(rc) == 0 and not is_errorish(t, timed_out):
        return False
    return True


def _last_error_line(text):
    lines = [str(x).strip() for x in str(text or "").splitlines() if str(x).strip()]
    for x in reversed(lines):
        if x.startswith("@@DSH_ERROR@@"):
            x = x[len("@@DSH_ERROR@@"):].strip()
            if x:
                return x[-240:]
            continue
        if x.startswith("@@"):
            continue
        return x[-240:]
    return ""


def judge(rc, text="", timed_out=False, detached=False, launched=True):
    """独立的 reboot 裁决（纯函数，便于单测）。

    返回 {"ok", "evidence", "verdict", "error"}：
      evidence = engine-ack | device-detached | engine-exit | ""
    """
    t = str(text or "")
    if any(c in t for c in ACK_CUES):
        return {"ok": True, "evidence": "engine-ack",
                "verdict": "引擎已确认复位指令发出", "error": ""}
    if not launched:
        return {"ok": False, "evidence": "", "verdict": "", "error": "未发送重启指令"}
    try:
        rcv = int(rc)
    except Exception:
        rcv = 1
    errish = is_errorish(t, timed_out)
    if rcv == 0 and not errish:
        return {"ok": True, "evidence": "engine-exit",
                "verdict": "引擎返回成功", "error": ""}
    if detached and (errish or rcv != 0):
        return {"ok": True, "evidence": "device-detached",
                "verdict": "设备已从 USB/COM 断开（复位已生效）", "error": ""}
    if timed_out:
        err = "等待引擎确认超时，且未观察到设备掉线"
    else:
        tail = _last_error_line(t)
        err = "重启未确认：" + (tail or ("命令失败 rc=%s" % rcv))
    return {"ok": False, "evidence": "", "verdict": "", "error": err}
