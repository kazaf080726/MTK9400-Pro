# -*- coding: utf-8 -*-
"""GPT 工坊 —— 从 scatter 重建 / Patch GPT、分析已有 PGPT 镜像（纯本地）。

为什么单独一个模块：
  * 原「从 Scatter 重建」只按 physical_start_addr 机械拼表，不做盘尾/保留区/对齐校验；
  * 参考实现（MTKFlasher 的 mtk_gpt）按 scatter 的 pgpt / sgpt 保留区定位
    first_usable 与备份 GPT，并能保留已有 PGPT 的分区唯一 GUID；
  * 这里用另一套独立代码实现同样的语义（文案与实现均为本工具重写），
    供 server.py 的 gpt_layout / gpt_build / gpt_analyze / gpt_flash 使用。

关键约定（与 MediaTek scatter 一致）：
  * 扇区大小：UFS 默认 4096，eMMC 默认 512；
  * linear_start_addr 落在 0xFFFF0000..0xFFFFFFFF 的分区，表示“贴着盘尾往前排”；
  * operation_type = NEEDRESIZE 的分区，结束位置 = 下一个分区的起点（或盘尾保留区）；
  * pgpt / sgpt 是 GPT 自己的保留区，不进入分区表项；它们的大小决定
    first_usable 与备份表所在位置；
  * 任何负 LBA / 零长度 / 重叠 / 越界 / 保留区不足，都在生成前直接拒绝 ——
    这些错误写进设备就是不可逆的分区表损坏。
"""
from __future__ import annotations

import os
import re
import struct
import uuid
import zlib
import xml.etree.ElementTree as ET


class GptStudioError(ValueError):
    """scatter / GPT 几何不合法（message 可直接给用户看）。"""


GPT_SIGNATURE = b"EFI PART"
GPT_REVISION = 0x00010000
GPT_HEADER_SIZE = 92
ENTRY_SIZE = 128
NUM_ENTRIES_DEFAULT = 128

# 标准 EFI 基本数据分区类型 GUID（raw 字节 = 混合端序；文本 EBD0A0A2-B9E5-4433-87C0-68B6B72699C7）
DATA_TYPE_GUID = bytes.fromhex("a2a0d0ebe5b9334487c068b6b72699c7")
# MediaTek 生成器给唯一分区 GUID 用的固定尾巴（把序号写在头 4 字节）
MTK_UID_TAIL = bytes.fromhex("c23988449bb000cb43c9ccd4")

SECTOR_SIZES = (512, 4096)


# ------------------------------------------------------------------ helpers
def _u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def _u64(b, off):
    return struct.unpack_from("<Q", b, off)[0]


def guid_text(raw: bytes) -> str:
    """GPT raw GUID → 大写文本（混合端序）。"""
    if not raw or len(raw) < 16:
        return ""
    d1, d2, d3 = struct.unpack_from("<IHH", raw, 0)
    return "%08X-%04X-%04X-%s-%s" % (
        d1, d2, d3, raw[8:10].hex().upper(), raw[10:16].hex().upper())


def parse_size(s):
    """解析磁盘容量文本：512GiB / 512GB / 512G / 134217728 字节 / int。"""
    if isinstance(s, bool):
        raise GptStudioError("磁盘容量格式不对")
    if isinstance(s, (int, float)):
        return int(s)
    t = str(s or "").strip().upper().replace(" ", "").replace("_", "").replace(",", "")
    if not t:
        raise GptStudioError("请先填写磁盘容量（如 512GiB，或直接填字节数）")
    if t.endswith("B"):
        t = t[:-1]
    mult = 1
    for suffix, m in (("TIB", 1024 ** 4), ("GIB", 1024 ** 3), ("MIB", 1024 ** 2), ("KIB", 1024),
                      ("TB", 10 ** 12), ("GB", 10 ** 9), ("MB", 10 ** 6), ("KB", 10 ** 3),
                      ("T", 1024 ** 4), ("G", 1024 ** 3), ("M", 1024 ** 2), ("K", 1024)):
        if t.endswith(suffix):
            mult = m
            t = t[: -len(suffix)]
            break
    try:
        v = int(float(t) * mult)
    except Exception:
        raise GptStudioError("磁盘容量无法解析：%s（示例：512GiB、256GB 或 134217728）" % s)
    if v <= 0:
        raise GptStudioError("磁盘容量必须大于 0")
    return v


