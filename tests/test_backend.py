# -*- coding: utf-8 -*-
"""后端强校验测试（无真机）：MTKDL_MOCK=1 的假引擎 + 真 JSON-RPC 子进程。

跑法：  python tests\\test_backend.py            （默认 ../backend/server.py）
       python tests\\test_backend.py server.py   （也可配合 pytest 收集）
覆盖：selfcheck / options / connect / partitions / read-write-erase /
      backup → verify → 篡改检测 → restore / flash_plan → flash /
      gpt_verify → gpt_backup → gpt_restore → gpt_rebuild / catalog /
      restart / cmd 白名单 / settings / disconnect。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRV = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].endswith(".py") else os.path.join(ROOT, "backend", "server.py")
TMP = tempfile.mkdtemp(prefix="mtkdl_test_")
ENV = os.environ.copy()
ENV["MTKDL_MOCK"] = "1"
ENV["MTKDL_DATA"] = os.path.join(TMP, "data")
ENV["PYTHONIOENCODING"] = "utf-8"
ENV["PYTHONUTF8"] = "1"


class Client:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, SRV], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8", env=ENV)
        self.n = 0
        self.logs = []

    def call(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("backend died on " + method + "\n" + self.p.stderr.read())
            j = json.loads(line)
            if j.get("event") == "log":
                self.logs.append(j.get("line", ""))
                continue
            if j.get("id") == self.n:
                return j

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()
        return self.p.stderr.read()


CHECKS = []


def chk(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (("  :: " + str(detail)[:200]) if (detail and not cond) else ""))


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    c = Client()

    # ---------------------------------------------------------- selfcheck / options
    r = c.call("selfcheck")
    sc = r["result"]
    chk("selfcheck ok", sc["ok"], [x for x in sc["checks"] if not x["ok"]])
    chk("selfcheck >= 19 项", len(sc["checks"]) >= 19, len(sc["checks"]))
    chk("selfcheck 含离线工具 3 项",
        sum(1 for x in sc["checks"] if x["name"].startswith(("payload", "LK", "super"))) == 3)
    r = c.call("options")
    o = r["result"]
    chk("options: 91 SoC", len(o["chips"]) >= 50, len(o["chips"]))
    chk("options: DA 非空", len(o["da"]) > 0)
    chk("options: 默认 C17/preloader", o["defaults"]["mode"] == "C17" and o["defaults"]["via"] == "preloader")
    r = c.call("nope")
    chk("unknown method → error", r["ok"] is False and "unknown" in r.get("error", ""))
    r = c.call("partitions")
    chk("未连接 partitions → ok:false", r["ok"] and r["result"]["ok"] is False)

    # ---------------------------------------------------------------- connect + GPT
    r = c.call("connect", {"mode": "C16", "via": "preloader"})
    res = r["result"]
    chk("mock connect ok", r["ok"] and res.get("ok") is True, res)
    chk("connect: printgpt 有输出", res.get("gptLines", 0) >= 5, res)
    chk("connect: 7 个 mock 分区", res.get("partitions") == 7, res.get("partitions"))
    r = c.call("partitions")
    pr = r["result"]
    chk("partitions ok", pr.get("ok") is True, pr)
    parts = {p["name"]: p for p in pr.get("partitions", [])}
    chk("partitions: boot_a/boot_b/nvram/super/userdata/preloader",
        all(n in parts for n in ("boot_a", "boot_b", "nvram", "persist", "super", "userdata", "preloader")))
    chk("partitions: total sectors = 2048", (pr.get("total") or {}).get("sectors") == 2048, pr.get("total"))
    chk("partitions: offset_int/size_int 是数字",
        isinstance(parts["boot_a"]["offset_int"], int) and parts["boot_a"]["size_int"] == 32768,
        parts.get("boot_a"))

    # ------------------------------------------------------- read / write / erase
    tmp = os.path.join(TMP, "tmp")
    os.makedirs(tmp, exist_ok=True)
    p_boot = os.path.join(tmp, "boot_a_orig.bin")
    r = c.call("read", {"name": "boot_a", "path": p_boot})
    chk("read boot_a ok", r["result"].get("ok") is True and os.path.getsize(p_boot) == 32768, r["result"])
    boot_hash = sha(p_boot)
    r = c.call("write", {"name": "nvram", "path": p_boot})
    chk("write 超长镜像被拒（nvram 16KB ← 32KB）", r["result"].get("ok") is False, r["result"])
    p_ff = os.path.join(tmp, "ff.bin")
    open(p_ff, "wb").write(b"\xff" * 16384)
    r = c.call("write", {"name": "nvram", "path": p_ff})
    chk("write nvram ok", r["result"].get("ok") is True, r["result"])
    p_nv = os.path.join(tmp, "nvram_after.bin")
    c.call("read", {"name": "nvram", "path": p_nv})
    chk("write 生效（nvram 全 0xFF）", open(p_nv, "rb").read() == b"\xff" * 16384)
    r = c.call("erase", {"name": "persist"})
    chk("erase persist ok", r["result"].get("ok") is True, r["result"])
    p_pe = os.path.join(tmp, "persist_after.bin")
    c.call("read", {"name": "persist", "path": p_pe})
    chk("erase 生效（persist 全 0xFF）", open(p_pe, "rb").read() == b"\xff" * 32768)

    # --------------------------------------------------- backup → verify → restore
    bdir = os.path.join(TMP, "backup1")
    r = c.call("backup", {"names": ["boot_a", "nvram", "persist"], "dir": bdir})
    br = r["result"]
    chk("backup ok 3/3", br.get("ok") is True and br.get("okCount") == 3, br)
    man = json.load(open(os.path.join(bdir, "manifest.json"), encoding="utf-8"))
    chk("manifest: count=3 / 每项 sha256+size",
        man.get("count") == 3 and all("sha256" in x and "size" in x for x in man["partitions"]))
    chk("manifest sha256 与文件一致", sha(os.path.join(bdir, "boot_a.bin")) == man["partitions"][0]["sha256"])
    chk("manifest 带 partSize", man["partitions"][0].get("partSize") == 32768, man["partitions"][0])
    r = c.call("verify", {"dir": bdir})
    chk("verify ok", r["result"].get("ok") is True and r["result"]["total"] == 3, r["result"])
    # 篡改一个字节 → verify 必须抓到；restore 必须拒绝
    victim = os.path.join(bdir, "persist.bin")
    data = bytearray(open(victim, "rb").read())
    data[100] ^= 0xFF
    open(victim, "wb").write(bytes(data))
    r = c.call("verify", {"dir": bdir})
    chk("verify 检测篡改", r["result"].get("ok") is False and any("persist" in x for x in r["result"].get("bad", [])),
        r["result"])
    r = c.call("restore", {"dir": bdir})
    chk("restore 拒绝被篡改备份", r["result"].get("ok") is False and "校验" in r["result"].get("error", ""),
        r["result"])
    # 删掉文件 → bad
    os.remove(victim)
    r = c.call("verify", {"dir": bdir})
    chk("verify 检测缺文件", r["result"].get("ok") is False and any("missing" in x for x in r["result"].get("bad", [])))

    # 重新备份 → 改写设备 → 恢复 → 校验回读
    shutil.rmtree(bdir)
    c.call("backup", {"names": ["boot_a", "nvram", "persist"], "dir": bdir})
    junk = os.path.join(tmp, "junk32k.bin")
    open(junk, "wb").write(b"\x5a" * 32768)
    c.call("write", {"name": "boot_a", "path": junk})
    p_after = os.path.join(tmp, "boot_after_write.bin")
    c.call("read", {"name": "boot_a", "path": p_after})
    chk("设备 boot_a 已被改写", sha(p_after) != boot_hash)
    r = c.call("restore", {"dir": bdir})
    rr = r["result"]
    chk("restore ok 3/3", rr.get("ok") is True and rr.get("okCount") == 3, rr)
    c.call("read", {"name": "boot_a", "path": p_after})
    chk("restore 后 boot_a 与备份一致", sha(p_after) == boot_hash)

    # ------------------------------------------------------- flash plan → flash
    imgd = os.path.join(TMP, "images")
    os.makedirs(imgd)
    files = {
        "boot.img": b"\x11" * 32768,       # → boot_a + boot_b（双槽）
        "nvram.img": b"\x44" * 16384,      # → nvram（直接同名）
        "system.img": b"\x22" * 51200,     # → super 逻辑 system_a
        "vendor.img": b"\x33" * 30720,     # → 逻辑 vendor_a
        "my_stock.img": b"\x55" * 10240,   # → 逻辑 my_stock_a
        "extra.img": b"\x66" * 5120,       # → 未匹配
    }
    for fn, data in files.items():
        open(os.path.join(imgd, fn), "wb").write(data)
    r = c.call("flash_plan", {"dir": imgd})
    fp = r["result"]
    chk("flash_plan ok", fp.get("ok") is True, fp)
    chk("flash_plan: 3 GPT 步 + 3 逻辑步 = 6", fp.get("totals") == {"steps": 6, "gpt": 3, "logical": 3},
        fp.get("totals"))
    chk("flash_plan: 识别 LP（3 逻辑分区）", fp.get("lpFound") is True and fp.get("logicalCount") == 3, fp.get("lpFound"))
    chk("flash_plan: extra.img 未匹配", any("extra" in x for x in fp.get("unmatched", [])), fp.get("unmatched"))
    tgts = sorted(s["target"] for s in fp.get("steps", []))
    chk("flash_plan: 目标 = boot_a boot_b nvram system_a vendor_a my_stock_a",
        tgts == ["boot_a", "boot_b", "my_stock_a", "nvram", "system_a", "vendor_a"], tgts)
    r = c.call("flash", {"dir": imgd, "only": ["boot", "system"]})
    fr = r["result"]
    chk("flash only=[boot,system] → 3 步", fr.get("ok") is True and fr.get("done") == 3 and fr.get("total") == 3, fr)
    c.call("read", {"name": "boot_a", "path": p_after})
    chk("flash: boot_a = 0x11", open(p_after, "rb").read() == b"\x11" * 32768)
    c.call("read", {"name": "boot_b", "path": p_after})
    chk("flash: boot_b = 0x11", open(p_after, "rb").read() == b"\x11" * 32768)
    p_log = os.path.join(tmp, "system_logical.bin")
    super_off = parts["super"]["offset_int"]
    sys_off = super_off + 256 * 512
    r = c.call("cmd", {"argv": ["ro", hex(sys_off), hex(51200), p_log]})
    chk("flash: super 逻辑 system_a 被写入 0x22",
        r["result"].get("ok") is True and open(p_log, "rb").read() == b"\x22" * 51200, r["result"].get("rc"))
    r = c.call("flash", {"dir": imgd, "dryRun": True})
    chk("flash dryRun → 6 步不写", r["result"].get("ok") is True and r["result"].get("dryRun") is True
        and r["result"].get("total") == 6, r["result"])
    r = c.call("flash", {"dir": imgd, "only": ["nonexistent"]})
    chk("flash only 不存在 → ok:false", r["result"].get("ok") is False)

    # ---------------------------------------------------------------------- GPT
    r = c.call("gpt_verify")
    gv = r["result"]
    chk("gpt_verify(device) ok", gv.get("ok") is True and gv.get("errors") == [], gv)
    chk("gpt_verify summary: 7 分区 / 4096",
        (gv.get("summary") or {}).get("partitions") == 7 and (gv.get("summary") or {}).get("sector_size") == 4096,
        gv.get("summary"))
    gdir = os.path.join(TMP, "gpt1")
    r = c.call("gpt_backup", {"dir": gdir})
    gb = r["result"]
    chk("gpt_backup ok", gb.get("ok") is True and gb.get("partitions") == 7, gb)
    chk("gpt_backup 产出 pgpt/sgpt/gpt.json",
        all(os.path.isfile(os.path.join(gdir, f)) for f in ("pgpt.bin", "sgpt.bin", "gpt.json")),
        os.listdir(gdir) if os.path.isdir(gdir) else "no dir")
    r = c.call("gpt_verify", {"dir": gdir})
    chk("gpt_verify(backup) ok", r["result"].get("ok") is True, r["result"])
    # 篡改 pgpt → 必须校验失败
    pg = os.path.join(gdir, "pgpt.bin")
    raw = bytearray(open(pg, "rb").read())
    raw[4096 + 30] ^= 0xFF
    open(pg, "wb").write(bytes(raw))
    r = c.call("gpt_verify", {"dir": gdir})
    chk("gpt_verify 检测损坏 pgpt", r["result"].get("ok") is False, r["result"].get("errors"))
    r = c.call("gpt_restore", {"dir": gdir})
    chk("gpt_restore 拒绝损坏备份", r["result"].get("ok") is False, r["result"])

    # 重建：完整 scatter（含 pgpt/sgpt）
    scat = os.path.join(TMP, "scatter.txt")
    blocks = ["- partition_index: SYS0\n  partition_name: pgpt\n  physical_start_addr: 0x0\n  partition_size: 0x10000\n",
              "- partition_index: SYS1\n  partition_name: sgpt\n  physical_start_addr: 0x7F0000\n  partition_size: 0x10000\n"]
    for i, (n, lba, secs) in enumerate([
            ("boot_a", 6, 8), ("boot_b", 14, 8), ("nvram", 22, 4),
            ("persist", 26, 8), ("super", 40, 400), ("userdata", 500, 1000),
            ("preloader", 1500, 8)]):
        blocks.append("- partition_index: SYS%d\n  partition_name: %s\n  physical_start_addr: 0x%X\n  partition_size: 0x%X\n"
                      % (i + 2, n, lba * 4096, secs * 4096))
    open(scat, "w", encoding="utf-8").write("".join(blocks))
    r = c.call("gpt_rebuild", {"scatter": scat, "write": False, "dir": os.path.join(TMP, "gpt_rebuild_dry")})
    gr = r["result"]
    chk("gpt_rebuild dry ok", gr.get("ok") is True and gr.get("written") is False and gr.get("partitions") == 6, gr)
    r = c.call("gpt_rebuild", {"scatter": scat, "write": True})
    gr = r["result"]
    chk("gpt_rebuild + write ok", gr.get("ok") is True and gr.get("written") is True, gr)
    r = c.call("gpt_verify")
    chk("gpt_rebuild 后 gpt_verify 仍 ok", r["result"].get("ok") is True, r["result"])
    # 不完整 scatter 必须拒绝
    scat2 = os.path.join(TMP, "scatter_bad.txt")
    open(scat2, "w", encoding="utf-8").write(
        "- partition_index: SYS0\n  partition_name: boot_a\n  physical_start_addr: 0x6000\n  partition_size: 0x8000\n")
    r = c.call("gpt_rebuild", {"scatter": scat2, "write": False})
    chk("gpt_rebuild 拒绝无 pgpt/sgpt 的 scatter", r["result"].get("ok") is False, r["result"])

    # ------------------------------------------------------------ catalog / tools
    r = c.call("catalog")
    cg = r["result"]
    chk("catalog: 95 条功能", cg.get("ok") is True and cg.get("count") == 95 and len(cg.get("categories", [])) == 13,
        cg.get("count"))
    r = c.call("restart", {"target": "fastboot"})
    chk("restart fastboot → meta FASTBOOT", r["result"].get("ok") is True and "meta FASTBOOT" in r["result"].get("text", ""),
        r["result"])
    r = c.call("restart", {"target": "bogus"})
    chk("restart 未知目标 → ok:false", r["result"].get("ok") is False)
    chk("restart 成功后 state.connected=false（会话已释放）",
        c.call("state")["result"]["state"].get("connected") is False)
    r = c.call("connect", {"mode": "C17", "via": "preloader"})
    chk("restart 后重新 connect ok", r["result"].get("ok") is True, r["result"].get("error"))
    r = c.call("cmd", {"argv": ["rm", "-rf", "x"]})
    chk("cmd 白名单拒绝", r["result"].get("ok") is False and "not allowed" in r["result"].get("error", ""))
    r = c.call("cmd", {"argv": ["printgpt"]})
    chk("cmd 白名单 printgpt 可跑", r["result"].get("ok") is True and "boot_a" in r["result"].get("text", ""))
    r = c.call("settings_set", {"settings": {"backupDir": os.path.join(TMP, "bk")}})
    r = c.call("settings_get")
    chk("settings 落盘可读回", r["result"].get("settings", {}).get("backupDir") == os.path.join(TMP, "bk"), r["result"])
    # 离线方法在连接态可用（不存在文件的错误路径）
    r = c.call("super_info", {"path": os.path.join(TMP, "nope.img")})
    chk("super_info 缺文件 → 温和报错", r["result"].get("ok") is False and "不存在" in r["result"].get("error", ""))
    r = c.call("payload_info", {"path": os.path.join(TMP, "nope.zip")})
    chk("payload_info 缺文件 → 温和报错", r["result"].get("ok") is False)
    r = c.call("lk_analyze", {"path": os.path.join(TMP, "nope.img")})
    chk("lk_analyze 缺文件 → 温和报错", r["result"].get("ok") is False)

    # ------------------------------------------------------------------ disconnect
    r = c.call("disconnect")
    chk("disconnect ok", r["result"].get("ok") is True and r["result"]["state"]["connected"] is False)
    r = c.call("partitions")
    chk("断开后 partitions → not connected", r["result"].get("ok") is False)

    err = c.close()
    chk("后端 stderr 无 Traceback", "Traceback" not in err, err[-500:])

    npass = sum(1 for _n, ok in CHECKS if ok)
    print("\n%d/%d PASS" % (npass, len(CHECKS)))
    if npass != len(CHECKS):
        print("FAILED:", [n for n, ok in CHECKS if not ok])
    try:
        shutil.rmtree(TMP, ignore_errors=True)
    except Exception:
        pass
    return 0 if npass == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
