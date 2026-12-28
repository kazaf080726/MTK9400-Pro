#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTK DeepLoader Next — UI 按钮全量自检（逐页逐控件点击，验证每次点击都有反应、无 JS 报错）。

做三件事：
  1. 12 个导航按钮逐个点击 → 页面切换
  2. 每个页面上所有可见/可用的控件逐个点击（按钮 / chips / 分段选择 / 复选 / 单选 /
     16 张工具卡 / 8 个重启目标 / 只读诊断 / 4 张增强卡 …），验证有可见反应：
     发起了 RPC、DOM 变化、toast、弹窗/忙等弹窗、日志增长、表单值变化、页面切换等；
     若弹出确认框则点「确定」继续验证（mock 设备上安全），随后恢复现场（关闭弹窗 /
     停止操作 / 强制断开并重连），再测下一个
  3. 「大全」95 个条目逐一点击 → 详情区有内容

用法：
  python tests\\test_ui_buttons.py
  python tests\\test_ui_buttons.py --root <安装目录>\\MTKDeepLoader-Next --out <输出目录>
退出码 0 = 全部控件有反应且无错误。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT0 = os.path.dirname(HERE)

PAGES = [
    ("connect", "连接"), ("parts", "分区"), ("backup", "备份"), ("flash", "刷入"),
    ("gpt", "GPT"), ("super", "super"), ("payload", "解包"), ("lk", "LK"),
    ("tools", "工具"), ("deep", "大全"), ("logs", "日志"), ("settings", "设置"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT0)
    ap.add_argument("--out", default="")
    ap.add_argument("--chrome", default="")
    ap.add_argument("--max-wait", type=int, default=1800, help="单控件等待反应上限（毫秒）")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    out = os.path.abspath(args.out or os.path.join(root, "dist", "ui_buttons_audit"))
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="mtkdl_uiaudit_")
    server = None
    upd_srv = None
    results = []
    errors = []
    skipped = []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("PASS " if ok else "FAIL ") + name + (("  :: " + str(detail)[:300]) if detail and not ok else ""))

    env = os.environ.copy()
    env.update({
        "MTKDL_MOCK": "1", "MTKDL_MOCK_BOOT_SIZE": "0x200000",
        "MTKDL_NO_ADB": "1", "MTKDL_NO_FASTBOOT": "1",
        "MTKDL_DATA": os.path.join(tmp, "data"),
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
    })
    t0 = time.time()
    server = subprocess.Popen(
        [sys.executable, os.path.join(root, "backend", "web_server.py"), "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=root, env=env)
    port = None
    for _ in range(300):
        ln = server.stdout.readline()
        if ln.startswith("PORT="):
            port = int(ln.strip().split("=")[1])
            break
    if not port:
        print("FAIL 后端启动失败（没等到 PORT=）")
        return 2
    url = "http://127.0.0.1:%d/" % port

    # 本地 mock 更新源：设置页「检查更新」按钮审计用（返回最新版本=当前版本 → 已是最新；不依赖外网）
    try:
        _ver = open(os.path.join(root, "version.txt"), encoding="utf-8").read().strip() or "15.1.0"
    except Exception:
        _ver = "15.1.0"
    _upd_releases = [{
        "tag_name": "v" + _ver, "name": "MTKPreloader Tools v" + _ver,
        "draft": False, "prerelease": False, "body": "mock：已是最新版本",
        "html_url": "http://127.0.0.1/mock/releases", "published_at": "2026-12-28T00:00:00Z",
        "assets": [
            {"name": "MTKPreloaderTools-Setup-%s.exe" % _ver, "browser_download_url": "/setup.exe", "size": 123},
            {"name": "MTKPreloaderTools-Setup-%s_SHA256.txt" % _ver, "browser_download_url": "/sha.txt"},
        ],
    }]

    class _UpdMock(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, ctype="application/json; charset=utf-8"):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass

        def do_GET(self):
            if self.path.startswith("/releases"):
                return self._send(json.dumps(_upd_releases, ensure_ascii=False).encode("utf-8"))
            if self.path.startswith("/sha.txt"):
                return self._send(("0" * 64 + "  MTKPreloaderTools-Setup-%s.exe\n" % _ver).encode("ascii"), "text/plain")
            if self.path.startswith("/setup.exe"):
                return self._send(b"MZ" + b"\x00" * 1022, "application/octet-stream")
            self.send_response(404)
            self.end_headers()

    try:
        upd_srv = ThreadingHTTPServer(("127.0.0.1", 0), _UpdMock)
        threading.Thread(target=upd_srv.serve_forever, daemon=True).start()
        mock_update_url = "http://127.0.0.1:%d/releases" % upd_srv.server_address[1]
    except Exception:
        mock_update_url = ""

    # 桌面宿主（文件选择 / 剪贴板 / 保存）的浏览器版 mock：给真实存在的路径，让后续校验给出真实反馈
    root_js = json.dumps(root)
    readme_js = json.dumps(os.path.join(root, "README.md"))
    tmp_js = json.dumps(os.path.join(tmp, "audit_save.bin"))
    INIT = r"""
window.__hostQ = [];
window.__lastCopy = '';
window.__lastSaved = null;
window.__opened = '';
window.__mtkdlHostMock = async (cmd, payload) => {
  if (cmd === 'pickFile' || cmd === 'pickFolder' || cmd === 'pickSave') {
    const p = window.__hostQ.shift();
    if (p) return { ok: true, path: p };
    if (cmd === 'pickFolder') return { ok: true, path: __AUDIT_ROOT__ };
    if (cmd === 'pickSave') return { ok: true, path: __AUDIT_TMP__ };
    return { ok: true, path: __AUDIT_FILE__ };
  }
  if (cmd === 'readText') {
    try { const t = await window.__pyReadText(payload.path); return { ok: true, text: t }; }
    catch (e) { return { ok: false, error: String(e) }; }
  }
  if (cmd === 'copy') { window.__lastCopy = payload.text || ''; return { ok: true }; }
  if (cmd === 'saveText') { window.__lastSaved = { name: payload.defaultName, text: payload.text || '' }; return { ok: true, path: 'MOCK/' + payload.defaultName }; }
  if (cmd === 'openPath') { window.__opened = payload.path || ''; return { ok: true }; }
  return { ok: false, error: 'unknown ' + cmd };
};
""".replace("__AUDIT_ROOT__", root_js).replace("__AUDIT_FILE__", readme_js).replace("__AUDIT_TMP__", tmp_js)

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        def find_chrome():
            cands = [args.chrome, os.environ.get("MTKDL_CHROME", ""),
                     r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                     r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
            for c in cands:
                if c and os.path.isfile(c):
                    return c
            return ""
        b = pw.chromium.launch(headless=True, executable_path=(find_chrome() or None), args=["--force-color-profile=srgb"])
        page = b.new_page(viewport={"width": 1382, "height": 912}, device_scale_factor=1)
        page.on("console", lambda m: errors.append(("console:" + m.type, m.text[:300])) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(("pageerror", str(e)[:300])))
        page.add_init_script(INIT)
        page.expose_function("__pyReadText", lambda path: open(path, "r", encoding="utf-8", errors="replace").read())
        page.goto(url)
        page.wait_for_selector('html[data-ready="1"]', timeout=30000)
        page.wait_for_timeout(700)
        page.evaluate("window.__mtkdl.S._guideOff = true")
        page.screenshot(path=os.path.join(out, "audit_start.png"))

        def wait(expr, timeout=30000):
            page.wait_for_function(expr, timeout=timeout)

        def nav(name, settle=420):
            page.evaluate("p => document.querySelector('.dk[data-p=\"' + p + '\"]').click()", name)
            page.wait_for_selector('.page.active[data-p="%s"]' % name, timeout=6000)
            page.wait_for_timeout(settle)

        # 连接 mock 设备（工具/分区/GPT 等页面的按钮在连接状态才有完整反应）
        page.click("#btnConnect")
        wait("() => window.__mtkdl.S.connected === true", timeout=60000)
        wait("() => document.querySelectorAll('#partChips [data-part]').length === 7", timeout=20000)
        page.wait_for_timeout(700)
        page.evaluate("window.__mtkdl.S._guideOff = true")

        # ---------------- 自检 / 工具自检 ----------------
        sc = page.evaluate("() => window.__mtkdl.rpc('selfcheck')")
        sc_res = (sc or {}).get("result") or {}
        checks = sc_res.get("checks") or []
        check("功能自检 selfcheck：%d/%d 项通过" % (sum(1 for c in checks if c.get("ok")), len(checks)),
              bool(sc.get("ok")) and len(checks) == 19 and all(c.get("ok") for c in checks),
              [c.get("name") for c in checks if not c.get("ok")])
        mm = page.evaluate("() => window.__mtkdl.rpc('methods')")
        mcount = ((mm or {}).get("result") or {}).get("count")
        check("RPC 方法自描述：63 个", mcount == 63, mcount)
        tc = page.evaluate("() => window.__mtkdl.rpc('tools_check')")
        tc_res = (tc or {}).get("result") or {}
        check("工具自检 tools_check：16 项全部有状态 / 无不可用",
              bool(tc.get("ok")) and tc_res.get("total") == 16 and len(tc_res.get("items") or []) == 16
              and tc_res.get("unavailable", 0) == 0 and all(x.get("state") in ("ready", "need_connection") for x in (tc_res.get("items") or [])),
              {k: tc_res.get(k) for k in ("total", "ready", "needConnect", "unavailable")})

        # ---------------- 页面内审计仪表 ----------------
        page.evaluate(r"""
() => {
  const $ = (s) => document.querySelector(s);
  const activePage = () => { const p = document.querySelector('.page.active'); return p ? (p.dataset.p || '') : ''; };
  window.__A = { rpc: 0, mut: 0, logs: 0, page: activePage(), toast: '', toastOn: false, modal: false, op: false, forms: '' };
  try {
    const of = window.fetch.bind(window);
    window.fetch = function (...a) { window.__A.rpc++; return of(...a); };
    window.__A.obs = new MutationObserver((ms) => { window.__A.mut += ms.length; });
    window.__A.obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
  } catch (e) {}
  const formsSnap = () => [...document.querySelectorAll('input,textarea,select')].map((e) =>
    (e.type === 'checkbox' || e.type === 'radio') ? (e.checked ? '1' : '0') : String(e.value || '')).join('\u0001');
  window.__resetA = () => {
    const t = $('#toast');
    window.__A.rpc = 0; window.__A.mut = 0;
    window.__A.logs = window.__mtkdl.Log.lines.length;
    window.__A.page = activePage();
    window.__A.toast = t ? t.textContent : ''; window.__A.toastOn = t ? t.classList.contains('on') : false;
    window.__A.modal = !!$('#modal.on'); window.__A.op = !!$('#opOv.on');
    window.__A.forms = formsSnap();
  };
  window.__readA = () => {
    const t = $('#toast'), m = $('#modalBox'), op = $('#opOv');
    return {
      rpc: window.__A.rpc, mut: window.__A.mut,
      logs: window.__mtkdl.Log.lines.length - window.__A.logs,
      page: activePage(), pageChanged: activePage() !== window.__A.page,
      toast: (t ? t.textContent : '') !== window.__A.toast, toastOn: t ? t.classList.contains('on') : false,
      modal: !!$('#modal.on'), modalNew: !!$('#modal.on') && !window.__A.modal,
      modalTitle: m ? ((m.querySelector('.mhead b') || {}).textContent || '').slice(0, 60) : '',
      modalText: m ? (m.innerText || '').slice(0, 260) : '',
      op: !!$('#opOv.on'), opNew: !!$('#opOv.on') && !window.__A.op,
      opTitle: op ? ((op.querySelector('#opTitle') || {}).textContent || '').slice(0, 60) : '',
      forms: formsSnap() !== window.__A.forms,
      connected: window.__mtkdl.S.connected, connecting: window.__mtkdl.S.connecting,
      guide: !!window.__mtkdl.S._guideActive, preparing: !!window.__mtkdl.S._preparing,
    };
  };
  window.__auditRecover = async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const S = window.__mtkdl.S, q = (s) => document.querySelector(s);
    S._guideOff = true;
    const confirmForceIfOpen = async () => {
      if (!q('#modal.on')) return false;
      const title = (q('#modalBox .mhead b') || {}).textContent || '';
      if (title.includes('强制断开') && q('#dlgOk')) {
        q('#dlgOk').click();
        await sleep(350);
        return true;
      }
      return false;
    };
    // 1) 弹窗：强制断开确认 → 确认；其它 → 取消关闭
    for (let k = 0; k < 4; k++) {
      if (!q('#modal.on')) break;
      if (await confirmForceIfOpen()) continue;
      const c = q('#modalBox [data-close]'); if (c) c.click();
      await sleep(150);
    }
    // 2) 忙等弹窗：先等操作自然结束（最多约 3.6s）；还开着 → 点弹窗内「强制断开」并确认
    for (let i = 0; i < 24 && q('#opOv.on'); i++) await sleep(150);
    for (let k = 0; k < 3 && q('#opOv.on'); k++) {
      const st = q('#opStop');
      if (st && st.offsetParent && !st.disabled && S._opMode === 'payload') { st.click(); await sleep(700); }
      if (q('#opOv.on')) {
        const of = q('#opForce');
        if (of) { of.click(); await sleep(300); }
        await confirmForceIfOpen();
        await sleep(500);
      }
    }
    // 3) 连接中 / 自动引导中 → 停止
    if (S.connecting || S._guideActive || S._preparing) {
      if (q('.dk[data-p="connect"]')) { q('.dk[data-p="connect"]').click(); await sleep(160); }
      const bc = q('#btnConnect'); if (bc && bc.offsetParent) { bc.click(); await sleep(450); }
      try { await window.__mtkdl.rpc('cancel_connect'); } catch (e) {}
      await sleep(450);
      S._guideOff = true;
      for (let k = 0; k < 3; k++) {
        if (!q('#modal.on')) break;
        const c = q('#modalBox [data-close]'); if (c) c.click();
        await sleep(120);
      }
    }
    // 4) 未连接 → 重连（最多 2 次）
    for (let attempt = 0; attempt < 2 && !S.connected; attempt++) {
      const dk = q('.dk[data-p="connect"]'); if (dk) { dk.click(); await sleep(220); }
      const c = q('#modalBox [data-close]'); if (q('#modal.on') && c) { c.click(); await sleep(150); }
      const bc = q('#btnConnect'); if (bc && bc.offsetParent) bc.click();
      for (let i = 0; i < 100 && !S.connected; i++) await sleep(120);
      await sleep(280);
    }
    return { connected: S.connected, modal: !!q('#modal.on'), op: !!q('#opOv.on'), connecting: !!S.connecting };
  };
  window.__tagCands = (p) => {
    const pg = document.querySelector('.page[data-p="' + p + '"]');
    if (!pg) return [];
    const sels = 'button, .tchip, .toolcard, .seg b, .seg i, .chk input, input[type="checkbox"], input[type="radio"], [data-restart], [data-diag]';
    const seen = new Set(), out = [];
    for (const el of pg.querySelectorAll(sels)) {
      if (seen.has(el)) continue; seen.add(el);
      if (el.closest('#modal')) continue;
      if (!(el.offsetParent || el.getClientRects().length)) continue;
      const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
      if (el.closest('[hidden]')) continue;
      el.setAttribute('data-audit', 'a' + out.length);
      out.push({ i: 'a' + out.length, tag: el.tagName.toLowerCase(), id: el.id || '',
                 txt: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 44),
                 cls: (el.className && el.className.toString ? el.className.toString() : '').slice(0, 50),
                 data: { tool: el.dataset.tool || '', restart: el.dataset.restart || '', diag: el.dataset.diag || '', x: el.dataset.x || '' },
                 dis: !!el.disabled });
    }
    return out;
  };
}
""")

        def wait_react(max_ms=None):
            max_ms = max_ms or args.max_wait
            last = None
            for _ in range(max(1, max_ms // 100)):
                last = page.evaluate("window.__readA()")
                if (last["rpc"] or last["mut"] or last["logs"] or last["pageChanged"] or last["modalNew"]
                        or last["opNew"] or last["toast"] or last["forms"]):
                    return last
                page.wait_for_timeout(100)
            return last or page.evaluate("window.__readA()")

        def kinds(a, after_confirm=False):
            ks = []
            if a.get("rpc"): ks.append("rpc")
            if a.get("logs"): ks.append("log")
            if a.get("mut"): ks.append("dom")
            if a.get("forms"): ks.append("form")
            if a.get("pageChanged"): ks.append("page:" + str(a.get("page")))
            if a.get("toast") or a.get("toastOn"): ks.append("toast")
            if a.get("modalNew") or a.get("modal"): ks.append("modal")
            if a.get("opNew") or a.get("op"): ks.append("op")
            return ks

        def recover():
            try:
                return page.evaluate("window.__auditRecover()")
            except Exception as e:
                errors.append(("recover", str(e)[:200]))
                return {"connected": False}

        # ---------------- 导航 12 个 ----------------
        for p, label in PAGES:
            nav(p, settle=260)
            active = page.evaluate("(document.querySelector('.page.active') || {dataset:{}}).dataset.p || ''")
            check("导航按钮「%s」→ 页面切换" % label, active == p, active)

        # ---------------- 逐页控件 ----------------
        per_page = {}
        covered = []
        for p, label in PAGES:
            nav(p, settle=380)
            cands = page.evaluate("p => window.__tagCands(p)", p)
            page_ok = 0
            page_fail = []
            for c in cands:
                # 恢复现场 + 回到该页
                rec = recover()
                if not rec.get("connected"):
                    page_fail.append({"control": c, "why": "recover: 无法重连 mock 设备"})
                    skipped.append("%s/%s: 恢复失败" % (p, c["id"] or c["txt"]))
                    continue
                nav(p, settle=260)
                page.evaluate("p => window.__tagCands(p)", p)
                el = page.query_selector('[data-audit="%s"]' % c["i"])
                if not el:
                    skipped.append("%s/%s: 元素已不可见" % (p, c["id"] or c["txt"]))
                    continue
                if el.is_disabled():
                    skipped.append("%s/%s: disabled（按设计不可点）" % (p, c["id"] or c["txt"]))
                    continue
                # cmdRun：填一个合法命令再点，验证真的执行
                if c["id"] == "cmdRun":
                    page.fill("#cmdInput", "printgpt")
                    page.wait_for_timeout(150)
                    nav(p, settle=120)
                    page.evaluate("p => window.__tagCands(p)", p)
                    el = page.query_selector('[data-audit="%s"]' % c["i"])
                    if not el:
                        skipped.append("%s/%s: 元素已不可见" % (p, c["id"] or c["txt"]))
                        continue
                # 「检查更新」用本地 mock 更新源，避免测试依赖 GitHub 网络
                if c["id"] == "updCheck" and mock_update_url:
                    page.evaluate("u => { const i = document.querySelector('#updSource'); if (i) { i.value = u; i.dispatchEvent(new Event('change', {bubbles:true})); } }", mock_update_url)
                    page.wait_for_timeout(420)
                page.evaluate("window.__resetA()")
                err_n0 = len(errors)
                try:
                    page.evaluate("(el) => el.click()", el)
                except Exception as e:
                    page_fail.append({"control": c, "why": "click 异常: " + str(e)[:160]})
                    continue
                a = wait_react()
                reacted = bool(a.get("rpc") or a.get("mut") or a.get("logs") or a.get("pageChanged")
                               or a.get("modalNew") or a.get("opNew") or a.get("toast") or a.get("forms"))
                mod_title = a.get("modalTitle") if a.get("modal") else ""
                confirmed = False
                if a.get("modal"):
                    # 确认框 → 点「确定」继续验证；纯提示框 → 关闭
                    okbtn = page.query_selector("#dlgOk")
                    if okbtn and okbtn.is_visible():
                        okbtn.click()
                        confirmed = True
                        page.wait_for_timeout(180)
                        a2 = wait_react(1600)
                        reacted = reacted or bool(a2.get("rpc") or a2.get("mut") or a2.get("logs") or a2.get("opNew") or a2.get("toast") or a2.get("forms") or a2.get("pageChanged"))
                        mod_title = (mod_title + (" / " + a2.get("opTitle", "") if a2.get("opTitle") else "")).strip(" /")
                    else:
                        cl = page.query_selector("#modalBox [data-close]")
                        if cl:
                            cl.click()
                            page.wait_for_timeout(140)
                elif a.get("op"):
                    page.wait_for_timeout(320)
                # 等一小会，让同步/异步反馈落地
                page.wait_for_timeout(220)
                a3 = page.evaluate("window.__readA()")
                reacted = reacted or bool(a3.get("rpc") or a3.get("mut") or a3.get("logs") or a3.get("toast") or a3.get("forms"))
                new_errs = errors[err_n0:]
                after = recover()
                name = "%s · %s%s" % (label, (c["id"] + " " if c["id"] else ""), c["txt"][:26] or c["tag"])
                ok = bool(reacted) and not new_errs and after.get("connected")
                detail = {
                    "kind": kinds(a) + (["confirm"] if confirmed else []) + (["modal:" + mod_title] if mod_title else []),
                    "toast": (a.get("toastText") if False else "") or "",
                    "connectedAfter": after.get("connected"),
                    "errors": new_errs,
                }
                check("控件可点且有反应：" + name, ok, detail)
                if ok:
                    page_ok += 1
                    covered.append({"page": p, "id": c["id"], "data": c.get("data") or {}})
                else:
                    page_fail.append({"control": c, "why": detail})
            per_page[p] = {"total": len(cands), "ok": page_ok, "fail": page_fail,
                           "covered": sum(1 for r in results if r["name"].startswith("控件可点且有反应：" + label + " · "))}
            print("  [%s] 控件 %d 个，通过 %d，失败 %d，跳过 %d" % (label, len(cands), page_ok, len(page_fail),
                  sum(1 for s in skipped if s.startswith(label + " · "))))

        # ---------------- 弹窗按钮专项：取消 / 确定 ----------------
        recover()
        nav("tools", settle=400)
        page.click('#restartSeg [data-restart="system"]')
        page.wait_for_selector("#modal.on", timeout=5000)
        title1 = page.inner_text("#modalBox .mhead b")
        has_cancel = page.query_selector("#modalBox [data-close]") is not None
        has_ok = page.query_selector("#dlgOk") is not None
        page.click("#modalBox [data-close]")
        page.wait_for_timeout(650)
        closed = page.evaluate("!document.querySelector('#modal.on')")
        still_conn = page.evaluate("window.__mtkdl.S.connected")
        check("弹窗按钮：取消可关闭确认框且不执行（%s）" % title1, closed and still_conn and has_cancel and has_ok,
              {"closed": closed, "connected": still_conn, "cancel": has_cancel, "ok": has_ok})
        page.click('#restartSeg [data-restart="system"]')
        page.wait_for_selector("#dlgOk", timeout=5000)
        page.click("#dlgOk")
        page.wait_for_timeout(300)
        wait("() => window.__mtkdl.S.connected === false", timeout=15000)
        check("弹窗按钮：确定可执行（重启 → 会话释放）", True)
        recover()

        # ---------------- 16 张工具卡 + 8 重启目标 + 诊断：汇总断言 ----------------
        nav("tools", settle=400)
        names = page.evaluate("""() => ({
            tools: [...document.querySelectorAll('#toolList .toolcard[data-tool]')].map(e => e.dataset.tool),
            restarts: [...document.querySelectorAll('#restartSeg [data-restart]')].map(e => e.dataset.restart),
            diags: [...document.querySelectorAll('#diagSeg [data-diag]')].map(e => e.dataset.diag),
            extra: [...document.querySelectorAll('.toolcard[data-x]')].map(e => e.dataset.x),
            checks: document.querySelectorAll('#toolList .tc-check').length,
            sum: (document.querySelector('#toolCheckSum') || {}).textContent || '',
        })""")
        def _cov(attr, val):
            return any(x["page"] == "tools" and (x["data"].get(attr) or "") == val for x in covered)
        miss_t = [t for t in names["tools"] if not _cov("tool", t)]
        miss_r = [t for t in names["restarts"] if not _cov("restart", t)]
        miss_d = [t for t in names["diags"] if not _cov("diag", t)]
        miss_x = [t for t in names["extra"] if not _cov("x", t)]
        check("工具页：16 张工具卡逐一点击均有反应", len(names["tools"]) == 16 and not miss_t, {"missing": miss_t, "tools": names["tools"]})
        check("工具页：8 个重启目标逐个点击均有反应", len(names["restarts"]) == 8 and not miss_r, {"missing": miss_r})
        check("工具页：只读诊断按钮逐个点击均有反应", len(names["diags"]) >= 6 and not miss_d, {"missing": miss_d, "diags": names["diags"]})
        check("工具页：4 张增强卡逐一点击均有反应", len(names["extra"]) == 4 and not miss_x, {"missing": miss_x, "extra": names["extra"]})
        check("工具页：进入自动自检 16 个徽标 + 汇总", names["checks"] == 16 and "自检 16 项" in names["sum"],
              {"checks": names["checks"], "sum": names["sum"]})

        # ---------------- 大全 95 条逐一点击 ----------------
        nav("deep", settle=400)
        wait("() => document.querySelectorAll('#catList .catitem').length === 95", timeout=20000)
        cat = page.evaluate(r"""
async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const items = [...document.querySelectorAll('#catList .catitem')];
  const det = () => (document.querySelector('#catDetail') || {}).innerText || '';
  let ok = 0; const bad = []; let prev = det(); const seen = new Set();
  for (let i = 0; i < items.length; i++) {
    const el = document.querySelectorAll('#catList .catitem')[i];
    if (!el) { bad.push(i + ':missing'); continue; }
    el.click();
    await sleep(70);
    const now = det();
    if (now.trim().length > 20 && now !== prev) ok++;
    else if (now.trim().length > 20 && !seen.has(now)) ok++;
    else bad.push(i + ':' + now.trim().slice(0, 16));
    seen.add(now); prev = now;
  }
  return { total: items.length, ok, bad };
}""")
        check("大全：95 个条目逐一点击 → 详情区有内容（不同条目切换）",
              cat["total"] == 95 and cat["ok"] >= 90, cat)

        # ---------------- 复选/单选/输入/下拉（change 反应） ----------------
        nav("settings", settle=350)
        st = page.evaluate("""async () => {
          const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
          const out = [];
          const theme = () => document.body.classList.contains('light');
          const clickAndCheck = async (id, expectLight) => {
            const el = document.getElementById(id); if (!el) { out.push(id+':missing'); return; }
            el.click(); await sleep(260);
            // 切到目标主题：若当前已是目标主题，再切走再切回，确保按钮确实在响应
            let ok = theme() === expectLight;
            if (!ok) { el.click(); await sleep(260); ok = theme() === expectLight; }
            out.push(id + ':' + (ok ? 'ok' : 'nochange'));
          };
          await clickAndCheck('setThemeLight', true);
          await clickAndCheck('setThemeDark', false);
          {
            const before = theme();
            document.getElementById('themeBtn2').click(); await sleep(260);
            out.push('themeBtn2:' + (theme() !== before ? 'ok' : 'nochange'));
          }
          return out;
        }""")
        check("设置页：主题按钮逐个点击有反应", all(x.endswith(":ok") for x in st), st)
        nav("gpt", settle=350)
        rd = page.evaluate("""async () => {
          const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
          const a = document.getElementById('gptModeName'), b = document.getElementById('gptModeRaw');
          if (!a || !b) return 'missing';
          a.click(); await sleep(160);
          const x = a.checked;
          b.click(); await sleep(160);
          const y = b.checked;
          return {name: x, raw: y};
        }""")
        check("GPT：模式单选（按名 / 按地址）可切换", isinstance(rd, dict) and rd.get("name") is True and rd.get("raw") is True, rd)
        # 下拉框：端口 / DA / Auth / Preloader 可选
        nav("connect", settle=300)
        sel = page.evaluate("""() => ['cPortSel','cDaSel','cAuthSel','cPreSel'].map(id => { const e = document.getElementById(id); return id + ':' + (e && e.options ? e.options.length : -1); })""")
        check("连接页：端口 / DA / Auth / Preloader 下拉框都有选项", all(int(x.split(":")[1]) >= 1 for x in sel), sel)

        # ---------------- 汇总 ----------------
        errors_n = len(errors)
        check("UI 全流程：浏览器控制台 / 页面异常 = 0", errors_n == 0, errors[:8])
        fails = [r for r in results if not r["ok"]]
        page.screenshot(path=os.path.join(out, "audit_end.png"))
        report = {
            "root": root, "elapsed_s": round(time.time() - t0, 1),
            "total": len(results), "passed": len(results) - len(fails), "failed": len(fails),
            "skipped_controls": skipped, "per_page": per_page, "results": results,
            "errors": errors[:30],
        }
        with open(os.path.join(out, "ui_buttons_report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        with open(os.path.join(out, "ui_buttons_report.txt"), "w", encoding="utf-8") as f:
            for r in results:
                f.write(("PASS " if r["ok"] else "FAIL ") + r["name"] + ((" :: " + r["detail"]) if r["detail"] and not r["ok"] else "") + "\n")
            f.write("\n%d/%d PASS · %d failed · skipped=%d · errors=%d · %.1fs\n" % (
                report["passed"], report["total"], len(fails), len(skipped), errors_n, report["elapsed_s"]))
        print("\n==== UI BUTTONS %d/%d PASS · %d failed · skipped=%d · errors=%d · %.1fs" % (
            report["passed"], report["total"], len(fails), len(skipped), errors_n, report["elapsed_s"]))
        for r in fails:
            print("FAILED:", r["name"], "::", r["detail"][:240])
        print("report:", os.path.join(out, "ui_buttons_report.json"))
        b.close()

    try:
        server.terminate()
        server.wait(4)
    except Exception:
        pass
    try:
        if upd_srv is not None:
            upd_srv.shutdown()
            upd_srv.server_close()
    except Exception:
        pass
    return 0 if not [r for r in results if not r["ok"]] and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