def _txt(el, tag, default=""):
    if el is None:
        return default
    v = el.find(tag)
    if v is None or v.text is None:
        return default
    return v.text.strip()


def _int_any(v, default=0):
    if v is None or str(v).strip() == "":
        return default
    s = str(v).strip()
    try:
        return int(s, 16) if s.lower().startswith("0x") else int(s, 0)
    except Exception:
        try:
            return int(s, 16)
        except Exception:
            return default


def _parse_scatter_xml(path):
    tree = ET.parse(path)
    root = tree.getroot()
    out = []
    for pi in root.iter("partition_index"):
        name = _txt(pi, "partition_name")
        if not name:
            continue
        out.append({
            "name": name,
            "start": _int_any(_txt(pi, "linear_start_addr") or _txt(pi, "physical_start_addr")),
            "size": _int_any(_txt(pi, "partition_size")),
            "operation": _txt(pi, "operation_type"),
            "reserved": _txt(pi, "is_reserved", "false").lower() == "true",
            "region": _txt(pi, "region"),
            "storage": _txt(pi, "storage"),
            "file_name": _txt(pi, "file_name"),
            "is_download": _txt(pi, "is_download", "false").lower() == "true",
        })
    return out


def _parse_scatter_text(path):
    """兜底：解析 MTK 风格的 `- partition_index: ...` 文本（含旧版简化 scatter）。"""
    try:
        text = open(path, "r", encoding="utf-8", errors="ignore").read()
    except Exception as e:
        raise GptStudioError("读取 scatter 失败：%s" % e)
    blocks = re.split(r"(?m)^\s*-\s*partition_index\s*:", text)
    out = []
    for b in blocks:
        if not b.strip():
            continue
        kv = {}
        for key, val in re.findall(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*?)\s*$", b):
            kv.setdefault(key, val.strip().strip('"').strip("'"))
        name = kv.get("partition_name", "")
        if not name:
            continue
        out.append({
            "name": name,
            "start": _int_any(kv.get("linear_start_addr") or kv.get("physical_start_addr")),
            "size": _int_any(kv.get("partition_size")),
            "operation": kv.get("operation_type", ""),
            "reserved": kv.get("is_reserved", "false").lower() == "true",
            "region": kv.get("region", ""),
            "storage": kv.get("storage", ""),
            "file_name": kv.get("file_name", ""),
            "is_download": kv.get("is_download", "false").lower() == "true",
        })
    return out


def parse_scatter(path, storage="ufs"):
    """解析 scatter → 某个存储介质、某个 region 的分区列表。

    兼容：
      * 标准 MTK scatter XML（linear_start_addr / storage / region / operation_type）；
      * 简化文本 scatter（只有 physical_start_addr 等字段，旧版测试/备份用的）。
    没有 storage 字段的简化 scatter 视为只有一种存储类型。
    """
    if not path or not os.path.isfile(path):
        raise GptStudioError("scatter 文件不存在：%s" % (path or "（空）"))
    raw = None
    try:
        raw = _parse_scatter_xml(path)
    except Exception:
        raw = None
    if not raw:
        raw = _parse_scatter_text(path)
    if not raw:
        raise GptStudioError("scatter 里没有解析到任何分区（文件格式不对？）")

    storage = (storage or "ufs").strip().lower()
    want_tag = "HW_STORAGE_EMMC" if storage == "emmc" else "HW_STORAGE_UFS"
    has_storage = any(p.get("storage") for p in raw)
    if has_storage:
        raw = [p for p in raw if str(p.get("storage", "")).upper() == want_tag
               or (storage == "emmc" and "EMMC" in str(p.get("storage", "")).upper())
               or (storage == "ufs" and "UFS" in str(p.get("storage", "")).upper())]
        if not raw:
            raise GptStudioError("scatter 里没有 %s 段的分区，请确认存储类型选择是否正确" % storage)

    # region 选择：pgtp 所在 region 才是目标分区表；没有 region 字段的简化 scatter 不筛
    has_region = any(p.get("region") for p in raw)
    if has_region:
        pgpt_regions = {p["region"] for p in raw
                        if p["name"].lower() == "pgpt" and p.get("operation", "").upper() == "INVISIBLE"}
        if not pgpt_regions:
            pgpt_regions = {p["region"] for p in raw if p["name"].lower() == "pgpt"}
        if len(pgpt_regions) > 1:
            raise GptStudioError("scatter 里有多个 pgpt 区域（%s），无法确定目标分区表"
                                 % "、".join(sorted(pgpt_regions)))
        if not pgpt_regions:
            raise GptStudioError("scatter 里找不到 pgpt 分区（不是完整分区表 scatter，无法重建 GPT）")
        reg = next(iter(pgpt_regions))
        raw = [p for p in raw if p["region"] == reg]

    if not any(p["name"].lower() == "pgpt" for p in raw):
        raise GptStudioError("scatter 里找不到 pgpt 分区（不是完整分区表 scatter，无法重建 GPT）")

    for i, p in enumerate(raw):
        p["raw_index"] = i
    return raw


