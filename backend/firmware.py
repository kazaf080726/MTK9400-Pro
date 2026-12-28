# -*- coding: utf-8 -*-
"""scatter 固件包 → 按分区名刷写计划（纯逻辑：不碰设备、不碰 UI）。

这条流程与「images 目录按 .img 名匹配」不同：
  * 只信固件包自己的 scatter：先按当前存储介质（UFS / eMMC）筛段，再只取
    user 区里 is_download=true 且能定位到镜像的分区；
  * boot 硬件区（UFS_LU0/LU1、EMMC_BOOT1/2）里的 preloader 单独补进来：
    它们不在 GPT 里，不能用 w 按名写，必须 wo 0x0 + --parttype boot1/2；
  * super 容器是特例：scatter 通常标 is_download=false，本包也不带 super.img。
    这里仍把它列出来（默认不勾）；已有 IMAGES/super.img 才可刷，否则标 needsSynth，
    引导用户先去 super 重组页合成；
  * 危险分区（userdata / oplusreserve2）默认不勾；sparse 镜像默认不勾、刷写前
    展开成 raw 再校验容量；preloader 默认不勾且按引导区真实容量硬校验。

接口：
    build_plan(pkg_dir, storage="ufs") -> (items, warnings)
    preflight(items, names=None, expanded=None, boot_sizes=None) -> (errors, warnings)
    build_commands(items, names=None, expanded=None) -> [step, ...]
    zip_has_payload(path) -> bool
"""
from __future__ import annotations

import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET

SUPER_NAME = "super"
PRELOADER_REGION_DEFAULT = 0x400000

DANGEROUS = {
    "userdata": "刷写会清空用户数据（等同恢复出厂），不可恢复",
    "oplusreserve2": "一机一码防回滚计数分区，刷错可能导致系统锁死",
}
LOGICAL_NAMES = {
    "system", "system_ext", "vendor", "product", "odm",
    "system_dlkm", "vendor_dlkm", "odm_dlkm",
}
PRELOADER_DANGER = "第一级引导位于 boot 硬件区，写错槽位或写坏可能无法开机"

_SPARSE_MAGIC = 0xED26FF3A


class FirmwareError(ValueError):
    """固件包 / scatter / 镜像校验失败（message 可直接展示给用户）。"""


# ------------------------------------------------------------------ path helpers
def find_scatter(pkg_dir):
    """在 <pkg>/IMAGES 下找 scatter：.xml 优先，其次 .txt。找不到返回 None。"""
    images = os.path.join(str(pkg_dir or ""), "IMAGES")
    if not os.path.isdir(images):
        return None
    names = []
    try:
        names = sorted(os.listdir(images))
    except OSError:
        return None
    for ext in (".xml", ".txt"):
        for name in names:
            low = name.lower()
            if "scatter" in low and low.endswith(ext):
                p = os.path.join(images, name)
                if os.path.isfile(p):
                    return p
    return None


def build_image_index(pkg_dir):
    """一次性索引 <pkg>/IMAGES（含子目录）：同名时根目录优先，结果可复现。"""
    images = os.path.join(str(pkg_dir or ""), "IMAGES")
    index = {}
    if not os.path.isdir(images):
        return index
    for root, dirs, files in os.walk(images):
        dirs.sort()
        files.sort()
        for name in files:
            if name not in index or root == images:
                index[name] = os.path.join(root, name)
    return index


def find_image(pkg_dir, file_name, index=None):
    """按 scatter 的 file_name 在 IMAGES 下找镜像（根优先，再查子目录索引）。"""
    fn = str(file_name or "").strip().strip('"').strip("'")
    if not fn or fn.upper() == "NONE":
        return None
    images = os.path.join(str(pkg_dir or ""), "IMAGES")
    direct = os.path.join(images, fn)
    if os.path.isfile(direct):
        return direct
    if index is None:
        index = build_image_index(pkg_dir)
    return index.get(fn)


def zip_has_payload(zip_path):
    """ZIP 内是否有 basename 为 payload.bin 的条目（只读中央目录，不解压）。"""
    with zipfile.ZipFile(zip_path) as z:
        return any(n.replace("\\", "/").split("/")[-1].lower() == "payload.bin"
                   for n in z.namelist())


