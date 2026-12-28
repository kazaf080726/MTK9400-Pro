# -*- coding: utf-8 -*-
"""fix 23 —— 实时性能监测 + 自适应资源调度（零依赖，纯 Windows API / ctypes）。

每 0.5s 采样一次：
  系统 CPU（GetSystemTimes）· 本工具占用（web_server 进程 + mtk.py 引擎，GetProcessTimes）
  内存占用 / 可用（GlobalMemoryStatusEx）

三档（tier）：
  boost   全速：外部负载低（电脑空闲）→ UI 满帧 + 多核哈希（workers 4，6 核机器）
  balanced 均衡：中等负载 → UI 保留主动画、哈希并发 2
  eco     低耗：外部负载高 / 内存紧张 → UI 降刷新（关背景粒子/光斑、去模糊、进度合并拉长）
           + 哈希并发 1 + 引擎进程 BelowNormal
—— 档位判定看「外部负载」= 系统 CPU − 本工具自身占用；
   这样我们自己的多核哈希不会把档位顶到 eco（否则会自激振荡）。
   但 workers 还会看系统总 CPU：自己把 CPU 顶太高（≥88% → 1，≥76% → 2）时自动降并发，保护机器。
—— 档位变更带滞回 + 连续 2 次确认（约 1s），一次抖动不会切档。
—— 引擎（mtk.py）进程优先级随档位：boost=AboveNormal / balanced=Normal / eco=BelowNormal。
"""
from __future__ import annotations

import os
import platform
import sys
import threading
import time

IS_WIN = os.name == "nt"
NCORES = os.cpu_count() or 4

# 档位 → 引擎进程优先级（Windows 常量）
PRIO_CLASS = {"boost": 0x8000, "balanced": 0x20, "eco": 0x4000}   # ABOVE_NORMAL / NORMAL / BELOW_NORMAL
THREAD_PRIO = {"boost": 1, "balanced": 0, "eco": -1}               # ABOVE_NORMAL / NORMAL / BELOW_NORMAL

