# -*- coding: utf-8 -*-
"""常驻 mtkclient server 会话（逻辑移植自旧版 MTK9400-Pro 的 MtkSession）。

协议（见 engine/mtkclient/Library/mtk_main.py 里的 `server` 分支）：

* 启动：`mtk.py <全局参数> server` → 会先 connect + configure_da，
  成功后打印 `@@DSH_READY@@`；
* 发命令：stdin 写 `<cid>\\t<shlex 命令行>\\n`
  → stdout 出现 `@@DSH_BEGIN <cid>@@` … 输出 … `@@DSH_END <cid> <rc>@@`。

这样只握手一次，后续 printgpt / r / w / e 等命令复用同一个 DA，不用重新进 preloader。
"""
from __future__ import annotations

import queue
import re
import subprocess
import threading
import time


class EngineSession:
    def __init__(self, cmd, cwd, env=None):
        self.cmd = list(cmd)
        self.cwd = cwd
        self.env = env
        self.proc = None
        self.on_line = None          # callable(str)，实时转发引擎输出
        self._q: queue.Queue = queue.Queue()
        self._cid = 0
        self._alive = False

    # ------------------------------------------------------------------ start
    def start(self):
        self.proc = subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", bufsize=1, cwd=self.cwd, env=self.env)
        self._alive = True
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for line in self.proc.stdout:
                self._q.put(line)
        except Exception:
            pass
        self._q.put(None)

    def _emit(self, line):
        if self.on_line is not None:
            try:
                self.on_line(line)
            except Exception:
                pass

    # ---------------------------------------------------------------- lifecycle
    def close(self):
        """礼貌退出：发 quit，等 3 秒，再强杀。"""
        try:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.stdin.write("quit\n")
                    self.proc.stdin.flush()
                except Exception:
                    pass
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        self._alive = False

    def kill(self):
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
        except Exception:
            pass
        self._alive = False

    # ------------------------------------------------------------------ waits
    def wait_ready(self, timeout=180.0, cancel=None, handshake_bonus=None):
        """等 @@DSH_READY@@（连接 + configure_da 完成）。期间的输出实时转发。

        timeout 只约束“等待 Preloader 握手”的阶段；handshake_bonus 给出时，一旦看到
        “Device detected”（握手已成功），就把截止时间延到 now + handshake_bonus。
        否则 OPLUS 22d9:0006 这种握手稍慢的机器会在 DA1/DA2 上传、SLA 认证还没走完时
        被 5 秒超时误杀（实测 17:52:03 握手成功、17:52:05 DA2 启动，死在 SLA 阶段）。
        """
        deadline = time.time() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                return False
            if time.time() > deadline:
                return False
            try:
                line = self._q.get(timeout=0.2)
            except queue.Empty:
                if self.proc is not None and self.proc.poll() is not None:
                    return False
                continue
            if line is None:
                return False
            if handshake_bonus is not None and "Device detected" in line:
                deadline = max(deadline, time.time() + float(handshake_bonus))
            if "@@DSH_READY@@" in line:
                return True
            if "@@DSH_FATAL@@" in line:
                self._emit(line)
                return False
            self._emit(line)

    def run_cmd(self, cmdline, timeout=600.0, cancel=None):
        """发一条命令，等 @@DSH_END <cid> <rc>@@。返回 (rc, text, timed_out)。"""
        if self.proc is None or self.proc.poll() is not None:
            return -1, "", False
        self._cid += 1
        cid = str(self._cid)
        try:
            self.proc.stdin.write("%s\t%s\n" % (cid, cmdline))
            self.proc.stdin.flush()
        except Exception as e:
            return -1, "写入会话失败: %s" % e, False
        text = []
        deadline = time.time() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                return -1, "".join(text), True
            if time.time() > deadline:
                return -1, "".join(text), True
            try:
                line = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                return -1, "".join(text), False
            if "@@DSH_END" in line:
                m = re.search(r"@@DSH_END\s+(\S+)\s+(-?\d+)@@", line)
                rc = int(m.group(2)) if m else 0
                return rc, "".join(text), False
            if "@@DSH_BEGIN" in line:
                continue
            text.append(line)
            self._emit(line)
