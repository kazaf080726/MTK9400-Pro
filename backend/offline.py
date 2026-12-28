#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线工具适配层（vendored，纯本地；不依赖 MTKFlasher 的 venv / 绝对路径）。

三个离线工具：
  - payload：payload_dumper（payload.bin / 含 payload.bin 的 OTA ZIP 扫描 + 解包）
  - LK：lk_patch（AArch64 指令级修补；分析不落盘，patch 产出 *_patched.img）
  - super：superparse（LP metadata 解析 / 逻辑分区解包）+ oplus_super_packer（打包）

依赖都在 ``backend/vendor/`` 下；本模块把 vendor 目录按 __file__ 的相对位置加进
sys.path。所有公开函数都可从 backend 目录 ``import offline`` 后直接调用。

公开 API（另一个模块 backend/server.py 会调用）：
  available() -> dict
  parse_headers(text) -> dict
  payload_scan(path, with_meta=False) -> list[dict]
  payload_extract(path, out_dir, names=None, workers=2, progress=None) -> dict
  lk_analyze(path) -> dict
  lk_patch(path, cats=15, out_path=None) -> dict
  super_parse(path) -> dict | None
  super_extract(path, outdir, progress=None) -> dict | None
  super_pack(def_path, out_dir=None, fullota=None, extra_args=None) -> dict
  OfflineError

返回结构（JSON 可直接序列化）：
  payload_scan   : [{"name": "boot", "size": 4096}, ...]（with_meta=True 时附
                    sizeReadable / sha256，供 GUI 清单展示）
  payload_extract: {"ok": bool, "files": [{"name","size","path"}], "out": out_dir,
                    "error": ""}                       # 失败也不抛，ok=False + error
  lk_analyze     : {"ok": bool, "rc": int,
                    "hits": [{"name","desc","at","result","code"}],
                    "stats": {"ok","already","skip","fail"},
                    "text": captured, "error"?: str}
  lk_patch       : {"ok": bool, "rc": int, "out": produced_path_or_ "",
                    "hits": [...], "stats": {"ok","already","skip","fail"},
                    "text": captured, "error"?: str}
  super_parse    : {"logical_block_size", "partitions": [...], "groups": [...]} | None
  super_extract  : {"ok": True, "files": [{"name","size","path"}], "out": outdir} | None
  super_pack     : {"ok": bool, "rc": int, "text": tail, "out": found_or_ "",
                    "error": str}

关于 LK 命中行的 ``result``：为便于界面直接显示，这里是标签
("ok" = 已修补/可修补, "already" = 已存在, "skip" = 跳过, "fail" = 失败)；
原始 PR_* 数值码另放在 ``code``（ok=1, already=0, skip=-2, fail=-1）。
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import shlex
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(HERE, "vendor")
if VENDOR_DIR not in sys.path:
    sys.path.insert(0, VENDOR_DIR)

SUPER_PACKER_DIR = os.path.join(VENDOR_DIR, "oplus_super_packer")
SUPER_PACKER_PY = os.path.join(SUPER_PACKER_DIR, "oplus_super_packer.py")
SUPER_PACKER_TOOLS = os.path.join(SUPER_PACKER_DIR, "partition_tools")
SUPER_PACKER_TOOLS_LINUX = os.path.join(SUPER_PACKER_DIR, "partition_tools_linux")

# super 打包日志可能很长：只回传尾部（与 MTKFlasher super 页一致，64 KiB）。
MAX_TEXT = 64 * 1024

# 分区名只允许安全字符，拒绝路径分隔符 / ".."，避免写文件时越出输出目录。
_RE_PART_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

# contextlib.redirect_stdout 改的是进程级 sys.stdout，多个线程同时调用会互相截胡。
# 另外 vendored payload_dumper 自己会 print()（"Total N partitions" 等）；backend
# 的 stdout 是 JSON-RPC 协议通道，必须把这些输出截走，不能漏到协议流里。
_STDOUT_LOCK = threading.Lock()
# payload_extract 期间 stdout 被重定向；调用方的 progress 回调可能要往真实的
# stdout 写 JSON-RPC 事件（server.emit），所以回调期间临时还给它真实 stdout。
# 这个锁只串行化回调，不能复用 _STDOUT_LOCK（后者被主线程整段持有）。
_PROGRESS_LOCK = threading.Lock()

