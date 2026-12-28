#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backend.offline（vendored 离线工具适配层）的真实数据测试。

无需 pytest，直接跑：
    python tests\\test_offline.py
    (也可用 pytest tests\\test_offline.py 收集；只用普通 assert)

覆盖：
  * available() 三项全 True
  * 手工构造的最小 payload.bin（CrAU v2 + protobuf manifest + REPLACE op）：
    payload_scan 列出 boot/vendor_boot，payload_extract 解出字节完全一致的镜像，
    进度回调、names 过滤、stdout 不污染 JSON-RPC 通道、坏文件优雅失败
  * 内嵌未压缩 payload.bin 的 OTA ZIP（同样的 scan / extract）
  * LK：全 0 垃圾镜像（分析不落盘、patch 不产出、命中/统计结构）；
    合成 MTK 容器被正确识别；真实 lk.img 端到端（可选，用环境变量指定）
  * super：lpmake 合成的极小 super.img → super_parse / super_extract 字节一致；
    64 KiB metadata 头也能解析；坏文件/缺文件 → None
  * super_pack：最小 super_def.json + FULL_OTA 目录 → super.img，能再被
    super_parse / super_extract 读回；extra_args 透传；失败不误报旧产物
  * 所有返回结构可 JSON 序列化（server.py 直接 json.dumps）

真实 LK 镜像可选（仓库里不放 10+ MB 二进制）：
    set MTKDL_TEST_LK=D:\\path\\to\\lk.img
    python tests\\test_offline.py
（也认 MTKFLASHER_LK，沿用 MTKFlasher 的约定。）

临时文件全部建在系统临时目录，用完即删。
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BACKEND = os.path.join(ROOT, "backend")
VENDOR = os.path.join(BACKEND, "vendor")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import offline  # noqa: E402

BLOCK = 4096

# 4096 字节已知数据（覆盖 0..255 所有字节值）；vendor_boot 用另一种 8192 字节图样。
BOOT_DATA = bytes(range(256)) * 16
VENDOR_BOOT_DATA = bytes((i * 7 + 3) % 256 for i in range(8192))

EXPECTED_PARTITIONS = [
    {"name": "boot", "size": len(BOOT_DATA)},
    {"name": "vendor_boot", "size": len(VENDOR_BOOT_DATA)},
]

_SKIPS = []


def _skip(reason):
    _SKIPS.append(str(reason))
    print("  SKIP: " + str(reason))


def _tempdir():
    return tempfile.TemporaryDirectory(prefix="mtkdl_offline_test_",
                                       ignore_cleanup_errors=True)


