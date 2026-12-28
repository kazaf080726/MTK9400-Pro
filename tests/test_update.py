#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTKPreloader Tools — 应用内更新专项自检。

覆盖：
  A. 更新核心（backend/update.py）：版本比较 / 源规范化 / GitHub Release 资产匹配（忽略旧产品 Release）/
     已是最新 / 缺 SHA256 拒绝 / 自定义 JSON 清单源 / SHA256 不匹配拒绝 / 下载校验成功 / 进度回调。
  B. 后端 RPC（真实 web_server）：/api/health（名称/版本/默认源）、settings.updateSource、
     update_check、update_download。
  C. 设置页 UI（Playwright + mock host）：
     品牌/版本显示；检查更新 → 已是最新；发现新版本 → 弹窗「否 / 是」；
     点「否」不执行；点「是」→ 下载校验 → Host.updateApply 收到受信任临时目录的 Setup；
     恢复默认更新源；检查失败弹窗；console/pageerror = 0。

用法：python tests\\test_update.py [--root <安装目录>\\MTKDeepLoader-Next] [--out <输出目录>]
退出码 0 = 全过。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT0 = os.path.dirname(HERE)
TMP_PREFIX = "MTKPreloaderTools-update-"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT0)
    ap.add_argument("--out", default="")
    ap.add_argument("--chrome", default="")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    out = os.path.abspath(args.out or os.path.join(root, "dist", "update_test"))
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="mtkdl_update_test_")
    results = []
    errors = []
    servers = []
    started = time.time()

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": str(detail)[:700]})
        print(("PASS " if ok else "FAIL ") + name + (("  :: " + str(detail)[:320]) if detail and not ok else ""))

    sys.path.insert(0, os.path.join(root, "backend"))
    import update as upd

    ver = open(os.path.join(root, "version.txt"), encoding="utf-8").read().strip()
    newver = "15.2.0"
    setup_name = "MTKPreloaderTools-Setup-%s.exe" % newver
    setup_bytes = b"MZ" + (b"MTKPreloaderTools-update-fixture-" + bytes(range(256))) * 1000
    sha = hashlib.sha256(setup_bytes).hexdigest()
    wrong_sha = "0" * 64

    def rel(tag, assets, body="", name=None):
        return {"tag_name": "v" + tag, "name": name or ("MTKPreloader Tools v" + tag),
                "draft": False, "prerelease": False, "body": body,
                "html_url": "http://example.invalid/releases/" + tag, "published_at": "2026-12-28T00:00:00Z",
                "assets": assets}

    def asset(name, path, size=0, digest=""):
        a = {"name": name, "browser_download_url": path, "size": size}
        if digest:
            a["digest"] = digest
        return a

    old_rel = rel("2.1.1", [asset("MTKDeepLoader.exe", "/setup.exe", len(setup_bytes)),
                            asset("MTKDeepLoader_SHA256.txt", "/sha.txt")], name="MTK DeepLoader v2.1.1")
    new_rel = rel("15.2.0", [asset("MTKPreloaderTools-Setup-%s.exe" % newver, "/setup.exe", len(setup_bytes)),
                             asset("MTKPreloaderTools-Setup-%s_SHA256.txt" % newver, "/sha.txt")],
                  body="## MTKPreloader Tools v15.2.0\n- 应用内更新测试\n- 修复若干问题\n- SHA256: " + sha)
    now_rel = rel(ver, [asset("MTKPreloaderTools-Setup-%s.exe" % ver, "/setup.exe", len(setup_bytes)),
                        asset("MTKPreloaderTools-Setup-%s_SHA256.txt" % ver, "/sha.txt")], body="当前最新")
    nosha_rel = rel("15.2.0", [asset("MTKPreloaderTools-Setup-%s.exe" % newver, "/setup.exe", len(setup_bytes))], body="没有校验信息")
    badsha_rel = rel("15.2.0", [asset("MTKPreloaderTools-Setup-%s.exe" % newver, "/setup.exe", len(setup_bytes)),
                                asset("MTKPreloaderTools-Setup-%s_SHA256.txt" % newver, "/sha-bad.txt")], body="错误校验值")
    manifest_obj = {"version": newver, "url": "/setup.exe", "sha256": sha, "notes": "自定义 JSON 清单源", "size": len(setup_bytes),
                    "page_url": "http://example.invalid/manifest"}

    class MockHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, ctype="application/json; charset=utf-8", code=200):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass

        def do_GET(self):
            p = self.path.split("?", 1)[0]
            if p == "/releases":
                return self._send(json.dumps([old_rel, now_rel, new_rel], ensure_ascii=False))
            if p == "/releases-now":
                return self._send(json.dumps([old_rel, now_rel], ensure_ascii=False))
            if p == "/releases-old":
                return self._send(json.dumps([old_rel], ensure_ascii=False))
            if p == "/releases-nosha":
                return self._send(json.dumps([old_rel, nosha_rel], ensure_ascii=False))
            if p == "/releases-badsha":
                return self._send(json.dumps([badsha_rel], ensure_ascii=False))
            if p == "/manifest.json":
                return self._send(json.dumps(manifest_obj, ensure_ascii=False))
            if p == "/sha.txt":
                return self._send(sha + "  " + setup_name + "\n", "text/plain")
            if p == "/sha-bad.txt":
                return self._send(wrong_sha + "  " + setup_name + "\n", "text/plain")
            if p == "/setup.exe":
                return self._send(setup_bytes, "application/octet-stream")
            return self._send("not found", "text/plain", 404)

    mock = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    servers.append(mock)
    base = "http://127.0.0.1:%d" % mock.server_address[1]
    src = base + "/releases"
    now_src = base + "/releases-now"
    old_src = base + "/releases-old"
    nosha_src = base + "/releases-nosha"
    badsha_src = base + "/releases-badsha"
    manifest_src = base + "/manifest.json"
    wproc = None

    try:
        # ---------------- A. 更新核心 ----------------
        check("更新核心：版本号读取 version.txt", upd.current_version() == ver, upd.current_version())
        check("更新核心：版本比较 v15.2.0 > v15.1.0 > v2.1.1",
              upd.version_key("v15.2.0") > upd.version_key(ver) > upd.version_key("v2.1.1"), "")
        rs = upd.resolve_source("https://github.com/kazaf080726/MTK9400-Pro")
        check("更新源：GitHub 仓库地址 → releases API",
              rs["fetch_url"] == "https://api.github.com/repos/kazaf080726/MTK9400-Pro/releases?per_page=100", rs)
        rs2 = upd.resolve_source("github.com/owner/repo/releases")
        check("更新源：github.com 简写 / releases 页面也可识别",
              rs2["fetch_url"] == "https://api.github.com/repos/owner/repo/releases?per_page=100", rs2)
        rs3 = upd.resolve_source(manifest_src)
        check("更新源：自定义 HTTP JSON 地址保留原样", rs3["kind"] == "manifest" and rs3["fetch_url"] == manifest_src, rs3)

        r = upd.check_update(src, current=ver)
        check("检查更新：选中最高版本、忽略旧产品 Release、读到 SHA256",
              r.get("ok") is True and r.get("available") is True and r.get("latest") == newver
              and (r.get("asset") or {}).get("name") == setup_name and r.get("sha256") == sha
              and (r.get("release") or {}).get("tag") == "v15.2.0", r)
        check("检查更新：更新说明来自 Release body", "应用内更新测试" in ((r.get("release") or {}).get("notes") or ""),
              (r.get("release") or {}).get("notes"))
        r_old = upd.check_update(old_src, current=ver)
        check("检查更新：只有旧产品 Release → 明确报错（不误更新）",
              r_old.get("ok") is False and "没有找到 MTKPreloader Tools 安装包" in (r_old.get("error") or ""), r_old)
        r_now = upd.check_update(now_src, current=ver)
        check("检查更新：当前已是最新版本 → available=False",
              r_now.get("ok") is True and r_now.get("available") is False and r_now.get("latest") == ver, r_now)
        r_nosha = upd.check_update(nosha_src, current=ver)
        check("检查更新：缺少 SHA256 校验信息 → 拒绝自动更新",
              r_nosha.get("ok") is False and "SHA256" in (r_nosha.get("error") or ""), r_nosha)
        r_man = upd.check_update(manifest_src, current=ver)
        check("检查更新：自定义 JSON 清单源可用",
              r_man.get("ok") is True and r_man.get("available") is True and r_man.get("latest") == newver
              and r_man.get("sha256") == sha, r_man)

        r_bad = upd.download_update(badsha_src, current=ver)
        bad_dir = os.path.join(tempfile.gettempdir(), TMP_PREFIX + newver)
        bad_left = os.path.isfile(os.path.join(bad_dir, setup_name))
        check("下载校验：SHA256 不匹配 → 失败，且不保留安装包",
              r_bad.get("ok") is False and "SHA256" in (r_bad.get("error") or "") and not bad_left, r_bad)

        prog = []
        r_dl = upd.download_update(src, current=ver, progress=lambda pct, got, total: prog.append((pct, got, total)))
        dpath = r_dl.get("setup_path") or ""
        check("下载校验：成功写入临时目录并通过 SHA256 / 大小校验",
              r_dl.get("ok") is True and os.path.isfile(dpath) and r_dl.get("sha256") == sha
              and os.path.getsize(dpath) == len(setup_bytes) and r_dl.get("version") == newver, r_dl)
        check("下载校验：进度回调 ≥2 次且到达 100%",
              len(prog) >= 2 and prog[-1][0] == 100 and prog[-1][1] == len(setup_bytes), prog[-3:])
        parent = os.path.basename(os.path.dirname(dpath)) if dpath else ""
        check("下载位置：%TEMP%/MTKPreloaderTools-update-<ver>/<合法 Setup 文件名>",
              parent == TMP_PREFIX + newver and os.path.basename(dpath) == setup_name, (parent, os.path.basename(dpath)))
        meta = {}
        try:
            meta = json.load(open(os.path.join(os.path.dirname(dpath), "update_ready.json"), encoding="utf-8"))
        except Exception:
            pass
        check("下载位置：update_ready.json 记录 version/sha256/setup_path",
              meta.get("version") == newver and meta.get("sha256") == sha and meta.get("setup_path") == dpath, meta)

        # ---------------- B. 后端 RPC ----------------
        env = os.environ.copy()
        env.update({"MTKDL_MOCK": "1", "MTKDL_NO_ADB": "1", "MTKDL_NO_FASTBOOT": "1",
                    "MTKDL_DATA": os.path.join(tmp, "data"), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        wproc = subprocess.Popen([sys.executable, os.path.join(root, "backend", "web_server.py"), "--port", "0"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=root, env=env)
        wport = None
        for _ in range(300):
            ln = wproc.stdout.readline()
            if ln.startswith("PORT="):
                wport = int(ln.strip().split("=")[1])
                break
        check("后端 RPC：web_server 启动", bool(wport), wport)
        wurl = "http://127.0.0.1:%d/" % (wport or 0)

        def rpc(method, params=None):
            req = urllib.request.Request(wurl + "api/rpc", data=json.dumps({"method": method, "params": params or {}}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            try:
                return json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
            except Exception as e:
                return {"ok": False, "error": str(e)}

        try:
            health = json.loads(urllib.request.urlopen(wurl + "api/health", timeout=10).read().decode("utf-8"))
        except Exception as e:
            health = {"error": str(e)}
        check("后端 RPC：/api/health 返回新品牌 / 版本 / 默认更新源",
              health.get("name") == "MTKPreloader Tools" and health.get("version") == ver
              and health.get("update_source_default") == "https://github.com/kazaf080726/MTK9400-Pro", health)
        j = rpc("settings_set", {"settings": {"updateSource": src}})
        check("后端 RPC：settings_set 保存 updateSource", j.get("ok") is True, j)
        j = rpc("update_check", {})
        chk1 = j.get("result") or {}
        check("后端 RPC：update_check 默认使用 settings.updateSource",
              j.get("ok") is True and chk1.get("ok") is True and chk1.get("available") is True and chk1.get("latest") == newver, j)
        j = rpc("update_check", {"source": nosha_src})
        chk2 = j.get("result") or {}
        check("后端 RPC：update_check 失败（缺 SHA256）返回 ok=False + 错误信息",
              j.get("ok") is True and chk2.get("ok") is False and "SHA256" in str(chk2.get("error")), j)
        j = rpc("update_download", {"source": src})
        dl2 = j.get("result") or {}
        check("后端 RPC：update_download 下载并校验成功",
              j.get("ok") is True and dl2.get("ok") is True and dl2.get("version") == newver
              and os.path.isfile(dl2.get("setup_path") or "") and dl2.get("sha256") == sha, j)
        # 还原默认更新源，便于 UI 启动时验证默认输入框
        rpc("settings_set", {"settings": {"updateSource": "https://github.com/kazaf080726/MTK9400-Pro"}})

        # ---------------- C. 设置页 UI ----------------
        from playwright.sync_api import sync_playwright
        chrome = next((c for c in [args.chrome, os.environ.get("MTKDL_CHROME", ""),
                                   r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                                   r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                                   r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                                   r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"] if c and os.path.isfile(c)), "") or None
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True, executable_path=chrome, args=["--force-color-profile=srgb"])
            page = b.new_page(viewport={"width": 1382, "height": 912}, device_scale_factor=1)
            page.on("console", lambda m: errors.append(("console:" + m.type, m.text[:300])) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(("pageerror", str(e)[:300])))
            page.add_init_script(r"""
window.__updApplied = null;
window.__mtkdlHostMock = async (cmd, payload) => {
  if (cmd === 'updateApply') { window.__updApplied = { path: payload.path || '', version: payload.version || '' }; return { ok: true }; }
  if (cmd === 'copy') { return { ok: true }; }
  if (cmd === 'openPath') { return { ok: true }; }
  if (cmd === 'pickFile' || cmd === 'pickFolder' || cmd === 'pickSave') { return { ok: true, path: '' }; }
  return { ok: false, error: 'mock: ' + cmd };
};
""")
            page.goto(wurl)
            page.wait_for_selector('html[data-ready="1"]', timeout=30000)
            page.wait_for_timeout(500)
            page.evaluate("window.__mtkdl.S._guideOff = true")
            check("UI：页面标题 / 顶栏品牌改为 MTKPreloader Tools",
                  page.title() == "MTKPreloader Tools · Liquid Glass"
                  and page.inner_text(".brand .bt b").strip() == "MTKPreloader Tools",
                  (page.title(), page.inner_text(".brand .bt b")))
            page.click('.dk[data-p="settings"]')
            page.wait_for_selector('.page.active[data-p="settings"]', timeout=5000)
            page.wait_for_timeout(400)
            cur = page.inner_text("#updCurVer").strip()
            check("UI：设置页显示当前版本 v%s" % ver, cur == "v" + ver, cur)
            about = page.inner_text('.page.active[data-p="settings"]')
            check("UI：设置页「关于」/更新卡片含新品牌与版本",
                  "MTKPreloader Tools" in about and ver in about and "应用更新" in about, about[:160])
            check("UI：更新源输入框默认值 = 默认 GitHub Release",
                  page.input_value("#updSource").strip() == "https://github.com/kazaf080726/MTK9400-Pro", page.input_value("#updSource"))
            page.screenshot(path=os.path.join(out, "01_settings_update_card.png"))

            def set_src(u):
                page.fill("#updSource", u)
                page.dispatch_event("#updSource", "change")
                page.wait_for_timeout(350)

            def click_check():
                page.click("#updCheck")

            # 1) 已是最新
            set_src(now_src)
            click_check()
            page.wait_for_function("() => (document.querySelector('#updStatus')||{}).textContent.includes('已是最新版本')", timeout=15000)
            st1 = page.inner_text("#updStatus")
            modal_open = page.evaluate("!!document.querySelector('#modal.on')")
            check("UI：检查更新 → 无更新直接显示「已是最新版本」，不弹更新确认框",
                  ("已是最新版本" in st1) and ("v" + ver in st1) and not modal_open, (st1, modal_open))
            js_set = page.evaluate("() => window.__mtkdl.rpc('settings_get')")
            saved_src = ((js_set or {}).get("result") or {}).get("settings", {}).get("updateSource")
            check("UI：自定义更新源写入 settings.json", saved_src == now_src, saved_src)

            # 2) 发现更新 → 弹窗 → 点「否」
            set_src(src)
            click_check()
            page.wait_for_selector("#modal.on", timeout=15000)
            page.wait_for_timeout(300)
            title = page.inner_text("#modalBox .mhead b")
            no_txt = page.inner_text("#updNo").strip()
            yes_txt = page.inner_text("#updYes").strip()
            body_txt = page.inner_text("#modalBox")
            page.screenshot(path=os.path.join(out, "02_update_confirm.png"))
            check("UI：发现新版本 → 弹窗询问，按钮为「否 / 是」",
                  ("v" + newver in title) and no_txt == "否" and yes_txt == "是", (title, no_txt, yes_txt))
            check("UI：更新弹窗含版本对比 / 更新说明 / 退出全部程序说明 / 更新源",
                  ("v" + ver in body_txt) and ("v" + newver in body_txt) and "应用内更新测试" in body_txt
                  and "退出全部程序" in body_txt and src in body_txt, body_txt[:240])
            page.click("#updNo")
            page.wait_for_timeout(650)
            closed = page.evaluate("!document.querySelector('#modal.on')")
            applied = page.evaluate("window.__updApplied")
            st2 = page.inner_text("#updStatus")
            check("UI：点「否」关闭弹窗、不执行更新（未调用 Host.updateApply）",
                  closed and applied is None and "取消更新" in st2, (closed, applied, st2))
            page.screenshot(path=os.path.join(out, "03_after_no.png"))

            # 3) 检查失败 → 错误弹窗（网络不可达）
            set_src("http://127.0.0.1:1/upd")
            click_check()
            page.wait_for_selector("#modal.on", timeout=20000)
            page.wait_for_timeout(300)
            et = page.inner_text("#modalBox")
            check("UI：更新源不可达 → 弹窗显示检查失败原因（不崩溃）", "检查更新失败" in et and "无法连接更新源" in et, et[:220])
            page.click("#modalBox [data-close]")
            page.wait_for_timeout(600)
            st3 = page.inner_text("#updStatus")
            check("UI：检查失败后状态栏标记失败且可继续操作", "检查更新失败" in st3 and not page.is_disabled("#updCheck"), st3)

            # 4) 恢复默认更新源
            page.click("#updReset")
            page.wait_for_timeout(500)
            dv = page.input_value("#updSource").strip()
            st4 = page.inner_text("#updStatus")
            js_set2 = page.evaluate("() => window.__mtkdl.rpc('settings_get')")
            saved2 = ((js_set2 or {}).get("result") or {}).get("settings", {}).get("updateSource")
            check("UI：恢复默认更新源按钮 → 输入框/状态/settings 都恢复默认",
                  dv == "https://github.com/kazaf080726/MTK9400-Pro" and "恢复默认" in st4
                  and saved2 == "https://github.com/kazaf080726/MTK9400-Pro", (dv, st4, saved2))

            # 5) 发现更新 → 点「是」→ 下载校验 → Host.updateApply（mock）
            set_src(src)
            click_check()
            page.wait_for_selector("#modal.on", timeout=15000)
            page.wait_for_timeout(250)
            page.click("#updYes")
            page.wait_for_function("() => !!window.__updApplied", timeout=30000)
            page.wait_for_timeout(350)
            ap = page.evaluate("window.__updApplied") or {}
            op_on = page.evaluate("!!document.querySelector('#opOv.on')")
            op_title = page.inner_text("#opTitle") if op_on else ""
            st5 = page.inner_text("#updStatus")
            logs = page.evaluate("window.__mtkdl.Log.lines.filter(l => l.includes('[update]'))")
            page.screenshot(path=os.path.join(out, "04_update_apply.png"))
            ap_path = ap.get("path") or ""
            ap_parent = os.path.basename(os.path.dirname(ap_path)) if ap_path else ""
            check("UI：点「是」→ 下载并校验更新包 → Host.updateApply 收到受信任临时目录的 Setup",
                  ap.get("version") == newver and os.path.basename(ap_path) == setup_name
                  and ap_parent == TMP_PREFIX + newver and os.path.isfile(ap_path)
                  and hashlib.sha256(open(ap_path, "rb").read()).hexdigest() == sha,
                  ap)
            check("UI：更新执行中显示忙等弹窗（更新模式）并记录下载日志",
                  op_on and "更新 MTKPreloader Tools" in op_title and any("下载" in x for x in logs), (op_on, op_title, logs[-4:]))
            check("UI：更新下载/校验状态与后台更新提示正确",
                  "SHA256" in " ".join(logs).upper() or "校验" in " ".join(logs) or "校验通过" in st5,
                  (st5, logs[-3:]))
            b.close()

        # ---------------- 汇总 ----------------
        check("UI 全流程：浏览器控制台 / 页面异常 = 0", len(errors) == 0, errors[:8])
        fails = [r for r in results if not r["ok"]]
        report = {"root": root, "version": ver, "results": results, "total": len(results),
                  "passed": len(results) - len(fails), "failed": len(fails), "errors": errors[:20],
                  "elapsed_s": round(time.time() - started, 1)}
        with open(os.path.join(out, "update_report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        with open(os.path.join(out, "update_report.txt"), "w", encoding="utf-8") as f:
            for r in results:
                f.write(("PASS " if r["ok"] else "FAIL ") + r["name"] + ((" :: " + r["detail"]) if r["detail"] and not r["ok"] else "") + "\n")
            f.write("\n%d/%d PASS · %d failed · errors=%d · %.1fs\n" % (report["passed"], report["total"], len(fails), len(errors), report["elapsed_s"]))
        print("\n==== UPDATE TEST %d/%d PASS · %d failed · errors=%d · %.1fs" % (
            sum(1 for r in results if r["ok"]), len(results), len([r for r in results if not r["ok"]]), len(errors), time.time() - started))
        for r in results:
            if not r["ok"]:
                print("FAILED:", r["name"], "::", r["detail"][:300])
        return 0 if not [r for r in results if not r["ok"]] and not errors else 1
    finally:
        try:
            if wproc is not None:
                wproc.terminate()
                wproc.wait(3)
        except Exception:
            pass
        for s in servers:
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass
        # 清理测试下载的假安装包（只删本次测试版本目录；不动其它版本）
        try:
            for name in os.listdir(tempfile.gettempdir()):
                if name == TMP_PREFIX + newver or name.startswith(TMP_PREFIX + newver + "-"):
                    shutil.rmtree(os.path.join(tempfile.gettempdir(), name), ignore_errors=True)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
