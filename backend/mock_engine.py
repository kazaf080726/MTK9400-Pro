# -*- coding: utf-8 -*-
"""MTKDL_MOCK=1 时的假引擎：让整条后端/UI 链路在无真机时也能被强校验。

它实现了 EngineSession 的同一套接口：
    on_line / start() / wait_ready() / run_cmd() -> (rc, text, timed_out) / close()

内部是一块 8MB 的虚拟磁盘（4096B 扇区、2048 扇区），带真的 GPT（主表+备份表，
CRC32 正确，由 gptimg.build_image 生成），4 个 GPT 分区 + 1 个 super 分区；
super 的 LP metadata 用 `.lp` 直接给出（等价于真机 ro 读 0x10000 字节后
superparse.parse_super 的结果）。r / w / ro / wo / e / printgpt 都走真实现。

注意：这是测试替身，只在环境变量 MTKDL_MOCK=1 时启用；正常启动永不走这里。
"""
from __future__ import annotations

import os
import shlex
import time
import uuid

try:
    from app.backend import gptimg
except Exception:                      # 直接 import 本模块时先补路径
    import bridge_env  # noqa: F401
    from app.backend import gptimg

SECTOR = 4096
TOTAL_SECTORS = 2048
DISK_SIZE = SECTOR * TOTAL_SECTORS          # 8 MB

# (name, first_lba, sectors)  —— 与真机一样按 4096B 扇区对齐
LAYOUT = [
    ("boot_a", 6, 8),          # 32 KB
    ("boot_b", 14, 8),         # 32 KB
    ("nvram", 22, 4),          # 16 KB
    ("persist", 26, 8),        # 32 KB
    ("super", 40, 400),        # 1.6 MB
    ("userdata", 500, 1000),   # 4 MB
    ("preloader", 1500, 8),    # 32 KB（工具页 preloader 读/写/擦 要能走通）
]
PART_SIZE = {n: s * SECTOR for n, _lba, s in LAYOUT}
PART_OFF = {n: lba * SECTOR for n, lba, _s in LAYOUT}
def _mock_boot_size():
    """fix 29：mock 引导区容量（默认 4MB；测试可用 MTKDL_MOCK_BOOT_SIZE 覆盖，
    用来证明容量确实来自 DA 上报而不是写死常量）。"""
    raw = os.environ.get("MTKDL_MOCK_BOOT_SIZE", "") or "0x400000"
    try:
        v = int(raw, 0)
    except Exception:
        v = 0x400000
    return v if v > 0 else 0x400000


BOOT_SIZE = _mock_boot_size()   # preloader 引导区（boot1/boot2）模拟容量

# super 里的逻辑分区（extent 的 target_data 以 512B 为单位，跟 liblp 一致）
SUPER_START = PART_OFF["super"]
LP = {
    "logical_block_size": 4096,
    "groups": ["main"],
    "partitions": [
        {"name": "system_a", "sectors": 100, "size": 100 * 512, "group": "main", "attributes": 0,
         "extents": [{"sectors": 100, "target_type": 0, "target_data": 256}]},
        {"name": "vendor_a", "sectors": 60, "size": 60 * 512, "group": "main", "attributes": 0,
         "extents": [{"sectors": 60, "target_type": 0, "target_data": 600}]},
        {"name": "my_stock_a", "sectors": 20, "size": 20 * 512, "group": "main", "attributes": 0,
         "extents": [{"sectors": 20, "target_type": 0, "target_data": 800}]},
    ],
}


def pattern(name: str, size: int) -> bytes:
    """确定性填充：同一分区名 → 同一内容（备份/恢复测试可重复）。"""
    seed = sum(ord(c) for c in name) % 251 + 1
    return bytes(((i * 37 + seed) % 251) for i in range(size))


