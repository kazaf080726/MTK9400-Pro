# -*- coding: utf-8 -*-
"""演示用的设备/分区样例数据（未接真机时给 UI 用，接入真机后由 printgpt 替换）。"""

PARTITIONS = [
    ("preloader", "0x0", "1.31 MB", "危险"),
    ("pgpt", "0x40000", "16 KB", "危险"),
    ("sgpt", "0x80000", "16 KB", "危险"),
    ("boot_a", "0x100000", "64 MB", "普通"),
    ("boot_b", "0x5100000", "64 MB", "普通"),
    ("init_boot_a", "0xA100000", "8 MB", "普通"),
    ("init_boot_b", "0xA900000", "8 MB", "普通"),
    ("vendor_boot_a", "0xB100000", "64 MB", "普通"),
    ("vendor_boot_b", "0xF100000", "64 MB", "普通"),
    ("dtbo_a", "0x13100000", "16 MB", "普通"),
    ("dtbo_b", "0x14100000", "16 MB", "普通"),
    ("vbmeta_a", "0x15100000", "8 KB", "普通"),
    ("vbmeta_b", "0x15200000", "8 KB", "普通"),
    ("lk_a", "0x15300000", "8 MB", "危险"),
    ("lk_b", "0x15B00000", "8 MB", "危险"),
    ("tee_a", "0x16300000", "16 MB", "关键"),
    ("tee_b", "0x17300000", "16 MB", "关键"),
    ("modem_a", "0x18300000", "128 MB", "普通"),
    ("modem_b", "0x20300000", "128 MB", "普通"),
    ("nvram", "0x28300000", "64 MB", "关键"),
    ("nvdata", "0x28700000", "64 MB", "关键"),
    ("nvcfg", "0x28B00000", "16 MB", "关键"),
    ("persist", "0x28C00000", "32 MB", "关键"),
    ("proinfo", "0x28E00000", "1 MB", "关键"),
    ("seccfg", "0x28F00000", "4 MB", "关键"),
    ("frp", "0x28F40000", "512 KB", "关键"),
    ("misc", "0x28F80000", "1 MB", "关键"),
    ("sec1", "0x28F90000", "16 MB", "关键"),
    ("boot_para", "0x29000000", "1 MB", "关键"),
    ("super", "0x29080000", "14.68 GB", "普通"),
    ("userdata", "0x3F800000", "220 GB", "普通"),
    ("metadata", "0x3E000000", "64 MB", "普通"),
    ("cache", "0x3D800000", "128 MB", "普通"),
]


def as_list():
    out = []
    for name, off, size, risk in PARTITIONS:
        out.append({"name": name, "offset": off, "size": size, "risk": risk})
    # 补到 97 条（演示：真实数量由 printgpt 决定）
    n = len(out)
    while n < 97:
        i = n - len(PARTITIONS) + 1
        out.append({
            "name": "oplusreserve_%02d" % i,
            "offset": "0x%X" % (0x500000000 + i * 0x2000000),
            "size": "32 MB",
            "risk": "普通",
        })
        n += 1
    return out
