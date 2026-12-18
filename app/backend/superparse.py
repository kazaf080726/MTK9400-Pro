# -*- coding: utf-8 -*-
"""解析 Android 动态分区 `super` 的 LP metadata（AOSP liblp 格式，纯只读）。

布局（liblp）：
  - 0x1000: LpMetadataGeometry（magic 0x616c4467 "gDla"；含 metadata_max_size / slot_count / logical_block_size）
  - 0x3000: LpMetadataHeader（magic 0x414c5030 "0PLA"）+ 表：partitions / extents / groups / block_devices
只读文件头几百 KB → 列出 super 里的逻辑分区（system_a、vendor_a …）、大小、组。
"""
import struct

GEOMETRY_MAGIC = 0x616C4467
HEADER_MAGIC = 0x414C5030
RESERVED = 4096
GEOMETRY_SIZE = 4096
PARTITION_ENTRY_SIZE = 52
EXTENT_ENTRY_SIZE = 24
GROUP_ENTRY_SIZE = 48


def human_size(n: int) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % n


def parse_super(path):
    """返回 {'logical_block_size', 'partitions':[{name,size,sectors,group,attributes}], 'groups':[...]}；不是 LP 返回 None。"""
    with open(path, "rb") as f:
        f.seek(RESERVED)
        g = f.read(52)
        if len(g) < 52:
            return None
        magic = struct.unpack_from("<I", g, 0)[0]
        if magic != GEOMETRY_MAGIC:
            return None
        max_size, slot_count, lb = struct.unpack_from("<III", g, 40)
        meta_off = RESERVED + GEOMETRY_SIZE * 2      # 0x3000
        f.seek(meta_off)
        h = f.read(256)
        if len(h) < 124 or struct.unpack_from("<I", h, 0)[0] != HEADER_MAGIC:
            return None
        header_size = struct.unpack_from("<I", h, 8)[0] or 256
        part_off, part_num, part_sz = struct.unpack_from("<III", h, 80)
        ext_off, ext_num, ext_sz = struct.unpack_from("<III", h, 92)
        grp_off, grp_num, grp_sz = struct.unpack_from("<III", h, 104)
        psz = part_sz or PARTITION_ENTRY_SIZE
        esz = ext_sz or EXTENT_ENTRY_SIZE
        gsz = grp_sz or GROUP_ENTRY_SIZE
        base = meta_off + header_size     # 表偏移是相对 header 之后（表区）的，不是相对 header 起点

        def table(off, num, size):
            f.seek(base + off)
            return f.read(num * size)

        pdata = table(part_off, part_num, psz)
        edata = table(ext_off, ext_num, esz)
        gdata = table(grp_off, grp_num, gsz)

        groups = [gdata[i * gsz:(i + 1) * gsz][:36].split(b"\0")[0].decode("utf-8", "replace")
                  for i in range(grp_num)]

        parts = []
        for i in range(part_num):
            e = pdata[i * psz:(i + 1) * psz]
            if len(e) < 52:
                break
            name = e[:36].split(b"\0")[0].decode("utf-8", "replace")
            attributes, first_ext, num_ext, group_index = struct.unpack_from("<IIII", e, 36)
            sectors = 0
            exts = []
            for j in range(first_ext, first_ext + num_ext):
                if j >= ext_num:
                    break
                ex = edata[j * esz:(j + 1) * esz]
                ns = struct.unpack_from("<Q", ex, 0)[0]
                tt = struct.unpack_from("<I", ex, 8)[0]
                td = struct.unpack_from("<Q", ex, 12)[0]
                sectors += ns
                exts.append({"sectors": ns, "target_type": tt, "target_data": td})
            parts.append({"name": name, "sectors": sectors, "size": sectors * 512,
                          "group": groups[group_index] if group_index < len(groups) else "",
                          "attributes": attributes, "extents": exts})
        return {"logical_block_size": lb, "partitions": parts, "groups": groups}

def extract_super(super_path, outdir, progress=None):
    """按 LP metadata 的 extent（linear）把 super 里的逻辑分区解出来 → outdir/<name>.img。返回 {name: size}。"""
    import os
    r = parse_super(super_path)
    if not r:
        return None
    os.makedirs(outdir, exist_ok=True)
    out = {}
    total = len(r["partitions"])
    with open(super_path, "rb") as f:
        for i, p in enumerate(r["partitions"]):
            if progress:
                try:
                    progress(i, total, p["name"])
                except Exception:
                    pass
            op = os.path.join(outdir, p["name"] + ".img")
            with open(op, "wb") as w:
                for e in p.get("extents", []):
                    f.seek(e["target_data"] * 512)
                    left = e["sectors"] * 512
                    while left > 0:
                        b = f.read(min(left, 4 << 20))
                        if not b:
                            break
                        w.write(b)
                        left -= len(b)
            out[p["name"]] = p["size"]
    return out