class MockSession:
    def __init__(self, mode="C16", via="preloader"):
        self.mode = mode
        self.via = via
        self.on_line = None
        self.closed = False
        self.history = []            # [(cmdline, rc)]
        self.lp = LP
        self._build_disk()
        # fix 28：独立 boot1/boot2 硬件区（preloader 引导区），内容确定性填充
        self.boot = {}
        for _b in ("boot1", "boot2"):
            _pat = pattern("preloader_boot_" + _b, BOOT_SIZE)
            self.boot[_b] = bytearray(_pat)

    # ------------------------------------------------------------------ disk
    def _build_disk(self):
        entries = []
        for name, lba, secs in LAYOUT:
            entries.append(gptimg.GptEntry(
                gptimg.EFI_BASIC_DATA_GUID, uuid.uuid4().bytes,
                lba, lba + secs - 1, 0, gptimg._name_to_raw(name)))
        img = gptimg.build_image(entries, TOTAL_SECTORS, SECTOR)
        self.img = img
        self.disk = bytearray(gptimg.disk_bytes(img))
        for name, lba, secs in LAYOUT:
            off = lba * SECTOR
            self.disk[off:off + secs * SECTOR] = pattern(name, secs * SECTOR)

    def _emit(self, line):
        if self.on_line is not None:
            try:
                self.on_line(line)
            except Exception:
                pass

    # -------------------------------------------------------------- lifecycle
    def start(self):
        self._emit("[mock] MTK6991 模拟引擎已启动（8MB 虚拟盘 / 6 GPT 分区 / 3 逻辑分区）")

    def wait_ready(self, timeout=180.0, cancel=None, handshake_bonus=None):
        # 与真实引擎 server 模式一致：READY 前上报存储类型 / 页大小 / boot1·boot2 容量
        self._emit("@@DSH_STORAGE ufs 0x1000 %s %s@@" % (hex(BOOT_SIZE), hex(BOOT_SIZE)))
        self._emit("[mock] Device detected (MT6991) → DA → @@DSH_READY@@")
        return True

    def close(self):
        if not self.closed:
            self.closed = True
            self._emit("[mock] session closed")

    def kill(self):
        self.close()

    # ---------------------------------------------------------------- helpers
    def _printgpt(self):
        lines = ["GPT Table:"]
        for name, lba, secs in LAYOUT:
            lines.append("%s:                Offset 0x%016X, Length 0x%016X, Flags 0x0"
                         % (name, lba * SECTOR, secs * SECTOR))
        lines.append("Total disk size:0x%X, sectors:0x%X" % (DISK_SIZE, TOTAL_SECTORS))
        return "\n".join(lines) + "\n"

    def _find(self, name):
        for n, lba, secs in LAYOUT:
            if n == name:
                return lba * SECTOR, secs * SECTOR
        return None

    @staticmethod
    def _opt(argv, flag, default=""):
        try:
            i = argv.index(flag)
            return argv[i + 1] if i + 1 < len(argv) else default
        except ValueError:
            return default

    def _r(self, name, path, parttype=""):
        if parttype in ("boot1", "boot2"):
            with open(path, "wb") as fh:
                fh.write(self.boot[parttype])
            return 0, "Read %s (%d bytes) → %s" % (parttype, BOOT_SIZE, path)
        f = self._find(name)
        if not f:
            return 1, "mock: no partition %s" % name
        off, size = f
        with open(path, "wb") as fh:
            fh.write(self.disk[off:off + size])
        return 0, "Read %s (%d bytes) → %s" % (name, size, path)

    def _w(self, name, path, parttype=""):
        if name == "gpt" and parttype in ("", "user"):
            data = open(path, "rb").read()
            self.disk[0:len(data)] = data
            return 0, "Wrote gpt ← %s (%d bytes)" % (path, len(data))
        if parttype in ("boot1", "boot2"):
            data = open(path, "rb").read()
            if len(data) > BOOT_SIZE:
                return 1, "Failed to write %s: image %d > boot region %d" % (parttype, len(data), BOOT_SIZE)
            self.boot[parttype][0:len(data)] = data
            return 0, "Wrote %s ← %s (%d bytes)" % (parttype, path, len(data))
        f = self._find(name)
        if not f:
            return 1, "mock: no partition %s" % name
        off, size = f
        data = open(path, "rb").read()
        if len(data) > size:
            return 1, "Failed to write %s: image %d > partition %d" % (name, len(data), size)
        self.disk[off:off + len(data)] = data
        return 0, "Wrote %s ← %s (%d bytes)" % (name, path, len(data))

    def _e(self, name, parttype=""):
        if parttype in ("boot1", "boot2"):
            self.boot[parttype][:] = b"\xff" * BOOT_SIZE
            return 0, "Erased %s (%d bytes)" % (parttype, BOOT_SIZE)
        f = self._find(name)
        if not f:
            return 1, "mock: no partition %s" % name
        off, size = f
        self.disk[off:off + size] = b"\xff" * size
        return 0, "Erased %s (%d bytes)" % (name, size)

    def _es(self, name, sectors, parttype=""):
        """完整擦除（逐扇区写零）的模拟；sectors 必须是扇区数。"""
        f = self._find(name)
        if not f:
            return 1, "mock: no partition %s" % name
        off, size = f
        total = size // SECTOR
        try:
            sectors = int(sectors)
        except Exception:
            return 1, "mock: invalid sectors"
        if sectors > total:
            return 1, ("Partition %s only has %d, you were using %d. Aborting"
                       % (name, total, sectors))
        n = sectors * SECTOR
        self.disk[off:off + n] = b"\x00" * n
        return 0, "Formatted sector %d with sector count %d." % (off // SECTOR, sectors)

    def _ro(self, off, size, path, parttype=""):
        if parttype in ("boot1", "boot2"):
            area = self.boot[parttype]
            if off < 0 or size <= 0 or off >= len(area):
                return 1, "mock: ro boot out of range 0x%X+0x%X" % (off, size)
            end = min(len(area), off + size)
            with open(path, "wb") as fh:
                fh.write(area[off:end])
            return 0, "Read %s 0x%X+0x%X → %s" % (parttype, off, end - off, path)
        if off < 0 or size <= 0 or off + size > len(self.disk):
            return 1, "mock: ro out of range 0x%X+0x%X" % (off, size)
        with open(path, "wb") as fh:
            fh.write(self.disk[off:off + size])
        return 0, "Read 0x%X+0x%X → %s" % (off, size, path)

    def _wo(self, off, size, path, parttype=""):
        data = open(path, "rb").read()
        if parttype in ("boot1", "boot2"):
            area = self.boot[parttype]
            if off < 0 or off + len(data) > len(area):
                return 1, "mock: wo out of range 0x%X+0x%X" % (off, len(data))
            area[off:off + len(data)] = data
            return 0, "Wrote %s 0x%X (%d bytes) ← %s" % (parttype, off, len(data), path)
        if off < 0 or off + len(data) > len(self.disk):
            return 1, "mock: wo out of range 0x%X+0x%X" % (off, len(data))
        self.disk[off:off + len(data)] = data
        return 0, "Wrote 0x%X (%d bytes) ← %s" % (off, len(data), path)

    # ----------------------------------------------------------------- run_cmd
    def run_cmd(self, cmdline, timeout=600.0, cancel=None):
        self.history.append(cmdline)
        try:
            argv = shlex.split(cmdline)
        except Exception:
            argv = cmdline.split()
        if not argv:
            return 1, "", False
        c = argv[0]
        parttype = self._opt(argv, "--parttype")
        area = self._opt(argv, "--area")          # 兼容：未用
        try:
            if c == "printgpt":
                return 0, self._printgpt(), False
            if c == "r" and len(argv) >= 3:
                return (*self._r(argv[1], argv[2], parttype), False)
            if c == "w" and len(argv) >= 3:
                return (*self._w(argv[1], argv[2], parttype), False)
            if c == "e" and len(argv) >= 2:
                return (*self._e(argv[1], parttype), False)
            if c == "es" and len(argv) >= 3:
                return (*self._es(argv[1], argv[2], parttype), False)
            if c == "ro" and len(argv) >= 4:
                return (*self._ro(int(argv[1], 0), int(argv[2], 0), argv[3], parttype), False)
            if c == "wo" and len(argv) >= 4:
                return (*self._wo(int(argv[1], 0), int(argv[2], 0), argv[3], parttype), False)
            if c == "reset":
                return 0, "mock: reset", False
            if c == "meta" and len(argv) >= 2:
                return 0, "mock: meta %s" % argv[1], False
            if c == "meta2":
                return 0, "mock: meta2", False
            if c == "gettargetconfig":
                return 0, "SBC: false\nDAA: false\nSLA: false", False
            if c in ("logs", "footer", "dumpbrom", "dumppreloader", "payload", "crash", "da", "stage", "plstage"):
                return 0, "mock: %s ok" % " ".join(argv), False
            return 1, "mock: unknown command %s" % " ".join(argv), False
        except Exception as e:
            return 1, "mock error: %s" % e, False