# lk_patch 的 PR_* 结果码（见 vendor/lk_patch/lk_universal_patch.py）。
_PR_OK = 1
_PR_ALREADY = 0
_PR_SKIP = -2
_PR_FAIL = -1
_PR_LABELS = {
    _PR_OK: "ok",
    _PR_ALREADY: "already",
    _PR_SKIP: "skip",
    _PR_FAIL: "fail",
}


class OfflineError(Exception):
    """离线工具的可预期失败（文件缺失 / payload 损坏 / 参数非法等）。"""


# --------------------------------------------------------------------- helpers

def _err_text(exc):
    """异常 → 单行人类可读文本（OfflineError 已经是中文，不再加类名前缀）。"""
    msg = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, OfflineError):
        return msg
    return "%s: %s" % (exc.__class__.__name__, msg)


def _is_safe_partition_name(name):
    s = str(name or "")
    return bool(s) and s not in (".", "..") and _RE_PART_NAME.fullmatch(s) is not None


def _tail(text, limit=MAX_TEXT):
    text = text or ""
    if limit and len(text) > limit:
        return text[-limit:]
    return text


def _super_tools_dir():
    """按当前 OS 选随包的 partition tools 目录（Windows 是默认目标平台）。"""
    if os.name == "nt":
        return SUPER_PACKER_TOOLS
    if os.path.isdir(SUPER_PACKER_TOOLS_LINUX):
        return SUPER_PACKER_TOOLS_LINUX
    return SUPER_PACKER_TOOLS


def _super_tools_needed():
    if os.name == "nt":
        return ("lpmake.exe", "simg2img.exe")
    return ("lpmake", "simg2img")


# ------------------------------------------------------------------ available

def available():
    """探测三个离线工具是否就绪；永不抛异常。

    返回 {"payload": bool, "lk": bool, "superpack": bool, "details": str}。
    details 为空说明全部就绪；否则列出缺失项及原因。
    """
    details = []
    payload = lk = superpack = False
    try:
        # payload_dumper.dumper 在 import 时就会拉起这些依赖。
        from payload_dumper.dumper import Dumper  # noqa: F401
        import bsdiff4.core  # noqa: F401
        import brotli  # noqa: F401
        import google.protobuf  # noqa: F401
        import zstd  # noqa: F401
        payload = True
    except Exception as exc:  # noqa: BLE001 - 探测函数必须吞掉一切
        details.append("payload: %s" % _err_text(exc))
    try:
        import lk_patch  # noqa: F401
        lk = True
    except Exception as exc:  # noqa: BLE001
        details.append("lk: %s" % _err_text(exc))
    try:
        import colorama  # noqa: F401 - oplus_super_packer.py 的模块级依赖
        tools = _super_tools_dir()
        missing = [n for n in _super_tools_needed()
                   if not os.path.isfile(os.path.join(tools, n))]
        if not os.path.isfile(SUPER_PACKER_PY):
            details.append("superpack: 缺少 %s" % SUPER_PACKER_PY)
        elif missing:
            details.append("superpack: %s 缺少 %s" % (tools, ", ".join(missing)))
        else:
            superpack = True
    except Exception as exc:  # noqa: BLE001
        details.append("superpack: %s" % _err_text(exc))
    try:
        # super_parse / super_extract 用的纯 Python 解析器；与 superpack 独立。
        import superparse  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        details.append("superparse: %s" % _err_text(exc))
    return {
        "payload": payload,
        "lk": lk,
        "superpack": superpack,
        "details": "; ".join(details) if details else "payload / lk / superpack ready",
    }


# -------------------------------------------------------------------- payload

_RE_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")