def is_sparse(path):
    """Android sparse 镜像魔数 0xED26FF3A。"""
    try:
        with open(path, "rb") as f:
            return struct.unpack("<I", f.read(4))[0] == _SPARSE_MAGIC
    except Exception:
        return False


# ------------------------------------------------------------------ scatter parser
def _txt(el, tag, default=""):
    if el is None:
        return default
    node = el.find(tag)
    if node is None or node.text is None:
        return default
    return node.text.strip()


def _int_any(v, default=0):
    if isinstance(v, bool):
        return default
    if isinstance(v, int):
        return v
    s = str(v or "").strip()
    if not s:
        return default
    try:
        return int(s, 16) if s.lower().startswith("0x") else int(s, 0)
    except Exception:
        try:
            return int(s, 16)
        except Exception:
            return default


def _parse_xml(path):
    root = ET.parse(path).getroot()
    out = []
    for pi in root.iter("partition_index"):
        name = _txt(pi, "partition_name")
        if not name:
            continue
        out.append({
            "name": name,
            "file_name": _txt(pi, "file_name"),
            "size": _int_any(_txt(pi, "partition_size")),
            "operation": _txt(pi, "operation_type"),
            "region": _txt(pi, "region"),
            "storage": _txt(pi, "storage"),
            "is_download": _txt(pi, "is_download", "false").lower() == "true",
        })
    return out


def _parse_text(path):
    text = open(path, "r", encoding="utf-8", errors="ignore").read()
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
            "file_name": kv.get("file_name", ""),
            "size": _int_any(kv.get("partition_size")),
            "operation": kv.get("operation_type", ""),
            "region": kv.get("region", ""),
            "storage": kv.get("storage", ""),
            "is_download": kv.get("is_download", "false").lower() == "true",
        })
    return out


def parse_scatter_raw(scatter_path):
    """解析 scatter 原始条目（XML 优先，失败回退 MTK 文本格式）。"""
    if not scatter_path or not os.path.isfile(scatter_path):
        raise FirmwareError("scatter 文件不存在：%s" % (scatter_path or "（空）"))
    rows = []
    try:
        rows = _parse_xml(scatter_path)
    except Exception:
        rows = []
    if not rows:
        try:
            rows = _parse_text(scatter_path)
        except Exception as e:
            raise FirmwareError("读取 scatter 失败：%s" % e)
    if not rows:
        raise FirmwareError("scatter 里没有解析到任何分区（文件格式不对？）")
    return rows


def _storage_tag(storage):
    return "EMMC" if str(storage or "").lower().startswith("emmc") else "UFS"


def _filter_storage(rows, storage):
    """按当前存储介质筛段；scatter 完全没有 storage 字段时视为单介质简化包。"""
    has_storage = any(str(r.get("storage") or "").strip() for r in rows)
    if not has_storage:
        return rows
    want = _storage_tag(storage)
    picked = [r for r in rows if want in str(r.get("storage") or "").upper()]
    if not picked:
        raise FirmwareError("scatter 里没有 %s 段的分区，请确认存储类型选择（UFS / eMMC）"
                            % ("UFS" if want == "UFS" else "eMMC"))
    return picked


def _parttype_for_region(region):
    """boot 硬件区 region → --parttype；user 区返回 None。"""
    r = re.sub(r"[\s\-]", "_", str(region or "").upper())
    if not r:
        return None
    if r.endswith("BOOT1") or r.endswith("BOOT_1") or r.endswith("LU0"):
        return "boot1"
    if r.endswith("BOOT2") or r.endswith("BOOT_2") or r.endswith("LU1"):
        return "boot2"
    return None


