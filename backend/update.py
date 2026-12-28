# -*- coding: utf-8 -*-
"""MTKPreloader Tools — 应用内更新核心（纯逻辑 + 标准库网络）。

发布约定（Release 只放 Setup 安装包 + SHA256 校验文件）：
  * Release 资产名：MTKPreloaderTools-Setup-<x.y.z>.exe
  * 校验文件：    MTKPreloaderTools-Setup-<x.y.z>_SHA256.txt（内容里含 64 位 SHA256）
  * 旧仓库里的旧产品 Release（MTKDeepLoader.exe 等）不匹配资产名，自动忽略。

更新源（可在设置里自定义）：
  * 默认：https://github.com/kazaf080726/MTK9400-Pro
  * GitHub 仓库地址 / releases 页面 / api.github.com releases 地址
  * 任意 HTTP(S) JSON：GitHub releases 数组 / {releases:[...]} / 简单清单
    {version, url, sha256, notes?, page_url?}

流程：check_update() 只检查；download_update() 下载 Setup 并校验 SHA256；
真正的后台覆盖由下载到的 Setup 以 /UPDATE 模式完成（见 installer/setup.cpp）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import bridge_env
    PROJECT = bridge_env.PROJECT
except Exception:  # 允许单独 import 做单测
    PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

APP_NAME = "MTKPreloader Tools"
DEFAULT_SOURCE = "https://github.com/kazaf080726/MTK9400-Pro"
ASSET_RE = re.compile(r"^MTKPreloaderTools-Setup-(\d+(?:\.\d+){1,3})\.exe$", re.I)
VERSION_RE = re.compile(r"[vV]?(\d+(?:\.\d+){1,3})")
HEX64_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
UA = "MTKPreloaderTools-Updater/1.0 (+https://github.com/kazaf080726/MTK9400-Pro)"
MAX_JSON = 8 * 1024 * 1024
UPDATE_DIR_PREFIX = "MTKPreloaderTools-update-"


def current_version() -> str:
    """当前版本。测试钩子 MTKDL_UPDATE_CURRENT_VERSION 可覆盖（仅用于本地/端到端更新测试）。"""
    env = os.environ.get("MTKDL_UPDATE_CURRENT_VERSION", "").strip()
    if env:
        v = parse_version(env)
        if v:
            return v
    try:
        with open(os.path.join(PROJECT, "version.txt"), encoding="utf-8-sig") as f:
            v = parse_version(f.read().strip())
            if v:
                return v
    except Exception:
        pass
    return "15.1.0"


def parse_version(s):
    m = VERSION_RE.search(str(s or ""))
    return m.group(1) if m else ""


def version_key(v):
    v = parse_version(v)
    return tuple(int(x) for x in v.split(".")) if v else ()


def resolve_source(source):
    """把用户填的更新源规范化。返回 {kind, raw, fetch_url, page_url}。"""
    raw = str(source or "").strip() or DEFAULT_SOURCE
    s = raw
    if s.lower().startswith("github.com/"):
        s = "https://" + s
    s = s.rstrip("/")
    low = s.lower()
    m = re.match(r"^https?://github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?$", s, re.I)
    if m:
        repo = "%s/%s" % (m.group(1), m.group(2))
        return {"kind": "github_repo", "raw": raw,
                "fetch_url": "https://api.github.com/repos/%s/releases?per_page=100" % repo,
                "page_url": "https://github.com/%s" % repo}
    m = re.match(r"^https?://github\.com/([^/\s]+)/([^/\s]+?)/releases(?:/.*)?$", s, re.I)
    if m:
        repo = "%s/%s" % (m.group(1), m.group(2))
        return {"kind": "github_repo", "raw": raw,
                "fetch_url": "https://api.github.com/repos/%s/releases?per_page=100" % repo,
                "page_url": "https://github.com/%s" % repo}
    if low.startswith("https://api.github.com/repos/") and "/releases" in low:
        return {"kind": "github_api", "raw": raw, "fetch_url": s, "page_url": ""}
    if low.startswith("http://") or low.startswith("https://"):
        return {"kind": "manifest", "raw": raw, "fetch_url": s, "page_url": ""}
    raise ValueError("更新源格式无效：请填 GitHub 仓库地址（https://github.com/owner/repo）或 http(s) JSON 地址")


def _open_url(url, timeout=20, accept="application/vnd.github+json, application/json, */*"):
    req = urllib.request.Request(str(url), headers={"User-Agent": UA, "Accept": accept})
    return urllib.request.urlopen(req, timeout=timeout)


def _err_msg(exc):
    if isinstance(exc, urllib.error.HTTPError):
        code = getattr(exc, "code", 0)
        if code in (403, 429):
            return ("更新源返回 HTTP %s（GitHub API 可能限流 / 被拦截；可稍后重试，或在设置里改用自定义镜像源）" % code)
        if code == 404:
            return "更新源不存在（HTTP 404）；请检查地址，或确认仓库 / Release 是公开的"
        return "更新源返回 HTTP %s" % code
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", exc)
        return "无法连接更新源（%s）；请检查网络 / 代理，或改用自定义镜像源" % reason
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "连接更新源超时；请稍后重试，或改用自定义镜像源"
    return str(exc)


def _fetch_json(url, timeout=20):
    with _open_url(url, timeout=timeout) as r:
        raw = r.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise ValueError("更新源返回内容过大")
    return json.loads(raw.decode("utf-8-sig", "replace"))


def _fetch_text(url, timeout=15, limit=128 * 1024):
    with _open_url(url, timeout=timeout, accept="*/*") as r:
        raw = r.read(limit + 1)
    return raw[:limit].decode("utf-8-sig", "replace")


def _asset_url(a):
    return str(a.get("browser_download_url") or a.get("url") or "")


def _candidates_from_payload(payload, base_url=""):
    releases = None
    if isinstance(payload, list):
        releases = payload
    elif isinstance(payload, dict):
        if isinstance(payload.get("releases"), list):
            releases = payload["releases"]
        elif "assets" in payload or "tag_name" in payload:
            releases = [payload]
    out = []
    if releases is not None:
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            if rel.get("draft") or rel.get("prerelease"):
                continue
            assets = [a for a in (rel.get("assets") or []) if isinstance(a, dict)]
            hit = None
            for a in assets:
                m = ASSET_RE.match(str(a.get("name") or ""))
                if m:
                    hit = (a, m.group(1))
                    break
            if not hit:
                continue
            asset, ver = hit
            url = _asset_url(asset)
            if not url:
                continue
            if base_url and not re.match(r"^https?://", url, re.I):
                url = urllib.parse.urljoin(base_url, url)
            out.append({
                "version": ver,
                "tag": str(rel.get("tag_name") or ""),
                "name": str(rel.get("name") or ""),
                "notes": str(rel.get("body") or "")[:8000],
                "html_url": str(rel.get("html_url") or ""),
                "published_at": str(rel.get("published_at") or ""),
                "asset_name": str(asset.get("name") or ""),
                "asset_url": url,
                "asset_size": int(asset.get("size") or 0),
                "assets": assets,
                "asset_digest": str(asset.get("digest") or ""),
                "manifest_sha256": "",
            })
        return out
    if isinstance(payload, dict):
        ver = parse_version(payload.get("version") or payload.get("tag") or payload.get("tag_name"))
        url = str(payload.get("url") or payload.get("asset_url") or payload.get("download_url") or "")
        if ver and url:
            if base_url and not re.match(r"^https?://", url, re.I):
                url = urllib.parse.urljoin(base_url, url)
            name = str(payload.get("asset_name") or payload.get("name") or "")
            if not ASSET_RE.match(name):
                name = "MTKPreloaderTools-Setup-%s.exe" % ver
            out.append({
                "version": ver,
                "tag": str(payload.get("tag") or ("v" + ver)),
                "name": str(payload.get("name") or (APP_NAME + " v" + ver)),
                "notes": str(payload.get("notes") or payload.get("body") or "")[:8000],
                "html_url": str(payload.get("page_url") or payload.get("html_url") or ""),
                "published_at": str(payload.get("published_at") or ""),
                "asset_name": name,
                "asset_url": url,
                "asset_size": int(payload.get("size") or 0),
                "assets": [],
                "asset_digest": str(payload.get("digest") or ""),
                "manifest_sha256": str(payload.get("sha256") or "").strip().lower(),
            })
    return out


def _sha256_for(cand, timeout=15):
    """从简单清单 / asset digest / *_SHA256.txt / release 正文里取 SHA256。"""
    m = str(cand.get("manifest_sha256") or "").strip().lower()
    if HEX64_RE.fullmatch(m):
        return m
    dg = str(cand.get("asset_digest") or "").strip().lower()
    if dg.startswith("sha256:"):
        dg = dg.split(":", 1)[1].strip()
        if HEX64_RE.fullmatch(dg):
            return dg
    name = str(cand.get("asset_name") or "")
    base = name[:-4] if name.lower().endswith(".exe") else name
    ver = str(cand.get("version") or "")
    assets = cand.get("assets") or []
    sum_assets = [a for a in assets if "sha256" in str(a.get("name") or "").lower()]
    # 优先匹配同版本 / 同文件名的校验文件
    sum_assets.sort(key=lambda a: 0 if (ver and ver in str(a.get("name") or "")) or (base and base.lower() in str(a.get("name") or "").lower()) else 1)
    for a in sum_assets:
        u = _asset_url(a)
        if not u:
            continue
        if not re.match(r"^https?://", u, re.I):
            u = urllib.parse.urljoin(str(cand.get("asset_url") or ""), u)
        try:
            txt = _fetch_text(u, timeout=timeout)
            m = HEX64_RE.search(txt)
            if m:
                return m.group(1).lower()
        except Exception:
            continue
    m = HEX64_RE.search(str(cand.get("notes") or ""))
    if m:
        return m.group(1).lower()
    return ""


def check_update(source=None, current=None, timeout=20):
    """检查更新；不改动安装目录，不下载大文件。返回 dict（ok/available/...）。"""
    try:
        resolved = resolve_source(source)
    except Exception as e:
        return {"ok": False, "error": "检查更新失败：" + str(e),
                "current": parse_version(current) or current_version()}
    cur = parse_version(current) or current_version()
    try:
        payload = _fetch_json(resolved["fetch_url"], timeout=timeout)
        cands = _candidates_from_payload(payload, resolved["fetch_url"])
    except Exception as e:
        return {"ok": False, "error": "检查更新失败：" + _err_msg(e), "source": resolved["raw"], "current": cur}
    if not cands:
        return {"ok": False, "source": resolved["raw"], "current": cur,
                "error": "更新源里没有找到 MTKPreloader Tools 安装包（Release 资产名需为 MTKPreloaderTools-Setup-x.y.z.exe）"}
    cands.sort(key=lambda c: (version_key(c["version"]), c.get("published_at") or ""), reverse=True)
    best = cands[0]
    try:
        sha = _sha256_for(best, timeout=timeout)
    except Exception as e:
        return {"ok": False, "error": "读取 SHA256 校验文件失败：" + _err_msg(e), "source": resolved["raw"], "current": cur}
    if not sha:
        return {"ok": False, "source": resolved["raw"], "current": cur,
                "error": "更新源缺少 SHA256 校验信息（需要 *_SHA256.txt 资产或清单里的 sha256），已拒绝自动更新"}
    available = version_key(best["version"]) > version_key(cur)
    return {
        "ok": True,
        "app": APP_NAME,
        "current": cur,
        "latest": best["version"],
        "available": available,
        "source": resolved["raw"],
        "page_url": best.get("html_url") or resolved.get("page_url") or "",
        "release": {
            "tag": best.get("tag") or ("v" + best["version"]),
            "name": best.get("name") or "",
            "notes": best.get("notes") or "",
            "html_url": best.get("html_url") or "",
            "published_at": best.get("published_at") or "",
        },
        "asset": {
            "name": best["asset_name"],
            "url": best["asset_url"],
            "size": int(best.get("asset_size") or 0),
            "version": best["version"],
        },
        "sha256": sha.lower(),
        "checked_at": int(time.time()),
    }


def download_update(source=None, progress=None, current=None, timeout=30):
    """检查并下载新版本 Setup 到 %TEMP%/MTKPreloaderTools-update-<ver>/，校验大小与 SHA256。"""
    info = check_update(source, current=current)
    if not info.get("ok"):
        return info
    if not info.get("available"):
        return {"ok": False, "current": info.get("current"), "latest": info.get("latest"),
                "available": False, "source": info.get("source"),
                "error": "当前已是最新版本（v%s）" % info.get("current")}
    asset = info["asset"]
    name = str(asset.get("name") or "")
    if not ASSET_RE.match(name):
        return {"ok": False, "error": "下载失败：更新包文件名不合法：" + name}
    sha = str(info.get("sha256") or "").lower()
    root = os.path.join(tempfile.gettempdir(), UPDATE_DIR_PREFIX + str(info["latest"]))
    if os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)
    if os.path.isdir(root):
        root = os.path.join(tempfile.gettempdir(), UPDATE_DIR_PREFIX + str(info["latest"]) + "-" + str(int(time.time())))
    try:
        os.makedirs(root, exist_ok=True)
    except Exception as e:
        return {"ok": False, "error": "下载失败：无法创建临时更新目录：" + str(e)}
    dst = os.path.join(root, name)
    part = dst + ".part"
    got = 0
    total = int(asset.get("size") or 0)
    try:
        with _open_url(asset["url"], timeout=timeout, accept="application/octet-stream, */*") as r:
            cl = r.headers.get("Content-Length")
            if not total and cl and str(cl).isdigit():
                total = int(cl)
            h = hashlib.sha256()
            last_pct = -1
            with open(part, "wb") as f:
                while True:
                    chunk = r.read(64 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if progress:
                        pct = int(got * 100 / total) if total > 0 else 0
                        if pct != last_pct:
                            last_pct = pct
                            try:
                                progress(pct, got, total)
                            except Exception:
                                pass
        if total and got != total:
            raise ValueError("下载不完整：%d / %d 字节" % (got, total))
        digest = h.hexdigest()
        if digest != sha:
            raise ValueError("SHA256 校验失败（下载文件损坏或被篡改）")
        os.replace(part, dst)
    except Exception as e:
        try:
            os.remove(part)
        except Exception:
            pass
        msg = str(e) if isinstance(e, ValueError) else _err_msg(e)
        return {"ok": False, "error": "下载更新包失败：" + msg, "source": info.get("source")}
    if progress:
        try:
            progress(100, got, total or got)
        except Exception:
            pass
    meta = {
        "app": APP_NAME,
        "version": str(info["latest"]),
        "setup_path": dst,
        "sha256": sha,
        "size": got,
        "source": info.get("source") or "",
        "page_url": info.get("page_url") or "",
        "downloaded_at": int(time.time()),
    }
    try:
        with open(os.path.join(root, "update_ready.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return {"ok": True, **meta, "release": info.get("release") or {}}