TIER_NAME = {"boost": "全速", "balanced": "均衡", "eco": "低耗"}
TIERS = ("boost", "balanced", "eco")

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.GetSystemTimes.argtypes = [ctypes.POINTER(FILETIME)] * 3
    _k32.GetSystemTimes.restype = wintypes.BOOL
    _k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    _k32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = ctypes.c_void_p
    _k32.GetCurrentProcess.restype = ctypes.c_void_p
    _k32.GetCurrentThread.restype = ctypes.c_void_p
    _k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(FILETIME)] * 4
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [ctypes.c_void_p]
    _k32.SetPriorityClass.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    _k32.SetPriorityClass.restype = wintypes.BOOL
    _k32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _k32.SetThreadPriority.restype = wintypes.BOOL

    def _ft(v):
        return (v.dwHighDateTime << 32) | v.dwLowDateTime

    def _sys_times():
        """→ (idle_ticks, total_ticks)。"""
        i = FILETIME()
        k = FILETIME()
        u = FILETIME()
        if not _k32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
            return 0, 0
        return _ft(i), _ft(k) + _ft(u)

    def _proc_times(pid=0):
        """→ 进程 CPU ticks（100ns）；pid=0 → 本进程。失败返回 0。"""
        if pid:
            h = _k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return 0
            own = True
        else:
            h = _k32.GetCurrentProcess()
            own = False
        c = FILETIME()
        e = FILETIME()
        k = FILETIME()
        u = FILETIME()
        ok = _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
        if own:
            _k32.CloseHandle(h)
        if not ok:
            return 0
        return _ft(k) + _ft(u)

    class MEMORYSTATUS(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("dwTotalPhys", ctypes.c_size_t), ("dwAvailPhys", ctypes.c_size_t),
                    ("dwTotalPageFile", ctypes.c_size_t), ("dwAvailPageFile", ctypes.c_size_t),
                    ("dwTotalVirtual", ctypes.c_size_t), ("dwAvailVirtual", ctypes.c_size_t)]

    def _mem():
        """→ (mem_load_percent, avail_mb)。GlobalMemoryStatusEx 失败则退回旧 GlobalMemoryStatus。"""
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if _k32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return float(m.dwMemoryLoad), int(m.ullAvailPhys // (1024 * 1024))
        try:
            m2 = MEMORYSTATUS()
            m2.dwLength = ctypes.sizeof(MEMORYSTATUS)
            if _k32.GlobalMemoryStatus(ctypes.byref(m2)):
                return float(m2.dwMemoryLoad), int(m2.dwAvailPhys // (1024 * 1024))
        except Exception:
            pass
        return 0.0, 0

    def set_thread_priority(tier):
        """在 worker 线程里调用：把当前线程优先级按档位设置。"""
        try:
            _k32.SetThreadPriority(_k32.GetCurrentThread(), THREAD_PRIO.get(tier, 0))
        except Exception:
            pass
else:  # 非 Windows：退化（仍可跑测试）
    def _sys_times():
        return 0, 0

    def _proc_times(pid=0):
        return int(time.process_time() * 10000000) if pid == 0 else 0

    def _mem():
        try:
            import shutil
            return 0.0, 0
        except Exception:
            return 0.0, 0

    def set_thread_priority(tier):
        pass

# ------------------------------------------------------------------ 档位判定（纯函数，可单测）
def classify(cpu, ext, mem, avail_mb, prev="balanced", mode="auto"):
    """一次判定的目标档位（带滞回）。

    cpu: 系统总 CPU%（0-100）
    ext: 外部负载% = 系统 CPU − 本工具自身占用（clamp≥0）
    mem: 内存占用%（0-100）；avail_mb: 可用物理内存 MB
    prev: 当前档位；mode: auto / boost / balanced / eco（强制档位）
    """
    if mode in ("boost", "balanced", "eco"):
        return mode
    pressure = (mem >= 88) or (avail_mb and avail_mb < 700)
    if prev == "eco":
        if pressure:
            return "eco"
        if ext <= 45 and cpu < 80:
            return "balanced"
        return "eco"
    if pressure or ext >= 65:
        return "eco"
    if prev == "boost":
        if ext <= 55 and cpu < 85:
            return "boost"
        return "balanced"
    # prev == balanced（或未知）
    if ext <= 35 and cpu < 80:
        return "boost"
    return "balanced"


# ---- 严重高负载（弹窗提醒「是否继续」）门槛（比 eco 更严；带滞回） ----
SEVERE_CPU = 90.0      # 系统总 CPU ≥ 90%
SEVERE_EXT = 80.0      # 外部负载 ≥ 80%
SEVERE_MEM = 92.0      # 内存 ≥ 92%
SEVERE_AVAIL_MB = 500  # 可用物理内存 < 500MB


def is_severe(cpu, ext, mem, avail_mb):
    """当前采样是否「很差」：CPU / 外部负载 / 内存 / 可用内存 任一越过红线。"""
    return (cpu >= SEVERE_CPU or ext >= SEVERE_EXT or mem >= SEVERE_MEM
            or (bool(avail_mb) and avail_mb < SEVERE_AVAIL_MB))


def severe_reasons(cpu, ext, mem, avail_mb):
    out = []
    if cpu >= SEVERE_CPU:
        out.append("CPU %.0f%%" % cpu)
    if ext >= SEVERE_EXT:
        out.append("外部负载 %.0f%%" % ext)
    if mem >= SEVERE_MEM:
        out.append("内存 %.0f%%" % mem)
    if avail_mb and avail_mb < SEVERE_AVAIL_MB:
        out.append("可用内存 %d MB" % int(avail_mb))
    return out


def _os_name():
    """Windows 10 / 11 识别（仅用于展示 & 兼容性确认；采样 API 本身 Win10/11 通用）。"""
    try:
        v = sys.getwindowsversion()
        if v.major == 10:
            return ("Windows 11" if v.build >= 22000 else "Windows 10") + " (build %d)" % v.build
        return "Windows %d.%d (build %d)" % (v.major, v.minor, v.build)
    except Exception:
        try:
            return platform.platform()
        except Exception:
            return "Windows"


OS_NAME = _os_name()


def workers_for(tier, cpu=0):
    """该档位下，哈希/校验线程池允许的并发数（还看系统总 CPU，避免自己打满）。"""
    if tier == "eco":
        return 1
    if tier == "boost":
        if cpu >= 88:
            return 1
        if cpu >= 76:
            return 2
        return max(2, min(NCORES - 2, 6))
    # balanced
    if cpu >= 80:
        return 1
    return max(2, NCORES // 3)


# ------------------------------------------------------------------ 采样状态机
_lock = threading.RLock()
_state = {
    "cpu": 0.0, "tool": 0.0, "ext": 0.0, "mem": 0.0, "memAvailMb": 0,
    "tier": "boost", "mode": "auto", "workers": workers_for("boost", 0),
    "enginePid": 0, "ts": 0.0, "severe": False, "severeReasons": [],
    "os": OS_NAME, "api": "GetSystemTimes/GetProcessTimes/GlobalMemoryStatusEx",
}
_cand_n = 0
_sev_n = 0
_engine_pid_getter = None
_last_prio = None
_started = False
_start_lock = threading.Lock()


def set_engine_pid_getter(fn):
    global _engine_pid_getter
    _engine_pid_getter = fn


def _engine_pid():
    try:
        return int(_engine_pid_getter() or 0) if _engine_pid_getter else 0
    except Exception:
        return 0


def set_mode(mode):
    mode = str(mode or "auto").strip().lower()
    if mode not in ("auto", "boost", "balanced", "eco"):
        mode = "auto"
    global _cand_n
    with _lock:
        if _state.get("mode") != mode:
            _state["mode"] = mode
            _cand_n = 0
        if mode in ("boost", "balanced", "eco"):
            # 强制档位立即生效（不等下一次 0.5s 采样）
            _state["tier"] = mode
            _state["workers"] = workers_for(mode, _state.get("cpu", 0))


def _apply_engine_priority(pid, tier):
    """把 mtk.py 引擎进程优先级按档位设置；同一 (pid, tier) 不重复调。"""
    global _last_prio
    if not IS_WIN or not pid:
        return
    key = (int(pid), PRIO_CLASS.get(tier, 0x20))
    if _last_prio == key:
        return
    h = _k32.OpenProcess(0x0200 | 0x1000, False, int(pid))   # SET_INFORMATION | QUERY_LIMITED
    if h:
        try:
            _k32.SetPriorityClass(h, key[1])
            _last_prio = key
        except Exception:
            pass
        finally:
            _k32.CloseHandle(h)


def _loop():
    global _cand_n, _last_prio, _sev_n
    prev_t = time.monotonic()
    prev_sys = _sys_times()
    prev_self = _proc_times(0)
    prev_ep = _engine_pid()
    prev_eng = _proc_times(prev_ep) if prev_ep else 0
    while True:
        time.sleep(0.5)
        try:
            now = time.monotonic()
            idle, total = _sys_times()
            dt = max(0.05, now - prev_t)
            dtotal = total - prev_sys[1]
            didle = idle - prev_sys[0]
            cpu = 100.0 * max(0, dtotal - didle) / max(1, dtotal) if dtotal > 0 else 0.0
            dself = _proc_times(0) - prev_self
            selfpct = 100.0 * max(0, dself) / (dt * 1e7 * NCORES)
            ep = _engine_pid()
            if ep and ep == prev_ep:
                deng = _proc_times(ep) - prev_eng
            else:
                deng = 0
            engpct = 100.0 * max(0, deng) / (dt * 1e7 * NCORES)
            mem, avail = _mem()
            tool = min(100.0, selfpct + engpct)
            ext = max(0.0, cpu - tool)
            with _lock:
                mode = _state.get("mode", "auto")
                prev_tier = _state.get("tier", "boost")
            cand = classify(cpu, ext, mem, avail, prev_tier, mode)
            if mode in ("boost", "balanced", "eco"):
                newtier = mode
            elif cand != prev_tier:
                _cand_n += 1
                newtier = cand if _cand_n >= 2 else prev_tier
                if _cand_n >= 2:
                    _cand_n = 0
            else:
                _cand_n = 0
                newtier = prev_tier
            wk = workers_for(newtier, cpu)
            # severe：比 eco 更严的「很差」状态 —— 2 次连续确认进入；退出要回到健康区间（滞回）
            with _lock:
                _prev_sev = bool(_state.get("severe"))
            if _prev_sev:
                _new_sev = not (cpu <= 80 and ext <= 65 and mem < 88 and (not avail or avail >= 800))
            else:
                if is_severe(cpu, ext, mem, avail):
                    _sev_n += 1
                    _new_sev = _sev_n >= 2
                else:
                    _sev_n = 0
                    _new_sev = False
            with _lock:
                _state.update({
                    "cpu": round(cpu, 1), "tool": round(tool, 1), "ext": round(ext, 1),
                    "mem": round(mem, 1), "memAvailMb": avail,
                    "tier": newtier, "workers": wk, "enginePid": ep, "ts": round(time.time(), 3),
                    "severe": _new_sev,
                    "severeReasons": severe_reasons(cpu, ext, mem, avail) if _new_sev else [],
                })
            _apply_engine_priority(ep, newtier)
            prev_t, prev_sys, prev_self, prev_ep, prev_eng = now, (idle, total), _proc_times(0), ep, _proc_times(ep) if ep else 0
        except Exception:
            # 监测线程绝不能把主流程带崩
            time.sleep(0.5)


def _ensure_started():
    global _started
    if _started:
        return
    with _start_lock:
        if _started:
            return
        _started = True
        t = threading.Thread(target=_loop, name="mtkdl-perf", daemon=True)
        t.start()


def start():
    _ensure_started()


def status():
    """给 UI / 调度用的快照（不阻塞）。"""
    _ensure_started()
    with _lock:
        s = dict(_state)
    s["cores"] = NCORES
    s["tierName"] = TIER_NAME.get(s.get("tier"), s.get("tier"))
    s["os"] = OS_NAME
    s["thresholds"] = {"severeCpu": SEVERE_CPU, "severeExt": SEVERE_EXT, "severeMem": SEVERE_MEM,
                       "severeAvailMb": SEVERE_AVAIL_MB}
    s["ok"] = True
    return s


def workers():
    """当前允许的哈希并发数（≥1）。"""
    with _lock:
        return max(1, int(_state.get("workers") or 1))


def tier():
    with _lock:
        return _state.get("tier", "boost")


def worker_init():
    """ThreadPoolExecutor(initializer=...)：新线程按当前档位设优先级。"""
    try:
        set_thread_priority(tier())
    except Exception:
        pass