def _split_regions(rows, storage):
    """拆出 user 区行与 boot 硬件区行。

    有 region 信息时：pgpt 所在 region 为 user 区（等价于参考的 UFS_LU2 / EMMC_USER）；
    boot 区按 region 映射到 boot1 / boot2。没有 region 的简化 scatter 全算 user 区。
    """
    has_region = any(str(r.get("region") or "").strip() for r in rows)
    if not has_region:
        return list(rows), []
    boot = [r for r in rows if _parttype_for_region(r.get("region"))]
    nonboot = [r for r in rows if not _parttype_for_region(r.get("region"))]
    pg_regions = []
    for r in nonboot:
        if str(r.get("name") or "").lower() == "pgpt" and r.get("region") not in pg_regions:
            pg_regions.append(r.get("region"))
    if len(pg_regions) > 1:
        raise FirmwareError("scatter 里出现多个 pgpt 区域（%s），无法确定 user 区"
                            % "、".join(str(x) for x in pg_regions))
    if pg_regions:
        user_region = pg_regions[0]
    else:
        # 没有 pgpt 的包（备份生成的简化 scatter 或裁剪包）：优先常见 user 区名，
        # 只有唯一非 boot region 时直接采用，否则拒绝猜测。
        pref = "UFS_LU2" if _storage_tag(storage) == "UFS" else "EMMC_USER"
        regions = []
        for r in nonboot:
            rg = r.get("region")
            if rg and rg not in regions:
                regions.append(rg)
        if pref in regions:
            user_region = pref
        elif len(regions) == 1:
            user_region = regions[0]
        elif not regions:
            user_region = ""
        else:
            raise FirmwareError("scatter 里找不到 pgpt，且存在多个 user 区（%s），无法确定目标"
                                % "、".join(str(x) for x in regions))
    user = [r for r in nonboot if (not r.get("region")) or r.get("region") == user_region]
    return user, boot


# ------------------------------------------------------------------ item helpers
def _group_of(name):
    n = str(name or "").lower()
    if n == SUPER_NAME:
        return "super 容器"
    if n.startswith("preloader"):
        return "引导区"
    if n in ("userdata", "cache", "metadata"):
        return "用户数据"
    if n.startswith(("modem", "md1", "md2", "md3", "nvram", "nvdata", "nvcfg", "persist",
                     "seccfg", "frp", "proinfo", "protect", "ocdt", "otp", "oplusreserve",
                     "md_sec", "radio", "baseband")):
        return "基带 / 一机一码"
    if n.startswith(("boot", "init_boot", "vendor_boot", "dtbo", "vbmeta", "lk", "tee",
                     "preloader", "spmfw", "scp", "sspm", "mcupm", "gd1")):
        return "引导链"
    if n.startswith(("system", "vendor", "product", "odm", "my_")):
        return "系统 / 逻辑镜像"
    return "固件"


def _make_item(name, image, size, sparse, parttype, danger, group=None, selected=None):
    if selected is None:
        selected = not danger and not sparse and not parttype
    return {
        "name": name,
        "image": image or "",
        "size": int(size or 0),
        "sparse": bool(sparse),
        "parttype": parttype,
        "danger": danger or "",
        "group": group or _group_of(name),
        "logical": False,
        "pending": False,
        "needsSynth": False,
        "selected": bool(selected),
        "tag": "",
        "desc": "",
    }


def _decorate(it):
    """按固定优先级生成 tag / desc（危险 > super > sparse > boot 区 > 普通）。"""
    name = it["name"]
    if it["danger"]:
        tag = "危险"
    elif name == SUPER_NAME:
        tag = "需合成" if it.get("needsSynth") else "super"
    elif it["sparse"]:
        tag = "sparse"
    elif it["parttype"]:
        tag = "boot区"
    else:
        tag = ""
    if it["danger"]:
        desc = it["danger"]
    elif name == SUPER_NAME:
        # 未合成时由 blocked / 弹窗告警给出完整指引，避免同一句在行内重复两遍。
        desc = ("" if it.get("needsSynth")
                else "已找到 IMAGES/super.img，可勾选整体写入 super 容器")
    elif it["sparse"]:
        desc = "sparse 镜像（刷写前自动展开为 raw）"
    elif it["parttype"]:
        desc = "boot 硬件区（--parttype %s）" % it["parttype"]
    else:
        desc = os.path.basename(it["image"]) if it["image"] else ""
    it["tag"] = tag
    it["desc"] = desc
    return it