def _expect_offline_error(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except offline.OfflineError:
        return
    raise AssertionError("%s 应抛 OfflineError" % getattr(fn, "__name__", fn))


# -------------------------------------------------------------------- payload

def _build_payload(path, partitions):
    """按 dumper.py parse_metadata 的格式写最小合法 payload.bin。

    头是 **大端**：magic "CrAU" | u64 version=2 | u64 manifest_size |
    u32 metadata_signature_size=0；随后是 protobuf DeltaArchiveManifest、
    0 字节 metadata signature，最后是数据区（op.data_offset 相对数据区起点）。
    """
    from payload_dumper import update_metadata_pb2 as um

    manifest = um.DeltaArchiveManifest()
    manifest.block_size = BLOCK
    blob = bytearray()
    for name, data in partitions:
        assert data and len(data) % BLOCK == 0, (name, len(data))
        part = manifest.partitions.add()
        part.partition_name = name
        op = part.operations.add()
        op.type = um.InstallOperation.REPLACE
        op.data_offset = len(blob)
        op.data_length = len(data)
        digest = hashlib.sha256(data).digest()
        op.data_sha256_hash = digest
        ext = op.dst_extents.add()
        ext.start_block = 0
        ext.num_blocks = len(data) // BLOCK
        part.new_partition_info.size = len(data)
        part.new_partition_info.hash = digest
        blob += data

    manifest_bytes = manifest.SerializeToString()
    header = struct.pack(">4sQQI", b"CrAU", 2, len(manifest_bytes), 0)
    with open(path, "wb") as f:
        f.write(header)
        f.write(manifest_bytes)
        f.write(blob)


def _build_payload_many_ops(path, nops=65536, chunk=512):
    """fix 29：一个分区 + 大量小 op 的 payload（用于验证解包进度/中止）。

    block_size=512、每 op 只 1 块：文件体积不大（65536 op ≈ 34 MB），但 op 数多，
    解包需要 ~3-4 秒，足够在 UI 里点「中止」并验证协作式取消。
    """
    from payload_dumper import update_metadata_pb2 as um
    manifest = um.DeltaArchiveManifest()
    manifest.block_size = chunk
    part = manifest.partitions.add()
    part.partition_name = "big"
    data = b"\x5A" * chunk
    digest = hashlib.sha256(data).digest()
    blob = bytearray()
    for i in range(nops):
        op = part.operations.add()
        op.type = um.InstallOperation.REPLACE
        op.data_offset = len(blob)
        op.data_length = len(data)
        op.data_sha256_hash = digest
        ext = op.dst_extents.add()
        ext.start_block = i
        ext.num_blocks = 1
        blob += data
    part.new_partition_info.size = len(blob)
    part.new_partition_info.hash = digest
    mb = manifest.SerializeToString()
    with open(path, "wb") as f:
        f.write(struct.pack(">4sQQI", b"CrAU", 2, len(mb), 0))
        f.write(mb)
        f.write(blob)


def _files_by_name(files):
    out = {}
    for f in files:
        assert set(f) == {"name", "size", "path"}, f
        assert f["name"] not in out, "duplicate file: %s" % f["name"]
        out[f["name"]] = f
    return out


def _check_extracted(files, expected, out_dir):
    by = _files_by_name(files)
    assert set(by) == set(expected), (sorted(by), sorted(expected))
    for name, data in expected.items():
        entry = by[name]
        assert entry["size"] == len(data), entry
        assert os.path.isfile(entry["path"]), entry
        assert os.path.normcase(os.path.abspath(entry["path"])) == \
            os.path.normcase(os.path.abspath(os.path.join(out_dir, name + ".img"))), entry
        with open(entry["path"], "rb") as f:
            got = f.read()
        assert got == data, "%s.img 内容不一致（%d != %d）" % (name, len(got), len(data))


def test_available():
    av = offline.available()
    assert isinstance(av, dict), av
    assert av.get("payload") is True, av
    assert av.get("lk") is True, av
    assert av.get("superpack") is True, av
    assert isinstance(av.get("details"), str), av
    json.dumps(av)


def test_payload_bin_roundtrip():
    with _tempdir() as td:
        payload = os.path.join(td, "payload.bin")
        _build_payload(payload, [("boot", BOOT_DATA),
                                 ("vendor_boot", VENDOR_BOOT_DATA)])

        # --- scan：结果只含 name/size；不往 stdout 漏 "Total N partitions"
        leaked = io.StringIO()
        with contextlib.redirect_stdout(leaked):
            parts = offline.payload_scan(payload)
        assert leaked.getvalue() == "", "payload_scan 污染 stdout: %r" % leaked.getvalue()
        assert parts == EXPECTED_PARTITIONS, parts
        assert all(set(p) == {"name", "size"} for p in parts), parts
        assert all(isinstance(p["name"], str) and isinstance(p["size"], int)
                   for p in parts), parts
        json.dumps(parts)

        # --- extract 全部（names=None）：进度回调 2 个 op，字节完全一致
        out = os.path.join(td, "out_all")
        events = []
        leaked = io.StringIO()
        with contextlib.redirect_stdout(leaked):
            r = offline.payload_extract(
                payload, out, names=None, workers=2,
                progress=lambda done, total, name: events.append((done, total, name)))
        assert leaked.getvalue() == "", "payload_extract 污染 stdout: %r" % leaked.getvalue()
        assert r["ok"] is True and r["error"] == "", r
        assert r["out"] == out, r
        _check_extracted(r["files"], {"boot": BOOT_DATA,
                                      "vendor_boot": VENDOR_BOOT_DATA}, out)
        assert len(events) == 2, events
        assert sorted(e[0] for e in events) == [1, 2], events
        assert all(e[1] == 2 for e in events), events
        assert {e[2] for e in events} == {"boot", "vendor_boot"}, events
        json.dumps(r)

        # --- names 过滤（只解 boot）+ 进度回调里的 print 应能到真实 stdout，
        #     而 Dumper 自己的 "Total ..." 仍然被截走。
        out_sel = os.path.join(td, "out_boot")
        events2 = []
        printed = io.StringIO()

        def on_progress(done, total, name):
            events2.append((done, total, name))
            print("PROGRESS %s %d/%d" % (name, done, total), flush=True)

        with contextlib.redirect_stdout(printed):
            r2 = offline.payload_extract(payload, out_sel, names=["boot"],
                                         workers=1, progress=on_progress)
        assert r2["ok"] is True and r2["error"] == "", r2
        _check_extracted(r2["files"], {"boot": BOOT_DATA}, out_sel)
        assert events2 == [(1, 1, "boot")], events2
        assert printed.getvalue().strip() == "PROGRESS boot 1/1", \
            repr(printed.getvalue())
        assert "Total" not in printed.getvalue(), repr(printed.getvalue())

        # --- 坏文件 / 缺文件：scan 抛 OfflineError，extract 返回 ok=False + error
        garbage = os.path.join(td, "garbage.bin")
        with open(garbage, "wb") as f:
            f.write(b"this is definitely not an Android payload")
        _expect_offline_error(offline.payload_scan, garbage)
        _expect_offline_error(offline.payload_scan, os.path.join(td, "nope.bin"))

        rg = offline.payload_extract(garbage, os.path.join(td, "bad_out"))
        assert rg["ok"] is False and rg["files"] == [], rg
        assert rg["error"] and isinstance(rg["error"], str), rg
        assert rg["out"] == os.path.join(td, "bad_out"), rg
        json.dumps(rg)

        rm = offline.payload_extract(os.path.join(td, "nope.bin"),
                                     os.path.join(td, "missing_out"))
        assert rm["ok"] is False and rm["error"] and rm["files"] == [], rm


def test_payload_ota_zip():
    with _tempdir() as td:
        raw = os.path.join(td, "payload.bin")
        _build_payload(raw, [("boot", BOOT_DATA),
                             ("vendor_boot", VENDOR_BOOT_DATA)])
        zp = os.path.join(td, "ota.zip")
        with open(raw, "rb") as f:
            payload_bytes = f.read()
        # payload_dumper 的 ziputil 只支持 STORED 的 payload.bin（真实 OTA 也是这样）。
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("payload.bin", payload_bytes)

        parts = offline.payload_scan(zp)
        assert parts == EXPECTED_PARTITIONS, parts
        out = os.path.join(td, "zip_out")
        events = []
        r = offline.payload_extract(zp, out, names=[], workers=2,
                                    progress=lambda d, t, n: events.append((d, t, n)))
        assert r["ok"] is True and r["error"] == "", r
        _check_extracted(r["files"], {"boot": BOOT_DATA,
                                      "vendor_boot": VENDOR_BOOT_DATA}, out)
        assert sorted(e[0] for e in events) == [1, 2], events
        assert all(e[1] == 2 for e in events), events
        json.dumps(r)


# ------------------------------------------------------------------------- LK

def _lk_math(stats):
    labels = {1: "ok", 0: "already", -2: "skip", -1: "fail"}
    counts = {"ok": 0, "already": 0, "skip": 0, "fail": 0}
    for hit in stats["hits"]:
        counts[hit["result"]] += 1
        assert labels[hit["code"]] == hit["result"], hit
    return counts


def _lk_container(entries, total):
    """按 MTK 分区头布局合成一张 MTK 容器镜像（同 MTKFlasher test_lk_patch）。"""
    from lk_patch import lk_universal_patch as lk

    img = bytearray(total)
    for name, off, size in entries:
        struct.pack_into("<I", img, off, lk.MTK_MAGIC)
        struct.pack_into("<I", img, off + 4, size & 0xFFFFFFFF)
        struct.pack_into("<I", img, off + 0x48, size >> 32)
        struct.pack_into("<I", img, off + 0x34, 0x200)
        raw = name.encode("utf-8")
        img[off + 8:off + 8 + len(raw)] = raw
    return img


def test_lk_junk_graceful_failure():
    with _tempdir() as td:
        junk = os.path.join(td, "junk.img")
        with open(junk, "wb") as f:
            f.write(b"\x00" * 4096)

        r = offline.lk_analyze(junk)
        assert r["ok"] is False and r["rc"] == 1, r
        assert r["hits"], "stats_out 应当带回失败/跳过明细"
        for h in r["hits"]:
            assert set(h) == {"name", "desc", "at", "result", "code"}, h
            assert isinstance(h["name"], str) and isinstance(h["desc"], str), h
            assert isinstance(h["at"], int), h
            assert h["result"] in ("ok", "already", "skip", "fail"), h
            assert isinstance(h["code"], int), h
        assert set(r["stats"]) == {"ok", "already", "skip", "fail"}, r["stats"]
        assert r["stats"]["ok"] == 0, r["stats"]
        assert _lk_math(r) == r["stats"], (r["hits"], r["stats"])
        assert "修补报告" in r["text"] and "未找到" in r["text"], r["text"][:200]
        assert r.get("error"), r
        assert not os.path.exists(os.path.join(td, "junk_patched.img")), "analyze 不能落盘"
        assert sorted(os.listdir(td)) == ["junk.img"], os.listdir(td)
        json.dumps(r)

        p = offline.lk_patch(junk)
        assert p["ok"] is False and p["rc"] == 1, p
        assert p["out"] == "", p
        assert p["stats"] == r["stats"], (p["stats"], r["stats"])
        assert p["hits"] == r["hits"], "同一垃圾镜像的 stats 应一致"
        assert p["text"], p
        assert not os.path.exists(os.path.join(td, "junk_patched.img"))
        assert sorted(os.listdir(td)) == ["junk.img"], os.listdir(td)
        json.dumps(p)

        # 显式 out_path 但无命中：同样不能产出文件、out 为空串
        explicit = os.path.join(td, "custom_out.img")
        p2 = offline.lk_patch(junk, out_path=explicit)
        assert p2["ok"] is False and p2["out"] == "", p2
        assert not os.path.exists(explicit), "无命中不应写 out_path"


def test_lk_synthetic_mtk_container():
    with _tempdir() as td:
        img = _lk_container([("lk", 0x0, 0xE00), ("bl2_ext", 0x1000, 0xC00)],
                            0x2000)
        path = os.path.join(td, "mtk_container.img")
        with open(path, "wb") as f:
            f.write(img)

        r = offline.lk_analyze(path)
        # 容器被识别（不是当成裸镜像），但代码全 0 → 无命中。
        assert "[分区识别] MTK 容器" in r["text"], r["text"][:200]
        assert "offset 0x200" in r["text"].replace("偏移", "offset"), r["text"][:300]
        assert "lk:" in r["text"] and "bl2_ext:" in r["text"], r["text"][:300]
        assert r["ok"] is False and r["rc"] == 1, r
        assert r["stats"]["ok"] == 0, r["stats"]
        assert sorted(os.listdir(td)) == ["mtk_container.img"], os.listdir(td)


def _real_lk_path():
    for env in ("MTKDL_TEST_LK", "MTKFLASHER_LK"):
        p = os.environ.get(env, "")
        if p and os.path.isfile(p):
            return p
    return ""


def test_lk_real_image_optional():
    src = _real_lk_path()
    if not src:
        _skip("未设置 MTKDL_TEST_LK/MTKFLASHER_LK，跳过真实 lk.img 端到端")
        return

    with _tempdir() as td:
        lk_img = os.path.join(td, "lk.img")
        shutil.copyfile(src, lk_img)
        original = open(lk_img, "rb").read()
        before = len(original)

        # 1) 分析：有命中，且不写默认的 *_patched.img
        raw_out = os.path.join(td, "lk_patched.img")
        r = offline.lk_analyze(lk_img)
        assert r["ok"] is True and r["rc"] == 0, r
        assert r["hits"] and r["stats"]["ok"] > 0, r["stats"]
        assert _lk_math(r) == r["stats"], (r["hits"], r["stats"])
        assert "dry-run" in r["text"], r["text"][-300:]
        assert not os.path.exists(raw_out), "analyze 不得产出文件"
        json.dumps(r)

        # 2) 默认 out_path：<输入>_patched.img
        p = offline.lk_patch(lk_img)
        assert p["ok"] is True and p["rc"] == 0, p
        assert os.path.normcase(p["out"]) == os.path.normcase(os.path.abspath(raw_out)), p
        assert os.path.isfile(p["out"]), p
        patched = open(p["out"], "rb").read()
        assert len(patched) == before, (len(patched), before)
        assert patched != original, "patch 后镜像应发生变化"
        assert p["stats"]["ok"] > 0, p["stats"]
        assert _lk_math(p) == p["stats"], (p["hits"], p["stats"])
        json.dumps(p)

        # 3) 产物再分析：已存在 → rc=1, ok=0, already>0（幂等）
        r2 = offline.lk_analyze(p["out"])
        assert r2["ok"] is False and r2["rc"] == 1, r2
        assert r2["stats"]["ok"] == 0 and r2["stats"]["already"] > 0, r2["stats"]
        json.dumps(r2)

        # 4) 显式 out_path + cats=1（只做类别 1）透传
        custom_dir = os.path.join(td, "custom")
        os.makedirs(custom_dir)
        custom = os.path.join(custom_dir, "lk_custom.img")
        p2 = offline.lk_patch(lk_img, cats=1, out_path=custom)
        assert p2["ok"] is True and p2["rc"] == 0, p2
        assert os.path.normcase(p2["out"]) == os.path.normcase(os.path.abspath(custom)), p2
        assert os.path.isfile(custom)
        assert os.path.getsize(custom) == before
        assert sum(p2["stats"].values()) <= sum(p["stats"].values()), \
            (p2["stats"], p["stats"])


# ---------------------------------------------------------------------- super

def _lpmake_exe():
    if os.name == "nt":
        return os.path.join(VENDOR, "oplus_super_packer", "partition_tools", "lpmake.exe")
    return os.path.join(VENDOR, "oplus_super_packer", "partition_tools_linux", "lpmake")


def _build_tiny_super_with_lpmake(td):
    """用 vendored lpmake 造一个 4 MiB 的合法 super.img（1 个 4 KiB 逻辑分区）。"""
    lpmake = _lpmake_exe()
    if not os.path.isfile(lpmake):
        _skip("vendored lpmake 不存在: %s" % lpmake)
        return None, None
    data = bytes((i * 29 + 11) % 256 for i in range(BLOCK))
    system = os.path.join(td, "system.img")
    with open(system, "wb") as f:
        f.write(data)
    super_img = os.path.join(td, "super.img")
    cmd = [lpmake,
           "--metadata-size", "65536", "--metadata-slots", "2",
           "--device", "super:4194304", "--group", "main:4194304",
           "--partition", "system:readonly:4096:main",
           "--image", "system=" + system,
           "--output", super_img]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as exc:
        _skip("无法运行 vendored lpmake: %s" % exc)
        return None, None
    if proc.returncode != 0 or not os.path.isfile(super_img):
        out = (proc.stdout or b"").decode("utf-8", "replace")
        raise AssertionError("lpmake 失败 rc=%s: %s" % (proc.returncode, out[-1000:]))
    return super_img, data


def test_super_parse_extract():
    with _tempdir() as td:
        # 坏文件 / 缺文件：一律 None，不抛异常
        garbage = os.path.join(td, "garbage.bin")
        with open(garbage, "wb") as f:
            f.write(b"\x00" * 16384 + b"not a super image")
        missing = os.path.join(td, "nope.img")
        assert offline.super_parse(garbage) is None
        assert offline.super_parse(missing) is None
        assert offline.super_extract(garbage, os.path.join(td, "g_out")) is None
        assert offline.super_extract(missing, os.path.join(td, "m_out")) is None

        super_img, data = _build_tiny_super_with_lpmake(td)
        if super_img is None:
            return

        info = offline.super_parse(super_img)
        assert info is not None, "lpmake 生成的 super.img 应能被解析"
        assert info["logical_block_size"] == 4096, info
        assert info["groups"] == ["default", "main"], info["groups"]
        assert len(info["partitions"]) == 1, info["partitions"]
        part = info["partitions"][0]
        assert part["name"] == "system", part
        assert part["size"] == BLOCK and part["sectors"] == 8, part
        assert part["group"] == "main" and part["extents"], part
        json.dumps(info)

        outdir = os.path.join(td, "extracted")
        events = []
        r = offline.super_extract(super_img, outdir,
                                  progress=lambda i, total, name: events.append((i, total, name)))
        assert r is not None and r["ok"] is True, r
        assert r["out"] == outdir, r
        _check_extracted(r["files"], {"system": data}, outdir)
        assert events == [(0, 1, "system")], events
        json.dumps(r)

        # server 从设备读 super 时只读前 64 KiB metadata（_read_super_lp）——也要能解析。
        head = os.path.join(td, "super_head_64k.bin")
        with open(super_img, "rb") as f:
            head_bytes = f.read(65536)
        with open(head, "wb") as f:
            f.write(head_bytes)
        head_info = offline.super_parse(head)
        assert head_info is not None, "64 KiB metadata 头应能解析"
        assert [p["name"] for p in head_info["partitions"]] == ["system"], head_info


def test_super_pack_roundtrip():
    av = offline.available()
    if not av.get("superpack"):
        _skip("superpack 不可用: %s" % av.get("details", ""))
        return
    if not os.path.isfile(_lpmake_exe()):
        _skip("vendored lpmake 不存在: %s" % _lpmake_exe())
        return

    with _tempdir() as td:
        fullota = os.path.join(td, "FULL_OTA")
        os.makedirs(fullota)
        data = bytes((i * 37 + 5) % 256 for i in range(BLOCK))
        with open(os.path.join(fullota, "system.img"), "wb") as f:
            f.write(data)

        # oplus_super_packer 的 FULL_OTA + super_def.json 模式（pack_mode 2）。
        defn = {
            "super_meta": {"path": "META/super_meta.raw", "size": 65536},
            "block_devices": [{"block_size": 4096, "size": 4194304,
                               "alignment": 1048576}],
            "groups": [{"name": "default", "maximum_size": 0},
                       {"name": "main_a", "maximum_size": 2097152}],
            "partitions": [{"name": "system_a", "group_name": "main_a",
                            "size": 4096, "path": "IMAGES/system.img"}],
        }
        def_path = os.path.join(td, "super_def.json")
        with open(def_path, "w", encoding="utf-8") as f:
            json.dump(defn, f)

        r = offline.super_pack(def_path, out_dir=fullota, fullota=fullota)
        assert r["ok"] is True and r["rc"] == 0, r
        expected = os.path.join(fullota, "super.img")
        assert os.path.isfile(expected), "应产出 %s" % expected
        assert os.path.normcase(r["out"]) == os.path.normcase(os.path.abspath(expected)), \
            (r["out"], expected)
        assert r["error"] == "", r
        assert "Super packing completed" in r["text"], r["text"][-500:]
        json.dumps(r)

        info = offline.super_parse(r["out"])
        assert info is not None, "合成出的 super.img 应可解析"
        names = [p["name"] for p in info["partitions"]]
        assert names == ["system_a"], names
        assert info["partitions"][0]["size"] == BLOCK, info["partitions"]
        exdir = os.path.join(td, "ex")
        ex = offline.super_extract(r["out"], exdir)
        assert ex is not None and ex["ok"] is True, ex
        _check_extracted(ex["files"], {"system_a": data}, exdir)

        # extra_args 透传（list 和字符串都支持）
        r2 = offline.super_pack(def_path, out_dir=fullota, fullota=fullota,
                                extra_args=["--no-vab", "--mslots", "2"])
        assert r2["ok"] is True and r2["rc"] == 0, r2
        assert r2["out"], r2
        r3 = offline.super_pack(def_path, out_dir=fullota, fullota=fullota,
                                extra_args="--no-vab --mslots 2")
        assert r3["ok"] is True and r3["rc"] == 0, r3
        assert os.path.isfile(r3["out"]), r3

        # 失败路径：即使 out_dir 里已有旧的 super.img，也不能把它当本次产物返回。
        bad_def = os.path.join(td, "bad_def.json")
        with open(bad_def, "w", encoding="utf-8") as f:
            f.write("not json")
        rf = offline.super_pack(bad_def, out_dir=fullota, fullota=fullota)
        assert rf["ok"] is False and rf["rc"] != 0, rf
        assert rf["out"] == "", rf
        assert rf["error"] and rf["text"], rf
        json.dumps(rf)


# ----------------------------------------------------------------------- main

TESTS = [
    test_available,
    test_payload_bin_roundtrip,
    test_payload_ota_zip,
    test_lk_junk_graceful_failure,
    test_lk_synthetic_mtk_container,
    test_lk_real_image_optional,
    test_super_parse_extract,
    test_super_pack_roundtrip,
]


def main():
    failed = []
    skipped = 0
    for fn in TESTS:
        skips_before = len(_SKIPS)
        try:
            fn()
        except Exception:  # noqa: BLE001
            failed.append(fn.__name__)
            print("FAIL " + fn.__name__)
            traceback.print_exc()
        else:
            if len(_SKIPS) > skips_before:
                skipped += 1
                print("SKIP " + fn.__name__ + " :: " + _SKIPS[-1])
            else:
                print("PASS " + fn.__name__)
    passed = len(TESTS) - len(failed) - skipped
    print("\n%d passed, %d skipped, %d failed (of %d)"
          % (passed, skipped, len(failed), len(TESTS)))
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
