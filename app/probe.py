#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实连接测试（命令行）：等设备 → 跑 engine/mtk.py printgpt → 抓输出/解析 GPT。

用法:
  python app/probe.py --mode C16 --via preloader --wait 600
  python app/probe.py --mode C17 --via preloader --wait 600
  python app/probe.py --mode C16 --via brom --auth <file> --wait 600
"""
import argparse
import os
import sys
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import python_pin  # noqa: E402

_rc = python_pin.enforce(os.path.abspath(__file__))
if _rc is not None:
    sys.exit(_rc)

from backend import engine_runner  # noqa: E402
from backend.paths import DEFAULT_DA, DEFAULT_AUTH, PROJECT_DIR  # noqa: E402


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="C16", choices=["C16", "C17"])
    ap.add_argument("--via", default="preloader", choices=["preloader", "brom"])
    ap.add_argument("--port", default=None, help="COM 口号（如 COM3）；不填 = WinUSB/USB 直连")
    ap.add_argument("--wait", type=float, default=0, help="等设备出现的秒数；0 = 立刻尝试")
    ap.add_argument("--timeout", type=float, default=120, help="单次尝试总超时（秒）")
    ap.add_argument("--idle", type=float, default=18, help="多少秒没新输出就认为卡死")
    ap.add_argument("--no-fallback", action="store_true", help="C16 卡住时不要自动回退 --skipmeid")
    ap.add_argument("--skipmeid", action="store_true", help="C16 也强制跳过 0xE1（上一轮实测：C16 的 0xE1 会 Pipe error 掉线）")
    ap.add_argument("--stackdump", action="store_true", help="每 10s dump 线程栈（排查卡死位置）")
    args = ap.parse_args()
    if args.stackdump:
        os.environ["MTKDL_STACKDUMP"] = "1"

    run_mode = args.mode
    mode_note = ""
    if args.mode == "C16" and args.skipmeid:
        run_mode = "C17"          # 同一个行为：带 --skipmeid
        mode_note = " + skipmeid（强制跳过 0xE1）"

    print("=" * 78)
    print("MTK DeepLoader 真实连接测试")
    print("  python :", sys.version.split()[0], "|", sys.executable)
    print("  engine :", engine_runner.MTK_PY)
    print("  DA     :", DEFAULT_DA, os.path.exists(DEFAULT_DA),
          ("%.0f KB" % (os.path.getsize(DEFAULT_DA) / 1024) if os.path.exists(DEFAULT_DA) else ""))
    print("  auth   :", DEFAULT_AUTH, os.path.exists(DEFAULT_AUTH))
    print("  mode   :", args.mode + mode_note, "| via:", args.via, "| port:", args.port or "USB/WinUSB")
    print("=" * 78)

    if not os.path.exists(DEFAULT_DA):
        print("DA 文件不存在，退出")
        return 2

    port_use = args.port

    def _pick_from_scan(scan):
        """COM / USB 同时扫；哪个先检测到走哪个；同一次都出现则 COM 优先（旧版 auto 逻辑）。"""
        usb = scan.get("usb") or []
        com = scan.get("com") or []
        if not usb and not com:
            return None, None
        if com:
            return com[0]["device"], "COM"
        return "", "USB"

    if args.wait > 0:
        print("等待 MTK 设备出现（最长 %ss）… COM 口与 USB 口同时检测，哪个先出现就走哪个" % int(args.wait))
        t0 = time.time()
        last_note = t0
        found = False
        while time.time() - t0 < args.wait:
            scan = engine_runner.scan_devices()
            if engine_runner.has_mtk_device(scan):
                print("\n发现设备:")
                for u in scan.get("usb", []):
                    print("   USB:", u["raw"])
                for c in scan.get("com", []):
                    print("   COM:", c["device"], "|", c["desc"])
                if port_use is None:
                    p, kind = _pick_from_scan(scan)
                    port_use = p
                    print("   → 采用 %s 通道%s" % (kind, ("（" + p + "）") if p else "（WinUSB）"))
                found = True
                break
            now = time.time()
            if now - last_note > 10:
                print("  …仍在等待（%ds）" % int(now - t0), flush=True)
                last_note = now
            time.sleep(0.25)
        if not found:
            print("\n等待超时：没有发现 MTK 设备。")
            scan = engine_runner.scan_devices()
            print("当前扫描:", engine_runner.describe_devices(scan))
            return 3
    else:
        scan = engine_runner.scan_devices()
        print("当前扫描:", engine_runner.describe_devices(scan))
        if port_use is None:
            p, kind = _pick_from_scan(scan)
            if kind:
                port_use = p
                print("   → 采用 %s 通道%s" % (kind, ("（" + p + "）") if p else "（WinUSB）"))

    logdir = os.path.join(PROJECT_DIR, "_ai-workspace", "logs")
    os.makedirs(logdir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(logdir, "connect_%s_%s_%s.log" % (stamp, args.mode, args.via))
    print("日志:", log_path)
    print("-" * 78)

    res = engine_runner.run_printgpt(
        mode=run_mode, via=args.via, port=port_use,
        timeout=args.timeout, idle_timeout=args.idle,
        echo=True, log_path=log_path,
        allow_skipmeid_fallback=not args.no_fallback,
    )

    print("-" * 78)
    print("尝试记录:")
    for a in res["attempts"]:
        print("  ", a)
    gpt = res.get("gpt") or {}
    parts = gpt.get("partitions") or []
    total = gpt.get("total")
    if res["ok"]:
        print("✅ 握手/读取成功：%d 个分区" % len(parts))
        if total:
            print("   磁盘: %s (%d 扇区)" % (total.get("disk"), total.get("sectors")))
        for p in parts[:25]:
            print("   %-22s %-14s %-10s %s" % (p["name"], p["offset"], p["size"], p["type"]))
        if len(parts) > 25:
            print("   … 还有 %d 个" % (len(parts) - 25))
        import json
        gp = os.path.join(logdir, "gpt_%s.json" % stamp)
        with open(gp, "w", encoding="utf-8") as f:
            json.dump(gpt, f, ensure_ascii=False, indent=1)
        print("GPT JSON:", gp)
        print("日志:", log_path)
        return 0
    else:
        print("❌ 失败（没拿到分区表）。详细看日志:", log_path)
        return 1


if __name__ == "__main__":
    sys.exit(main())
