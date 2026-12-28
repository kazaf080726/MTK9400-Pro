# -*- coding: utf-8 -*-
"""自定义绝对地址读写（ro / wo）的参数校验与命令生成（纯逻辑）。

绕过 GPT 分区名，按“存储单元 + 绝对偏移 + 长度”直接读写 flash：
    USER   → 不传 --parttype（DA 默认 user 区）
    BOOT_1 → --parttype boot1（独立 boot 硬件区，0x0 起）
    BOOT_2 → --parttype boot2

安全边界（与页面确认框配合）：
  * 偏移 / 长度只接受 hex（可带 0x）或 int；长度必须 > 0，偏移不能为负；
  * 写入时源文件必须存在，且不能大于指定写入长度（超出会写到范围外）；
  * 写 boot1/boot2 时按该引导区实际容量（DA 上报优先，缺省 4MB）硬校验：
    裸写不会被引擎按区容量截断，超限会覆盖相邻存储；
  * 范围 > 16MB 只作为提示（large=True），不阻止，由调用方确认耗时与风险。
"""
from __future__ import annotations

import os
import re

UNITS = {"USER": None, "BOOT_1": "boot1", "BOOT_2": "boot2"}
SOFT_LIMIT = 0x1000000
PRELOADER_REGION_DEFAULT = 0x400000


def _hex(v, name):
    if isinstance(v, bool):
        raise ValueError("%s 不是十六进制数：%s" % (name, v))
    if isinstance(v, int):
        return v
    s = str(v if v is not None else "").strip()
    if not s:
        raise ValueError("%s 不能为空" % name)
    if s.lower().startswith("0x"):
        s = s[2:]
    if not re.fullmatch(r"[0-9a-fA-F]+", s):
        raise ValueError("%s 不是十六进制数：%s" % (name, v))
    return int(s, 16)


def prepare(unit, start, size, filename, write=False, region_size=0, label=""):
    """校验参数并生成一条 ro/wo 命令。

    unit        — USER / BOOT_1 / BOOT_2（大小写不敏感；空 = USER）
    start       — 起始绝对偏移（hex 字符串或 int）
    size        — 字节数（hex 字符串或 int，>0）
    filename    — 读取=输出文件；写入=源文件
    write       — False=ro 读取，True=wo 写入
    region_size — 写 boot 硬件区时的容量上限（0 = 未知，由调用方决定是否用默认值）
    label       — 可选的说明（例如“boot1 引导区”）

    返回 dict：{unit, parttype, start, size, file, args, large, softLimit, desc, label}。
    校验失败抛 ValueError。large=True 只表示超过 SOFT_LIMIT，不阻止。
    """
    unit_u = str(unit or "USER").strip().upper()
    if unit_u not in UNITS:
        raise ValueError("未知单元：%s（只支持 USER / BOOT_1 / BOOT_2）" % unit)
    start_i = _hex(start, "起始地址")
    size_i = _hex(size, "大小")
    if start_i < 0:
        raise ValueError("起始地址不能为负数")
    if size_i <= 0:
        raise ValueError("大小必须大于 0")
    if not filename:
        raise ValueError("文件路径不能为空")
    fn = os.path.abspath(str(filename))
    if write and not os.path.isfile(fn):
        raise ValueError("写入源文件不存在：%s" % fn)
    if write and os.path.getsize(fn) > size_i:
        raise ValueError("源文件（%d 字节）大于指定写入长度（%d 字节）；超出范围的数据不会被写入，请改为一致"
                         % (os.path.getsize(fn), size_i))
    parttype = UNITS[unit_u]
    if write and parttype:
        if region_size and size_i > int(region_size):
            raise ValueError("写入范围 %d 字节超过 %s 引导区容量 %d 字节：boot 区为裸写，超限会溢出覆盖相邻存储"
                             % (size_i, parttype, int(region_size)))
    args = ["wo" if write else "ro", "0x%x" % start_i, "0x%x" % size_i, fn]
    if parttype:
        args += ["--parttype", parttype]
    return {"unit": unit_u, "parttype": parttype, "start": start_i, "size": size_i,
            "file": fn, "args": args, "large": size_i > SOFT_LIMIT,
            "softLimit": SOFT_LIMIT, "desc": describe(unit_u, start_i, size_i),
            "label": label or ""}


def describe(unit, start, size):
    return "%s 起始 0x%x，长度 0x%x（%d 字节）" % (
        str(unit or "USER").upper(), int(start), int(size), int(size))