# ------------------------------------------------------------------ plan
def _boot_region_items(pkg_dir, boot_rows, index):
    """从 boot 硬件区提取 preloader 条目；每个 parttype 只取第一条。"""
    items, seen_pt = [], set()
    for r in boot_rows:
        if not r.get("is_download"):
            continue
        name = str(r.get("name") or "")
        pt = _parttype_for_region(r.get("region"))
        if not name or not pt or pt in seen_pt:
            continue
        fn = str(r.get("file_name") or "")
        image = find_image(pkg_dir, fn, index=index) if fn and fn.upper() != "NONE" else None
        if not image:
            continue
        seen_pt.add(pt)
        it = _make_item(name, image, r.get("size") or 0, is_sparse(image), pt,
                        PRELOADER_DANGER, group="引导区", selected=False)
        it["desc"] = PRELOADER_DANGER
        it["tag"] = "危险"
        items.append(it)
    return items


def build_plan(pkg_dir, storage="ufs"):
    """解析固件包，返回 (items, warnings)。可能抛 FirmwareError。"""
    pkg_dir = str(pkg_dir or "")
    if not os.path.isdir(pkg_dir):
        raise FirmwareError("固件包目录不存在：%s" % (pkg_dir or "（空）"))
    scatter_path = find_scatter(pkg_dir)
    if not scatter_path:
        raise FirmwareError("固件包 IMAGES/ 下未找到 scatter（文件名需含 scatter 的 .xml / .txt）")
    rows = _filter_storage(parse_scatter_raw(scatter_path), storage)
    user_rows, boot_rows = _split_regions(rows, storage)
    images_dir = os.path.join(pkg_dir, "IMAGES")
    index = build_image_index(pkg_dir)
    warnings, items, seen = [], [], set()

    for e in user_rows:
        name = str(e.get("name") or "")
        if not name:
            continue
        dl = bool(e.get("is_download"))
        if not dl:
            if name.lower() == SUPER_NAME:
                sup = os.path.join(images_dir, "super.img")
                it = _make_item(name, sup if os.path.isfile(sup) else "", e.get("size") or 0,
                                is_sparse(sup) if os.path.isfile(sup) else False,
                                None, "", group="super 容器", selected=False)
                it["needsSynth"] = not os.path.isfile(sup)
                if name in seen:
                    warnings.append("重复分区 %s，已跳过" % name)
                    continue
                seen.add(name)
                items.append(_decorate(it))
                if it["needsSynth"]:
                    warnings.append("super 未找到 IMAGES/super.img，请先在「super 重组」页合成后再勾选刷写")
                else:
                    warnings.append("检测到已合成的 IMAGES/super.img，可勾选整体刷写 super 容器")
            # 其余 is_download=false 是一机一码 / 安全分区：固件包不负责写，
            # 按名 w 会用固件包版本覆盖设备独有数据 → 整条跳过。
            continue

        fn = str(e.get("file_name") or "")
        if not fn or fn.upper() == "NONE":
            continue
        if name in seen:
            warnings.append("重复分区 %s，已跳过" % name)
            continue
        seen.add(name)
        image = find_image(pkg_dir, fn, index=index)
        if not image:
            warnings.append("%s 的镜像 %s 未在 IMAGES/ 找到，已跳过" % (name, fn))
            continue
        sparse = is_sparse(image)
        danger = DANGEROUS.get(name, "")
        it = _make_item(name, image, e.get("size") or 0, sparse, None, danger)
        items.append(_decorate(it))
        if sparse:
            warnings.append("%s 是 sparse 镜像，刷写前需展开成 raw（会先确认）" % name)

    pre_items = _boot_region_items(pkg_dir, boot_rows, index)
    for it in pre_items:
        if it["name"] in seen:
            continue
        seen.add(it["name"])
        items.append(it)
        warnings.append("%s 位于 boot 硬件区（--parttype %s）：默认不勾；确需刷写请确认镜像与目标槽匹配"
                        % (it["name"], it["parttype"]))

    if not items:
        warnings.append("scatter 里没有可刷的分区（is_download=true 且镜像存在）")
    return items, warnings


