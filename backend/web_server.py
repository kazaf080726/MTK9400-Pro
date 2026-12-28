#!/usr/bin/env python3
"""MTKPreloader Tools · 本地 Web UI 服务。

把 backend/server.py 的 63 个 JSON-RPC 方法挂到本机 HTTP 上，同时伺服 ui/web/ 的
静态页面（就是 v15「液态玻璃」那套界面），并用 SSE 把后端日志实时推给页面。

    python backend/web_server.py --port 0
    → 打印一行  PORT=<端口>   （只监听 127.0.0.1）

接口：
    GET  /                    ui/web/index.html
    GET  /<asset>             ui/web/ 下的静态文件
    POST /api/rpc             {"method": "...", "params": {...}} → {"ok": true, "result": ...}
    GET  /api/logs?after=N    已缓存的日志（回溯用）
    GET  /api/events?after=N  SSE 日志流（先补发 after 之后的 backlog，再接实时）
    GET  /api/health          存活检查
"""
import argparse
import atexit
import json
import mimetypes
import os
import signal
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "ui", "web")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import server as core  # noqa: E402  （同目录的 JSON-RPC 后端）
import update as _upd  # noqa: E402  （应用内更新）

# ---------------------------------------------------------------- log fan-out
_logs = []                    # [{"seq": int, "line": str}, ...]
_next_seq = 0
_log_cond = threading.Condition()
_MAX_LOGS = 6000
_stop = threading.Event()
_rpc_lock = threading.RLock()


def _emit(obj):
    """接管 server.emit：日志进环形缓冲 + 唤醒 SSE，不再写 stdout。"""
    global _next_seq
    try:
        if isinstance(obj, dict) and obj.get("event") == "log":
            line = str(obj.get("line", ""))
            with _log_cond:
                _next_seq += 1
                _logs.append({"seq": _next_seq, "line": line})
                if len(_logs) > _MAX_LOGS:
                    del _logs[: len(_logs) - _MAX_LOGS]
                _log_cond.notify_all()
    except Exception:
        pass


core.emit = _emit


# 这些方法不碰设备会话、也不和别人抢全局状态 → 不加 _rpc_lock。
# 关键：connect 等 MTK 握手最长 120s 期间，fastboot detect / adb_reboot / state 仍要能立刻响应，
# 不然用户先点了「连接设备」再点「检测 Fastboot / ADB」会像没反应一样。
_LOCK_FREE = {"fastboot", "state", "methods", "cancel_connect", "cancel_payload",
              "force_disconnect", "perf_status", "tools_check", "update_check", "update_download"}


def _call(method, params):
    """串行执行后端方法（后端状态是全局的；fastboot/state/methods 例外）。"""
    try:
        fn = core.METHODS.get(method or "")
    except Exception:
        fn = None
    if fn is None:
        return {"ok": False, "error": "unknown method: " + str(method)}

    def _run():
        try:
            core._called.add(method)
            res = fn(params or {})
            return {"ok": True, "result": res}
        except Exception as e:
            traceback.print_exc()
            return {"ok": False, "error": str(e)}

    if method in _LOCK_FREE:
        return _run()
    with _rpc_lock:
        return _run()


def _writing_coverage():
    cf = os.environ.get("MTKDL_COVERAGE_FILE")
    if not cf:
        return
    try:
        with open(cf, "w", encoding="utf-8") as f:
            json.dump(sorted(core._called), f)
    except Exception:
        pass


def _shutdown_once():
    if _stop.is_set():
        return
    _stop.set()
    try:
        if core._sess is not None:
            core._sess.close()
    except Exception:
        pass
    _writing_coverage()


atexit.register(_shutdown_once)


def _on_signal(signum, frame):
    _shutdown_once()
    os._exit(0)