def get_reserved_region_sizes(parts, sector_size):
    """(pgpt 区域扇区数, sgpt 区域扇区数)；缺 sgpt 时第二项为 None。"""
    pg = sg = None
    for p in parts:
        if p["name"].lower() == "pgpt":
            pg = max(1, int(p.get("size") or 0) // sector_size)
        elif p["name"].lower() == "sgpt":
            sg = max(1, int(p.get("size") or 0) // sector_size)
    return pg, sg


def validate_layout(resolved, total_lba):
    """逐条校验几何；违规直接抛 GptStudioError（带具体分区与原因）。"""
    if not resolved:
        raise GptStudioError("scatter 里没有可生成 GPT 的分区")
    for r in resolved:
        if r["first_lba"] < 0 or r["last_lba"] < 0:
            raise GptStudioError(
                "分区 %s 的 LBA 为负（first=%d, last=%d）：磁盘容量可能装不下 scatter 的布局，"
                "请确认「磁盘容量」填的是整机实际容量" % (r["name"], r["first_lba"], r["last_lba"]))
        if r["last_lba"] < r["first_lba"]:
            raise GptStudioError(
                "分区 %s 长度为 0 或负（first=%d, last=%d）：NEEDRESIZE 的结束位置由下一个分区推导，"
                "scatter 里可能有重复或过密的地址" % (r["name"], r["first_lba"], r["last_lba"]))
        if r["last_lba"] >= total_lba:
            raise GptStudioError(
                "分区 %s 越界（last_lba=%d ≥ 总 LBA %d）：分区大小超出磁盘容量"
                % (r["name"], r["last_lba"], total_lba))
    for a, b in zip(resolved, resolved[1:]):
        if a["last_lba"] >= b["first_lba"]:
            raise GptStudioError(
                "分区 %s（last_lba=%d）与 %s（first_lba=%d）重叠：scatter 地址/大小不自洽，"
                "写进设备会导致分区数据互相覆盖"
                % (a["name"], a["last_lba"], b["name"], b["first_lba"]))


def resolve_layout(parts, disk_bytes, sector_size):
    """把 scatter 分区解析成磁盘上的 first/last LBA（含 NEEDRESIZE / 盘尾分区规则）。"""
    if sector_size not in SECTOR_SIZES:
        raise GptStudioError("扇区大小只能是 512 或 4096")
    if disk_bytes <= 0 or disk_bytes % sector_size:
        raise GptStudioError("磁盘容量（%s 字节）不是扇区大小 %d 的整数倍"
                             % (disk_bytes, sector_size))
    total_lba = disk_bytes // sector_size
    reserved_tail, normal = [], []
    sgpt_lba = 0

    for p in parts:
        nm = p["name"].lower()
        if nm in ("pgpt", "sgpt"):
            if nm == "sgpt":
                sz = int(p.get("size") or 0) // sector_size
                sgpt_lba = sz if sz else 1
            continue
        addr = int(p.get("start") or 0)
        if 0xFFFF0000 <= addr <= 0xFFFFFFFF:
            reserved_tail.append(p)
        else:
            normal.append(p)

    disk_end_lba = total_lba - sgpt_lba
    reserved_tail.sort(key=lambda x: int(x.get("start") or 0))

    resolved = []
    cursor = disk_end_lba
    tail_entries = []
    for p in reversed(reserved_tail):
        sz = int(p.get("size") or 0) // sector_size
        if sz == 0:
            sz = 1
        first = cursor - sz
        last = cursor - 1
        tail_entries.append((p, first, last))
        cursor = first
    tail_entries.reverse()
    reserved_start_lba = cursor

    normal.sort(key=lambda x: int(x.get("start") or 0))
    for i, p in enumerate(normal):
        first = int(p.get("start") or 0) // sector_size
        if str(p.get("operation") or "").upper() == "NEEDRESIZE":
            nxt = (int(normal[i + 1].get("start") or 0) // sector_size
                   if i + 1 < len(normal) else reserved_start_lba)
            last = min(nxt, reserved_start_lba) - 1
        else:
            sz = int(p.get("size") or 0) // sector_size
            if sz == 0:
                sz = 1
            last = first + sz - 1
        resolved.append({"name": p["name"], "first_lba": first, "last_lba": last,
                         "guid_index": int(p.get("raw_index", i))})

    for p, first, last in tail_entries:
        resolved.append({"name": p["name"], "first_lba": first, "last_lba": last,
                         "guid_index": int(p.get("raw_index", 0))})

    resolved.sort(key=lambda r: r["first_lba"])
    validate_layout(resolved, total_lba)
    for r in resolved:
        r["size"] = (r["last_lba"] - r["first_lba"] + 1) * sector_size
    return resolved


# ------------------------------------------------------------- GPT assembly
def _mtk_unique_guid(index):
    return struct.pack("<I", int(index) & 0xFFFFFFFF) + MTK_UID_TAIL


def _name_to_raw(name):
    return str(name).encode("utf-16-le")[:72].ljust(72, b"\x00")


def _name_from_raw(raw):
    return raw.decode("utf-16-le", "replace").split("\x00", 1)[0]


def _build_entry(name, first, last, unique_guid, type_guid=None, attrs=0):
    return (bytes(type_guid or DATA_TYPE_GUID)[:16].ljust(16, b"\x00") +
            bytes(unique_guid)[:16].ljust(16, b"\x00") +
            struct.pack("<QQQ", int(first), int(last), int(attrs)) +
            _name_to_raw(name))


def _protective_mbr(total_lba, sector_size):
    mbr = bytearray(sector_size)
    entry = struct.pack("<B3sB3sII", 0, b"\x00\x00\x00", 0xEE, b"\x00\x00\x00",
                        1, min(max(0, total_lba - 1), 0xFFFFFFFF))
    mbr[0x1BE:0x1BE + len(entry)] = entry
    mbr[0x1FE:0x1FE + 2] = b"\x55\xaa"
    return bytes(mbr)


def _build_header(my_lba, alt_lba, first_usable, last_usable, disk_guid, entries_lba,
                  num_entries, entries_crc, sector_size):
    hdr = bytearray(sector_size)
    hdr[0:8] = GPT_SIGNATURE
    struct.pack_into("<I", hdr, 8, GPT_REVISION)
    struct.pack_into("<I", hdr, 12, GPT_HEADER_SIZE)
    struct.pack_into("<I", hdr, 20, 0)
    struct.pack_into("<Q", hdr, 24, int(my_lba))
    struct.pack_into("<Q", hdr, 32, int(alt_lba))
    struct.pack_into("<Q", hdr, 40, int(first_usable))
    struct.pack_into("<Q", hdr, 48, int(last_usable))
    hdr[56:72] = disk_guid
    struct.pack_into("<Q", hdr, 72, int(entries_lba))
    struct.pack_into("<I", hdr, 80, int(num_entries))
    struct.pack_into("<I", hdr, 84, ENTRY_SIZE)
    struct.pack_into("<I", hdr, 88, entries_crc & 0xFFFFFFFF)
    crc = zlib.crc32(bytes(hdr[0:GPT_HEADER_SIZE])) & 0xFFFFFFFF
    struct.pack_into("<I", hdr, 16, crc)
    return bytes(hdr)


def _validate_geometry(entries_raw, num_entries, sector_size, total_lba,
                       first_usable, last_usable, pgpt_bytes, sgpt_bytes,
                       pgpt_lba, sgpt_lba):
    entries_sectors = -(-(num_entries * ENTRY_SIZE) // sector_size)
    if last_usable < first_usable:
        raise GptStudioError(
            "磁盘容量不足以容纳 GPT 自身（first_usable=%d > last_usable=%d）："
            "请确认「磁盘容量」填的是整机实际容量，或减少分区表项数"
            % (first_usable, last_usable))
    if first_usable < 2 + entries_sectors:
        raise GptStudioError(
            "pgpt 保留区（%d 扇区）容不下 %d 个表项（%d 扇区）：表项会压进第一个可用扇区；"
            "请把 scatter 的 pgpt 区改大，或减少表项数"
            % (first_usable, num_entries, entries_sectors))
    for i in range(num_entries):
        e = entries_raw[i * ENTRY_SIZE:(i + 1) * ENTRY_SIZE]
        if len(e) < ENTRY_SIZE or e[0:16] == b"\x00" * 16:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        name = _name_from_raw(e[56:128])
        if first >= total_lba:      # 被 --exclude 挪到盘尾之外的停用分区
            continue
        if last < first:
            raise GptStudioError("分区 %s 长度为零或负（first=%d, last=%d）" % (name, first, last))
        if first < first_usable or last > last_usable:
            raise GptStudioError(
                "分区 %s（LBA %d..%d）落在可用区间 %d..%d 之外："
                "写入后设备会读到越界表项，可能覆盖 GPT 保留区或相邻分区"
                % (name, first, last, first_usable, last_usable))
    if pgpt_lba is not None and pgpt_bytes > pgpt_lba * sector_size:
        raise GptStudioError(
            "PGPT 镜像（%d 字节）超过 scatter 的 pgpt 区（%d 字节）：刷写会覆盖第一个分区；"
            "请把 scatter 的 pgpt 区改大，或减少表项数"
            % (pgpt_bytes, pgpt_lba * sector_size))
    if sgpt_lba is not None and sgpt_bytes != sgpt_lba * sector_size:
        raise GptStudioError(
            "SGPT 镜像（%d 字节）与 scatter 的 sgpt 区（%d 字节）不一致："
            "备份头里的表项位置会指不到真实落盘处，备份 GPT 会损坏"
            % (sgpt_bytes, sgpt_lba * sector_size))


def assemble_images(entries_raw, disk_bytes, sector_size, num_entries=128,
                    disk_guid=None, pgpt_lba=None, sgpt_lba=None):
    """拼出 (PGPT, SGPT) 字节；PGPT 长度 = pgpt 保留区（缺省按 GPT 自身开销）。"""
    if sector_size not in SECTOR_SIZES:
        raise GptStudioError("扇区大小只能是 512 或 4096")
    total_lba = disk_bytes // sector_size
    entries_sectors = -(-(num_entries * ENTRY_SIZE) // sector_size)
    alt_lba = total_lba - 1
    front = pgpt_lba if pgpt_lba is not None else 2 + entries_sectors
    back = sgpt_lba if sgpt_lba is not None else entries_sectors + 1
    first_usable = front
    last_usable = alt_lba - back
    pgpt_bytes = front * sector_size
    sgpt_bytes = back * sector_size

    _validate_geometry(entries_raw, num_entries, sector_size, total_lba,
                       first_usable, last_usable, pgpt_bytes, sgpt_bytes, pgpt_lba, sgpt_lba)

    entries_crc = zlib.crc32(entries_raw) & 0xFFFFFFFF
    guid = bytes(disk_guid) if disk_guid else uuid.uuid4().bytes_le

    ph = _build_header(1, alt_lba, first_usable, last_usable, guid, 2,
                       num_entries, entries_crc, sector_size)
    backup_entries_lba = total_lba - back
    bh = _build_header(alt_lba, 1, first_usable, last_usable, guid, backup_entries_lba,
                       num_entries, entries_crc, sector_size)

    pgpt = bytearray(_protective_mbr(total_lba, sector_size) + ph + entries_raw)
    if len(pgpt) > pgpt_bytes:
        raise GptStudioError("PGPT 镜像（%d 字节）超过可用镜像尺寸（%d 字节）"
                             % (len(pgpt), pgpt_bytes))
    pgpt.extend(b"\x00" * (pgpt_bytes - len(pgpt)))

    header_slot = sgpt_bytes - sector_size
    if len(entries_raw) > header_slot:
        raise GptStudioError(
            "分区表项（%d 字节）放不进备份 GPT 保留区头部（%d 字节）；请增大 scatter 的 sgpt 区"
            % (len(entries_raw), header_slot))
    sgpt = bytearray(entries_raw)
    sgpt.extend(b"\x00" * (header_slot - len(sgpt)))
    sgpt = bytes(sgpt[:header_slot]) + bh
    return bytes(pgpt), bytes(sgpt)


def build_entries(resolved, num_entries, preserve=None):
    """构造表项数组；preserve: {分区名: 原 unique GUID bytes}（Patch 时保留）。"""
    buf = bytearray(num_entries * ENTRY_SIZE)
    if len(resolved) > num_entries:
        raise GptStudioError("%d 个分区，但只给了 %d 个表项槽位" % (len(resolved), num_entries))
    for i, r in enumerate(resolved):
        ug = (preserve or {}).get(r["name"]) or _mtk_unique_guid(r.get("guid_index", i))
        buf[i * ENTRY_SIZE:(i + 1) * ENTRY_SIZE] = _build_entry(
            r["name"], r["first_lba"], r["last_lba"], ug)
    return bytes(buf)


# ------------------------------------------------------------- analysis
def _scan_one_sector(data, sector_size):
    """从 PGPT 字节按给定扇区大小读取 header + entries，返回 dict；不合法规抛错。"""
    hdr_off = sector_size
    if len(data) < hdr_off + GPT_HEADER_SIZE:
        raise GptStudioError("PGPT 镜像太小，放不下 GPT 头")
    hdr = data[hdr_off:hdr_off + GPT_HEADER_SIZE]
    if hdr[0:8] != GPT_SIGNATURE:
        raise GptStudioError("扇区偏移 %d 处找不到 EFI PART 签名（扇区大小不对？）" % hdr_off)
    hsize = _u32(hdr, 12)
    if hsize < GPT_HEADER_SIZE or hsize > sector_size:
        raise GptStudioError("GPT 头长度非法：%d" % hsize)
    stored_crc = _u32(hdr, 16)
    chk = bytearray(data[hdr_off:hdr_off + hsize])
    chk[16:20] = b"\x00" * 4
    if zlib.crc32(chk) & 0xFFFFFFFF != stored_crc:
        raise GptStudioError("GPT 头 CRC32 不匹配（镜像损坏）")
    entries_lba = _u64(hdr, 72)
    count = _u32(hdr, 80)
    esize = _u32(hdr, 84)
    if entries_lba == 0:
        raise GptStudioError("GPT 表项起始 LBA 为 0（非法）")
    if esize != ENTRY_SIZE:
        raise GptStudioError("不支持的 GPT 表项大小：%d" % esize)
    if count <= 0 or count > 1024:
        raise GptStudioError("GPT 表项数量非法：%d" % count)
    eoff = entries_lba * sector_size
    elen = count * ENTRY_SIZE
    if eoff + elen > len(data):
        raise GptStudioError("PGPT 镜像在分区表项处被截断")
    if zlib.crc32(data[eoff:eoff + elen]) & 0xFFFFFFFF != _u32(hdr, 88):
        raise GptStudioError("分区表项 CRC32 不匹配（镜像损坏）")
    entries = []
    for i in range(count):
        e = data[eoff + i * ENTRY_SIZE:eoff + (i + 1) * ENTRY_SIZE]
        if e[0:16] == b"\x00" * 16:
            continue
        first, last, attrs = struct.unpack_from("<QQQ", e, 32)
        entries.append({
            "index": i,
            "name": _name_from_raw(e[56:128]),
            "typeGuid": guid_text(e[0:16]),
            "uniqueGuid": guid_text(e[16:32]),
            "uniqueRaw": e[16:32],
            "firstLba": first,
            "lastLba": last,
            "attrs": attrs,
        })
    entries.sort(key=lambda x: x["firstLba"])
    for x in entries:
        x["size"] = max(0, x["lastLba"] - x["firstLba"] + 1) * sector_size
    return {
        "sectorSize": sector_size,
        "headerSize": hsize,
        "revision": _u32(hdr, 8),
        "headerCrc": stored_crc,
        "entriesCrc": _u32(hdr, 88),
        "diskGuid": guid_text(hdr[56:72]),
        "diskGuidRaw": hdr[56:72],
        "firstUsableLba": _u64(hdr, 40),
        "lastUsableLba": _u64(hdr, 48),
        "backupLba": _u64(hdr, 32),
        "totalLba": _u64(hdr, 32) + 1,
        "entryCount": count,
        "entries": entries,
    }


def analyze_pgpt(path, sector_size=None):
    """分析已有 PGPT.img：自动尝试 4096 / 512 扇区，返回结构 + 问题列表。"""
    if not path or not os.path.isfile(path):
        raise GptStudioError("PGPT 镜像不存在：%s" % (path or "（空）"))
    data = open(path, "rb").read()
    tries = [int(sector_size)] if sector_size else []
    for ss in (4096, 512):
        if ss not in tries:
            tries.append(ss)
    last_err = None
    r = None
    for ss in tries:
        try:
            r = _scan_one_sector(data, ss)
            break
        except Exception as e:
            last_err = e
    if r is None:
        raise GptStudioError("读取 PGPT.img 失败：%s" % last_err)

    ss = r["sectorSize"]
    total = r["totalLba"]
    errors = []
    if total <= 0:
        errors.append("总 LBA 非法")
    ordered = sorted(r["entries"], key=lambda x: x["firstLba"])
    for x in ordered:
        if x["lastLba"] < x["firstLba"]:
            errors.append("分区 %s 长度为 0 或负（first=%d, last=%d）"
                          % (x["name"], x["firstLba"], x["lastLba"]))
        elif x["lastLba"] >= total:
            errors.append("分区 %s 越界（last_lba=%d ≥ 总 LBA %d）"
                          % (x["name"], x["lastLba"], total))
        if x["firstLba"] < r["firstUsableLba"] and x["firstLba"] < total:
            errors.append("分区 %s 落在 first_usable=%d 之前（first=%d）"
                          % (x["name"], r["firstUsableLba"], x["firstLba"]))
    for a, b in zip(ordered, ordered[1:]):
        if a["lastLba"] >= b["firstLba"]:
            errors.append("分区 %s（last=%d）与 %s（first=%d）重叠"
                          % (a["name"], a["lastLba"], b["name"], b["firstLba"]))
    if r["firstUsableLba"] > r["lastUsableLba"]:
        errors.append("可用 LBA 区间非法（first_usable > last_usable）")

    guided = []
    for x in ordered:
        guided.append({
            "name": x["name"], "firstLba": x["firstLba"], "lastLba": x["lastLba"],
            "size": x["size"], "uniqueGuid": x["uniqueGuid"],
            "typeGuid": x["typeGuid"], "attrs": x["attrs"],
        })
    r["entries"] = guided
    r["ok"] = not errors
    r["errors"] = errors
    r["diskSize"] = r["totalLba"] * ss
    r["fileName"] = os.path.basename(path)
    return r


# --------------------------------------------------------- build (generate / patch)
def build_gpt(scatter, storage, disk_size, out_dir, existing=None, sector_size=None):
    """生成或 Patch GPT 并落盘；返回预览/校验结果（不写设备）。

    existing 给定时走 Patch：按分区名保留原 unique GUID，并保留原磁盘 GUID。
    """
    storage = (storage or "ufs").strip().lower()
    if storage not in ("ufs", "emmc"):
        raise GptStudioError("存储类型只能是 ufs 或 emmc")
    if sector_size is None:
        sector_size = 4096 if storage == "ufs" else 512
    sector_size = int(sector_size)
    if sector_size not in SECTOR_SIZES:
        raise GptStudioError("扇区大小只能是 512 或 4096")
    disk_bytes = parse_size(disk_size)

    parts = parse_scatter(scatter, storage)
    resolved = resolve_layout(parts, disk_bytes, sector_size)
    pgpt_lba, sgpt_lba = get_reserved_region_sizes(parts, sector_size)

    existing_entries = {}
    disk_guid = None
    mode = "generate"
    if existing:
        ex = analyze_pgpt(existing, sector_size)
        if ex.get("sectorSize") != sector_size:
            raise GptStudioError(
                "原 PGPT 的扇区大小是 %d，与当前选择（%s → %d）不一致；"
                "请改对存储类型，或换一份与目标机型匹配的 PGPT.img"
                % (ex.get("sectorSize"), storage, sector_size))
        if ex.get("errors"):
            raise GptStudioError("原 PGPT 布局不合法，不能作为 Patch 的 GUID 来源：" + "；".join(ex["errors"][:4]))
        existing_entries = {e["name"]: e for e in ex["entries"]}
        disk_guid = ex["diskGuidRaw"]
        mode = "patch"

    num_entries = len(resolved) if mode == "patch" else NUM_ENTRIES_DEFAULT
    preserve = {n: e["uniqueRaw"] for n, e in existing_entries.items() if e.get("uniqueRaw")}
    entries_raw = build_entries(resolved, num_entries, preserve if mode == "patch" else None)
    pgpt, sgpt = assemble_images(entries_raw, disk_bytes, sector_size, num_entries=num_entries,
                                 disk_guid=disk_guid, pgpt_lba=pgpt_lba, sgpt_lba=sgpt_lba)

    out_dir = out_dir or ""
    if not out_dir:
        raise GptStudioError("缺少输出目录")
    os.makedirs(out_dir, exist_ok=True)
    p_path = os.path.join(out_dir, "PGPT.img")
    s_path = os.path.join(out_dir, "SGPT.img")
    with open(p_path, "wb") as f:
        f.write(pgpt)
    with open(s_path, "wb") as f:
        f.write(sgpt)

    total_lba = disk_bytes // sector_size
    preserved = sum(1 for r in resolved if r["name"] in existing_entries) if mode == "patch" else 0
    # 回读刚生成的 PGPT 做一次独立校验（防止拼装逻辑自身出错）
    check = analyze_pgpt(p_path, sector_size)
    if check.get("errors"):
        raise GptStudioError("生成的 PGPT 自检未通过：" + "；".join(check["errors"][:4]))

    rows = []
    for r in resolved:
        orig = existing_entries.get(r["name"]) if mode == "patch" else None
        rows.append({
            "name": r["name"], "firstLba": r["first_lba"], "lastLba": r["last_lba"],
            "size": r["size"], "sizeText": "", "preservedGuid": bool(orig),
            "uniqueGuid": orig["uniqueGuid"] if orig else "",
        })
    return {
        "ok": True, "mode": mode, "out": out_dir, "pgptPath": p_path, "sgptPath": s_path,
        "pgptSize": len(pgpt), "sgptSize": len(sgpt),
        "sectorSize": sector_size, "storage": storage, "diskSize": disk_bytes,
        "totalLba": total_lba, "numEntries": num_entries, "entries": rows,
        "preservedCount": preserved, "pgptRegionLba": pgpt_lba, "sgptRegionLba": sgpt_lba,
        "diskGuid": check["diskGuid"],
        "summary": {"sectorSize": sector_size, "totalLba": total_lba, "diskSize": disk_bytes,
                    "firstUsableLba": check["firstUsableLba"], "lastUsableLba": check["lastUsableLba"],
                    "entryCount": num_entries, "diskGuid": check["diskGuid"]},
    }


def sgpt_offset(total_lba, sgpt_size, sector_size):
    """SGPT 在磁盘上的字节偏移 = 盘尾 - SGPT 镜像长度。"""
    return int(total_lba) * int(sector_size) - int(sgpt_size)


def layout_preview(scatter, storage, disk_size, existing=None, sector_size=None):
    """只解析/校验、不落盘：给 UI 的「生成并预览」用。"""
    storage = (storage or "ufs").strip().lower()
    if storage not in ("ufs", "emmc"):
        raise GptStudioError("存储类型只能是 ufs 或 emmc")
    if sector_size is None:
        sector_size = 4096 if storage == "ufs" else 512
    sector_size = int(sector_size)
    disk_bytes = parse_size(disk_size)
    parts = parse_scatter(scatter, storage)
    resolved = resolve_layout(parts, disk_bytes, sector_size)
    pgpt_lba, sgpt_lba = get_reserved_region_sizes(parts, sector_size)
    rows = []
    for r in resolved:
        rows.append({"name": r["name"], "firstLba": r["first_lba"], "lastLba": r["last_lba"],
                     "size": r["size"]})
    return {"ok": True, "storage": storage, "sectorSize": sector_size, "diskSize": disk_bytes,
            "totalLba": disk_bytes // sector_size, "entries": rows,
            "pgptRegionLba": pgpt_lba, "sgptRegionLba": sgpt_lba,
            "source": "scatter", "warnings": []}