def parse_headers(text):
    """把自定义请求头文本解析成 dict（仅 URL 模式使用）。

    每行一条 ``Key: Value``；空行忽略。非法行（没有冒号 / key 不合法 / 值含控制字符）
    直接抛 OfflineError —— 鉴权头写错时宁可报错，也不静默丢弃。重复 key 后者覆盖。
    也接受现成 dict（值统一转字符串并做同样校验）。
    """
    if isinstance(text, dict):
        pairs = list(text.items())
    else:
        pairs = []
        for raw in str(text or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            if ":" not in line:
                raise OfflineError("请求头格式有误（每行应为 Key: Value）：%s" % line[:120])
            k, v = line.split(":", 1)
            pairs.append((k, v))
    out = {}
    for k, v in pairs:
        key = str(k or "").strip()
        val = str(v if v is not None else "").strip()
        if not key or not _RE_HEADER_NAME.match(key):
            raise OfflineError("请求头名称不合法：%r" % key)
        if any(ord(ch) < 0x20 and ch != "\t" or ord(ch) == 0x7F for ch in val):
            raise OfflineError("请求头 %s 的值含控制字符" % key)
        out[key] = val
    return out

def _norm_payload_names(names):
    """None / [] → []（全部）；列表或逗号分隔字符串 → 去空后的名字列表。"""
    if names is None:
        return []
    if isinstance(names, (str, bytes)):
        if isinstance(names, bytes):
            names = names.decode("utf-8", "replace")
        return [s.strip() for s in names.split(",") if s.strip()]
    out = []
    for item in names:
        if isinstance(item, bytes):
            item = item.decode("utf-8", "replace")
        item = str(item).strip()
        if item:
            out.append(item)
    return out


def _validate_payload_names(names, label="payload"):
    bad = [n for n in names if not _is_safe_partition_name(n)]
    if bad:
        raise OfflineError("%s 含非法分区名：%s"
                           % (label, "、".join(repr(n) for n in bad[:5])))


def payload_scan(path, with_meta=False):
    """列出 payload 的分区（本地 payload.bin 或内嵌未压缩 payload.bin 的 OTA ZIP）。

    默认返回 [{"name": str, "size": int}, ...]（保持既有调用方契约）；
    with_meta=True 时额外附 sizeReadable / sha256（sha256 来自 payload manifest 的
    PartitionInfo.hash，仅展示，不在解包后复核）。
    解析失败一律抛 OfflineError。
    """
    try:
        src = os.fspath(path)
    except TypeError as exc:
        raise OfflineError("无效的 payload 路径：%r" % (path,)) from exc
    if not os.path.isfile(src):
        raise OfflineError("payload 文件不存在：%s" % src)
    try:
        from payload_dumper import mtio
        from payload_dumper.dumper import Dumper
    except Exception as exc:  # noqa: BLE001
        raise OfflineError("payload_dumper 不可用：%s" % _err_text(exc)) from exc

    f = None
    try:
        f = mtio.MTFile(src, "r")
        # 与 MTKFlasher ui/payload.py::scan() 相同的调用方式：
        # output_files=False（不写 partitions_info.json）、progress_cb 走回调分支
        # （不初始化 enlighten 终端进度条）。
        with _STDOUT_LOCK, contextlib.redirect_stdout(io.StringIO()):
            dumper = Dumper(f, out="", list_partitions=True, output_files=False,
                            progress_cb=lambda done, total, name: None)
        parts = list(getattr(dumper, "partitions_info", []) or [])
        _validate_payload_names([p.get("partition_name") for p in parts])
        out = []
        for p in parts:
            sz = int(p.get("size_in_bytes") or 0)
            item = {
                "name": str(p.get("partition_name")),
                "size": sz,
            }
            if with_meta:
                item["sizeReadable"] = str(p.get("size_readable") or "")
                item["sha256"] = str(p.get("hash") or "").lower()
            out.append(item)
        return out
    except OfflineError:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一转成 OfflineError 抛给调用方
        raise OfflineError("解析 payload 失败：%s" % _err_text(exc)) from exc
    finally:
        if f is not None:
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass


def _payload_files(out_dir, names):
    files = []
    for name in names:
        if not _is_safe_partition_name(name):
            continue
        p = os.path.join(out_dir, "%s.img" % name)
        if os.path.isfile(p):
            files.append({"name": name, "size": os.path.getsize(p), "path": p})
    return files


def payload_extract(path, out_dir, names=None, workers=2, progress=None, cancel_event=None):
    """进程内用 vendored Dumper 解包（支持 payload.bin / OTA ZIP）。

    names: None / [] = 全部；也可传名字列表或逗号分隔字符串。
    progress(done_ops, total_ops, partition_name)：每完成一个 op 回调一次。
    cancel_event: threading.Event 或 None；set() 后由后台监视线程调用 Dumper.cancel()
                  协作式中止（已写出的部分文件保留在输出目录，不保证完整）。
    成功：{"ok": True, "files": [{"name","size","path"}], "out": out_dir, "error": ""}
    失败/中止：{"ok": False, "files": [], "out": out_dir, "error": "...", "cancelled": bool}
    （不抛异常）

    name 是分区名（不含 .img）；path 指向写出的 <out_dir>/<name>.img。
    """
    out_s = os.fspath(out_dir)
    result = {"ok": False, "files": [], "out": out_s, "error": "", "cancelled": False}
    try:
        src = os.fspath(path)
        if not os.path.isfile(src):
            raise OfflineError("payload 文件不存在：%s" % src)
        req_names = _norm_payload_names(names)
        _validate_payload_names(req_names)
        if cancel_event is not None and cancel_event.is_set():
            result.update({"error": "已中止", "cancelled": True})
            return result
        try:
            from payload_dumper import mtio
            from payload_dumper.dumper import Dumper
        except Exception as exc:  # noqa: BLE001
            raise OfflineError("payload_dumper 不可用：%s" % _err_text(exc)) from exc
        try:
            want_workers = int(workers or 1)
        except Exception:  # noqa: BLE001
            want_workers = 1
        # 与 MTKFlasher open_extractor 一致：至少 1，至多 CPU 核数。
        workers_n = max(1, min(want_workers, max(1, os.cpu_count() or 1)))
        os.makedirs(out_s, exist_ok=True)
        # 始终传 progress_cb（哪怕是个 no-op），这样 Dumper 不会 import enlighten
        # 也不会建终端进度条。Dumper 的进度回调在工作线程里被调用；此时
        # sys.stdout 是捕获缓冲，先把真实 stdout 临时还给调用方回调，进度事件
        # 才不会被一起吞掉。
        real_stdout = sys.stdout

        def cb(done, total, name):
            if not callable(progress):
                return
            with _PROGRESS_LOCK:
                saved = sys.stdout
                sys.stdout = real_stdout
                try:
                    progress(done, total, name)
                except Exception:  # noqa: BLE001 - 与 Dumper 一样忽略回调异常
                    pass
                finally:
                    sys.stdout = saved

        f = mtio.MTFile(src, "r")
        dumper = None
        stop_watch = None
        watch_thread = None
        try:
            # Dumper 会往 stdout 打 "Total N partitions" / 进度空行；backend 的
            # stdout 是 JSON-RPC 协议流，这里整体截走（进度只走 progress 回调）。
            with _STDOUT_LOCK, contextlib.redirect_stdout(io.StringIO()):
                dumper = Dumper(f, out=out_s,
                                images=",".join(req_names) if req_names else "",
                                workers=workers_n, progress_cb=cb)
                if cancel_event is not None:
                    stop_watch = threading.Event()

                    def _watch_cancel():
                        # Dumper.cancel() 只在每个 op 开始前检查；用户点「中止」后
                        # 后台线程置标志，当前 op 结束即停，避免无限等下去。
                        while not stop_watch.wait(0.1):
                            if cancel_event.is_set():
                                try:
                                    dumper.cancel()
                                except Exception:  # noqa: BLE001
                                    pass
                                return

                    watch_thread = threading.Thread(target=_watch_cancel, daemon=True,
                                                    name="payload-cancel")
                    watch_thread.start()
                try:
                    dumper.run()
                except Exception:
                    # 由取消导致的异常（futures.CancelledError 等）转为正常的中止结果；
                    # 其它失败继续抛给外层转成 error。
                    if not (cancel_event is not None and cancel_event.is_set()):
                        raise
        finally:
            if stop_watch is not None:
                stop_watch.set()
            if watch_thread is not None:
                watch_thread.join(timeout=2.0)
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass
        if cancel_event is not None and cancel_event.is_set():
            result.update({"ok": False, "files": [], "error": "已中止", "cancelled": True})
            return result
        # 成功解出的名字：指定了 names 用 names，否则用 manifest 里的全部分区。
        planned = list(req_names)
        if not planned and dumper is not None:
            planned = [str(p.partition_name) for p in dumper.dam.partitions]
        result["files"] = _payload_files(out_s, planned)
        result["ok"] = True
    except Exception as exc:  # noqa: BLE001 - API 约定：失败用 ok=False/error 表达
        result["error"] = _err_text(exc)
    return result


# ------------------------------------------------------------------------- LK

def _import_lk():
    try:
        import lk_patch as lkmod
    except Exception as exc:  # noqa: BLE001
        raise OfflineError("lk_patch 不可用：%s" % _err_text(exc)) from exc
    return lkmod


def _lk_stats(counts):
    ok, already, skip, fail = counts
    return {"ok": int(ok), "already": int(already),
            "skip": int(skip), "fail": int(fail)}


def _lk_hits(stats):
    """把 process_file 的 stats 元组 (name, desc, at, result) 转成 JSON 结构。"""
    hits = []
    for item in stats or []:
        try:
            name, desc, at, code = item
        except Exception:  # noqa: BLE001
            continue
        try:
            code_i = int(code)
        except Exception:  # noqa: BLE001
            code_i = _PR_FAIL
        hits.append({
            "name": str(name),
            "desc": str(desc),
            "at": int(at) if isinstance(at, (int, float)) else at,
            "result": _PR_LABELS.get(code_i, "fail"),
            "code": code_i,
        })
    return hits


def _lk_failure_reason(stats_obj, text):
    """rc != 0 时给 UI 的一句原因（原文仍完整在 text 里）。"""
    if "无法读取文件" in (text or ""):
        return "无法读取文件"
    if "无法写入输出文件" in (text or ""):
        return "无法写入输出文件"
    if stats_obj.get("already", 0) > 0 and stats_obj.get("ok", 0) == 0:
        return "镜像已修补过，无需重复修补"
    return "未找到可修补的特征（可能是不支持的镜像）"


def _lk_call(func, path, cats, write, out_path=None):
    """统一执行 process_file + 捕获 stdout + 组装返回结构。"""
    lkmod = _import_lk()
    src = os.fspath(path)
    target = None
    if write:
        target = (os.fspath(out_path) if out_path not in (None, "")
                  else lkmod.make_out_name(src))
    stats = []
    buf = io.StringIO()
    try:
        with _STDOUT_LOCK, contextlib.redirect_stdout(buf):
            if write:
                ret = lkmod.process_file(src, cats=cats, write=True,
                                         stats_out=stats, out_path=target)
            else:
                ret = lkmod.process_file(src, cats=cats, write=False,
                                         stats_out=stats)
    except Exception as exc:  # noqa: BLE001
        text = buf.getvalue()
        counts = _lk_stats((0, 0, 0, 0))
        res = {"ok": False, "rc": -1, "hits": _lk_hits(stats),
               "stats": counts, "text": text, "error": _err_text(exc)}
        if write:
            res["out"] = ""
        return res
    rc, n_ok, n_already, n_skip, n_fail = ret
    text = buf.getvalue()
    counts = _lk_stats((n_ok, n_already, n_skip, n_fail))
    res = {
        "ok": int(rc) == 0,
        "rc": int(rc),
        "hits": _lk_hits(stats),
        "stats": counts,
        "text": text,
    }
    if int(rc) != 0:
        res["error"] = _lk_failure_reason(counts, text)
    if write:
        # 只有确实产出了文件才给路径；否则空串（避免把旧文件误当成本次产物）。
        res["out"] = (os.path.abspath(target)
                      if target and os.path.isfile(target) else "")
    return res


def lk_analyze(path):
    """只分析 LK 镜像（write=False，绝不落盘）。返回 ok/rc/hits/stats/text。"""
    return _lk_call(None, path, 15, False, None)


def lk_patch(path, cats=15, out_path=None):
    """修补 LK 镜像并写出；out_path 缺省 = make_out_name(path)（*_patched.img）。

    返回 {"ok","rc","out","hits","stats":{"ok","already","skip","fail"},"text"}；
    out 为本次实际存在的产物路径（绝对路径），没有产出时为空串。
    """
    return _lk_call(None, path, cats, True, out_path)


# ----------------------------------------------------------------------- super

def super_parse(path):
    """解析 super 的 LP metadata；不是 super / 文件不存在 / 解析失败 → None。"""
    try:
        src = os.fspath(path)
        if not os.path.isfile(src):
            return None
        import superparse
        return superparse.parse_super(src)
    except Exception:  # noqa: BLE001 - 约定：失败返回 None（不是 LP 或读不了）
        return None


def super_extract(path, outdir, progress=None):
    """按 LP extent 把逻辑分区解到 outdir/<name>.img。

    成功：{"ok": True, "files": [{"name","size","path"}], "out": outdir}
    非 LP / 文件不存在：None。progress(i, total, name) 透传给 vendored extract_super。
    """
    try:
        src = os.fspath(path)
        out_s = os.fspath(outdir)
    except TypeError:
        return None
    info = super_parse(src)
    if not info:
        return None
    # 分区名来自 super 元数据，先校验再让 extract_super 拼接输出路径，防目录穿越。
    bad = [p.get("name") for p in info.get("partitions", [])
           if not _is_safe_partition_name(p.get("name"))]
    if bad:
        raise OfflineError("super 含非法分区名：%s"
                           % "、".join(repr(n) for n in bad[:5]))
    try:
        import superparse
        sizes = superparse.extract_super(src, out_s, progress=progress)
    except OfflineError:
        raise
    if sizes is None:
        return None
    files = []
    for name, meta_size in sizes.items():
        fp = os.path.join(out_s, "%s.img" % name)
        # 以磁盘上实际写出的字节数为准（截断的 super 里元数据 size 可能偏大）。
        size = os.path.getsize(fp) if os.path.isfile(fp) else int(meta_size or 0)
        files.append({"name": name, "size": size, "path": fp})
    return {"ok": True, "files": files, "out": out_s}


def _normalize_extra_args(extra_args):
    """extra_args 可为 None / list / tuple / 字符串。字符串在 Windows 上保留路径反斜杠。"""
    if not extra_args:
        return []
    if isinstance(extra_args, (str, bytes)):
        if isinstance(extra_args, bytes):
            extra_args = extra_args.decode("utf-8", "replace")
        if os.name == "nt":
            tokens = shlex.split(extra_args, posix=False)
            tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'"
                      else t for t in tokens]
        else:
            tokens = shlex.split(extra_args, posix=True)
        return [str(t) for t in tokens if str(t) != ""]
    out = []
    for arg in extra_args:
        if isinstance(arg, os.PathLike):
            arg = os.fspath(arg)
        s = str(arg)
        if s != "":
            out.append(s)
    return out