# ------------------------------------------------------------------ preflight / commands
def _boot_cap(boot_sizes, parttype):
    """引导区容量：优先 DA 上报的 bootN_size；缺失返回 (0, False)。"""
    m = boot_sizes or {}
    try:
        v = int(m.get("%s_size" % parttype) or 0)
    except Exception:
        v = 0
    return (v, True) if v > 0 else (0, False)


def preflight(items, names=None, expanded=None, boot_sizes=None):
    """刷写前校验，只针对已选分区。返回 (errors, warnings)。

    names      — 选中的分区名列表；None = 取 items 里 selected=True 的项
    expanded   — {分区名: 展开后的 raw 路径}
    boot_sizes — {'boot1_size': int, 'boot2_size': int}（DA 上报值）
    """
    errors, warnings = [], []
    by_name = {it["name"]: it for it in items}
    if names is None:
        picked = [it for it in items if it.get("selected")]
    else:
        names = [str(n) for n in names]
        picked = []
        seen = set()
        for n in names:
            if n in seen:
                errors.append("重复分区：%s" % n)
                continue
            seen.add(n)
            it = by_name.get(n)
            if it is None:
                errors.append("未知分区：%s" % n)
                continue
            picked.append(it)
    exp = expanded or {}
    for it in picked:
        name = it["name"]
        if it.get("logical"):
            errors.append("%s 是 super 逻辑分区，不能按名 w" % name)
            continue
        if it.get("needsSynth"):
            errors.append("super 尚未合成：请先在「super 重组」页生成 IMAGES/super.img")
            continue
        if not it.get("image") or not os.path.isfile(it["image"]):
            errors.append("镜像不存在：%s" % name)
            continue
        img_path = exp.get(name) or it["image"]
        if it.get("sparse") and name not in exp:
            errors.append("%s 是 sparse 镜像且尚未展开，不能直接刷写" % name)
            continue
        if not os.path.isfile(img_path):
            errors.append("%s 的待写镜像不存在：%s" % (name, img_path))
            continue
        try:
            img_size = os.path.getsize(img_path)
        except OSError as e:
            errors.append("%s 镜像读取失败：%s" % (name, e))
            continue
        if it.get("parttype"):
            cap, known = _boot_cap(boot_sizes, it["parttype"])
            if not known:
                cap = PRELOADER_REGION_DEFAULT
                warnings.append("%s 未获取到引导区实际容量，暂按默认 %s 校验；请确认镜像不超过本机 boot 区"
                                % (name, "4MB"))
            if img_size > cap:
                errors.append("%s 镜像（%d 字节）超过引导区容量（%d 字节）；裸写会溢出覆盖相邻存储，已拒绝"
                              % (name, img_size, cap))
        if int(it.get("size") or 0) and img_size > int(it["size"]):
            errors.append("%s 镜像（%d 字节）大于分区容量（%d 字节）；超出部分会被静默截断，已拒绝"
                          % (name, img_size, int(it["size"])))
        if it.get("danger"):
            warnings.append("%s：%s" % (name, it["danger"]))
    return errors, warnings


def build_commands(items, names=None, expanded=None):
    """生成刷写命令：普通分区 w <名>；boot 区 wo 0x0 <长度> <镜像> --parttype。

    返回 [{"name","target","args","parttype","preloader","size"}, ...]，全部参数为 str。
    """
    exp = expanded or {}
    if names is None:
        picked = [it for it in items if it.get("selected")]
    else:
        want = set(str(n) for n in names)
        picked = [it for it in items if it["name"] in want]
    steps = []
    for it in picked:
        if it.get("logical"):
            continue
        img = exp.get(it["name"]) or it.get("image") or ""
        try:
            size = os.path.getsize(img) if img and os.path.isfile(img) else int(it.get("size") or 0)
        except OSError:
            size = int(it.get("size") or 0)
        pt = it.get("parttype")
        if pt:
            args = ["wo", "0x0", str(size), str(img), "--parttype", str(pt)]
            target = "%s（boot 硬件区）" % pt
        else:
            args = ["w", str(it["name"]), str(img)]
            target = it["name"]
        steps.append({"name": it["name"], "target": target, "args": args,
                      "parttype": pt, "preloader": bool(pt), "size": int(size)})
    return steps