# ----------------------------------------------------------------- http bits
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MTKDLWeb/1.0"

    def log_message(self, fmt, *args):      # 安静：不往控制台刷每条请求
        pass

    # -- helpers ------------------------------------------------------------
    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        if rel == "favicon.ico":
            svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
                   "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
                   "<stop stop-color='#7cc4ff'/><stop offset='1' stop-color='#5eead4'/>"
                   "</linearGradient></defs><rect width='64' height='64' rx='16' fill='#07101f'/>"
                   "<text x='32' y='44' font-size='36' font-weight='800' text-anchor='middle' "
                   "fill='url(#g)' font-family='Segoe UI,sans-serif'>M</text></svg>")
            return self._send(200, svg, "image/svg+xml")
        full = os.path.abspath(os.path.join(WEB, rel.replace("/", os.sep)))
        if not (full == WEB or full.startswith(WEB + os.sep)) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json",
                                                    "image/svg+xml"):
            ctype += "; charset=utf-8"
        try:
            with open(full, "rb") as f:
                body = f.read()
        except OSError:
            return self._send(404, "not found", "text/plain; charset=utf-8")
        return self._send(200, body, ctype)

    def _sse(self, after):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        last = int(after)
        last_beat = time.time()
        try:
            while not _stop.is_set():
                with _log_cond:
                    pending = [e for e in _logs if e["seq"] > last]
                    if not pending:
                        _log_cond.wait(0.8)
                        pending = [e for e in _logs if e["seq"] > last]
                if pending:
                    chunks = []
                    for e in pending:
                        last = e["seq"]
                        chunks.append("data: " + json.dumps(e, ensure_ascii=False) + "\n\n")
                    self.wfile.write("".join(chunks).encode("utf-8"))
                    self.wfile.flush()
                elif time.time() - last_beat > 12:
                    last_beat = time.time()
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    # -- routes -------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/health":
            return self._json({"ok": True, "name": _upd.APP_NAME, "version": _upd.current_version(),
                               "update_source_default": _upd.DEFAULT_SOURCE,
                               "web": "liquid-glass", "python": sys.executable,
                               "root": ROOT, "data": getattr(core, "DATA", ""),
                               "old": getattr(core, "OLD", "")})
        if u.path == "/api/logs":
            try:
                after = int((q.get("after") or ["0"])[0] or 0)
            except Exception:
                after = 0
            with _log_cond:
                got = [e for e in _logs if e["seq"] > after]
                seq = _next_seq
            return self._json({"ok": True, "logs": got, "seq": seq})
        if u.path == "/api/events":
            try:
                after = int((q.get("after") or ["0"])[0] or 0)
            except Exception:
                after = 0
            return self._sse(after)
        return self._static(u.path)

    def _origin_ok(self):
        """阻止别的网页跨站 POST 到本机随机端口（同源 fetch / 无 Origin 的本机脚本放行）。"""
        o = self.headers.get("Origin") or ""
        if not o:
            return True
        try:
            port = self.server.server_address[1]
        except Exception:
            return False
        return o in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)

    def do_POST(self):
        u = urlparse(self.path)
        if not self._origin_ok():
            return self._json({"ok": False, "error": "forbidden origin"}, 403)
        if u.path == "/api/quit":
            self._json({"ok": True, "bye": True})
            def _bye():
                time.sleep(0.05)
                _shutdown_once()
                os._exit(0)
            threading.Thread(target=_bye, daemon=True).start()
            return
        if u.path != "/api/rpc":
            return self._json({"ok": False, "error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > 8 * 1024 * 1024:
                return self._json({"ok": False, "error": "body too large"}, 413)
            raw = self.rfile.read(n) if n else b"{}"
            req = json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            return self._json({"ok": False, "error": "bad request: " + str(e)}, 400)
        if not isinstance(req, dict):
            return self._json({"ok": False, "error": "request body must be a JSON object"}, 400)
        method = req.get("method") or ""
        if not isinstance(method, str):
            return self._json({"ok": False, "error": "method must be a string"}, 400)
        params = req.get("params") or {}
        if not isinstance(params, dict):
            return self._json({"ok": False, "error": "params must be an object"}, 400)
        return self._json(_call(method, params))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0, help="0 = 随机空闲端口")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--selftest", action="store_true", help="只跑 selfcheck + methods 后退出")
    ap.add_argument("--watch-stdin", action="store_true", help="宿主关闭 stdin 时优雅退出（收掉设备会话）")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    if args.selftest:
        sc = core.method_selfcheck({})
        print(json.dumps({"ok": sc["ok"], "checks": sc["checks"]}, ensure_ascii=False))
        print(json.dumps({"ok": True, "count": len(core.METHODS)}, ensure_ascii=False))
        return 0 if sc["ok"] else 1

    # 应用启动时先捕获最早的日志
    _emit({"event": "log", "line": "MTKPreloader Tools · Web UI server ready"})
    srv = Server((args.host, args.port), Handler)
    port = srv.server_address[1]
    print("PORT=%d" % port, flush=True)
    print("URL=http://%s:%d/" % (args.host, port), flush=True)

    # 后台预热 adb server（冷启 ~5.4s → 预热后 adb devices ~22ms）：
    # 这样用户点「检测 Fastboot / ADB」时通常 40ms 内就出弹窗。
    def _prewarm():
        try:
            core.warm_adb(10.0)
        except Exception:
            pass

    if os.environ.get("MTKDL_NO_ADB") != "1":
        threading.Thread(target=_prewarm, daemon=True).start()

    if args.watch_stdin:
        def _watch_stdin():
            try:
                for _ in sys.stdin:
                    pass
            except Exception:
                pass
            _shutdown_once()
            os._exit(0)
        threading.Thread(target=_watch_stdin, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except Exception:
            pass

    try:
        srv.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        _shutdown_once()
        try:
            srv.server_close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