def _super_img_candidates(def_path, out_dir, fullota):
    """按 packer 的写盘规则列出 super.img 可能位置（排前面的优先）。"""
    cands = []

    def add(p):
        p = os.path.normpath(os.path.abspath(p))
        if p not in cands:
            cands.append(p)

    # 1) 工具固定写出的位置：fullota 模式 → <fullota>/super.img；
    #    domestic 模式 → <path>/IMAGES/super.img（packer v1.0.1 没有 --output）。
    if fullota:
        add(os.path.join(fullota, "super.img"))
    if os.path.isdir(def_path):
        add(os.path.join(def_path, "IMAGES", "super.img"))
    # 2) 调用方给的输出目录提示
    if out_dir:
        add(os.path.join(out_dir, "super.img"))
        add(os.path.join(out_dir, "IMAGES", "super.img"))
    # 3) def 文件所在目录（含 META/ 的固件包还找 <pkg>/IMAGES/super.img）
    if os.path.isdir(def_path):
        add(os.path.join(def_path, "super.img"))
    else:
        d = os.path.dirname(os.path.abspath(def_path))
        add(os.path.join(d, "super.img"))
        add(os.path.join(d, "IMAGES", "super.img"))
        if os.path.basename(d).lower() == "meta":
            add(os.path.join(os.path.dirname(d), "IMAGES", "super.img"))
    # 4) 子进程 cwd（vendored 目录）
    add(os.path.join(SUPER_PACKER_DIR, "super.img"))
    return cands


