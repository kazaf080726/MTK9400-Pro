#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTK DeepLoader Next · v15 液态玻璃 Web UI 全流程测试（Playwright + mock 后端 + fixtures）。

真实点击 12 页：连接 / 分区读写擦 / 备份+校验+恢复 / images 计划+刷入 / GPT 校验+备份+
恢复+重建 / super 解包+合成 / payload 解包 / LK 分析+修补 / 工具（重启·vbmeta·seccfg·
RPMB·Preloader·ro·wo·cmd）/ 功能大全搜索 / 主题 / 日志复制导出 / 断开。

用法：
  python tests\test_webui.py [--root <项目或安装目录>] [--out <截图目录>]
需要 playwright（开发环境）；Chrome/Edge 任一已安装即可。
"""
import os, sys, subprocess, time, json, shutil, tempfile, argparse, hashlib

_DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ap = argparse.ArgumentParser()
_ap.add_argument("--root", default=_DEFAULT_ROOT)
_ap.add_argument("--out", default="")
_args = _ap.parse_args()
ROOT = os.path.abspath(_args.root)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

import test_deep
import test_offline

SHOTS = os.path.abspath(_args.out) if _args.out else os.path.join(tempfile.gettempdir(), "mtkdl_webui_shots")
os.makedirs(SHOTS, exist_ok=True)

tmp = tempfile.mkdtemp(prefix="mtkdl_pwflow_")
fix = os.path.join(tmp, "fix")
os.makedirs(fix, exist_ok=True)
real_lk = test_deep.find_real_lk()
print("tmp", tmp, "real_lk", bool(real_lk))
fx = test_deep.build_fixtures(fix, real_lk)
# UI 深测的 images（boot 32768×0x11, system 51200×0x22）
imgdir = os.path.join(fix, "ui_images")
os.makedirs(imgdir, exist_ok=True)
open(os.path.join(imgdir, "boot.img"), "wb").write(b"\x11" * 32768)
open(os.path.join(imgdir, "system.img"), "wb").write(b"\x22" * 51200)

# fix 28：GPT 工坊的完整 scatter（pgpt 0x6000 = 6 LBA / sgpt 0x5000 = 5 LBA @盘尾，与 mock 4096B 扇区盘一致）
_sc28 = ["- partition_index: SYS0\n  partition_name: pgpt\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x0\n  partition_size: 0x6000\n",
         "- partition_index: SYS1\n  partition_name: sgpt\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x7FB000\n  partition_size: 0x5000\n"]
_lay28 = [("boot_a", 6, 8), ("boot_b", 14, 8), ("nvram", 22, 4), ("persist", 26, 8),
          ("super", 40, 400), ("userdata", 500, 1000), ("preloader", 1500, 8)]
for _i, (_n, _lba, _secs) in enumerate(_lay28):
    _sc28.append("- partition_index: SYS%d\n  partition_name: %s\n  storage: HW_STORAGE_UFS\n  physical_start_addr: 0x%X\n  partition_size: 0x%X\n"
                 % (_i + 2, _n, _lba * 4096, _secs * 4096))
scatter28 = os.path.join(fix, "scatter28.txt")
open(scatter28, "w", encoding="utf-8").write("".join(_sc28))
# fix 28：payload 直刷 fixture（boot 可映射 boot_a/b；system 是 super 逻辑分区；userdata 危险；vendor_boot 无目标）
pf_payload = os.path.join(fix, "pf_payload.bin")
test_offline._build_payload(pf_payload, [("boot", test_offline.BOOT_DATA), ("system", b"\x33" * 4096),
                                         ("userdata", b"\x44" * 4096),
                                         ("vendor_boot", test_offline.VENDOR_BOOT_DATA)])
sup_flash_src = os.path.join(fix, "super_flash_4k.img")
open(sup_flash_src, "wb").write(b"\xAB" * 0x1000)

env = os.environ.copy()
env["MTKDL_MOCK"] = "1"
env["MTKDL_MOCK_BOOT_SIZE"] = "0x200000"   # fix 29：引导区 2MB（与默认 4MB 区分，验证 DA 上报值生效）
env["MTKDL_NO_ADB"] = "1"      # 测试用假 ADB 路由 / 不依赖本机真实手机；也避免启动 adb server
env["MTKDL_NO_FASTBOOT"] = "1"  # 不依赖本机真实 fastboot 设备（否则连接前 detect 会弹真机重启窗）
env["PYTHONUTF8"] = "1"
env["PYTHONIOENCODING"] = "utf-8"
env["MTKDL_DATA"] = os.path.join(tmp, "data")
cov = os.path.join(tmp, "coverage.json")
env["MTKDL_COVERAGE_FILE"] = cov
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "web_server.py"), "--port", "0"],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=ROOT, env=env)
port = None
for _ in range(200):
    ln = p.stdout.readline()
    if ln.startswith("PORT="):
        port = int(ln.split("=")[1]); break
print("port", port)
url = "http://127.0.0.1:%d/" % port

results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))
    print(("PASS " if cond else "FAIL ") + name + (("  :: " + str(detail)) if (detail and not cond) else ""))

errors = []
INIT = r"""
window.__hostQ = [];
window.__lastCopy = '';
window.__lastSaved = null;
window.__mtkdlHostMock = async (cmd, payload) => {
  if (cmd === 'pickFile' || cmd === 'pickFolder' || cmd === 'pickSave') {
    const p = window.__hostQ.shift();
    return p ? { ok: true, path: p } : { ok: false, error: 'no mock path queued' };
  }
  if (cmd === 'readText') {
    try { const t = await window.__pyReadText(payload.path); return { ok: true, text: t }; }
    catch (e) { return { ok: false, error: String(e) }; }
  }
  if (cmd === 'copy') { window.__lastCopy = payload.text || ''; return { ok: true }; }
  if (cmd === 'saveText') { window.__lastSaved = { name: payload.defaultName, text: payload.text || '' }; return { ok: true, path: 'MOCK/' + payload.defaultName }; }
  if (cmd === 'openPath') { window.__opened = payload.path; return { ok: true }; }
  return { ok: false, error: 'unknown ' + cmd };
};
"""

with sync_playwright() as pw:
    def _find_chrome():
        cands = [os.environ.get("MTKDL_CHROME", ""),
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
        for c in cands:
            if c and os.path.isfile(c):
                return c
        return ""
    chrome = _find_chrome()
    b = pw.chromium.launch(headless=True, executable_path=(chrome or None), args=["--force-color-profile=srgb"])
    page = b.new_page(viewport={"width": 1382, "height": 912}, device_scale_factor=1)
    page.on("console", lambda m: errors.append((m.type, m.text)) if m.type in ("error",) else None)
    page.on("pageerror", lambda e: errors.append(("pageerror", str(e))))
    page.add_init_script(INIT)
    page.expose_function("__pyReadText", lambda path: open(path, "r", encoding="utf-8", errors="replace").read())
    page.goto(url)
    page.wait_for_selector('html[data-ready="1"]', timeout=30000)
    page.wait_for_timeout(900)
    page.evaluate("window.__mtkdl.S._guideOff = true")     # 自动引导（7s 重检循环）在普通流程里关掉，专门用例再开

    # Progress 洪水合并：备份/读分区时引擎 300+ 行/秒 → WebView 100% 卡死（用户实测备份卡死）
    page.evaluate("""() => { for (let i = 0; i < 3000; i++) window.__mtkdl.streamLine('Progress: |###| ' + i + '% Read: (0x1/0x2), 20 MB/s'); }""")
    page.wait_for_timeout(600)
    flood = page.evaluate("""() => { const p = window.__mtkdl.Log.lines.filter(l => l.startsWith('Progress:')); return {n: p.length, last: p[p.length - 1] || ''}; }""")
    check("Progress 洪水合并：3000 行进流 → 200ms 只落最后 1 条（不再卡死）",
          flood["n"] <= 3 and "2999" in flood["last"], flood)

    def wait(expr, arg=None, timeout=25000):
        page.wait_for_function(expr, arg=arg, timeout=timeout)

    def logwait(s, timeout=25000):
        wait("s => window.__mtkdl.Log.lines.some(l => l.includes(s))", s, timeout)

    def nav(name, settle=650):
        page.click('.dk[data-p="%s"]' % name)
        page.wait_for_selector('.page.active[data-p="%s"]' % name, timeout=5000)
        page.wait_for_timeout(settle)

    def q(path):
        page.evaluate("p => window.__hostQ.push(p)", path)

    def shot(name):
        page.screenshot(path=os.path.join(SHOTS, name + ".png"))

    # ---------------- connect ----------------
    check("ready + selfcheck 19/19", "19/19" in page.inner_text("#cSelfCount"), page.inner_text("#cSelfCount"))
    page.click("#btnConnect")
    wait("() => document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=60000)
    wait("() => document.querySelectorAll('#partChips [data-part]').length === 7", timeout=20000)
    check("connect: 7 partitions in chips", True)
    check("connect: device info updated", "8.0 MB" in page.inner_text("#dvCap"), page.inner_text("#dvCap"))
    wait("() => document.querySelectorAll('#lpChips [data-lp]').length === 3", timeout=20000)
    check("connect: device_lp 3 logical partitions", True)
    page.wait_for_timeout(700)
    shot("01_connect_connected")

    # 刷新页面：后端会话还在 → boot 的 state 对账应恢复「已连接 + 分区表」
    page.reload()
    page.wait_for_selector('html[data-ready="1"]', timeout=30000)
    page.wait_for_timeout(800)
    page.evaluate("window.__mtkdl.S._guideOff = true")
    wait("() => document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=20000)
    wait("() => document.querySelectorAll('#partChips [data-part]').length === 7", timeout=20000)
    check("reload: state 对账 → UI 恢复已连接 + 7 分区", True)
    page.wait_for_timeout(600)
    shot("01b_reload_synced")

    # ---------------- parts ----------------
    nav("parts")
    page.fill("#partSearch", "boot")
    page.wait_for_timeout(300)
    n_boot = page.eval_on_selector_all("#partChips [data-part]", "els => els.length")
    check("parts: search boot → 2", n_boot == 2, n_boot)
    page.fill("#partSearch", "")
    page.wait_for_timeout(300)
    check("parts: clear → 7", page.eval_on_selector_all("#partChips [data-part]", "els => els.length") == 7)
    shot("02_parts")

    # read boot_a
    page.click('#partChips [data-part="boot_a"]')
    page.wait_for_timeout(500)
    rp = os.path.join(fix, "read_boot_a.bin")
    q(rp)
    page.click("#pdRead")
    for _ in range(100):
        if os.path.isfile(rp) and os.path.getsize(rp) > 0: break
        page.wait_for_timeout(100)
    check("parts: read boot_a 32768", os.path.isfile(rp) and os.path.getsize(rp) == 32768, os.path.getsize(rp) if os.path.isfile(rp) else -1)

    # write boot_a
    page.wait_for_timeout(500)
    page.click('#partChips [data-part="boot_a"]')
    page.wait_for_timeout(500)
    q(fx["write_boot"])
    page.click("#pdWrite")
    page.wait_for_timeout(600)
    page.click("#dlgOk")
    logwait("[write] ✓ boot_a")
    page.wait_for_timeout(700)
    check("parts: write boot_a logged", True)
    shot("03_parts_after_write")

    # readback boot_a
    page.click('#partChips [data-part="boot_a"]')
    page.wait_for_timeout(500)
    rb = os.path.join(fix, "readback_boot.bin")
    q(rb)
    page.click("#pdRead")
    for _ in range(100):
        if os.path.isfile(rb) and os.path.getsize(rb) == 32768: break
        page.wait_for_timeout(100)
    data = open(rb, "rb").read() if os.path.isfile(rb) else b""
    check("parts: readback boot_a all 0x77", len(data) == 32768 and data[0] == 0x77 and data[-1] == 0x77, len(data))

    # erase nvram + readback FF
    page.wait_for_timeout(500)
    page.click('#partChips [data-part="nvram"]')
    page.wait_for_timeout(500)
    page.click("#pdErase")
    page.wait_for_timeout(600)
    page.click("#dlgOk")
    logwait("[erase] ✓ nvram")
    page.wait_for_timeout(700)
    page.click('#partChips [data-part="nvram"]')
    page.wait_for_timeout(500)
    rb2 = os.path.join(fix, "readback_nvram.bin")
    q(rb2)
    page.click("#pdRead")
    for _ in range(100):
        if os.path.isfile(rb2) and os.path.getsize(rb2) > 0: break
        page.wait_for_timeout(100)
    d2 = open(rb2, "rb").read() if os.path.isfile(rb2) else b""
    check("parts: erase nvram → all 0xFF", len(d2) == 16384 and d2 == b"\xff" * 16384, len(d2))
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)

    # 失败时要看到真实原因（_run 只有 rc/text，errText 应回退到 text）
    page.click('#partChips [data-part="boot_a"]')
    page.wait_for_timeout(500)
    q(os.path.join(fix, "no_such_dir", "bad.bin"))
    page.click("#pdRead")
    page.wait_for_selector("#modal.on", timeout=8000)
    page.wait_for_timeout(900)
    mtext = page.inner_text("#modalBox")
    check("parts: 读失败弹窗带真实原因（不再只有「失败」）",
          "读取失败" in mtext and ("mock error" in mtext or "rc=" in mtext or "No such file" in mtext), mtext[:240])
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)

    # ---------------- fix 28：完整擦除（es 写零）/ 恢复出厂 / preloader 写入激活槽 / 槽检测 ----------------
    # 完整擦除 nvram（16KB / 4 扇区）→ 全 0x00（与快速擦除 0xFF 区分）
    page.click('#partChips [data-part="nvram"]')
    page.wait_for_timeout(500)
    page.click("#pdEraseFull")
    page.wait_for_timeout(600)
    page.click("#dlgOk")
    logwait("[erase·full] ✓ nvram")
    page.wait_for_timeout(700)
    rb3 = os.path.join(fix, "readback_nvram_full.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','nvram',p]})", rb3)
    for _ in range(60):
        if os.path.isfile(rb3) and os.path.getsize(rb3) == 16384: break
        page.wait_for_timeout(100)
    d3 = open(rb3, "rb").read() if os.path.isfile(rb3) else b""
    check("完整擦除（es 逐扇区写零）：nvram → 全 0x00（与快速 0xFF 不同）", d3 == b"\x00" * 16384, len(d3))
    page.wait_for_timeout(300)

    # preloader 写入引导区（手动 boot1，--parttype）→ 回读一致
    pre_img = os.path.join(fix, "preloader_test.bin")
    pdata = bytes((i * 13 + 7) % 256 for i in range(0x1234))
    open(pre_img, "wb").write(pdata)
    page.select_option("#partBootSel", "boot1")
    q(pre_img)
    page.click("#partWritePre")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(500)
    dlg_pre = page.inner_text("#modalBox")
    check("写入 preloader：确认框标明 boot1 / DA 上报的 2.0 MB 容量 / 变砖警告",
          "boot1" in dlg_pre and "2.0 MB" in dlg_pre and "DA 上报" in dlg_pre and "无法启动" in dlg_pre, dlg_pre[:240])
    page.click("#dlgOk")
    logwait("[preloader] ✓ 已写入 boot1")
    page.wait_for_timeout(500)
    pre_rd = os.path.join(fix, "preloader_boot1_rd.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['ro','0x0','0x1234',p,'--parttype','boot1']})", pre_rd)
    for _ in range(60):
        if os.path.isfile(pre_rd) and os.path.getsize(pre_rd) == len(pdata): break
        page.wait_for_timeout(100)
    check("preloader 写入 boot1 后回读一致（w preloader <img> --parttype boot1）",
          os.path.isfile(pre_rd) and open(pre_rd, "rb").read() == pdata)
    page.wait_for_timeout(400)

    # 检测当前槽：mock 没有 misc/para → 如实提示未识别，不自动瞎猜
    page.click("#partSlotDetect")
    page.wait_for_selector("#modal.on", timeout=6000)
    page.wait_for_timeout(500)
    slot_txt = page.inner_text("#modalBox")
    check("检测当前槽：misc/para 无标志时如实提示未识别（可手动选 boot1/boot2）",
          "未识别到激活槽" in slot_txt and "boot1" in slot_txt and "boot2" in slot_txt, slot_txt[:160])
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    check("激活槽标签回落到未检测（不残留错误槽位）",
          "未检测" in page.inner_text("#partSlotLabel"), page.inner_text("#partSlotLabel"))
    page.select_option("#partBootSel", "")

    # 恢复出厂设置：只列存在的数据分区（mock 只有 userdata），可勾选子集 → 快速擦 → 0xFF
    page.select_option("#partEraseMode", "quick")
    page.click("#partFactory")
    page.wait_for_selector("#dlgFacGo", timeout=8000)
    page.wait_for_timeout(500)
    fac_txt = page.inner_text("#modalBox")
    fac_names = page.eval_on_selector_all("input[data-facname]", "els => els.map(e => e.dataset.facname)")
    check("恢复出厂弹窗：只列 userdata / cache / metadata 中存在项（mock 只有 userdata）+ 可勾选子集 + 不碰 persist",
          fac_names == ["userdata"] and "绝不碰 persist" in fac_txt, (fac_names, fac_txt[:120]))
    page.click("#dlgFacGo")
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    logwait("[factory] ✓ 恢复出厂完成 1/1")
    page.wait_for_timeout(700)
    uf = os.path.join(fix, "userdata_after_factory.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','userdata',p]})", uf)
    for _ in range(100):
        if os.path.isfile(uf) and os.path.getsize(uf) == 1000 * 4096: break
        page.wait_for_timeout(100)
    ud = open(uf, "rb").read() if os.path.isfile(uf) else b""
    check("恢复出厂（快速）：userdata → 0xFF（4000KB）", len(ud) == 1000 * 4096 and set(ud) == {0xFF}, len(ud))
    page.select_option("#partEraseMode", "full")
    page.click("#partFactory")
    page.wait_for_selector("#dlgFacGo", timeout=8000)
    page.wait_for_timeout(400)
    page.click("#dlgFacGo")
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    logwait("[factory] ✓ 恢复出厂完成 1/1")
    page.wait_for_timeout(900)
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','userdata',p]})", uf)
    for _ in range(100):
        if os.path.isfile(uf) and os.path.getsize(uf) == 1000 * 4096: break
        page.wait_for_timeout(100)
    ud2 = open(uf, "rb").read() if os.path.isfile(uf) else b""
    check("恢复出厂（完整写零）：userdata → 全 0x00（4000KB）", len(ud2) == 1000 * 4096 and set(ud2) == {0x00}, len(ud2))
    page.select_option("#partEraseMode", "quick")
    shot("03b_parts_erase_factory_preloader")

    # ---------------- backup ----------------
    nav("backup")
    page.click("#bkAll")
    page.wait_for_timeout(600)
    n_ck = page.eval_on_selector_all("input[data-bkname]", "els => els.filter(e => e.checked).length")
    check("backup dialog: full excludes userdata → 6", n_ck == 6, n_ck)
    mdef = page.evaluate("""() => { const S = window.__mtkdl.S; const old = S.parts;
        S.parts = old.concat([{name:'metadata', size:'16.0 MB'}, {name:'userdata', size:'457 GB'}]);
        const s = window.__mtkdl.bkSelectedDefaults ? [...window.__mtkdl.bkSelectedDefaults('all')] : null;
        S.parts = old; return s; }""")
    check("全量默认不勾选 userdata / metadata（含 metadata 分区时）",
          mdef is not None and "metadata" not in mdef and "userdata" not in mdef and "boot_a" in mdef and len(mdef) == 6, mdef)
    page.click('[data-bkcat="onecode"]'); page.wait_for_timeout(250)
    n_oc = page.eval_on_selector_all("input[data-bkname]", "els => els.filter(e => e.checked).map(e => e.dataset.bkname)")
    check("备份语义分类快选「一机一码」：nvram + persist（mock）", sorted(n_oc) == ["nvram", "persist"], n_oc)
    page.click('[data-bkset="all"]'); page.wait_for_timeout(200)
    bkdir = os.path.join(fix, "ui_backup")
    page.fill("#dlgBkDir", bkdir)
    page.click("#dlgBkGo")
    wait("() => document.querySelector('#bkChip').textContent.includes('校验通过')", timeout=40000)
    check("backup: backup + auto verify", os.path.isfile(os.path.join(bkdir, "manifest.json")))
    check("backup: 同时备份 GPT（pgpt.bin）", os.path.isfile(os.path.join(bkdir, "pgpt.bin")))
    bku = page.evaluate("""() => ({ring: document.querySelector('#bkRingPct').textContent, step: document.querySelector('#bkStepNow').textContent,
        done: document.querySelector('#bkMiniDone').textContent, doneN: document.querySelectorAll('#bkList .bki.done').length,
        totalN: document.querySelectorAll('#bkList .bki').length, state: document.querySelector('#bkRingState').textContent})""")
    check("backup UI: 一个总环形进度 100% + 清单 6/6 全是 ✓（不是刷屏进度行）",
          "100" in bku["ring"] and bku["step"] == "6 / 6" and bku["done"] == "6 / 6"
          and bku["doneN"] == 6 and bku["totalN"] == 6 and "完成" in bku["state"], bku)
    pfl = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[backup] 预检') || l.startsWith('[backup] 复核'))")
    check("备份前预检 + 备份后复核：勾选=收到、漏 0 多 0 重复 0 ✓",
          any("预检" in x and "漏 0" in x and "✓" in x and ("多 0" in x or "未知 0" in x) for x in pfl)
          and any("复核" in x and "请求 6" in x and "漏 0" in x and "多 0" in x and "✓" in x for x in pfl), pfl[-3:])
    shot("04_backup_done")
    # verify button
    page.click("#bkVerify")
    page.wait_for_timeout(600)
    page.click("#dlgVfGo")
    logwait("[verify] ✓")
    # restore：先增强预检（只读）→ 结果/提醒确认 → 才写入
    page.wait_for_timeout(500)
    page.click("#bkRestore")
    page.wait_for_timeout(600)
    page.click("#dlgRsGo")
    page.wait_for_selector("#dlgRsProceed", timeout=30000)
    page.wait_for_timeout(500)
    pf_txt = page.inner_text("#modalBox")
    check("恢复前增强预检：扇区 / 容量 / GUID / 偏移 / 目标分区 / preloader 提醒 + 确认继续",
          all(k in pf_txt for k in ("扇区大小", "磁盘容量", "磁盘 GUID", "分区起始扇区", "目标分区",
                                    "preloader 引导区", "继续恢复")), pf_txt[:300])
    shot("04_restore_preflight")
    page.click("#dlgRsProceed")
    wait("() => document.querySelector('#bkChip').textContent.includes('恢复完成')", timeout=40000)
    check("backup: restore completed", True)
    page.wait_for_timeout(400)
    bst_txt = page.inner_text("#bkAllStatus")
    check("备份含 preloader 引导区：恢复不自动刷（提示去分区页写激活槽）",
          "preloader 引导区 2 项未自动刷" in bst_txt, bst_txt[:200])
    page.wait_for_timeout(400)

    # 恢复前预检硬错误：篡改 manifest 的扇区（512 vs 4096）→ 拒绝恢复、列出检查项、不写任何分区
    tamp = os.path.join(fix, "ui_backup_bad_sector")
    if os.path.isdir(tamp):
        shutil.rmtree(tamp)
    shutil.copytree(bkdir, tamp)
    _m = json.load(open(os.path.join(tamp, "manifest.json"), encoding="utf-8"))
    _m["sector_size"] = 512
    json.dump(_m, open(os.path.join(tamp, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False)
    n_res0 = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[restore] ✓ ')).length")
    page.click("#bkRestore")
    page.wait_for_timeout(600)
    page.fill("#dlgRsDir", tamp)
    page.click("#dlgRsGo")
    page.wait_for_selector("#modalBox .pfchecks", timeout=20000)
    page.wait_for_timeout(500)
    bad_txt = page.inner_text("#modalBox")
    check("恢复前预检硬错误：篡改扇区（512 vs 4096）→ 拒绝恢复、列检查项、不动设备",
          "恢复前校验未通过" in bad_txt and "扇区大小" in bad_txt and "已拒绝恢复" in bad_txt
          and "恢复被拒绝" in page.inner_text("#bkChip")
          and page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[restore] ✓ ')).length") == n_res0,
          (bad_txt[:160], page.inner_text("#bkChip")))
    shot("04b_restore_preflight_rejected")
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)

    # ---------------- scatter（备份目录里生成的 scatter.txt）→ 按 Scatter 刷入 ----------------
    scat = os.path.join(bkdir, "scatter.txt")
    check("backup: 生成 scatter.txt", os.path.isfile(scat))
    nav("flash")
    page.click("#cardScatter"); page.wait_for_timeout(500)
    page.fill("#dlgScFile", scat)
    page.click("#dlgScPrev")
    wait("() => document.querySelectorAll('#dlgScList .dlgitem').length > 0", timeout=15000)
    ns = page.eval_on_selector_all("#dlgScList .dlgitem", "els => els.length")
    check("scatter: 预览 6 条且含 boot_a.bin", ns == 6 and "boot_a.bin" in page.inner_text("#dlgScList"), ns)
    page.wait_for_timeout(300)
    page.click("#dlgScGo")
    wait("() => !window.__mtkdl.S.busy && window.__mtkdl.Log.lines.filter(l => l.startsWith('[scatter] ✓')).length >= %d" % ns, timeout=120000)
    check("scatter: 按 Scatter 刷入 6/6 成功", True)
    page.wait_for_timeout(500)

    # ---------------- busy 期间阻挡 stage 点击（防并发排队） ----------------
    nav("gpt")
    page.evaluate("window.__mtkdl.S.busy = true")
    nb = page.evaluate("window.__mtkdl.Log.lines.length")
    page.click("#gptVerify")
    page.wait_for_timeout(500)
    check("busy guard: 执行中点击 stage 被挡（无新日志/无弹窗）",
          page.evaluate("window.__mtkdl.Log.lines.length") == nb and page.locator("#modal.on").count() == 0
          and "正在执行" in page.inner_text("#toast"), page.inner_text("#toast")[:80])
    page.evaluate("window.__mtkdl.S.busy = false")
    page.wait_for_timeout(300)

    # ---------------- flash ----------------
    nav("flash")
    q(imgdir)
    page.click("#btnFlashWizard")
    page.wait_for_selector("#goFlash", timeout=20000)
    page.wait_for_timeout(600)
    dlg_txt = page.inner_text("#modalBox")
    check("flash plan: 逻辑目标显示 system_a、无 [object Object]",
          "system_a" in dlg_txt and "[object Object]" not in dlg_txt, dlg_txt[:240])
    nst = page.eval_on_selector_all("input[data-flname]", "els => els.length")
    check("flash plan dialog: 2 images", nst == 2, nst)
    # fix 28：计划弹窗的推荐集 / 全不选 / 备份联动（备份含 boot_a → 取消勾选 boot）
    page.click("#flPlanNone"); page.wait_for_timeout(200)
    check("Flash 计划：全不选 → 0 勾选",
          page.eval_on_selector_all("input[data-flname]", "els => els.filter(e => e.checked).length") == 0)
    page.click("#flPlanRec"); page.wait_for_timeout(200)
    check("Flash 计划：选推荐（非危险）→ 2 个普通镜像都勾上",
          page.eval_on_selector_all("input[data-flname]", "els => els.filter(e => e.checked).length") == 2)
    page.fill("#flBkDir", bkdir)
    page.click("#flBkApply")
    wait("() => (document.querySelector('#flBkStat')||{}).textContent && document.querySelector('#flBkStat').textContent.includes('取消勾选')", timeout=15000)
    flbk = page.evaluate("""() => ({stat: document.querySelector('#flBkStat').textContent,
        checked: [...document.querySelectorAll('input[data-flname]')].filter(e => e.checked).map(e => e.dataset.flname)})""")
    check("Flash 备份联动：手动点按钮 → 取消勾选备份已有分区（boot_a→boot），system 保留",
          "取消勾选 1 个" in flbk["stat"] and flbk["checked"] == ["system"], flbk)
    page.click("#flPlanAll"); page.wait_for_timeout(200)
    page.click("#goFlash")
    wait("() => document.querySelector('#flChip').textContent.includes('刷入完成')", timeout=90000)
    page.wait_for_timeout(600)
    check("flash: completed + ring 100%", "100" in page.inner_text("#ringPct"), page.inner_text("#ringPct"))
    shot("05_flash_done")
    check("flash: mini steps set", page.inner_text("#flMiniSteps") not in ("—", ""), page.inner_text("#flMiniSteps"))

    # ---------------- GPT ----------------
    nav("gpt")
    page.click("#gptVerify")
    wait("() => document.querySelector('#gptOut').textContent.includes('GPT 校验通过')", timeout=30000)
    check("gpt: verify current", True)
    gdir = os.path.join(fix, "ui_gpt")
    page.click("#gptBackup")
    page.wait_for_timeout(600)
    page.fill("#dlgGbDir", gdir)
    page.click("#dlgGbGo")
    wait("() => document.querySelector('#gptOut').textContent.includes('已备份 GPT')", timeout=30000)
    check("gpt: backup files", os.path.isfile(os.path.join(gdir, "pgpt.bin")))
    page.wait_for_timeout(500)
    page.click("#gptVerifyDir")
    page.wait_for_timeout(600)
    page.fill("#dlgGvdDir", gdir)
    page.click("#dlgGvdGo")
    wait("() => document.querySelector('#gptOut').textContent.includes('备份 GPT 校验通过')", timeout=30000)
    check("gpt: verify dir", True)
    page.wait_for_timeout(500)
    page.click("#gptRestore")
    page.wait_for_timeout(600)
    page.fill("#dlgGrDir", gdir)
    page.click("#dlgGrGo")
    wait("() => document.querySelector('#gptOut').textContent.includes('GPT 已恢复')", timeout=30000)
    check("gpt: restore", True)
    page.wait_for_timeout(500)
    page.click("#gptRebuild")
    page.wait_for_timeout(600)
    page.fill("#dlgGrsFile", fx["scatter"])
    page.click("#dlgGrsGo")
    wait("() => document.querySelector('#gptResult').textContent.includes('GPT 重建完成')", timeout=30000)
    check("gpt: rebuild", True)
    shot("06_gpt_done")
    page.wait_for_timeout(600)
    page.click("#gptVerify")
    wait("() => document.querySelector('#gptOut').textContent.includes('GPT 校验通过')", timeout=30000)
    check("gpt: verify after rebuild", True)

    # ---------------- fix 28：GPT 工坊（生成 / 预览 / 分析 / Patch 保留 GUID / 双模式写回） ----------------
    page.click("#gptAutoBtn")
    page.wait_for_timeout(600)
    autof = page.evaluate("""() => ({disk: document.querySelector('#gptDisk').value,
        storage: document.querySelector('#gptStorage').value, det: document.querySelector('#gptDetect').textContent})""")
    check("GPT 工坊：从设备自动回填存储类型 UFS / 扇区 4096 / 磁盘容量（8MB）",
          autof["storage"] == "ufs" and autof["disk"] == "8388608" and "UFS" in autof["det"], autof)
    page.fill("#gptScatter", scatter28)
    page.click("#gptLayoutBtn")
    wait("() => document.querySelector('#gptStudioStat').textContent.includes('预览')", timeout=20000)
    page.wait_for_timeout(400)
    lay28 = page.evaluate("""() => ({n: document.querySelectorAll('#gptPreviewBody tr').length,
        txt: document.querySelector('#gptPreviewBody').textContent, stat: document.querySelector('#gptStudioStat').textContent})""")
    check("GPT 工坊：解析 scatter → 预览 7 个分区（含 preloader / LBA 范围）",
          lay28["n"] == 7 and "preloader" in lay28["txt"] and "1500" in lay28["txt"], (lay28["n"], lay28["stat"][:120]))
    shot("06b_gpt_studio_layout")
    page.click("#gptGenerateBtn")
    wait("() => { const w = window.__mtkdl.S.gpt.work; return w && w.mode === 'generate'; }", timeout=30000)
    page.wait_for_timeout(600)
    wg = page.evaluate("() => window.__mtkdl.S.gpt.work")
    check("GPT 工坊：生成 PGPT.img / SGPT.img（128 表项，落盘）",
          wg.get("mode") == "generate" and wg.get("numEntries") == 128
          and os.path.isfile(wg.get("pgptPath") or "") and os.path.isfile(wg.get("sgptPath") or "")
          and wg.get("pgptSize") == 0x6000 and wg.get("sgptSize") == 0x5000, wg)
    page.fill("#gptPgpt", wg.get("pgptPath") or "")
    page.click("#gptAnalyzeBtn")
    wait("() => document.querySelector('#gptStudioStat').textContent.includes('分析完成')", timeout=20000)
    page.wait_for_timeout(400)
    ana = page.evaluate("""() => ({valid: (window.__mtkdl.S.gpt.analysis||{}).valid, n: document.querySelectorAll('#gptPreviewBody tr').length,
        txt: document.querySelector('#gptPreviewBody').textContent, stat: document.querySelector('#gptStudioStat').textContent})""")
    check("GPT 工坊：分析已有 PGPT.img → 7 个分区 + GUID + 磁盘 GUID + 扇区 4096",
          ana["valid"] is True and ana["n"] == 7 and "GUID" in ana["stat"] and "4096" in ana["stat"], ana["stat"][:160])
    page.click("#gptPatchBtn")
    wait("() => { const w = window.__mtkdl.S.gpt.work; return w && w.mode === 'patch'; }", timeout=30000)
    page.wait_for_timeout(500)
    wp = page.evaluate("() => window.__mtkdl.S.gpt.work")
    ptxt = page.inner_text("#gptPreviewBody")
    check("GPT 工坊：Patch 生成 → 保留原 7 个 unique GUID + 原磁盘 GUID",
          wp.get("mode") == "patch" and wp.get("preservedCount") == 7 and wp.get("numEntries") == 7
          and wp.get("diskGuid") == wg.get("diskGuid") and "保留原 GUID" in ptxt,
          (wp.get("mode"), wp.get("preservedCount"), wp.get("numEntries"), wp.get("diskGuid") == wg.get("diskGuid")))
    shot("06c_gpt_studio_patch")
    # 规范写法 w gpt（name 模式）
    page.check("#gptModeName")
    log0 = page.evaluate("window.__mtkdl.Log.lines.length")
    page.click("#gptFlashBtn")
    page.wait_for_selector("#dlgGptFlashGo", timeout=8000)
    page.wait_for_timeout(400)
    page.click("#dlgGptFlashGo")
    wait("n => window.__mtkdl.Log.lines.slice(n).some(l => l.includes('[gpt_flash] ✓ 2/2'))", log0, timeout=40000)
    page.wait_for_timeout(700)
    gf = page.evaluate("""() => ({stat: document.querySelector('#gptFlashStat').textContent,
        logs: window.__mtkdl.Log.lines.filter(l => l.includes('[gpt_flash]')).slice(-6)})""")
    gv = page.evaluate("() => window.__mtkdl.rpc('gpt_verify').then(j => j.result)")
    check("GPT 工坊：规范写法 w gpt 刷写 → 自动备份当前 GPT + 写回 + 读回校验通过",
          "读回校验通过" in gf["stat"] and any("规范写法 w gpt" in x for x in gf["logs"])
          and any("SGPT" in x for x in gf["logs"]) and gv.get("ok") is True
          and (gv.get("summary") or {}).get("partitions") == 7, (gf["stat"][:120], gv.get("ok"), gv.get("errors")))
    # 按地址 wo 0x0 … --parttype（raw 模式）
    page.check("#gptModeRaw")
    log1 = page.evaluate("window.__mtkdl.Log.lines.length")
    page.click("#gptFlashBtn")
    page.wait_for_selector("#dlgGptFlashGo", timeout=8000)
    page.wait_for_timeout(400)
    page.click("#dlgGptFlashGo")
    wait("n => window.__mtkdl.Log.lines.slice(n).some(l => l.includes('按地址写到 0x0'))", log1, timeout=40000)
    wait("n => window.__mtkdl.Log.lines.slice(n).some(l => l.includes('[gpt_flash] ✓ 2/2'))", log1, timeout=40000)
    page.wait_for_timeout(700)
    gf2 = page.evaluate("""() => ({stat: document.querySelector('#gptFlashStat').textContent,
        logs: window.__mtkdl.Log.lines.filter(l => l.includes('[gpt_flash]')).slice(-6)})""")
    gv2 = page.evaluate("() => window.__mtkdl.rpc('gpt_verify').then(j => j.result)")
    check("GPT 工坊：按地址 wo 0x0 … --parttype user 兜底刷写 → 读回校验通过",
          any("--parttype user" in x or "按地址" in x for x in gf2["logs"]) and gv2.get("ok") is True
          and (gv2.get("summary") or {}).get("partitions") == 7, (gf2["logs"][-3:], gv2.get("ok")))
    shot("06d_gpt_studio_done")
    page.wait_for_timeout(500)

    # ---------------- super ----------------
    nav("super")
    q(fx["super_img"])
    page.click("#supPickImg")
    page.wait_for_timeout(700)
    page.click("#supInfo")
    wait("() => document.querySelectorAll('#supChips .tchip').length > 0", timeout=30000)
    check("super: info", page.eval_on_selector_all("#supChips .tchip", "els => els.length") > 0)
    sout = os.path.join(fix, "super_out")
    q(sout)
    page.click("#supPickOut")
    page.wait_for_timeout(600)
    page.click("#supExtract")
    wait("() => document.querySelector('#supRes').textContent.includes('已解出')", timeout=60000)
    check("super: extract", os.path.isdir(sout) and len(os.listdir(sout)) > 0)
    page.wait_for_timeout(500)
    q(fx["super_def"])
    page.click("#supPickDef")
    page.wait_for_timeout(600)
    q(fx["fullota"])
    page.click("#supPickFull")
    page.wait_for_timeout(600)
    page.click("#supPack")
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    wait("() => document.querySelector('#supStatus').textContent.includes('合成完成')", timeout=120000)
    check("super: pack", True)
    # fix 29：super 页直接刷写（raw → w super；后端拒绝 sparse / 超容量）
    q(sup_flash_src)
    page.click("#supPickImg")
    page.wait_for_timeout(700)
    page.click("#supFlash")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(500)
    sup_conf = page.inner_text("#modalBox")
    check("super 刷写确认框：super 分区 / 镜像路径 / 拒绝 sparse 与超容量 / 不可撤销",
          "super 分区" in sup_conf and sup_flash_src in sup_conf
          and "sparse" in sup_conf and "容量" in sup_conf and "不可撤销" in sup_conf, sup_conf[:260])
    page.click("#dlgOk")
    logwait("[super_flash] ✓", timeout=30000)
    wait("() => document.querySelector('#supRes').textContent.includes('super 已写入设备')", timeout=20000)
    page.wait_for_timeout(600)
    sup_rd = os.path.join(fix, "super_after_flash.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','super',p]})", sup_rd)
    for _ in range(80):
        if os.path.isfile(sup_rd) and os.path.getsize(sup_rd) == 400 * 4096: break
        page.wait_for_timeout(100)
    _supb = open(sup_rd, "rb").read() if os.path.isfile(sup_rd) else b""
    check("super 页刷写：w super 写入成功 · 读回前 4KB = 0xAB", len(_supb) == 400 * 4096 and _supb[:0x1000] == b"\xAB" * 0x1000, len(_supb))
    shot("07b_super_flash_done")
    shot("07_super_done")

    # ---------------- payload ----------------
    nav("payload")
    q(fx["payload"])
    page.click("#plPickBin")
    wait("() => document.querySelectorAll('#plBody tr[data-plrow]').length === 2", timeout=30000)
    check("payload: info 2 partitions", True)
    pl_tbl = page.evaluate("""() => ({
        heads: [...document.querySelectorAll('#plTable thead th')].map(e => e.textContent.trim()),
        rows: [...document.querySelectorAll('#plBody tr[data-plrow]')].map(tr => ({
            name: tr.dataset.plrow, checked: tr.querySelector('input').checked,
            size: tr.querySelector('.plsize').textContent, hash: tr.querySelector('.plhash').textContent,
            hashTitle: tr.querySelector('.plhash').title})),
        sum: document.querySelector('#plSum').textContent})""")
    pl_row = {r["name"]: r for r in pl_tbl["rows"]}
    check("payload 列表：4 列（勾选/分区/大小/SHA256）· 默认全选 · SHA256 = manifest hash",
          pl_tbl["heads"] == ["", "分区", "大小", "SHA256"] and len(pl_tbl["rows"]) == 2
          and all(r["checked"] for r in pl_tbl["rows"])
          and pl_row["boot"]["hash"] == hashlib.sha256(test_offline.BOOT_DATA).hexdigest()
          and "已选 2 / 共 2" in pl_tbl["sum"], pl_tbl)
    page.fill("#plSearch", "vendor"); page.wait_for_timeout(250)
    vis1 = page.evaluate("() => [...document.querySelectorAll('#plBody tr[data-plrow]')].filter(e => e.style.display !== 'none').map(e => e.dataset.plrow)")
    page.click("#plBody tr[data-plrow='vendor_boot'] input")
    page.fill("#plSearch", ""); page.wait_for_timeout(250)
    vis2 = page.evaluate("() => [...document.querySelectorAll('#plBody tr[data-plrow]')].filter(e => e.style.display !== 'none').map(e => e.dataset.plrow)")
    chk_after = page.evaluate("() => [...document.querySelectorAll('#plBody tr[data-plrow]')].filter(e => e.querySelector('input').checked).map(e => e.dataset.plrow)")
    check("payload 搜索：按名过滤只留 vendor_boot · 清空后恢复 · 勾选状态保留（boot 仍选 / vendor_boot 取消）",
          vis1 == ["vendor_boot"] and vis2 == ["boot", "vendor_boot"] and chk_after == ["boot"],
          (vis1, vis2, chk_after))
    page.click("#plNone"); page.wait_for_timeout(200)
    page.click("#plExtract"); page.wait_for_timeout(500)
    check("payload: 全不选 → 不解包、提示先勾选", "未勾选" in page.inner_text("#toast"), page.inner_text("#toast")[:120])
    page.click("#plAll"); page.wait_for_timeout(200)
    pout = os.path.join(fix, "payload_out")
    q(pout)
    page.click("#plPickOut")
    page.wait_for_timeout(500)
    check("payload 输出目录：选择后回填 #plOut", page.input_value("#plOut") == pout, page.input_value("#plOut"))
    page.click("#plExtract")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(400)
    pl_conf = page.inner_text("#modalBox")
    check("payload 解包确认框：2 分区 / 输出目录 / 并行数 / 大小提示",
          "分区数：2" in pl_conf and pout in pl_conf and "并行：" in pl_conf and "KB" in pl_conf, pl_conf[:260])
    page.click("#dlgOk")
    wait("() => document.querySelector('#plStatus').textContent.includes('已解出')", timeout=60000)
    check("payload: extract boot.img + vendor_boot.img", os.path.isfile(os.path.join(pout, "boot.img"))
          and os.path.isfile(os.path.join(pout, "vendor_boot.img")))
    page.wait_for_timeout(800)
    shot("08_payload_done")

    # ---------------- fix 29：payload 解包中止（大量小 op，点忙等弹窗「中止解包」→ cancel_payload） ----------------
    abort_out = os.path.join(fix, "payload_abort_out")
    page.fill("#plPath", fx["abort_payload"])
    page.fill("#plOut", abort_out)
    page.click("#plInfo")
    wait("() => document.querySelectorAll('#plBody tr[data-plrow]').length === 1", timeout=60000)
    page.click("#plExtract")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(250)
    page.click("#dlgOk")
    wait("() => { const b = document.querySelector('#opStop'); return !!(b && b.style.display !== 'none' && b.textContent.includes('中止解包')); }", timeout=6000)
    ab_mid = page.evaluate("""() => ({busy: window.__mtkdl.S.busy,
        state: document.querySelector('#opState').textContent, title: document.querySelector('#opTitle').textContent,
        stop: document.querySelector('#opStop').textContent, pct: document.querySelector('#opPct').textContent})""")
    page.click("#opStop")
    wait("() => document.querySelector('#plStatus').textContent.includes('已中止')", timeout=20000)
    page.wait_for_timeout(600)
    ab_end = page.evaluate("""() => ({busy: window.__mtkdl.S.busy, chip: document.querySelector('#plChip').textContent,
        status: document.querySelector('#plStatus').textContent, overlay: document.querySelector('#opOv').classList.contains('on'),
        stopHidden: document.querySelector('#opStop').style.display === 'none'})""")
    check("payload 中止解包：忙等弹窗出现「中止解包」→ cancel_payload（lock-free）→ 已中止、弹窗关闭、不误报完成",
          ab_mid["busy"] and "解包中" in ab_mid["state"] and "中止解包" in ab_mid["stop"]
          and "解包" in ab_mid["title"] and not ab_end["busy"] and "已中止" in ab_end["chip"]
          and "已中止" in ab_end["status"] and "请勿" in ab_end["status"]
          and not ab_end["overlay"] and ab_end["stopHidden"], (ab_mid, ab_end))
    shot("08a_payload_abort")
    page.wait_for_timeout(400)

    # ---------------- fix 28：payload 直刷（勾选 / 目标槽 A·B / 危险分区 / 备份联动 / 目标存在校验） ----------------
    nav("flash")
    page.fill("#pfPath", pf_payload)
    page.click("#pfScan")
    page.wait_for_selector("#pfGo", timeout=30000)
    page.wait_for_timeout(700)
    pf_info = page.evaluate("""() => ({
        n: document.querySelectorAll('#pfList .pfrow').length,
        rows: [...document.querySelectorAll('#pfList .pfrow')].map(r => ({name: r.dataset.pfRow,
            dis: r.querySelector('input').disabled, checked: r.querySelector('input').checked,
            target: r.querySelector('input').dataset.pftarget, txt: r.textContent})),
        sum: document.querySelector('#pfSum').textContent, warn: document.querySelector('#pfWarn').textContent})""")
    pf_row = {r["name"]: r for r in pf_info["rows"]}
    check("payload 直刷弹窗：4 分区 · boot→boot_a · system 逻辑置灰 · userdata 危险默认不勾 · vendor_boot 无目标",
          pf_info["n"] == 4 and pf_row["boot"]["target"] == "boot_a" and pf_row["boot"]["checked"]
          and pf_row["system"]["dis"] and "逻辑" in pf_row["system"]["txt"]
          and (not pf_row["userdata"]["checked"]) and "危险" in pf_row["userdata"]["txt"]
          and pf_row["vendor_boot"]["target"] == "" and "无目标" in pf_row["vendor_boot"]["txt"],
          (pf_info["n"], {k: (v["checked"], v["dis"], v["target"]) for k, v in pf_row.items()}))
    page.click("#pfAll"); page.wait_for_timeout(250)
    w_all = page.inner_text("#pfWarn")
    check("payload 直刷：全选 → 危险分区告警（含 userdata）+ 未匹配告警（vendor_boot）",
          "危险分区" in w_all and "userdata" in w_all and "映射不到" in w_all and "vendor_boot" in w_all, w_all[:160])
    page.click("#pfRec"); page.wait_for_timeout(250)
    rec = page.evaluate("() => [...document.querySelectorAll('input[data-pfname]')].filter(e => e.checked).map(e => e.dataset.pfname)")
    check("payload 直刷：选推荐（非危险）→ 只勾可映射普通分区 boot（1 个）", rec == ["boot"], rec)
    shot("08b_payload_plan")
    # 备份联动：把备份里已有的 boot（备份名 boot_a / boot_b）取消勾选
    page.fill("#pfBkDir", bkdir)
    page.click("#pfBkApply")
    wait("() => document.querySelector('#pfBkStat').textContent.includes('取消勾选 1 个')", timeout=15000)
    pf_bk = page.evaluate("""() => ({stat: document.querySelector('#pfBkStat').textContent,
        checked: [...document.querySelectorAll('input[data-pfname]')].filter(e => e.checked).map(e => e.dataset.pfname),
        sum: document.querySelector('#pfSum').textContent})""")
    check("payload 备份联动：备份含 boot_a → 取消勾选 boot（不动 logical / 未勾项）",
          "取消勾选 1 个" in pf_bk["stat"] and pf_bk["checked"] == [] and "已选 0" in pf_bk["sum"], pf_bk)
    page.click("#pfRec"); page.wait_for_timeout(250)
    # 槽 A：boot → boot_a；只解勾选项 → w
    page.click("#pfGo")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(400)
    conf_txt = page.inner_text("#modalBox")
    check("payload 刷写确认框：列 boot → boot_a / 槽 A / 合计大小 / 不可撤销",
          "boot → boot_a" in conf_txt and "槽 A" in conf_txt and "不可撤销" in conf_txt, conf_txt[:200])
    page.click("#dlgOk")
    logwait("[payload_flash] ✓ 1/1")
    wait("() => document.querySelector('#pfStatus').textContent.includes('刷写完成')", timeout=20000)
    page.wait_for_timeout(500)
    ba = os.path.join(fix, "boot_a_after_payload.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','boot_a',p]})", ba)
    for _ in range(80):
        if os.path.isfile(ba) and os.path.getsize(ba) == 32768: break
        page.wait_for_timeout(100)
    bdata = open(ba, "rb").read() if os.path.isfile(ba) else b""
    check("payload 直刷：boot → boot_a 写入成功（前 4096 字节 = payload boot 数据）",
          bdata[:4096] == test_offline.BOOT_DATA, (len(bdata), bdata[:8]))
    shot("08c_payload_flash_a")

    # 目标存在校验：默认勾选了 vendor_boot（无目标）→ 点刷被拒绝、指出分区名，不写入
    page.click("#pfScan")
    page.wait_for_selector("#pfGo", timeout=30000)
    page.wait_for_timeout(500)
    n_pl0 = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[payload_flash]')).length")
    page.click("#pfGo")
    page.wait_for_selector("#modal.on", timeout=8000)
    page.wait_for_timeout(500)
    miss_txt = page.inner_text("#modalBox")
    check("payload preflight：选中未匹配分区的目标存在校验 → 拒绝并点名 vendor_boot（未解包未写）",
          "目标槽位映射失败" in miss_txt and "vendor_boot" in miss_txt
          and page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[payload_flash]')).length") == n_pl0, miss_txt[:200])
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)

    # 目标槽 B：boot → boot_b（切换槽位重新映射）
    page.click("#pfScan")
    page.wait_for_selector("#pfGo", timeout=30000)
    page.wait_for_timeout(500)
    page.select_option("#pfSlot", "b")
    page.wait_for_selector("#pfGo", timeout=30000)
    wait("() => window.__mtkdl.S.pflash.slot === 'b'", timeout=10000)
    page.wait_for_timeout(500)
    b_slot = page.evaluate("""() => ({target: document.querySelector('input[data-pfname="boot"]').dataset.pftarget,
        slot: (window.__mtkdl.S.pflash.plan||{}).slot})""")
    check("payload 目标槽 B：boot → boot_b（重新解析映射）", b_slot["target"] == "boot_b" and b_slot["slot"] == "b", b_slot)
    page.click("#pfRec"); page.wait_for_timeout(250)
    n_before = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.startsWith('[payload_flash] ✓ 1/1')).length")
    page.click("#pfGo")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(400)
    page.click("#dlgOk")
    wait("n => window.__mtkdl.Log.lines.filter(l => l.startsWith('[payload_flash] ✓ 1/1')).length > n", n_before, timeout=40000)
    page.wait_for_timeout(600)
    st_b = page.inner_text("#pfStatus")
    bb = os.path.join(fix, "boot_b_after_payload.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['r','boot_b',p]})", bb)
    for _ in range(80):
        if os.path.isfile(bb) and os.path.getsize(bb) == 32768: break
        page.wait_for_timeout(100)
    bdata2 = open(bb, "rb").read() if os.path.isfile(bb) else b""
    check("payload 直刷槽 B：boot → boot_b 写入成功（前 4096 字节 = payload boot 数据）",
          "boot → boot_b" in st_b and bdata2[:4096] == test_offline.BOOT_DATA, (st_b[:120], len(bdata2)))
    shot("08d_payload_flash_b")
    page.wait_for_timeout(500)

    # ---------------- fix 29：scatter 固件包来源（is_download / sparse / preloader / super 合成提示 / OTA ZIP 分流） ----------------
    nav("flash")
    page.fill("#fwPkg", fx["fw_pkg"])
    page.click("#fwScan")
    page.wait_for_selector("#fwGo", timeout=30000)
    page.wait_for_timeout(600)
    fw = page.evaluate("""() => ({
        rows: [...document.querySelectorAll('#fwList .fwrow')].map(r => ({
            name: r.dataset.fwRow, checked: r.querySelector('input').checked,
            danger: r.querySelector('input').dataset.fwdanger,
            blocked: r.querySelector('input').dataset.fwblocked,
            raw: r.querySelector('input').dataset.fwrawsize,
            txt: r.textContent})),
        sum: document.querySelector('#fwSum').textContent,
        warn: document.querySelector('#fwWarn').textContent,
        head: document.querySelector('#modalBox .mhead').textContent,
        modal: document.querySelector('#modalBox').innerText})""")
    fw_rows = {r["name"]: r for r in fw["rows"]}
    check("固件包解析：5 项（boot_a/persist/userdata/super/preloader）· nvram(is_download=false) 被跳过",
          [r["name"] for r in fw["rows"]] == ["boot_a", "persist", "userdata", "super", "preloader"], [r["name"] for r in fw["rows"]])
    check("固件包默认勾选：非危险非 sparse = boot_a；persist(sparse) / userdata(危险) / preloader(危险) / super 默认不勾",
          fw_rows["boot_a"]["checked"] and not fw_rows["persist"]["checked"]
          and not fw_rows["userdata"]["checked"] and not fw_rows["preloader"]["checked"]
          and not fw_rows["super"]["checked"]
          and "已选 1 / 共 5" in fw["sum"], fw["sum"])
    check("固件包标记：persist=sparse · userdata=危险 · preloader=危险/boot1/boot 硬件区 · super=需合成/不可写",
          "sparse" in fw_rows["persist"]["txt"] and "危险" in fw_rows["userdata"]["txt"]
          and "危险" in fw_rows["preloader"]["txt"] and "boot1" in fw_rows["preloader"]["txt"]
          and "boot 硬件区" in fw_rows["preloader"]["txt"]
          and "需合成" in fw_rows["super"]["txt"] and "尚未合成" in fw_rows["super"]["blocked"]
          and "不可写" in fw_rows["super"]["txt"], (fw_rows["persist"]["txt"], fw_rows["super"]["blocked"]))
    check("固件包弹窗：super 未合成提示 + 引导区容量（2.0 MB / DA 上报）可见",
          "super 未合成" in fw["warn"] and "2.0 MB" in fw["modal"] and "DA 上报" in fw["modal"],
          (fw["warn"][:120], fw["modal"][:220]))
    shot("08e_firmware_plan_pending")
    page.click("#fwRec"); page.wait_for_timeout(250)
    fw_rec = page.evaluate("() => [...document.querySelectorAll('#fwList input[data-fwname]')].filter(c => c.checked).map(c => c.dataset.fwname)")
    check("固件包选推荐：仅排除危险项（boot_a / persist / super 勾上；userdata / preloader 不选）",
          fw_rec == ["boot_a", "persist", "super"], fw_rec)
    page.click("#fwGo")
    page.wait_for_selector("#modalBox .mnote", timeout=6000)
    page.wait_for_timeout(400)
    fw_block_txt = page.inner_text("#modalBox")
    check("固件包：勾选未合成的 super 点刷写 → 拒绝并提示先到 super 重组页（不写入）",
          "这些分区当前不可写" in fw_block_txt and "super 尚未合成" in fw_block_txt
          and "super 重组" in fw_block_txt
          and not page.evaluate("window.__mtkdl.Log.lines.some(l => l.startsWith('[firmware_flash]'))"), fw_block_txt[:200])
    page.click("#modalBox [data-close]")
    page.wait_for_timeout(400)

    # 已有 IMAGES/super.img 的固件包：super 不再需要合成；实际刷 boot_a + sparse persist + 引导区 preloader
    page.fill("#fwPkg", fx["fw_pkg_ready"])
    page.click("#fwScan")
    page.wait_for_selector("#fwGo", timeout=30000)
    page.wait_for_timeout(600)
    fw_ready = page.evaluate("""() => [...document.querySelectorAll('#fwList .fwrow')].map(r => ({
        name: r.dataset.fwRow, blocked: r.querySelector('input').dataset.fwblocked, txt: r.textContent}))""")
    fwr = {r["name"]: r for r in fw_ready}
    check("固件包（已有 IMAGES/super.img）：super 标记为可合成已就绪、不再阻塞",
          "已找到" in fwr["super"]["txt"] and "需合成" not in fwr["super"]["txt"]
          and fwr["super"]["blocked"] == "", (fwr["super"]["txt"], fwr["super"]["blocked"]))
    shot("08f_firmware_plan_ready")
    page.click("#fwNone"); page.wait_for_timeout(250)
    for _n in ("boot_a", "persist", "preloader"):
        page.check('#fwList input[data-fwname="%s"]' % _n)
    page.wait_for_timeout(300)
    fw_sel = page.evaluate("""() => ({sum: document.querySelector('#fwSum').textContent,
        warn: document.querySelector('#fwWarn').textContent,
        checked: [...document.querySelectorAll('#fwList input[data-fwname]')].filter(c => c.checked).map(c => c.dataset.fwname)})""")
    check("固件包手动选择：boot_a + persist + preloader · 危险提示 + 预计写入大小",
          fw_sel["checked"] == ["boot_a", "persist", "preloader"]
          and "危险" in fw_sel["warn"] and "preloader" in fw_sel["warn"]
          and "已选 3 / 共 5" in fw_sel["sum"], fw_sel)
    page.click("#fwGo")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(400)
    fw_conf = page.inner_text("#modalBox")
    check("固件包刷写确认框：列分区 / 含引导区提示 / 预计大小 / 不可撤销",
          "boot_a、persist、preloader" in fw_conf and "含引导区项" in fw_conf
          and "预计写入" in fw_conf and "不可撤销" in fw_conf, fw_conf[:260])
    page.click("#dlgOk")
    wait("() => window.__mtkdl.Log.lines.some(l => l.startsWith('[firmware_flash] ✓ 3/3'))", timeout=60000)
    page.wait_for_timeout(700)
    fw_st = page.inner_text("#fwStatus")
    check("固件包刷写：3/3 完成（普通 w + sparse 展开 + 引导区 wo --parttype）",
          "刷写完成" in fw_st and "3/3" in fw_st and "已清理" in fw_st, fw_st[:200])
    shot("08g_firmware_done")
    # 读回核对：boot_a = 镜像；persist 前 0x4000 = sparse 展开后的 raw；boot1 = preloader
    fw_files = [("boot_a", os.path.join(fix, "fw_boota_rd.bin"), 0x8000),
                ("persist", os.path.join(fix, "fw_persist_rd.bin"), 0x8000)]
    for _nm, _fp, _sz in fw_files:
        page.evaluate("([n,p]) => window.__mtkdl.rpc('cmd', {argv: ['r', n, p]})", [_nm, _fp])
        for _ in range(80):
            if os.path.isfile(_fp) and os.path.getsize(_fp) == _sz: break
            page.wait_for_timeout(100)
    _b = open(fw_files[0][1], "rb").read() if os.path.isfile(fw_files[0][1]) else b""
    _p = open(fw_files[1][1], "rb").read() if os.path.isfile(fw_files[1][1]) else b""
    _b1f = os.path.join(fix, "fw_boot1_rd.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['ro','0x0','0x1000',p,'--parttype','boot1']})", _b1f)
    for _ in range(80):
        if os.path.isfile(_b1f) and os.path.getsize(_b1f) == 0x1000: break
        page.wait_for_timeout(100)
    _b1 = open(_b1f, "rb").read() if os.path.isfile(_b1f) else b""
    check("固件包读回：boot_a 全 32KB = 固件镜像 · persist 前 16KB = sparse 展开 raw · boot1 = preloader",
          _b == fx["fw_boot_data"] and _p[:0x4000] == fx["fw_persist_raw"] and _b1 == b"\x50" * 0x1000,
          (len(_b), len(_p), len(_b1)))

    # OTA ZIP 分流：含 payload.bin → 自动填入 payload 直刷并进入其弹窗；不含 payload → 明确拒绝（不解压）
    page.fill("#fwPkg", fx["fw_zip_payload"])
    page.click("#fwScan")
    page.wait_for_selector("#pfGo", timeout=30000)
    page.wait_for_timeout(600)
    zip_route = page.evaluate("""() => ({pf: document.querySelector('#pfPath').value,
        title: document.querySelector('#modalBox .mhead').textContent,
        fwtag: document.querySelector('#fwTag').textContent})""")
    check("固件包选含 payload.bin 的 OTA ZIP → 分流到 payload 直刷弹窗（目标槽映射）",
          zip_route["pf"] == fx["fw_zip_payload"] and "payload 直刷" in zip_route["title"]
          and "payload" in zip_route["fwtag"], zip_route)
    page.keyboard.press("Escape"); page.wait_for_timeout(500)
    page.fill("#fwPkg", fx["fw_zip_nopayload"])
    page.click("#fwScan")
    page.wait_for_selector("#modalBox .mnote", timeout=15000)
    page.wait_for_timeout(500)
    nozip = page.inner_text("#modalBox")
    check("固件包选不含 payload 的 ZIP → 拒绝并提示先解压散包（不处理 scatter-in-zip）",
          "没有 payload.bin" in nozip and "解压" in nozip and "scatter" in nozip, nozip[:200])
    page.click("#modalBox [data-close]"); page.wait_for_timeout(400)

    # ---------------- LK ----------------
    nav("lk")
    q(fx["lk"])
    page.click("#lkPick")
    page.wait_for_timeout(700)
    page.click("#lkAnalyze")
    wait("() => document.querySelectorAll('#lkHits .hit').length > 0", timeout=60000)
    nh = page.eval_on_selector_all("#lkHits .hit", "els => els.length")
    check("lk: analyze hits", nh > 0, nh)
    shot("09_lk_analyze")
    gate0 = page.evaluate("() => ({dis: document.querySelector('#lkPatch').disabled, acks: [...document.querySelectorAll('#lkAcks input')].length})")
    check("LK 风险确认：3 条勾选前「生成」按钮禁用", gate0["dis"] is True and gate0["acks"] == 3, gate0)
    for _id in ("#lkAck1", "#lkAck2", "#lkAck3"):
        page.check(_id)
    page.wait_for_timeout(200)
    check("LK 风险确认：逐条勾选 3 项后「生成」才可用", page.evaluate("() => !document.querySelector('#lkPatch').disabled"), True)
    page.click("#lkPatch")
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    wait("() => document.querySelector('#lkChip').textContent.includes('已生成')", timeout=60000)
    check("lk: patch generated", os.path.isfile(os.path.join(fix, "lk_patched.img")) or os.path.isfile(os.path.join(fix, "lk_patched.img")), page.inner_text("#lkStatus"))
    shot("10_lk_patch")

    # ---------------- tools ----------------
    nav("tools")
    tc = page.evaluate("""() => ({n: document.querySelectorAll('#toolList .toolcard[data-tool]').length,
        desc: [...document.querySelectorAll('#toolList .toolcard .tc-desc')].filter(e => e.textContent.trim().length > 10).length,
        notes: [...document.querySelectorAll('#toolList .toolcard .tc-list li')].length,
        tags: document.querySelectorAll('#toolList .toolcard .tc-tag').length,
        wide: document.querySelectorAll('.toolmoregrid .toolcard.wide').length})""")
    check("工具页：16 张详细工具卡片（每张有说明 + 命令/注意）+ 3 张底部说明卡（重启目标 / 只读诊断 / 自定义命令）",
          tc["n"] == 16 and tc["desc"] == 16 and tc["notes"] >= 16 and tc["tags"] == 16 and tc["wide"] == 3, tc)
    page.wait_for_function("() => (document.querySelector('#toolCheckSum') || {}).textContent && document.querySelector('#toolCheckSum').textContent.includes('自检 16 项')", timeout=15000)
    tcs = page.evaluate("() => ({sum: document.querySelector('#toolCheckSum').textContent, n: document.querySelectorAll('#toolList .tc-check').length})")
    check("工具 16 项全部自检（进页自动）：16 个状态徽标 + 统计", tcs["n"] == 16 and "自检 16 项" in tcs["sum"], tcs)
    page.click("#toolCheckAll"); page.wait_for_timeout(900)
    tcs2 = page.evaluate("() => document.querySelector('#toolCheckSum').textContent")
    check("工具全部自检（已连接）：显示就绪数", "自检 16 项" in tcs2 and "就绪" in tcs2, tcs2)
    q(fix); page.click('[data-x="pkg"]'); page.wait_for_function("() => document.querySelector('#exPkgStat').textContent.includes('图像')", timeout=10000)
    q(bkdir); page.click('[data-x="diff"]'); page.wait_for_function("() => document.querySelector('#exDiffStat').textContent.includes('备份')", timeout=10000)
    q(os.path.join(bkdir, "manifest.json")); page.click('[data-x="hash"]'); page.wait_for_function("() => document.querySelector('#exHashStat').textContent.includes('SHA256')", timeout=15000)
    page.click('[data-x="slot"]'); page.wait_for_function("() => document.querySelector('#exSlotStat').textContent.length > 3", timeout=10000)
    ex = page.evaluate("""() => ({pkg: document.querySelector('#exPkgStat').textContent, diff: document.querySelector('#exDiffStat').textContent, hash: document.querySelector('#exHashStat').textContent, slot: document.querySelector('#exSlotStat').textContent})""")
    check("4 项增强功能：固件包体检 · 备份差异 · SHA256 · 激活槽检测", "sparse" in ex["pkg"] and "设备" in ex["diff"] and "SHA256:" in ex["hash"] and len(ex["slot"]) > 3, ex)
    page.click('#diagSeg [data-diag="gettargetconfig"]')
    logwait("gettargetconfig ✓")
    check("tools: gettargetconfig", True)
    page.wait_for_timeout(600)
    page.click('[data-tool="vbmeta"]')
    page.wait_for_selector("#dlgVbGo", timeout=5000)
    page.wait_for_timeout(500)
    page.select_option("#dlgVbMode", "1")
    page.click("#dlgVbGo")
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    logwait("vbmeta 修补 1 ✓")
    check("tools: vbmeta", True)
    page.wait_for_timeout(600)
    page.click('[data-tool="bl"]')
    page.wait_for_selector("#dlgBlUnlock", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgBlUnlock")
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    logwait("BL 解锁 ✓")
    check("tools: BL unlock", True)
    page.wait_for_timeout(600)
    q(os.path.join(fix, "rpmb.bin"))
    page.click('[data-tool="rpmb"]')
    page.wait_for_selector("#dlgRpmbR", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgRpmbR")
    logwait("RPMB 读取 ✓")
    check("tools: rpmb read", True)
    page.wait_for_timeout(600)
    q(os.path.join(fix, "preloader.bin"))
    page.click('[data-tool="preloader"]')
    page.wait_for_selector("#dlgPlR", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgPlR")
    logwait("Preloader 读取 ✓")
    check("tools: preloader read", True)
    page.wait_for_timeout(600)
    # fix 29：rawaddr 对话框（分区页入口 + 工具卡入口 / 单位化 / 容量校验 / 强确认）
    nav("parts")
    page.wait_for_timeout(400)
    check("分区页有「自定义绝对地址读写」入口", page.locator("#partRaw").is_visible())
    page.click("#partRaw")
    page.wait_for_selector("#rawUnit", timeout=8000)
    page.wait_for_timeout(500)
    page.select_option("#rawUnit", "BOOT_1")
    page.fill("#rawStart", "0x0")
    page.fill("#rawSize", "0x1000")
    page.select_option("#rawMode", "read")
    raw_b1 = os.path.join(fix, "raw_boot1_rd.bin")
    page.fill("#rawFile", raw_b1)
    raw_cap = page.inner_text("#rawCap")
    check("rawaddr 对话框：BOOT_1 容量提示 = DA 上报的 2.0 MB",
          "2.0 MB" in raw_cap and "DA 上报" in raw_cap, raw_cap[:180])
    shot("11b_rawaddr_dialog")
    page.click("#rawGo")
    logwait("[rawaddr] ✓ 已读取", timeout=30000)
    for _ in range(80):
        if os.path.isfile(raw_b1) and os.path.getsize(raw_b1) == 0x1000: break
        page.wait_for_timeout(100)
    _rawb1 = open(raw_b1, "rb").read() if os.path.isfile(raw_b1) else b""
    check("rawaddr 读取 BOOT_1（ro --parttype boot1）：文件 = 引导区前 4KB（固件包 preloader 写入内容）",
          _rawb1 == b"\x50" * 0x1000, len(_rawb1))
    page.wait_for_timeout(500)

    nav("tools")
    page.click('[data-tool="address"]')
    page.wait_for_selector("#rawUnit", timeout=8000)
    page.wait_for_timeout(500)
    page.select_option("#rawUnit", "BOOT_1")
    page.fill("#rawStart", "0x0")
    page.fill("#rawSize", "0x300000")
    page.select_option("#rawMode", "write")
    page.fill("#rawFile", raw_b1)
    page.click("#rawGo")
    page.wait_for_timeout(800)
    raw_err = page.inner_text("#rawErr")
    check("rawaddr 写 BOOT_1：3MB > DA 上报 2MB → 后端拒绝、弹窗保留、不产生写确认",
          "超过 boot1 引导区容量" in raw_err and "2097152" in raw_err
          and page.locator("#rawGo").is_visible(), raw_err[:200])
    shot("11c_rawaddr_reject_boot1_oversize")
    page.select_option("#rawUnit", "USER")
    page.fill("#rawStart", "0x60000")
    page.fill("#rawSize", "0x1000")
    page.select_option("#rawMode", "write")
    page.fill("#rawFile", raw_b1)
    page.click("#rawGo")
    page.wait_for_selector("#dlgOk", timeout=8000)
    page.wait_for_timeout(500)
    raw_conf = page.inner_text("#modalBox")
    check("rawaddr 写入确认框：绝对地址 / 源文件 / 绕过 GPT / 变砖警告",
          "0x60000" in raw_conf and raw_b1 in raw_conf and "绕过 GPT" in raw_conf and "变砖" in raw_conf, raw_conf[:240])
    page.click("#dlgOk")
    logwait("[rawaddr] ✓ 已写入", timeout=30000)
    page.wait_for_timeout(500)
    raw_verify = os.path.join(fix, "raw_wo_verify.bin")
    page.evaluate("(p) => window.__mtkdl.rpc('cmd', {argv: ['ro','0x60000','0x1000',p]})", raw_verify)
    for _ in range(80):
        if os.path.isfile(raw_verify) and os.path.getsize(raw_verify) == 0x1000: break
        page.wait_for_timeout(100)
    _rawv = open(raw_verify, "rb").read() if os.path.isfile(raw_verify) else b""
    check("rawaddr 写 USER @0x60000（wo）：读回与源文件一致", _rawv == b"\x50" * 0x1000, len(_rawv))
    page.wait_for_timeout(600)
    # cmd runner
    page.fill("#cmdInput", "printgpt")
    page.click("#cmdRun")
    logwait("[cmd] rc=")
    check("tools: cmd run printgpt", True)
    page.wait_for_timeout(600)
    # 重启放最后：成功后会话释放 → UI 应回未连接（后端 state 也要 false）
    page.click('#restartSeg [data-restart="fastboot"]')
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.wait_for_timeout(500)
    page.click("#dlgOk")
    wait("() => !document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=30000)
    page.wait_for_timeout(700)
    stc = page.evaluate("window.__mtkdl.rpc('state').then(j => j.result.state.connected)")
    check("tools: restart fastboot → 会话释放 / UI 回未连接", stc is False and not page.evaluate("window.__mtkdl.S.connected"),
          (stc, page.inner_text("#devchipTxt")))
    rlog = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.includes('[restart]')).slice(-6)")
    check("tools: restart 走独立判定（日志含 证据= / 判定原因；不出现『重启未确认』）",
          any("[restart] ✓ fastboot" in x and "证据=" in x and "引擎返回成功" in x for x in rlog)
          and not any("重启未确认" in x for x in rlog), rlog)
    shot("11_tools_done")

    # ---------------- catalog ----------------
    nav("deep")
    wait("() => document.querySelectorAll('#catList .catitem').length === 95", timeout=20000)
    check("catalog: 95 items", True)
    page.fill("#catSearch", "erase")
    page.wait_for_timeout(500)
    ne = page.eval_on_selector_all("#catList .catitem", "els => els.length")
    check("catalog: search erase narrows", 0 < ne < 95, ne)
    page.fill("#catSearch", "")
    page.wait_for_timeout(500)
    check("catalog: clear → 95", page.eval_on_selector_all("#catList .catitem", "els => els.length") == 95)
    shot("12_catalog")
    page.eval_on_selector("#catList .catitem", "el => el.click()")
    page.wait_for_timeout(400)
    check("catalog: detail shown", len(page.inner_text("#catDetail").strip()) > 20, page.inner_text("#catDetail")[:60])

    # ---------------- theme + log + settings ----------------
    nav("settings")
    page.click("#setThemeLight")
    page.wait_for_timeout(600)
    check("theme: light applied", page.evaluate("document.body.classList.contains('light')"))
    shot("13_light_settings")
    page.click("#setThemeDark")
    page.wait_for_timeout(500)
    check("theme: dark applied", not page.evaluate("document.body.classList.contains('light')"))
    nav("logs")
    page.click("#logCopy")
    page.wait_for_timeout(300)
    check("logs: copy captured", len(page.evaluate("window.__lastCopy")) > 100, len(page.evaluate("window.__lastCopy")))
    page.click("#logExport")
    page.wait_for_timeout(500)
    check("logs: export captured", page.evaluate("window.__lastSaved && window.__lastSaved.text.length > 100"))
    shot("14_logs")

    # ---------------- reconnect（restart 之后）→ disconnect ----------------
    nav("connect")
    page.click("#btnConnect")
    wait("() => document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=30000)
    wait("() => document.querySelectorAll('#partChips [data-part]').length === 7", timeout=20000)
    check("restart 后重新连接 OK（7 分区）", True)
    page.wait_for_timeout(500)
    page.click("#btnConnect")
    wait("() => !document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=30000)
    check("disconnect ok", True)
    page.wait_for_timeout(500)
    dlog = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.includes('[disconnect]')).slice(-4)")
    check("disconnect = 先重启设备(reset) 再断会话（不用手动断开）",
          any("reset ✓" in x for x in dlog) and any("设备已重启" in x for x in dlog), dlog)
    page.wait_for_timeout(700)
    shot("15_connect_disconnected")

    # ---------------- 无设备连接：时间线不得假装前进（只跟真实引擎日志） ----------------
    held = []

    def _hold_connect(route):
        try:
            req = json.loads(route.request.post_data or "{}")
        except Exception:
            req = {}
        if req.get("method") == "connect":
            held.append(route)          # 挂起：模拟「一直等不到设备」
            return
        route.continue_()

    page.route("**/api/rpc", _hold_connect)
    page.click("#btnConnect")
    page.wait_for_timeout(4200)
    steps = page.evaluate("""() => ({
        step: document.querySelector('#cStep').textContent,
        now: [...document.querySelectorAll('.csteps .tl.now')].map(e => e.dataset.s),
        done: [...document.querySelectorAll('.csteps .tl.done')].map(e => e.dataset.s),
        btnDisabled: document.querySelector('#btnConnect').disabled,
        btnText: document.querySelector('#btnConnect').textContent,
        stopShown: getComputedStyle(document.querySelector('#btnStop')).display !== 'none'
    })""")
    check("无设备连接 4.2s：时间线仍停在第 1 步（不再自己跑到第 3 步）· 按钮可停止",
          "第 1 步" in steps["step"] and steps["now"] == ["1"] and steps["done"] == []
          and steps["btnDisabled"] is False and "停止" in steps["btnText"] and steps["stopShown"] is True, steps)
    ov = page.evaluate("""() => { const o = document.querySelector('#opOv'); const c = o.querySelector('.opcard').getBoundingClientRect();
        return {on: o.classList.contains('on'), w: Math.round(c.width), h: Math.round(c.height), vw: innerWidth, vh: innerHeight,
                steps: document.querySelectorAll('#opSteps span').length, now: [...document.querySelectorAll('#opSteps .now')].map(e => e.dataset.os),
                log: document.querySelectorAll('#opLog .ol').length, mode: o.classList.contains('connmode'),
                bodyBusy: document.body.classList.contains('opbusy'), headline: document.querySelector('#opText').textContent.slice(0, 40)}; }""")
    check("连接时大弹窗：≈3/4 窗口 + 5 步 + 原始日志 + 背景锁死（FLIP 到中央）",
          ov["on"] and ov["w"] >= ov["vw"] * 0.7 and ov["h"] >= ov["vh"] * 0.6 and ov["steps"] == 5
          and ov["now"] == ["1"] and ov["log"] >= 1 and ov["mode"] and ov["bodyBusy"], ov)
    pf = page.evaluate("""() => ({tier: document.documentElement.dataset.perf || '',
        txt: document.querySelector('#opPerf').textContent})""")
    check("性能监测：连接弹窗实时显示 CPU / 内存 / 档位（perf_status 轮询）",
          pf["tier"] in ("boost", "balanced", "eco") and "CPU" in pf["txt"] and "内存" in pf["txt"] and "线程" in pf["txt"], pf)
    eco = page.evaluate("""() => { window.__mtkdl.perfApply({tier:'eco', cpu:88, tool:64, mem:71, workers:1});
        return {tier: document.documentElement.dataset.perf, disp: getComputedStyle(document.querySelector('#fx')).display,
                txt: document.querySelector('#opPerf').textContent,
                dur: getComputedStyle(document.querySelector('.opspin')).animationDuration}; }""")
    check("perf 低耗档：data-perf=eco → 背景粒子关闭 · spinner 降速 · 性能条显示低耗",
          eco["tier"] == "eco" and eco["disp"] == "none" and "低耗" in eco["txt"] and eco["dur"] == "3s", eco)
    page.evaluate("window.__mtkdl.perfApply({tier:'boost', cpu:12, tool:5, mem:55, workers:4})")
    page.wait_for_timeout(200)
    page.evaluate("window.__mtkdl.perfApply({tier:'eco', severe:true, severeReasons:['CPU 96%','内存 93%'], cpu:96, tool:70, mem:93, memAvailMb:420, workers:1})")
    page.wait_for_timeout(500)
    wn = page.evaluate("""() => ({on: document.querySelector('#modal').classList.contains('on'),
        title: (document.querySelector('#modalBox .mhead b') || {}).textContent || '',
        txt: document.querySelector('#modalBox').textContent || '',
        stop: !!document.querySelector('#dlgPerfStop'), go: !!document.querySelector('#dlgPerfGo')})""")
    check("严重高负载 → 弹窗提醒是否继续（负载过高 · 提示数据可能出错 · 强制停止 / 继续）",
          wn["on"] and "负载过高" in wn["title"] and "是否继续" in wn["title"] and wn["stop"] and wn["go"]
          and "强制停止" in wn["txt"] and "继续" in wn["txt"] and "数据" in wn["txt"] and "出错" in wn["txt"],
          {k: (wn[k][:90] if isinstance(wn[k], str) else wn[k]) for k in wn})
    page.click("#dlgPerfGo")
    page.wait_for_timeout(600)
    w2 = page.evaluate("""() => ({modal: document.querySelector('#modal').classList.contains('on'),
        conn: !!window.__mtkdl.S.connecting, ov: document.querySelector('#opOv').classList.contains('on'),
        log: window.__mtkdl.Log.lines.filter(l => l.includes('高负载提醒')).slice(-2)})""")
    page.evaluate("window.__mtkdl.perfApply({tier:'eco', severe:true, severeReasons:['CPU 96%'], cpu:96, tool:70, mem:93, workers:1})")
    page.wait_for_timeout(400)
    w3 = page.evaluate("document.querySelector('#modal').classList.contains('on')")
    check("高负载提醒选「继续」→ 弹窗关 · 连接继续 · 45s 冷却内不重复弹",
          w2["modal"] is False and w2["conn"] is True and w2["ov"] is True and w3 is False
          and any("继续" in x for x in w2["log"]), (w2, w3))
    page.evaluate("window.__mtkdl.perfApply({tier:'boost', cpu:12, tool:5, mem:55, workers:4})")
    assert held, "connect 请求没被挂起"
    held[0].fulfill(status=200, content_type="application/json",
                    body=json.dumps({"ok": True, "result": {"ok": False, "error": "连接失败：没等到设备握手（模拟）"}}))
    page.wait_for_timeout(900)
    check("无设备连接失败后：回到第 1 步 · 弹窗可关",
          page.inner_text("#cStep").startswith("第 1 步") and page.locator("#modal.on").count() == 1,
          (page.inner_text("#cStep"), page.inner_text("#modalBox")[:80]))
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    page.unroute("**/api/rpc")

    # ---------------- 连接中点「停止连接」→ cancel_connect → 立刻回未连接 ----------------
    held2 = []
    cstate = {"cancel": 0}

    def _hold_cancel(route):
        try:
            req = json.loads(route.request.post_data or "{}")
        except Exception:
            req = {}
        if req.get("method") == "connect":
            held2.append(route)
            return
        if req.get("method") == "cancel_connect":
            cstate["cancel"] += 1
            # 真实后端：cancel_connect 置事件 → 挂着的 connect 立刻返回 cancelled
            while held2:
                try:
                    held2.pop().fulfill(status=200, content_type="application/json",
                        body=json.dumps({"ok": True, "result": {"ok": False, "cancelled": True, "error": "已停止连接"}}))
                except Exception:
                    pass
            route.continue_()      # 真发给后端（记 coverage；没有 connect 在跑也安全）
            return
        route.continue_()

    page.route("**/api/rpc", _hold_cancel)
    page.click("#btnConnect")
    wait("() => document.querySelector('#btnConnect').textContent.includes('停止')", timeout=8000)
    page.wait_for_timeout(700)
    page.click("#opStop")
    wait("() => !window.__mtkdl.S.connecting && document.querySelector('#btnConnect').textContent.includes('连接设备')", timeout=8000)
    page.wait_for_timeout(400)
    st = page.evaluate("""() => ({
        conn: !!window.__mtkdl.S.connecting, step: document.querySelector('#cStep').textContent,
        btn: document.querySelector('#btnConnect').textContent,
        stopShown: getComputedStyle(document.querySelector('#btnStop')).display !== 'none',
        logs: window.__mtkdl.Log.lines.filter(l => l.includes('[cancel]') || l.includes('已停止连接')).slice(-3)
    })""")
    check("连接中点「停止连接」→ cancel_connect → 立刻回未连接 · 停止按钮隐藏",
          cstate["cancel"] == 1 and st["conn"] is False and "连接设备" in st["btn"]
          and st["stopShown"] is False and "第 1 步" in st["step"]
          and any("已停止连接" in x for x in st["logs"]), (cstate, st))
    page.unroute("**/api/rpc")
    page.wait_for_timeout(400)

    # ---------------- Fastboot / ADB 检测 → 确认重启（路由伪造检测结果，不真重启） ----------------
    rstate = {"mode": "adb", "reboot": None}

    def _route_rpc(route):
        try:
            req = json.loads(route.request.post_data or "{}")
        except Exception:
            req = {}
        if req.get("method") == "fastboot":
            act = (req.get("params") or {}).get("action")
            if act == "detect":
                if rstate["mode"] == "adb":
                    res = {"ok": True, "result": {"ok": True, "fastboot": [], "adb": [{"serial": "ADB-SN-1", "state": "device"}], "found": True, "ms": 42}}
                else:
                    res = {"ok": True, "result": {"ok": True, "fastboot": ["FB-SN-1"], "adb": [], "found": True, "ms": 31}}
                route.fulfill(status=200, content_type="application/json", body=json.dumps(res))
                return
            if act in ("adb_reboot", "reboot"):
                rstate["reboot"] = act
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "result": {"ok": True, "text": ""}}))
                return
        route.continue_()

    page.route("**/api/rpc", _route_rpc)
    # 连接前先 detect：有 ADB 设备 → 不启动 120s 握手，直接弹窗确认重启
    page.click("#btnConnect")
    page.wait_for_selector("#dlgRebootGo", timeout=8000)
    page.wait_for_timeout(500)
    dlg = page.inner_text("#modalBox")
    check("连接前自动 detect(ADB) → 直接弹窗确认重启（不再傻等 MTK 握手）",
          "ADB" in dlg and "是否重启" in dlg and "adb reboot" in dlg and "音量上" in dlg, dlg[:200])
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    page.click("#fbDev")
    page.wait_for_selector("#dlgRebootGo", timeout=8000)
    page.wait_for_timeout(500)
    dlg = page.inner_text("#modalBox")
    check("detect(ADB): 弹窗含 ADB / 是否重启 / 教程 / adb reboot（普通重启）",
          "ADB" in dlg and "是否重启" in dlg and "教程" in dlg and "adb reboot" in dlg
          and "音量上" in dlg and "音量下" in dlg and "5 秒" in dlg, dlg[:200])
    page.click("#dlgRebootGo")
    page.wait_for_timeout(900)
    check("detect(ADB): 确认后执行 adb_reboot", rstate.get("reboot") == "adb_reboot", rstate)
    page.wait_for_timeout(700)
    rstate.update({"mode": "fastboot", "reboot": None})
    page.click("#fbDev")
    page.wait_for_selector("#dlgRebootGo", timeout=8000)
    page.wait_for_timeout(500)
    dlg = page.inner_text("#modalBox")
    check("detect(Fastboot): 弹窗含 Fastboot / 是否重启 / 教程",
          "Fastboot" in dlg and "是否重启" in dlg and "教程" in dlg and "fastboot reboot" in dlg
          and "音量上" in dlg, dlg[:200])
    page.click("#dlgRebootGo")
    page.wait_for_timeout(900)
    check("detect(Fastboot): 确认后执行 fastboot reboot", rstate.get("reboot") == "reboot", rstate)
    page.unroute("**/api/rpc")
    page.wait_for_timeout(700)

    # ---------------- 自动引导状态机：ADB 重启→握手（7s 没设备）→Fastboot 自动重启→握手→回到 ADB 弹窗 ----------------
    gstate = {"detect": 0, "connect": 0, "reboot": 0, "adb_reboot": 0}

    def _route_guide(route):
        try:
            req = json.loads(route.request.post_data or "{}")
        except Exception:
            req = {}
        m = req.get("method")
        act = (req.get("params") or {}).get("action")
        if m == "fastboot":
            if act == "detect":
                gstate["detect"] += 1
                n = gstate["detect"]
                if n == 1 or n >= 3:
                    res = {"ok": True, "result": {"ok": True, "fastboot": [], "adb": [{"serial": "ADB-GUIDE", "state": "device"}], "found": True, "ms": 40}}
                else:
                    res = {"ok": True, "result": {"ok": True, "fastboot": ["FB-GUIDE"], "adb": [], "found": True, "ms": 35}}
                route.fulfill(status=200, content_type="application/json", body=json.dumps(res))
                return
            if act == "adb_reboot":
                gstate["adb_reboot"] += 1
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "result": {"ok": True, "serial": "ADB-GUIDE", "text": ""}}))
                return
            if act == "reboot":
                gstate["reboot"] += 1
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "result": {"ok": True, "text": "Rebooting OK"}}))
                return
        if m == "connect":
            gstate["connect"] += 1
            # 模拟 7 秒内没等到握手
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "result": {"ok": False, "error": "连接失败：没等到设备握手（guide test）"}}))
            return
        route.continue_()

    page.evaluate("window.__mtkdl.S._guideOff = false")
    page.route("**/api/rpc", _route_guide)
    page.click("#btnConnect")                      # detect → ADB → 弹窗确认
    page.wait_for_selector("#dlgRebootGo", timeout=8000)
    page.wait_for_timeout(400)
    page.click("#dlgRebootGo")                     # adb reboot → 立刻握手 → 失败 → 7s 状态重检
    wait("() => window.__mtkdl.Log.lines.some(l => l.includes('检测到 Fastboot → 直接 fastboot reboot'))", timeout=20000)
    wait("() => window.__mtkdl.Log.lines.some(l => l.includes('检测到 ADB（回到系统）→ 弹窗确认重启'))", timeout=20000)
    page.wait_for_timeout(600)
    gtxt = page.inner_text("#modalBox")
    gok = (gstate["adb_reboot"] == 1 and gstate["reboot"] == 1 and gstate["connect"] == 2
           and "ADB" in gtxt and "是否重启" in gtxt
           and page.evaluate("window.__mtkdl.S._guideActive") is False)
    check("自动引导：ADB 重启→握手→7s 无设备→Fastboot 自动重启→再握手→回到 ADB 弹窗", gok, (gstate, gtxt[:120]))
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    page.unroute("**/api/rpc")
    page.evaluate("window.__mtkdl.S._guideOff = true")

    # ---------------- 强制停止（备份中）→ 全功能强制复位 ----------------
    page.evaluate("window.__mtkdl.S._guideOff = true")
    page.click("#btnConnect")
    wait("() => document.querySelector('#devchipTxt').textContent.includes('已连接')", timeout=30000)
    page.click('.dk[data-p="backup"]'); page.wait_for_timeout(600)
    held_bk = []

    def _hold_bk_route(route):
        try: req = json.loads(route.request.post_data or "{}")
        except Exception: req = {}
        if req.get("method") == "backup": held_bk.append(route); return
        route.continue_()

    page.route("**/api/rpc", _hold_bk_route)
    page.click("#bkCrit"); page.wait_for_timeout(500); page.fill("#dlgBkDir", bkdir); page.click("#dlgBkGo")
    wait("() => document.querySelector('#opOv').classList.contains('on')", timeout=8000)
    page.wait_for_timeout(800)            # 等备份对话框关闭动画结束（modal 还在 on 时不弹提醒）
    page.evaluate("window.__mtkdl.perfWarnReset()")
    page.evaluate("window.__mtkdl.perfApply({tier:'eco', severe:true, severeReasons:['CPU 96%','内存 93%'], cpu:96, tool:70, mem:93, memAvailMb:420, workers:1})")
    page.wait_for_selector("#dlgPerfStop", timeout=5000)
    page.click("#dlgPerfStop")           # 高负载提醒 →「强制停止」（直接 executeForceDisconnect，无二次确认）
    wait("() => !document.querySelector('#opOv').classList.contains('on')", timeout=8000)
    for h in held_bk:
        try: h.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "result": {"ok": False, "error": "已强制停止"}}))
        except Exception: pass
    page.wait_for_timeout(700)
    fst = page.evaluate("""() => ({conn: !!window.__mtkdl.S.connected, busy: !!window.__mtkdl.S.busy,
        bkRun: !!(window.__mtkdl.S.bk && window.__mtkdl.S.bk.running),
        chip: document.querySelector('#bkChip').textContent, badge: document.querySelector('#bkBadge').textContent,
        ring: document.querySelector('#bkRingState').textContent, items: document.querySelectorAll('#bkList .bki').length,
        listTxt: document.querySelector('#bkList').textContent.slice(0, 40), allst: document.querySelector('#bkAllStatus').textContent,
        bg: document.querySelector('#bgchip').textContent, bodyBusy: document.body.classList.contains('opbusy'),
        modal: document.querySelector('#modal').classList.contains('on')})""")
    check("强制停止（备份中）→ 全功能强制复位：弹窗关 / 未连接 / 备份页回初始",
          fst["conn"] is False and fst["busy"] is False and fst["bkRun"] is False
          and fst["chip"] == "未开始" and "待开始" in fst["badge"] and "等待开始" in fst["ring"]
          and fst["items"] == 0 and "点「备份关键分区」" in fst["listTxt"] and "强制断开" in fst["allst"]
          and "idle" in fst["bg"] and fst["bodyBusy"] is False and fst["modal"] is False, fst)
    page.unroute("**/api/rpc")
    page.click('.dk[data-p="connect"]'); page.wait_for_timeout(500)   # 回到连接页继续后续用例

    # ---------------- 卡死保护：强制断开（force_disconnect，无锁） ----------------
    page.click("#btnForce")
    page.wait_for_selector("#dlgOk", timeout=5000)
    page.click("#dlgOk")
    page.wait_for_timeout(800)
    fs = page.evaluate("""() => ({conn: !!window.__mtkdl.S.connected, busy: !!window.__mtkdl.S.busy,
        btn: document.querySelector('#btnConnect').textContent,
        log: window.__mtkdl.Log.lines.filter(l => l.includes('[force]')).slice(-2)})""")
    check("卡死保护「强制断开」→ force_disconnect → 状态复位（未连接/不忙）",
          fs["conn"] is False and fs["busy"] is False and "连接设备" in fs["btn"]
          and any("已强制断开" in x for x in fs["log"]), fs)

    # ---------------- remaining API coverage + graceful quit ----------------
    page.click("#fbDev")
    page.wait_for_selector("#modalBox .mnote", timeout=5000)
    page.wait_for_timeout(500)
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    for _m, _pr in [("state", {}), ("lastgpt", {}), ("set_slot", {"slot": "a"}), ("methods", {}),
                    ("update_check", {"source": "http://127.0.0.1:1/upd"}),
                    ("update_download", {"source": "http://127.0.0.1:1/upd"})]:
        page.evaluate("([m, pr]) => window.__mtkdl.rpc(m, pr)", [_m, _pr])
        page.wait_for_timeout(150)
    page.wait_for_timeout(400)
    b.close()

    import urllib.request
    try:
        urllib.request.urlopen(urllib.request.Request(url + "api/quit", data=b"{}", method="POST"), timeout=10).read()
    except Exception as e:
        print("quit err:", e)
    try:
        p.wait(timeout=15)
    except Exception:
        p.kill()

    called = []
    if os.path.isfile(cov):
        try:
            called = json.load(open(cov, encoding="utf-8"))
        except Exception:
            called = []
    expected = {"backup", "catalog", "cmd", "connect", "device_lp", "disconnect", "erase", "fastboot",
                "flash", "flash_plan", "gpt_backup", "gpt_rebuild", "gpt_restore", "gpt_verify", "lastgpt",
                "lk_analyze", "lk_patch", "methods", "options", "partitions", "payload_extract",
                "payload_info", "read", "restart", "restore", "scan", "selfcheck", "set_slot",
                "cancel_connect", "force_disconnect", "settings_get", "settings_set", "state", "super_extract", "super_info",
                "super_pack", "verify", "write", "tools_check", "pkg_inspect", "backup_diff", "hash_file", "slot_detect",
                "factory_reset", "preloader_write", "restore_preflight", "backup_names", "payload_plan", "payload_flash",
                "gpt_autofill", "gpt_layout", "gpt_analyze", "gpt_build", "gpt_flash",
                "firmware_scan", "firmware_flash", "rawaddr_plan", "rawaddr_run", "super_flash",
                "cancel_payload", "update_check", "update_download"}
    missing = sorted(expected - set(called))
    check("API 覆盖 63/63（本次 UI 流程实际调用）", not missing, missing)

print("\n==== errors:", len(errors))
for e in errors[:20]:
    print(e)
fails = [r for r in results if not r[1]]
print("==== %d/%d PASS" % (len(results) - len(fails), len(results)))
for f in fails:
    print("FAILED:", f[0], "::", f[2])
try:
    p.terminate(); p.wait(4)
except Exception:
    p.kill()
err = p.stderr.read()
if err.strip():
    print("stderr tail:", err[-2000:])
if os.path.isfile(cov):
    called = json.load(open(cov, encoding="utf-8"))
    print("methods called (%d):" % len(called), called)
print("SHOTS", SHOTS)
print("TMP", tmp)
sys.exit(0 if not fails else 1)