def _snapshot_super_imgs(def_path, out_dir, fullota):
    """运行前记录候选 super.img 的 (mtime_ns, size)，用于判断本次是否新写/覆盖。"""
    snap = {}
    for p in _super_img_candidates(def_path, out_dir, fullota):
        try:
            st = os.stat(p)
            snap[p] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snap


def _find_super_img(def_path, out_dir, fullota, before, allow_stale):
    """找 super.img：优先本次新写（或覆盖）的；rc!=0 时不返回旧的残留文件。"""
    existing = [p for p in _super_img_candidates(def_path, out_dir, fullota)
                if os.path.isfile(p)]
    if not existing:
        return ""
    fresh = []
    for p in existing:
        try:
            st = os.stat(p)
            if before.get(p) != (st.st_mtime_ns, st.st_size):
                fresh.append(p)
        except OSError:
            pass
    if fresh:
        return fresh[0]
    return existing[0] if allow_stale else ""


def super_pack(def_path, out_dir=None, fullota=None, extra_args=None):
    """起子进程调用 vendored oplus_super_packer.py 合成 super.img。

    def_path: 固件包目录 / super_def.json（原样传给 --path）
    fullota : FULL_OTA 目录（给出时传 --fullota）
    out_dir : 输出位置提示（packer 没有 --output，实际写盘位置固定；这里只用于查找）
    extra_args: 追加给 packer 的参数（list 或字符串，如 ["--sparse"]）
    返回 {"ok": rc==0, "rc": int, "text": 尾部日志, "out": 找到的 super.img 或 "",
          "error": str}。启动失败也返回同样结构（rc=-1），不抛异常。
    """
    try:
        def_s = os.fspath(def_path)
        out_hint = os.fspath(out_dir) if out_dir else None
        ota_s = os.fspath(fullota) if fullota else None
        extras = _normalize_extra_args(extra_args)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "rc": -1, "text": "", "out": "",
                "error": _err_text(exc)}

    cmd = [sys.executable, SUPER_PACKER_PY, "--path", def_s,
           "--binpath", _super_tools_dir()]
    if ota_s:
        cmd += ["--fullota", ota_s]
    cmd += extras

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.setdefault("PYTHONUNBUFFERED", "1")

    before = _snapshot_super_imgs(def_s, out_hint, ota_s)
    error = ""
    try:
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            cmd, cwd=SUPER_PACKER_DIR, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
        rc = int(proc.returncode)
        # Windows 上 sys.exit(-1) 的 returncode 是 4294967295；归一成 -1 便于界面显示。
        if os.name == "nt" and rc > 0x7FFFFFFF:
            rc -= 0x100000000
        raw = proc.stdout or b""
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    except Exception as exc:  # noqa: BLE001 - 启动失败也用结果字典表达
        rc = -1
        error = "无法启动 oplus_super_packer：%s" % _err_text(exc)
        text = error

    found = _find_super_img(def_s, out_hint, ota_s, before, allow_stale=(rc == 0))
    if rc != 0 and not error:
        error = "oplus_super_packer 退出码 %s" % rc
    return {
        "ok": rc == 0,
        "rc": rc,
        "text": _tail(text),
        "out": found,
        "error": error,
    }
