/* MTKPreloader Tools · v15 液态玻璃 UI —— 真实接线层
 * 视觉/动效（光斑、透镜、dock 磁吸、倾斜、扯衣服、涟漪、弹窗液态展开、粒子、
 * 状态背景、逐块 reveal）照 v15 原样保留；数据与动作全部接 backend/web_server.py。
 * 作者：Kazaf-DeepSeek harness
 */
(() => {
  'use strict';

  /* ───────────────────────────── helpers ───────────────────────────── */
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const baseName = (p) => String(p || '').replace(/[\\/]+$/, '').split(/[\\/]/).pop() || '';
  const dirName = (p) => { const s = String(p || '').replace(/[\\/]+$/, ''); const i = Math.max(s.lastIndexOf('\\'), s.lastIndexOf('/')); return i >= 0 ? s.slice(0, i) : ''; };
  const joinPath = (dir, name) => {
    if (!name) return '';
    if (/^[A-Za-z]:[\\/]/.test(name) || /^[\\/]/.test(name)) return name;
    return String(dir || '').replace(/[\\/]+$/, '') + '\\' + String(name).replace(/^[\\/]+/, '');
  };
  function fmtSize(n) {
    n = Number(n) || 0;
    const u = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return i === 0 ? Math.round(n) + ' B' : n.toFixed(1) + ' ' + u[i];
  }
  function toHex(v) {
    if (typeof v === 'number') return '0x' + v.toString(16);
    if (typeof v === 'string') return v;
    return v == null ? '—' : String(v);
  }
  function parseHex(s, dflt) {
    const t = String(s == null ? '' : s).trim();
    if (!t) return dflt;
    const n = /^0x/i.test(t) ? parseInt(t, 16) : parseInt(t, 10);
    return Number.isFinite(n) ? n : dflt;
  }
  const isOk = (j) => !!(j && j.ok !== false && !(j.result && j.result.ok === false));
  let _perfTier = 'boost';   // fix 23：boost / balanced / eco（实时负载档位）
  let _perfTimer = 0;
  let _perfWarnShowing = false, _perfWarnUntil = 0;   // fix 25：严重高负载提醒弹窗状态 / 冷却
  function errText(j) {
    if (!j) return '无响应';
    if (j.error) return String(j.error);
    const r = j.result || {};
    if (r.error) return String(r.error);
    // _run 类方法（read / write / erase / cmd / restart / wo…）失败时只有 rc + text
    if (r.text) {
      const tx = String(r.text).trim();
      if (tx) return (r.rc != null ? 'rc=' + r.rc + ' · ' : '') + tx.slice(-320);
    }
    if (r.rc != null) return '命令失败 rc=' + r.rc;
    return '失败';
  }

  /* ───────────────────────────── backend RPC ───────────────────────────── */
  async function rpc(method, params = {}) {
    try {
      const r = await fetch('/api/rpc', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ method, params }),
      });
      const j = await r.json();
      return j;
    } catch (e) {
      return { ok: false, error: '后端连接失败：' + (e && e.message ? e.message : e) };
    }
  }

  /* ───────────────────────────── host bridge (WebView2 ↔ Qt) ───────────────────────────── */
  const Host = {
    seq: 1,
    pending: new Map(),
    lastError: '',
    webview: (window.chrome && window.chrome.webview) || null,
    init() {
      if (this.webview) {
        this.webview.addEventListener('message', (e) => this._resolve(e.data));
      }
    },
    _resolve(msg) {
      if (!msg || msg.id == null) return;
      const p = this.pending.get(msg.id);
      if (p) { this.pending.delete(msg.id); p(msg); }
    },
    req(cmd, payload = {}) {
      const mock = window.__mtkdlHostMock;
      if (typeof mock === 'function') {
        return Promise.resolve().then(() => mock(cmd, payload)).then((r) => r || { ok: false, error: 'mock 无响应' })
          .catch((e) => ({ ok: false, error: String(e) }));
      }
      if (!this.webview) return Promise.resolve({ ok: false, error: '此功能只在桌面应用（WebView2 宿主）里可用' });
      const id = this.seq++;
      return new Promise((resolve) => {
        this.pending.set(id, resolve);
        try { this.webview.postMessage(Object.assign({ id, cmd }, payload)); }
        catch (e) { this.pending.delete(id); resolve({ ok: false, error: String(e) }); }
        setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); resolve({ ok: false, error: '宿主响应超时' }); } }, 300000);
      });
    },
    async pickFile(title, filters, start) {
      const r = await this.req('pickFile', { title: title || '选择文件', filters: filters || '', start: start || '' });
      this.lastError = (r && r.ok) ? '' : ((r && r.error) || '');
      return r && r.ok ? (r.path || '') : '';
    },
    async pickFolder(title, start) {
      const r = await this.req('pickFolder', { title: title || '选择目录', start: start || '' });
      this.lastError = (r && r.ok) ? '' : ((r && r.error) || '');
      return r && r.ok ? (r.path || '') : '';
    },
    async pickSave(title, defaultName, filters, start) {
      const r = await this.req('pickSave', { title: title || '保存文件', defaultName: defaultName || '', filters: filters || '', start: start || '' });
      this.lastError = (r && r.ok) ? '' : ((r && r.error) || '');
      return r && r.ok ? (r.path || '') : '';
    },
    async saveText(title, defaultName, text) {
      return this.req('saveText', { title: title || '导出日志', defaultName: defaultName || 'mtkdl_log.txt', text: text || '' });
    },
    async readText(path) {
      const r = await this.req('readText', { path });
      this.lastError = (r && r.ok) ? '' : ((r && r.error) || '');
      return r && r.ok ? String(r.text || '') : null;
    },
    async copy(text) {
      if (this.webview || typeof window.__mtkdlHostMock === 'function') {
        const r = await this.req('copy', { text: text || '' });
        if (r && r.ok) return r;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        try { await navigator.clipboard.writeText(text); return { ok: true }; } catch (e) { /* fallback */ }
      }
      return this.req('copy', { text: text || '' });
    },
    async openPath(path) { return this.req('openPath', { path: path || '' }); },
    async updateApply(setupPath, version) { return this.req('updateApply', { path: setupPath || '', version: version || '' }); },
  };

  /* ───────────────────────────── state ───────────────────────────── */
  const CRITICAL = ['nvram', 'nvdata', 'nvcfg', 'persist', 'sec1', 'proinfo', 'protect1', 'protect2',
    'seccfg', 'ocdt', 'md_sec', 'otp', 'frp', 'misc', 'boot_para', 'dram_para',
    'cdt_engineering_a', 'cdt_engineering_b'];
  const S = {
    booted: false,
    connected: false, connecting: false, busy: false,
    selfcheck: null, selfCheckOk: false,
    options: null, settings: {},
    selMode: 'C17', selVia: 'preloader', selPort: 'auto', selTimeout: 120,
    selDa: '', selAuth: '', selPre: '',
    ports: [], usb: [],
    parts: [], total: null, lp: [],
    hosts: null,
    theme: 'dark',
    bkDir: '', gptDir: '',
    flash: { running: false, dir: '', plan: null, only: [] },
    pflash: { path: '', slot: 'a', plan: null, backupDir: '', backupNames: [] },
    fw: { pkg: '', plan: null, running: false, total: 0 },
    gpt: { auto: null, work: null, preview: [], analysis: null, _autoDisk: '' },
    partSlot: '',
    gptDirLast: '',
    sup: { def: '', root: '', full: '', img: '', out: '', preload: '', company: '' },
    pl: { path: '', out: '', parts: [], search: '', running: false },
    device: null,
    lk: { path: '', cats: 1 | 2 | 8 },
    cat: { data: null, cat: '', q: '', sel: -1 },
    bk: { running: false, names: [], dir: '', total: 0, done: 0, ok: 0, fail: 0, curPct: 0, curBytes: 0, curTotal: 0, totalBytes: 0, doneBytes: 0, speed: '', eta: '' },
    logCount: 0, lastSeq: 0, _connStep: 0, _connectFlow: false, _detecting: false,
    _guideActive: false, _guideCount: 0, _guideTimer: 0, _guideOff: false,
    _preparing: false, _prepAbort: false, _stopping: false, _guideStopReq: false,
  };
  window.__mtkdl = { S, rpc, Host, streamLine };

  /* fix 29：设备几何 / 引导区容量（DA 上报优先，缺省 4MB） */
  const BOOT_CAP_FALLBACK = 0x400000;
  function devBootCap(boot) {
    const d = S.device || {};
    const cap = Number(d[boot + '_cap'] || 0);
    const src = String(d[boot + '_source'] || (cap ? 'da' : 'default'));
    return cap > 0 ? { cap, src } : { cap: BOOT_CAP_FALLBACK, src: 'default' };
  }
  function bootCapText(boot) {
    const x = devBootCap(boot);
    return fmtSize(x.cap) + (x.src === 'da' ? '（DA 上报）' : '（默认 4MB 回退）');
  }
  function absorbDevice(r) {
    if (!r || typeof r !== 'object') return;
    const d = Object.assign({}, S.device || {});
    if (r.sector_size != null && r.sector_size) d.sector_size = Number(r.sector_size) || 0;
    if (r.disk_size != null && r.disk_size) d.disk_size = Number(r.disk_size) || 0;
    if (r.flashtype) d.flashtype = r.flashtype;
    if (r.platform) d.platform = r.platform;
    if (r.model) d.model = r.model;
    if (r.boot1_cap != null) {
      d.boot1_cap = Number(r.boot1_cap) || 0; d.boot1_source = r.boot1_source || '';
      d.boot2_cap = Number(r.boot2_cap) || 0; d.boot2_source = r.boot2_source || '';
    }
    // gpt_autofill 的字段名（camelCase）
    if (r.storage) d.flashtype = r.storage;
    if (r.sectorSize) d.sector_size = Number(r.sectorSize) || 0;
    if (r.diskBytes) d.disk_size = Number(r.diskBytes) || 0;
    if (r.boot1Size != null) {
      d.boot1_cap = Number(r.boot1Size) || 0; d.boot1_source = r.boot1Source || '';
      d.boot2_cap = Number(r.boot2Size) || 0; d.boot2_source = r.boot2Source || '';
      if (r.boot1Source === 'da') d.boot1_size = d.boot1_cap;
      if (r.boot2Source === 'da') d.boot2_size = d.boot2_cap;
    }
    S.device = d;
  }

  /* ───────────────────────────── theme ───────────────────────────── */
  function applyTheme(light) {
    document.body.classList.toggle('light', !!light);
    S.theme = light ? 'light' : 'dark';
    const st = $('#setThemeStatus');
    if (st) st.textContent = light ? '当前：浅色 · 液态玻璃' : '当前：深空 · 液态玻璃';
    try { localStorage.setItem('mtkdl.theme', S.theme); } catch (e) {}
  }
  function saveSettings(obj) {
    Object.assign(S.settings, obj);
    rpc('settings_set', { settings: obj }).then((j) => {
      if (!isOk(j)) toast('设置保存失败：' + errText(j), 2600);
    });
  }
  function toggleTheme() {
    applyTheme(S.theme !== 'light');
    saveSettings({ theme: S.theme });
  }

  /* ───────────────────────────── toast ───────────────────────────── */
  const toastEl = $('#toast');
  let toastT = 0;
  function toast(msg, ms) {
    toastEl.textContent = String(msg == null ? '' : msg);
    toastEl.classList.add('on');
    clearTimeout(toastT);
    toastT = setTimeout(() => toastEl.classList.remove('on'), ms || 2200);
  }
  window.toast = toast;

  /* ───────────────────────────── background state + particles ───────────────────────────── */
  const bgSt = { state: 'idle', p: 0 };
  const STATE_HUE = { idle: '0deg', connecting: '14deg', connected: '-16deg', busy: '24deg', error: '146deg' };
  function setBg(s, p) {
    bgSt.state = s; bgSt.p = p || 0;
    document.body.dataset.bg = s;
    document.documentElement.style.setProperty('--statehue', STATE_HUE[s] || '0deg');
    const sp = document.querySelector('#bgchip span');
    if (sp) sp.textContent = s === 'busy' ? 'busy ' + Math.round(bgSt.p * 100) + '%' : s;
  }
  const fxc = document.getElementById('fx');
  const fctx = fxc ? fxc.getContext('2d') : null;
  let fw = 0, fh = 0;
  function fxresize() { if (!fxc) return; fw = fxc.width = innerWidth; fh = fxc.height = innerHeight; }
  addEventListener('resize', fxresize); fxresize();
  const fparts = Array.from({ length: 54 }, () => ({ x: Math.random(), y: Math.random(), a: Math.random() * 6.283, sp: .25 + Math.random() * .55 }));
  let _fxSkip = 0;
  (function fxloop() {
    if (_perfTier === 'eco') { if (fctx) fctx.clearRect(0, 0, fw, fh); setTimeout(fxloop, 900); return; }
    if (_perfTier === 'balanced') { _fxSkip = (_fxSkip + 1) % 2; if (_fxSkip) { requestAnimationFrame(fxloop); return; } }
    if (fctx) {
      const st = bgSt.state;
      const speed = st === 'connecting' ? 2.0 : st === 'busy' ? .8 + bgSt.p * 2.0 : st === 'error' ? .25 : st === 'connected' ? .7 : .5;
      const alpha = st === 'connecting' ? .5 : st === 'busy' ? .52 : st === 'error' ? .4 : .26;
      const col = st === 'error' ? '251,113,133' : st === 'connected' ? '94,234,212' : st === 'connecting' ? '124,196,255' : '124,196,255';
      fctx.clearRect(0, 0, fw, fh);
      for (const q of fparts) {
        q.a += (Math.random() - .5) * .035 * speed;
        q.x += Math.cos(q.a) * q.sp * speed * .0007; q.y += Math.sin(q.a) * q.sp * speed * .0007;
        if (q.x < 0) q.x += 1; if (q.x > 1) q.x -= 1; if (q.y < 0) q.y += 1; if (q.y > 1) q.y -= 1;
      }
      fctx.lineWidth = 1;
      for (let i = 0; i < fparts.length; i++) {
        for (let j = i + 1; j < fparts.length; j++) {
          const dx = (fparts[i].x - fparts[j].x) * fw, dy = (fparts[i].y - fparts[j].y) * fh;
          const d = Math.sqrt(dx * dx + dy * dy);
          if (d < 150) {
            fctx.strokeStyle = 'rgba(' + col + ',' + (alpha * .35 * (1 - d / 150)).toFixed(3) + ')';
            fctx.beginPath(); fctx.moveTo(fparts[i].x * fw, fparts[i].y * fh); fctx.lineTo(fparts[j].x * fw, fparts[j].y * fh); fctx.stroke();
          }
        }
      }
      for (const q of fparts) {
        fctx.fillStyle = 'rgba(' + col + ',' + alpha + ')';
        fctx.beginPath(); fctx.arc(q.x * fw, q.y * fh, 1.5, 0, 6.283); fctx.fill();
      }
    }
    requestAnimationFrame(fxloop);
  })();

  /* ───────────────────────────── pointer spotlight + orbs parallax ───────────────────────────── */
  let px = innerWidth / 2, py = innerHeight / 3;
  addEventListener('pointermove', (e) => { px = e.clientX; py = e.clientY; }, { passive: true });
  const orbs = $$('.orb');
  (function tickPointer() {
    if (_perfTier === 'eco') { setTimeout(tickPointer, 400); return; }
    document.documentElement.style.setProperty('--mx', px + 'px');
    document.documentElement.style.setProperty('--my', py + 'px');
    const nx = (px / innerWidth - .5), ny = (py / innerHeight - .5);
    orbs.forEach((o, i) => {
      const k = (i + 1) * 7;
      o.style.marginLeft = (-nx * k) + 'px';
      o.style.marginTop = (-ny * k) + 'px';
    });
    requestAnimationFrame(tickPointer);
  })();

  /* ───────────────────────────── liquid lens ───────────────────────────── */
  const lens = $('#lens');
  let lx = px, ly = py, lensOn = false;
  addEventListener('pointerenter', () => { lensOn = true; lens.style.opacity = 1; });
  addEventListener('pointerleave', () => { lensOn = false; lens.style.opacity = 0; });
  (function tickLens() {
    if (_perfTier === 'eco') { setTimeout(tickLens, 500); return; }
    lx += (px - lx) * .16; ly += (py - ly) * .16;
    lens.style.transform = `translate(${lx}px,${ly}px)`;
    requestAnimationFrame(tickLens);
  })();

  /* ───────────────────────────── dock: sliding glow + magnetic hover ───────────────────────────── */
  const dock = $('#dock'), glow = $('#dockGlow');
  const dks = $$('.dk');
  const pages = $$('.page');
  function placeGlow(el, first) {
    if (!el || !dock) return;
    const r = el.getBoundingClientRect(), d = dock.getBoundingClientRect();
    glow.style.width = r.width + 'px';
    if (first) glow.style.transition = 'none';
    glow.style.transform = `translateX(${r.left - d.left}px)`;
    if (first) requestAnimationFrame(() => { glow.style.transition = ''; });
  }
  let switching = false;
  let pendingSel = null;
  let pageHook = null;
  function select(page) {
    S._sel = { page, at: Date.now(), state: 'enter' };
    const cur = document.querySelector('.page.active');
    if (cur && cur.dataset.p === page) { pendingSel = null; return; }
    if (switching) { pendingSel = page; S._sel.state = 'queued'; return; }
    switching = true;
    S._sel.state = 'started';
    const next = document.querySelector('.page[data-p="' + page + '"]');
    if (!next) { switching = false; return; }
    document.body.dataset.p = page;
    dks.forEach((b) => b.classList.toggle('active', b.dataset.p === page));
    placeGlow($('.dk.active'));
    const reveal = () => {
      cur.classList.remove('active');
      cur.style.transform = ''; cur.style.opacity = '';
      next.classList.add('active');
      const items = Array.from(next.querySelectorAll('[data-rv]'));
      items.forEach((el) => el.classList.remove('rv'));
      requestAnimationFrame(() => items.forEach((el) => el.classList.add('rv')));
      if (pageHook) { try { pageHook(page); } catch (e) { console.warn(e); } }
      setTimeout(() => {
        switching = false; S._sel.state = 'idle';
        if (pendingSel) { const p = pendingSel; pendingSel = null; select(p); }
      }, 420);
    };
    const a = cur.animate([{ opacity: 1, transform: 'translateY(0) scale(1)' }, { opacity: 0, transform: 'translateY(-10px) scale(.985)' }],
      { duration: 170, easing: 'cubic-bezier(.4,0,.8,.3)', fill: 'forwards' });
    a.onfinish = () => { a.cancel(); reveal(); };
  }
  dks.forEach((b) => b.addEventListener('click', () => select(b.dataset.p)));
  addEventListener('resize', () => placeGlow($('.dk.active')));
  addEventListener('load', () => placeGlow($('.dk.active'), true));

  dock.addEventListener('pointermove', (e) => {
    dks.forEach((b) => {
      const r = b.getBoundingClientRect();
      const c = r.left + r.width / 2;
      const d = (e.clientX - c) / 90;
      const k = Math.max(0, 1 - Math.abs(d));
      b.style.transform = `translateY(${-6 * k}px) scale(${1 + .06 * k})`;
    });
  });
  dock.addEventListener('pointerleave', () => dks.forEach((b) => b.style.transform = ''));

  /* ───────────────────────────── card tilt + glare ───────────────────────────── */
  $$('.tilt').forEach((card) => {
    card.addEventListener('pointermove', (e) => {
      const r = card.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      card.style.setProperty('--rx', ((.5 - y) * 7).toFixed(2) + 'deg');
      card.style.setProperty('--ry', ((x - .5) * 9).toFixed(2) + 'deg');
      card.style.setProperty('--gx', (x * 100).toFixed(1) + '%');
      card.style.setProperty('--gy', (y * 100).toFixed(1) + '%');
    });
    card.addEventListener('pointerleave', () => {
      card.style.setProperty('--rx', '0deg'); card.style.setProperty('--ry', '0deg');
    });
  });

  /* ───────────────────────────── ripple ───────────────────────────── */
  addEventListener('pointerdown', (e) => {
    const t = e.target.closest('.cta, .tchip, .dk, .bigbtn');
    if (!t) return;
    const r = t.getBoundingClientRect();
    const d = Math.max(r.width, r.height) * 1.2;
    const s = document.createElement('span');
    s.className = 'ripple';
    s.style.width = s.style.height = d + 'px';
    s.style.left = (e.clientX - r.left - d / 2) + 'px';
    s.style.top = (e.clientY - r.top - d / 2) + 'px';
    t.style.position = 'relative'; t.style.overflow = 'hidden';
    t.appendChild(s); setTimeout(() => s.remove(), 650);
  });

  /* ───────────────────────────── dialogs: liquid morph from trigger ───────────────────────────── */
  const scrim = $('#scrim'), modalEl = $('#modal'), mbox = $('#modalBox');
  let dlgTrigger = null;
  let dlgEpoch = 0;
  function openDialog(html, trigger) {
    dlgEpoch++;
    try { mbox.getAnimations().forEach((x) => x.cancel()); scrim.getAnimations().forEach((x) => x.cancel()); } catch (e) {}
    dlgTrigger = trigger || document.activeElement;
    mbox.innerHTML = html;
    mbox.style.visibility = 'visible';
    mbox.style.opacity = '1';
    scrim.classList.add('on'); modalEl.classList.add('on');
    const tr = (dlgTrigger && dlgTrigger.getBoundingClientRect) ? dlgTrigger.getBoundingClientRect() : null;
    const mr = mbox.getBoundingClientRect();
    let cx = innerWidth / 2, cy = innerHeight / 2;
    if (tr) { cx = tr.left + tr.width / 2; cy = tr.top + tr.height / 2; }
    const dx = cx - (mr.left + mr.width / 2), dy = cy - (mr.top + mr.height / 2);
    const sx = tr ? Math.max(.14, Math.min(1, tr.width / mr.width)) : .6;
    const sy = tr ? Math.max(.14, Math.min(1, tr.height / mr.height)) : .6;
    scrim.animate([{ clipPath: `circle(0px at ${cx}px ${cy}px)` }, { clipPath: `circle(120vmax at ${cx}px ${cy}px)` }],
      { duration: 540, easing: 'cubic-bezier(.22,.9,.25,1)' });
    mbox.animate([
      { transform: `translate(${dx}px,${dy}px) scale(${sx},${sy})`, opacity: .2, borderRadius: '16px' },
      { transform: 'translate(0,0) scale(1,1)', opacity: 1, borderRadius: '28px' },
    ], { duration: 560, easing: 'cubic-bezier(.2,.95,.22,1.06)' });
  }
  function closeDialog() {
    if (!modalEl.classList.contains('on')) return;
    const epoch = dlgEpoch;
    const tr = dlgTrigger ? (dlgTrigger.getBoundingClientRect ? dlgTrigger.getBoundingClientRect() : null) : null;
    const mr = mbox.getBoundingClientRect();
    let frames = [{ opacity: 1 }, { opacity: 0 }];
    if (tr) {
      const cx = tr.left + tr.width / 2, cy = tr.top + tr.height / 2;
      const dx = cx - (mr.left + mr.width / 2), dy = cy - (mr.top + mr.height / 2);
      const sx = Math.max(.14, Math.min(1, tr.width / mr.width)), sy = Math.max(.14, Math.min(1, tr.height / mr.height));
      frames = [{ transform: 'translate(0,0) scale(1,1)', opacity: 1, borderRadius: '28px' },
        { transform: `translate(${dx}px,${dy}px) scale(${sx},${sy})`, opacity: .15, borderRadius: '16px' }];
    }
    const a = mbox.animate(frames, { duration: 360, easing: 'cubic-bezier(.5,0,.75,.3)', fill: 'forwards' });
    scrim.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 360, fill: 'forwards' });
    a.onfinish = () => {
      if (epoch !== dlgEpoch) return;   // 已经打开了新弹窗 —— 不要清掉它
      mbox.style.visibility = 'hidden';
      mbox.getAnimations().forEach((x) => x.cancel());
      scrim.getAnimations().forEach((x) => x.cancel());
      modalEl.classList.remove('on'); scrim.classList.remove('on'); mbox.innerHTML = '';
    };
  }
  scrim.addEventListener('click', closeDialog);
  mbox.addEventListener('click', (e) => {
    if (e.target.closest('[data-close]')) { e.preventDefault(); closeDialog(); }
  });

  function modal(title, body, foot, trigger, mount) {
    openDialog(`<div class="mhead"><b>${esc(title)}</b><button class="mx" data-close>✕</button></div>${body}<div class="mfoot">${foot || '<button class="mbtn ghost" data-close>关闭</button>'}</div>`, trigger);
    const box = $('#modalBox');
    wirePickers(box);
    if (mount) mount(box);
    return box;
  }
  function alertDialog(title, msg, trigger) {
    modal(title, `<div class="mnote" style="white-space:pre-wrap;font-size:12.5px;line-height:1.75">${esc(msg)}</div>`,
      '<button class="mbtn ghost" data-close>关闭</button>', trigger);
  }
  function confirmDialog(title, msg, okLabel, danger, onOk, trigger) {
    modal(title, `<div class="mnote" style="white-space:pre-wrap;font-size:12.5px;line-height:1.8;margin-bottom:4px">${esc(msg)}</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn ${danger ? 'danger' : ''}" id="dlgOk">${esc(okLabel || '确定')}</button>`, trigger,
      (box) => { $('#dlgOk', box).addEventListener('click', () => { closeDialog(); onOk(); }); });
  }
  function wirePickers(box) {
    $$('[data-pickfolder]', box).forEach((b) => b.addEventListener('click', async () => {
      const inp = $('#' + b.dataset.pickfolder, box);
      const p = await Host.pickFolder(b.dataset.title || '选择目录', inp ? inp.value : '');
      if (p && inp) inp.value = p;
      if (!p && inp && !inp.value && !Host.webview && !window.__mtkdlHostMock) toast('请在桌面应用里选择目录（或直接粘贴路径）');
    }));
    $$('[data-pickfile]', box).forEach((b) => b.addEventListener('click', async () => {
      const inp = $('#' + b.dataset.pickfile, box);
      const p = await Host.pickFile(b.dataset.title || '选择文件', b.dataset.filters || '', inp ? inp.value : '');
      if (p && inp) inp.value = p;
      if (!p && inp && !inp.value && !Host.webview && !window.__mtkdlHostMock) toast('请在桌面应用里选择文件（或直接粘贴路径）');
    }));
    $$('[data-picksave]', box).forEach((b) => b.addEventListener('click', async () => {
      const inp = $('#' + b.dataset.picksave, box);
      const p = await Host.pickSave(b.dataset.title || '保存文件', b.dataset.default || '', b.dataset.filters || '', inp ? inp.value : '');
      if (p && inp) inp.value = p;
    }));
  }
  function dirRow(id, label, value, placeholder) {
    return `<div class="mrow"><span>${esc(label)}</span><span style="display:flex;gap:8px;flex:1;justify-content:flex-end;min-width:0"><input class="minput" id="${id}" placeholder="${esc(placeholder || '')}" value="${esc(value || '')}" style="flex:1"><button class="tchip" type="button" data-pickfolder="${id}">选择…</button></span></div>`;
  }
  function fileRow(id, label, value, placeholder, filters, title) {
    return `<div class="mrow"><span>${esc(label)}</span><span style="display:flex;gap:8px;flex:1;justify-content:flex-end;min-width:0"><input class="minput" id="${id}" placeholder="${esc(placeholder || '')}" value="${esc(value || '')}" style="flex:1"><button class="tchip" type="button" data-pickfile="${id}" data-filters="${esc(filters || '')}" data-title="${esc(title || '选择文件')}">浏览…</button></span></div>`;
  }

  /* ───────────────────────────── detail dialogs (v15 原文) ───────────────────────────── */
  const DETAIL_TITLES = { connect: '连接', parts: '分区表', backup: '备份与恢复', flash: '刷入分区', gpt: 'GPT 分区表', super: 'super 重组', payload: 'payload 解包', lk: 'LK 修补', tools: '工具' };
  function openDetail(kind, trigger) {
    const text = (window.MTK_DETAILS || {})[kind];
    if (!text) return;
    modal('详细 · ' + (DETAIL_TITLES[kind] || kind),
      `<div class="dtext">${text}</div>`, '<button class="mbtn ghost" data-close>关闭</button>', trigger);
  }
  const DETAIL_PAGES = ['connect', 'parts', 'backup', 'flash', 'gpt', 'super', 'payload', 'lk', 'tools'];
  DETAIL_PAGES.forEach((kind) => {
    const pg = document.querySelector('.page[data-p="' + kind + '"]');
    const ph = pg && pg.querySelector('.phead');
    if (!ph) return;
    const chip = ph.querySelector('.stepchip');
    const btn = document.createElement('button');
    btn.className = 'detailbtn'; btn.textContent = '详细';
    btn.addEventListener('click', (e) => openDetail(kind, e.currentTarget));
    if (chip) chip.parentNode.insertBefore(btn, chip); else ph.appendChild(btn);   // 连接页 stepchip 在 flex 包装里
  });

  /* ───────────────────────────── reveal / press / cloth drag (v15) ───────────────────────────── */
  document.querySelectorAll('.rv').forEach((el) => { el.dataset.rv = '1'; });
  document.addEventListener('animationend', (e) => {
    if (e.target.classList && e.target.classList.contains('rv')) e.target.classList.remove('rv');
  });
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b && !b.closest('#modal')) {
      b.animate([{ transform: 'scale(.95)' }, { transform: 'scale(1.035)' }, { transform: 'scale(1)' }],
        { duration: 280, easing: 'cubic-bezier(.2,1.5,.4,1)' });
    }
  });

  let justDragged = false;
  $$('.card, .hero').forEach((el) => {
    let st = null;
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button')) return;
      const r = el.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const ox = e.clientX < cx ? 100 : 0, oy = e.clientY < cy ? 100 : 0;
      const ax = r.left + r.width * ox / 100, ay = r.top + r.height * oy / 100;
      const vx = e.clientX - ax, vy = e.clientY - ay, vl = Math.hypot(vx, vy) || 1;
      st = { x: e.clientX, y: e.clientY, ox, oy, ux: vx / vl, uy: vy / vl, r, moved: false, id: e.pointerId };
      el.style.transformOrigin = ox + '% ' + oy + '%';
    });
    el.addEventListener('pointermove', (e) => {
      if (!st || e.pointerId !== st.id) return;
      const dx = e.clientX - st.x, dy = e.clientY - st.y;
      const dist = Math.hypot(dx, dy);
      if (!st.moved && dist < 7) return;
      if (!st.moved) { st.moved = true; el.classList.add('cloth'); const pg = el.closest('.page'); if (pg) pg.style.overflow = 'visible'; try { el.setPointerCapture(e.pointerId); } catch (_) {} }
      const pull = dx * st.ux + dy * st.uy;
      const k = 1 - Math.exp(-Math.abs(pull) / 260);
      const f = 1 + Math.sign(pull) * k * 0.22;
      const side = dx * -st.uy + dy * st.ux;
      const sk = Math.max(-5, Math.min(5, side / 34));
      el.style.transform = `scale(${f.toFixed(3)}, ${(1 + (f - 1) * 0.82).toFixed(3)}) skew(${(sk * .55).toFixed(2)}deg, ${(sk * .22).toFixed(2)}deg)`;
      el.style.setProperty('--gx', ((e.clientX - st.r.left) / st.r.width * 100).toFixed(1) + '%');
      el.style.setProperty('--gy', ((e.clientY - st.r.top) / st.r.height * 100).toFixed(1) + '%');
    });
    const end = () => {
      if (!st) return;
      if (st.moved) {
        justDragged = true;
        el.classList.remove('cloth');
        const t0 = el.style.transform;
        el.style.transform = '';
        const a = el.animate([{ transform: t0 }, { transform: 'scale(1,1) skew(0deg,0deg)' }],
          { duration: 640, easing: 'cubic-bezier(.18,1.45,.3,1)', fill: 'both' });
        a.onfinish = () => { a.cancel(); el.style.transformOrigin = ''; const pg = el.closest('.page'); if (pg) pg.style.overflow = ''; justDragged = false; };
      } else {
        el.style.transformOrigin = '';
      }
      st = null;
    };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
  });

  /* ───────────────────────────── keyboard ───────────────────────────── */
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { closeDialog(); return; }
    if (_opOn) return;            // 操作弹窗期间锁死数字切页
    const n = parseInt(e.key, 10);
    if (n >= 1 && n <= 9 && !e.ctrlKey && !e.metaKey && !/INPUT|TEXTAREA|SELECT/.test((e.target && e.target.tagName) || '')) {
      const b = dks[n - 1]; if (b) select(b.dataset.p);
    }
  });

  /* ───────────────────────────── logs ───────────────────────────── */
  const logBox = $('#logBox');
  const logSeen = new Set();
  function logClass(line) {
    if (/\[(err|error)\]|✗|Traceback|失败|错误|not allowed|not connected/.test(line)) return 'er';
    if (/⚠|\[warn\]|警告/.test(line)) return 'wa';
    if (/✓|\[ok\]|成功|完成|ready/i.test(line)) return 'ok';
    return '';
  }
  const Log = {
    lines: [],
    push(line) {
      line = String(line == null ? '' : line);
      this.lines.push(line);
      if (this.lines.length > 20000) this.lines.splice(0, this.lines.length - 20000);
      S.logCount = this.lines.length;
      if (logBox) {
        const nearBottom = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 140;
        const d = document.createElement('div');
        d.className = 'll ' + logClass(line);
        d.textContent = line;
        logBox.appendChild(d);
        while (logBox.childElementCount > 2400) logBox.removeChild(logBox.firstElementChild);
        if (nearBottom) logBox.scrollTop = logBox.scrollHeight;
      }
      const c = $('#logCount'); if (c) c.textContent = this.lines.length + ' 行';
      if (_opOn) opLogAppend(line);
    },
    local(line) { this.push(line); },
    clear() {
      this.lines = []; S.logCount = 0;
      if (logBox) logBox.innerHTML = '';
      const c = $('#logCount'); if (c) c.textContent = '0 行';
    },
    text() { return this.lines.join('\n'); },
  };
  window.__mtkdl.Log = Log;

  /* ===== fix 23：实时性能监测 → 自适应资源分配（UI 刷新率 / 哈希并发 / 引擎优先级） ===== */
  function perfApply(p) {
    if (!p || !p.tier) return;
    const tier = (p.tier === 'eco' || p.tier === 'balanced') ? p.tier : 'boost';
    const prev = _perfTier;
    _perfTier = tier;
    document.documentElement.dataset.perf = tier;
    S.perf = p;
    const name = tier === 'eco' ? '低耗 · UI 降帧' : tier === 'balanced' ? '均衡' : '全速';
    let txt = 'CPU ' + Math.round(p.cpu || 0) + '%（本工具 ' + Math.round(p.tool || 0) + '%）· 内存 ' + Math.round(p.mem || 0)
      + '% · ' + name + ' · ' + (p.workers || 1) + ' 线程';
    const el = $('#opPerf'); if (el) el.textContent = '性能：' + txt;
    if (p.severe) { txt += ' · ⚠ 负载过高'; if (el) el.textContent = '性能：' + txt; }
    if (prev !== tier) Log.local('[perf] → ' + txt);
    perfWarnMaybe(p);
  }
  async function perfWarnMaybe(p) {
    if (!_opOn || !p || !p.severe) return;
    const mo = $('#modal').classList.contains('on');
    if (_perfWarnShowing) {
      if (!mo) { _perfWarnShowing = false; if (Date.now() > _perfWarnUntil) _perfWarnUntil = Date.now() + 1500; }
      return;
    }
    if (mo || Date.now() < _perfWarnUntil) return;
    _perfWarnShowing = true;
    _perfWarnUntil = Date.now() + 1200;      // 没用按钮选（Esc/✕ 关掉）→ 1.5s 后再提醒，必须做选择
    const why = (p.severeReasons || []).join(' · ') || ('CPU ' + Math.round(p.cpu || 0) + '% · 内存 ' + Math.round(p.mem || 0) + '%');
    const opname = ($('#opTitle') && $('#opTitle').textContent) || '当前操作';
    modal('⚠ 电脑负载过高 — 是否继续？',
      `<div class="mnote" style="white-space:pre-wrap;font-size:12.5px;line-height:1.85">当前状态：${esc(why)}\n正在执行：${esc(opname)}\n\n电脑 CPU / 内存 / 负载这么高还继续读写、刷入、解包，可能因抢占、USB 排队、磁盘繁忙导致数据出错。\n工具无法保证这次数据一定正确（备份后可点「校验备份」自查；刷入 / 恢复出错风险更高，可能变砖）。\n\n· 强制停止：立刻中断本次操作 + 强制断开会话（推荐）\n· 继续：继续执行，并继续实时监测；若持续高负载，稍后还会再次提醒</div>`,
      '<button class="mbtn danger" id="dlgPerfStop">强制停止</button><button class="mbtn" id="dlgPerfGo">继续</button>',
      $('#opForce'), (box) => {
        $('#dlgPerfGo', box).addEventListener('click', () => {
          _perfWarnShowing = false; _perfWarnUntil = Date.now() + 45000;
          closeDialog(); Log.local('[perf] 高负载提醒 → 用户选择「继续」');
          toast('已选择继续 · 高负载下请注意数据可能出错', 2400);
        });
        $('#dlgPerfStop', box).addEventListener('click', () => {
          _perfWarnShowing = false; _perfWarnUntil = Date.now() + 30000;
          closeDialog(); Log.local('[perf] 高负载提醒 → 用户选择「强制停止」');
          executeForceDisconnect();
        });
      });
  }
  async function perfPoll() {
    _perfTimer = 0;
    if (!_opOn) return;
    let p = null;
    try {
      const j = await rpc('perf_status', { mode: S.perfMode || 'auto' });
      p = (j && j.result) || null;
    } catch (e) {}
    if (p && p.tier) perfApply(p);
    if (_opOn) _perfTimer = setTimeout(perfPoll, _perfTier === 'eco' ? 2000 : _perfTier === 'balanced' ? 1500 : 1000);
  }
  function perfStart() {
    if (_perfTimer) clearTimeout(_perfTimer);
    _perfTimer = setTimeout(perfPoll, 200);
  }
  function perfStop() {
    if (_perfTimer) clearTimeout(_perfTimer);
    _perfTimer = 0;
    if (_perfTier !== 'boost') { _perfTier = 'boost'; document.documentElement.dataset.perf = 'boost'; }
    const el = $('#opPerf'); if (el) el.textContent = '性能监测：—';
  }
  function setPerfModeUI() {
    $$('#perfSeg [data-perfmode]').forEach((b) => b.classList.toggle('on', b.dataset.perfmode === (S.perfMode || 'auto')));
    const st = $('#setPerfStatus');
    if (st) st.textContent = '当前：' + ({ auto: '自动（按实时负载）', boost: '全速（强制）', eco: '省电（强制）' }[S.perfMode || 'auto']);
  }
  function setPerfMode(mode) {
    S.perfMode = (mode === 'boost' || mode === 'eco') ? mode : 'auto';
    setPerfModeUI();
    saveSettings({ perfMode: S.perfMode });
    rpc('perf_status', { mode: S.perfMode }).then((j) => { if (isOk(j) && j.result) perfApply(j.result); });
    toast('性能调度：' + ({ auto: '自动（按实时负载）', boost: '全速', eco: '省电' }[S.perfMode]), 1800);
  }
  window.__mtkdl.perfApply = perfApply;
  function perfWarnReset() { _perfWarnShowing = false; _perfWarnUntil = 0; }
  window.__mtkdl.perfWarnReset = perfWarnReset;

  // 备份/读/刷 时引擎会每条 256KB 打一行 Progress（实测 300+ 行/秒）→ 每行 createElement + scrollHeight
  // → WebView 渲染进程 100% 卡死。这里合并进度行：200ms 只落最后一条（其它日志照旧）。
  let _progQ = '', _progT = 0;
  function _progMs() { return _perfTier === 'eco' ? 700 : _perfTier === 'balanced' ? 350 : 200; }
  function isProgLine(line) { return /^(Progress:|Done \|)/.test(line); }
  function streamLine(line) {
    if (isProgLine(line)) {
      _progQ = line;
      if (_progT) return;
      _progT = setTimeout(() => {
        _progT = 0; const l = _progQ; _progQ = '';
        if (!l) return;
        if (S.bk && S.bk.running) { trackLog(l); opLogAppend(l); return; }   // 备份中：Progress 只喂环形进度条 + 弹窗原始日志，不进日志页
        Log.push(l); trackLog(l);
      }, _progMs());
      return;
    }
    Log.push(line); trackLog(line);
  }

  let es = null;
  function startEvents() {
    if (es) { try { es.close(); } catch (e) {} }
    es = new EventSource('/api/events?after=' + S.lastSeq);
    es.onmessage = (ev) => {
      let e; try { e = JSON.parse(ev.data); } catch (_) { return; }
      if (!e || e.seq == null) return;
      if (e.seq <= S.lastSeq) return;
      if (logSeen.has(e.seq)) return;
      logSeen.add(e.seq);
      S.lastSeq = e.seq;
      streamLine(e.line);
    };
    es.onerror = () => { /* EventSource 自动重连；重复的 seq 由 lastSeq 挡掉 */ };
  }
  async function loadInitialLogs() {
    try {
      const j = await (await fetch('/api/logs?after=0')).json();
      (j.logs || []).forEach((e) => {
        if (e.seq <= S.lastSeq || logSeen.has(e.seq)) return;
        logSeen.add(e.seq); S.lastSeq = Math.max(S.lastSeq, e.seq);
        if (!isProgLine(e.line)) Log.push(e.line);      // 初载也不铺几千条 Progress
      });
      if (j.seq) S.lastSeq = Math.max(S.lastSeq, j.seq);
      if (logBox) logBox.scrollTop = logBox.scrollHeight;
    } catch (e) { /* ignore */ }
    startEvents();
  }
  $('#logCopy').addEventListener('click', async () => {
    const t = Log.text();
    const r = await Host.copy(t);
    if (r && r.ok) toast('已复制全部日志（' + t.length + ' 字符）');
    else toast('复制失败：' + ((r && r.error) || '剪贴板不可用'), 2800);
  });
  $('#logExport').addEventListener('click', async (e) => {
    const r = await Host.saveText('导出日志', 'mtkdl_log.txt', Log.text());
    if (r && r.ok) toast('已导出日志 → ' + (r.path || ''));
    else if (r && r.error) toast('导出失败：' + r.error);
  });
  $('#logClear').addEventListener('click', () => { Log.clear(); toast('日志已清空'); });
  logBox.addEventListener('scroll', () => {});

  /* ───────────────────────────── ring gauge ───────────────────────────── */
  const ringVal = $('#ringVal'), ringPct = $('#ringPct'), stepNow = $('#stepNow'), ringFile = $('#ringFile'), ringState = $('#ringState'), tickerFile = $('#tickerFile'), tickerTxt = $('#tickerTxt');
  const RING_C = 439.8;
  ringVal.style.transition = 'stroke-dashoffset .45s cubic-bezier(.16,1,.3,1)';
  function setRing(pct) {
    pct = clamp(Number(pct) || 0, 0, 100);
    ringVal.style.strokeDashoffset = (RING_C * (1 - pct / 100)).toFixed(1);
    ringPct.innerHTML = Math.round(pct) + '<small>%</small>';
  }
  function setTicker(txt, file) { if (tickerTxt) tickerTxt.textContent = txt || ''; if (tickerFile) tickerFile.textContent = file || '—'; }

  /* ───────────────────────────── connect steps / flash steps ───────────────────────────── */
  // 时间线只跟「真实日志」走：不再用定时器假装推进（没设备时永远停在 第1步·等待设备）。
  let _opOn = false, _opMode = 'op';
  const CONN_STEP_TXT = { 1: '等待设备（请插线）', 2: '正在握手', 3: '上传 DA1', 4: 'DA2 patch', 5: 'printgpt' };
  function setConnectSteps(n) {
    S._connStep = n;
    $$('.csteps .tl').forEach((tl) => {
      const s = Number(tl.dataset.s);
      tl.classList.toggle('done', n === 99 || s < n);
      tl.classList.toggle('now', n !== 99 && s === n);
    });
    if (S.connecting && n !== 99) {
      const el = $('#cStep');
      if (el) el.innerHTML = '第 <b>' + n + '</b> 步 · ' + (CONN_STEP_TXT[n] || '');
    }
    if (_opOn && _opMode === 'connect') {
      $$('#opSteps span').forEach((el) => {
        const s = Number(el.dataset.os);
        el.classList.toggle('done', n === 99 || s < n);
        el.classList.toggle('now', n !== 99 && s === n);
      });
      if (n !== 99) {
        opSet({ text: '第 ' + n + ' 步 · ' + (CONN_STEP_TXT[n] || ''),
                meta: '模式 ' + S.selMode + ' · 方式 ' + (S.selVia === 'brom' ? 'BROM + exploit' : 'Preloader') + ' · 通道 ' + ($('#cChan') ? $('#cChan').textContent : '—') });
        const pctEl = $('#opPct'); if (pctEl) pctEl.textContent = String(n);
        const unit = $('#opPctUnit'); if (unit) unit.textContent = '/ 5';
        const bar = $('#opBar'); if (bar && bar.parentElement) { bar.parentElement.classList.remove('indet'); bar.style.width = ((n - 1) / 5 * 100).toFixed(0) + '%'; }
      }
    }
  }
  function setFlashSteps(n) {
    $$('.tl[data-fs]').forEach((tl) => {
      const s = Number(tl.dataset.fs);
      tl.classList.toggle('done', n === 99 || s < n);
      tl.classList.toggle('now', n !== 99 && s === n);
    });
  }

  /* 大号操作弹窗（约占窗口 3/4）：实时进度 + 步骤 + 原始日志 + 动画；背景模糊、其他功能锁死 */
  let _opLogN = 0;
  function opLogAppend(line) {
    if (!_opOn) return;
    const box = $('#opLog'); if (!box) return;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    const d = document.createElement('div');
    d.className = 'ol ' + logClass(line);
    d.textContent = String(line == null ? '' : line);
    box.appendChild(d);
    while (box.childElementCount > 500) box.removeChild(box.firstElementChild);
    _opLogN++;
    const c = $('#opLogCount'); if (c) c.textContent = _opLogN + ' 行';
    if (nearBottom) box.scrollTop = box.scrollHeight;
  }
  function opOpen(title, text, mode) {
    const ov = $('#opOv'); if (!ov) return;
    _opOn = true; _opMode = mode || 'op';
    $('#opTitle').textContent = title || '正在执行…';
    $('#opText').textContent = text || '请稍候…';
    $('#opMeta').textContent = '—';
    $('#opState').textContent = _opMode === 'connect' ? '● 连接中' : (_opMode === 'payload' ? '● 解包中' : (_opMode === 'update' ? '● 更新中' : '● 进行中'));
    const pctEl = $('#opPct'); if (pctEl) pctEl.textContent = '…';
    const unit = $('#opPctUnit'); if (unit) unit.textContent = '';
    const bar = $('#opBar'); if (bar) { bar.style.width = '0%'; if (bar.parentElement) bar.parentElement.classList.add('indet'); }
    const steps = $('#opSteps'); if (steps) steps.style.display = _opMode === 'connect' ? '' : 'none';
    const stop = $('#opStop');
    if (stop) {
      stop.disabled = false;
      stop.textContent = _opMode === 'connect' ? '■ 停止连接' : (_opMode === 'payload' ? '■ 中止解包' : '■ 停止');
      stop.style.display = (_opMode === 'connect' || _opMode === 'payload') ? '' : 'none';
    }
    const force = $('#opForce');
    if (force) force.style.display = _opMode === 'update' ? 'none' : '';
    ov.classList.toggle('connmode', _opMode === 'connect');
    const logBox = $('#opLog'); if (logBox) logBox.innerHTML = '';
    _opLogN = 0;
    const lc = $('#opLogCount'); if (lc) lc.textContent = '0 行';
    ov.classList.add('on'); ov.setAttribute('aria-hidden', 'false');
    document.body.classList.add('opbusy');
    perfStart();
  }
  function opSet(o) {
    if (!_opOn || !o) return;
    if (o.title != null) $('#opTitle').textContent = o.title;
    if (o.text != null) $('#opText').textContent = o.text;
    if (o.meta != null) $('#opMeta').textContent = o.meta;
    if (o.unit != null) { const u = $('#opPctUnit'); if (u) u.textContent = o.unit; }
    const bar = $('#opBar'), wrap = bar && bar.parentElement;
    const pctEl = $('#opPct');
    if (o.pct != null) {
      if (pctEl) pctEl.textContent = String(Math.round(Number(o.pct) || 0));
      if (wrap) { wrap.classList.remove('indet'); bar.style.width = Math.max(0, Math.min(100, Number(o.pct) || 0)).toFixed(1) + '%'; }
    }
    if (o.indet) { if (wrap) wrap.classList.add('indet'); if (pctEl) pctEl.textContent = '…'; }
  }
  function opClose() {
    if (!_opOn) return;
    _opOn = false; _opMode = 'op';
    perfStop();
    if (_perfWarnShowing) { _perfWarnShowing = false; closeDialog(); }   // 操作结束/强制停止 → 高负载提醒一并关
    document.body.classList.remove('opbusy');
    const ov = $('#opOv');
    if (ov) { ov.classList.remove('on', 'connmode'); ov.setAttribute('aria-hidden', 'true'); }
    const card = ov && ov.querySelector('.opcard');
    if (card) { card.style.transform = ''; card.style.opacity = ''; card.style.transition = ''; card.style.animation = ''; }
    const stop = $('#opStop'); if (stop) stop.style.display = 'none';
    const force = $('#opForce'); if (force) force.style.display = '';
    const steps = $('#opSteps'); if (steps) steps.style.display = 'none';
  }
  // 连接：复用大弹窗（显示 5 步 + 实时日志），从底部时间线 FLIP 到窗口中央
  function connDlgOpen(text) {
    if (_opOn && _opMode === 'connect') { if (text) opSet({ text }); return; }
    opOpen('正在连接设备…', text || '检测 Fastboot / ADB…', 'connect');
    const steps = $('#opSteps');
    if (steps) steps.innerHTML = [1, 2, 3, 4, 5].map((i) => `<span data-os="${i}">${i} · ${esc(CONN_STEP_TXT[i] || '')}</span>`).join('');
    const cs = document.querySelector('.csteps'), card = document.querySelector('#opOv .opcard');
    if (cs && card) {
      const a = cs.getBoundingClientRect(), b = card.getBoundingClientRect();
      if (a.width > 50 && b.width > 0) {
        const dx = (a.left + a.width / 2) - (b.left + b.width / 2);
        const dy = (a.top + a.height / 2) - (b.top + b.height / 2);
        const sx = a.width / b.width, sy = a.height / b.height;
        card.style.transition = 'none';
        card.style.transformOrigin = 'center';
        card.style.transform = `translate(${dx}px,${dy}px) scale(${sx},${sy})`;
        card.style.opacity = '0.25';
        requestAnimationFrame(() => requestAnimationFrame(() => {
          card.style.transition = 'transform .58s cubic-bezier(.2,1,.3,1), opacity .4s';
          card.style.transform = 'none';
          card.style.opacity = '1';
        }));
      }
    }
  }
  function connDlgClose() { if (_opOn && _opMode === 'connect') opClose(); }
  function busyBegin(op) {
    S.busy = true; S._forceAbort = false; setBg('busy');
    if (op) {
      const o = (typeof op === 'string') ? { title: op } : op;
      opOpen(o.title || '正在执行…', o.text || '请稍候…', o.mode);
    }
  }
  function busyEnd(ok) {
    S.busy = false;
    opClose();
    setBg(ok ? (S.connected ? 'connected' : 'idle') : 'error');
  }

  /* ───────────────────────────── selfcheck / options / scan ───────────────────────────── */
  function findCheck(sub) { return ((S.selfcheck && S.selfcheck.checks) || []).find((c) => String(c.name || '').includes(sub)); }
  function summaryCheck(label, subs) {
    let c = null;
    for (const s of subs) { c = findCheck(s); if (c) break; }
    if (!c) return null;
    return `<span title="${esc(c.detail || '')}">${c.ok ? '✓' : '✗'} ${esc(label)}${c.ok ? '' : ' <b>失败</b>'}</span>`;
  }
  function renderSelfcheck() {
    const sc = S.selfcheck;
    if (!sc) return;
    const checks = sc.checks || [];
    const n = checks.length, nok = checks.filter((c) => c.ok).length;
    S.selfCheckOk = !!sc.ok;
    const el = $('#cChecks');
    if (el) {
      const want = [
        summaryCheck('engine/mtk.py', ['engine/mtk.py']),
        summaryCheck('OPLUS_DA_mt6991.bin', ['OPLUS_DA_mt6991.bin']),
        summaryCheck('Auth 文件', ['Auth 文件', 'Auth']),
        summaryCheck('fastboot.exe', ['fastboot.exe']),
        summaryCheck('Python 3.13', ['Python 3.13']),
      ].filter(Boolean);
      el.innerHTML = want.join('');
    }
    const cnt = $('#cSelfCount');
    if (cnt) { cnt.textContent = nok + '/' + n; cnt.style.color = nok === n ? '' : 'var(--a4)'; }
    const sm = $('#cSelfMore'); if (sm) sm.textContent = '查看 ' + n + ' 项';
    const st = $('#setChecks');
    if (st) st.innerHTML = checks.map((c) => `<span title="${esc(c.detail || '')}" style="color:${c.ok ? '' : 'var(--a4)'}">${c.ok ? '✓' : '✗'} ${esc(c.name)}</span>`).join('');
    const t = $('#toolChip'); if (t) t.textContent = nok === n ? '只读自检通过' : '自检 ' + nok + '/' + n;
  }
  function openSelfcheckDialog(trigger) {
    const checks = (S.selfcheck && S.selfcheck.checks) || [];
    const rows = checks.map((c) => `<div class="mrow"><span>${c.ok ? '✓' : '✗'} ${esc(c.name)}</span><b style="font-size:11px;font-weight:400;max-width:60%;text-align:right;word-break:break-all;color:var(--muted)">${esc(c.detail || '')}</b></div>`).join('');
    modal('只读自检 · ' + checks.filter((c) => c.ok).length + '/' + checks.length,
      `<div style="max-height:56vh;overflow:auto">${rows}</div>`, '<button class="mbtn ghost" data-close>关闭</button>', trigger);
  }
  async function doSelfCheck(announce) {
    const j = await rpc('selfcheck');
    if (!j.ok || !j.result) { toast('自检失败：' + errText(j)); return false; }
    S.selfcheck = j.result;
    renderSelfcheck();
    if (announce) {
      const cs = (S.selfcheck.checks || []); const nok = cs.filter((c) => c.ok).length;
      toast(S.selfCheckOk ? `✓ 自检 ${nok}/${cs.length} 通过` : `✗ 自检未通过（${nok}/${cs.length}）`, 2600);
      Log.local('[selfcheck] ' + nok + '/' + cs.length);
      if (S.selfCheckOk) await loadOptions();
      return S.selfCheckOk;
    }
    if (S.selfCheckOk) await loadOptions();
    return S.selfCheckOk;
  }
  async function loadOptions() {
    const j = await rpc('options');
    if (!j.ok || !j.result) { toast('读取选项失败：' + errText(j)); return; }
    S.options = j.result;
    const d = S.options.defaults || {};
    if (!S.selDa) S.selDa = d.da || '';
    if (!S.selAuth) S.selAuth = d.auth || '';
    // 没存过设置时跟随后端 options.defaults（之前 S 初值非空让 defaults 永远不生效）
    if (S.settings.mode !== 'C16' && S.settings.mode !== 'C17' && d.mode) S.selMode = d.mode;
    if (S.settings.via !== 'brom' && S.settings.via !== 'preloader' && d.via) S.selVia = d.via;
    if (S.options.modes && S.options.modes.length && !S.options.modes.some((m) => m.id === S.selMode)) S.selMode = S.options.modes[0].id;
    applyModeUI();
    await doScan(false);
  }
  function applyModeUI() {
    const hl = (els, onFn) => els.forEach((el) => {
      const on = onFn(el);
      // 未选中必须明确写回默认值：CSS 里 .mline .seg b 历史默认是高亮样式，只清成 '' 会看起来「取消不掉」
      el.style.background = on ? 'rgba(124,196,255,.16)' : 'transparent';
      el.style.color = on ? 'var(--a1)' : 'var(--muted)';
      el.style.borderColor = on ? 'rgba(124,196,255,.4)' : 'var(--glass-b)';
    });
    hl($$('#modeSeg b, #modeSeg i'), (el) => el.dataset.mode === S.selMode);
    hl($$('#viaSeg b, #viaSeg i'), (el) => el.dataset.via === S.selVia);
    hl($$('#toSeg b, #toSeg i'), (el) => Number(el.dataset.to) === Number(S.selTimeout || 120));
    const opt = S.options || {};
    const fillSel = (sel, arr, cur, empty) => {
      const el = $(sel); if (!el) return;
      const list = (arr || []).slice();
      if (cur && !list.includes(cur)) list.unshift(cur);        // 默认 OPLUS_DA 不在列表里也要能显示
      el.innerHTML = (empty ? `<option value="">${esc(empty)}</option>` : '') +
        list.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
      el.value = cur || '';
    };
    fillSel('#cDaSel', opt.da, S.selDa, '');
    fillSel('#cAuthSel', opt.auth, S.selAuth, '');
    fillSel('#cPreSel', opt.preloader, S.selPre, '（默认 · 自动探测）');
    const ps = $('#cPortSel');
    if (ps) {
      ps.innerHTML = '<option value="auto">自动 · USB → COM（推荐）</option><option value="">仅 USB · WinUSB</option>' +
        S.ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)} · ${esc(p.desc || '')}</option>`).join('');
      ps.value = (S.selPort === 'auto' || S.selPort === '' || S.ports.some((p) => p.device === S.selPort)) ? S.selPort : 'auto';
    }
    const mb = $('#cModeBadge'); if (mb) mb.textContent = S.selMode;
    const vb = $('#cViaBadge'); if (vb) vb.textContent = S.selVia === 'brom' ? 'BROM + exploit' : 'Preloader';
    const ch = $('#cChan'); if (ch) ch.textContent = S.selPort === 'auto' ? '自动 · USB → COM' : (S.selPort ? ('COM · ' + S.selPort) : '仅 USB · WinUSB');
    const da = baseName(S.selDa) || 'DA loader';
    const tl = $('#tlDa'); if (tl) tl.textContent = da.slice(0, 34);
  }
  async function doScan(announce) {
    const j = await rpc('scan');
    if (!j.ok || !j.result) { if (announce) toast('扫描失败：' + errText(j)); return; }
    S.ports = j.result.ports || [];
    S.usb = j.result.usb || [];
    if (/^COM\d+/.test(S.selPort) && !S.ports.some((x) => x.device === S.selPort)) S.selPort = 'auto';
    const usbEl = $('#cUsb');
    if (usbEl) usbEl.textContent = S.usb.length ? S.usb.map((u) => u.vid + ':' + u.pid).join(', ') : '未检测到 USB 设备';
    const comEl = $('#cCom');
    const p = S.ports.find((x) => x.device === S.selPort);
    if (comEl) comEl.textContent = p ? (p.device + (p.desc ? ' · ' + p.desc : '')) : (S.selPort === 'auto' ? (S.ports.length ? ('自动探测（' + S.ports.length + ' 个 COM）') : '自动探测（无 COM）') : (S.selPort === '' ? '不使用 COM' : (S.ports.length ? ('未指定 · 可选 ' + S.ports.length + ' 个') : '无 COM 端口')));
    if (announce) toast('已扫描 · COM ' + S.ports.length + ' 个 · USB ' + (S.usb.length ? S.usb.map((u) => u.vid + ':' + u.pid).join(', ') : '无'), 2400);
    Log.local('[scan] COM ' + S.ports.length + ' · USB ' + (S.usb.length ? S.usb.map((u) => u.vid + ':' + u.pid).join(', ') : '无'));
    applyModeUI();
  }

  /* ───────────────────────────── connect / disconnect ───────────────────────────── */
  function setConnectedUI() {
    const c = S.connected;
    $('#devchipTxt').textContent = c ? ('已连接 · ' + S.selMode) : '未连接';
    const b = $('#btnConnect');
    if (S._stopping) b.textContent = '停止中…';
    else if (S.connecting) b.textContent = '■ 停止连接';
    else if (S._preparing) b.textContent = '检测设备… 点此停止';
    else b.textContent = c ? '重启并断开' : '连接设备';
    b.disabled = false;
    b.classList.toggle('stop', !!S.connecting || !!S._stopping);
    const sb = $('#btnStop');
    if (sb) {
      sb.style.display = (S.connecting || S._guideActive) ? '' : 'none';
      sb.textContent = S._guideActive ? '■ 停止引导' : '■ 停止连接';
      sb.disabled = !!S._stopping;
    }
    if (S.connecting) {
      const cs = S._connStep || 1;
      $('#cStep').innerHTML = '第 <b>' + cs + '</b> 步 · ' + (CONN_STEP_TXT[cs] || '');
    } else {
      $('#cStep').innerHTML = c ? '第 <b>5</b> 步 · 已连接' : '第 <b>1</b> 步 · 等待设备';
    }
    if (c) {
      $('#dvChip').textContent = 'MT6991';
      $('#dvCur').textContent = (S.selVia === 'brom' ? 'BROM' : 'Preloader') + ' · ' + S.selMode;
    } else {
      $('#dvChip').textContent = '—'; $('#dvParts').textContent = '—'; $('#dvCap').textContent = '—';
      $('#dvSector').textContent = '—'; $('#dvCur').textContent = '未连接';
      $('#tlParts').textContent = '分区表';
    }
    const lc = $('#cLast');
    const last = S.settings.lastConnect;
    if (last && last.parts) lc.textContent = last.chip + ' · ' + last.parts + ' 分区 · ' + last.disk;
    else lc.textContent = '—';
  }
  function resetPartsUI() {
    S.parts = []; S.lp = []; S.total = null;
    S.partSlot = '';
    { const sl = $('#partSlotLabel'); if (sl) { sl.textContent = '激活槽：未检测'; sl.className = 'slotbadge'; } }
    $('#partChips').innerHTML = '<span class="muted" style="font-size:12px">连接设备后点「刷新 printgpt」读取分区表</span>';
    $('#lpChips').innerHTML = '<span class="muted" style="font-size:12px">连接后读取 super 的 LP metadata（geometry / header / extent）。</span>';
    $('#partsCount').textContent = '未读取'; $('#lpCount').textContent = '未读取';
    $('#partsChip').textContent = 'printgpt';
    $('#partsSub').textContent = 'printgpt 读取 · 点击分区可读 / 写 / 擦';
  }
  function markDisconnected() {
    S.connected = false; S.connecting = false;
    S.device = null;
    setConnectedUI();
    setConnectSteps(1);
    resetPartsUI();
    setBg('idle');
    const s = $('#cStep'); if (s) s.innerHTML = '第 <b>1</b> 步 · 等待设备';
    setTicker('准备就绪', '—');
    // 设备会话没了 → 之前基于分区表生成的刷入计划作废
    S.flash.plan = null; S.flash.dir = ''; S.flash.only = [];
    resetFlashUI();
  }
  async function doConnect(opts) {
    if (S.connecting) return;
    if (S.connected) { await doDisconnect(); return; }
    if (!S.booted) { toast('正在初始化，请稍候…', 1600); return; }
    if (!S.selfCheckOk) { toast('自检未通过，先看「只读自检」'); openSelfcheckDialog($('#cSelfMore')); return; }
    // 默认：手动「连接设备」也走自动引导状态机（7s 握手 → 没设备就重检 ADB/Fastboot/COM…）。
    // 自动化测试用 S._guideOff 关掉；opts.guide 是引导流程内部的再次尝试。
    const guide = !!(opts && opts.guide) || !S._guideOff;
    if (!guide) { stopGuide(); S._guideStopReq = false; }
    if (guide && !(opts && opts.guide)) {
      // 用户点「连接设备」开启一轮新的引导
      S._guideActive = true; S._guideCount = 0; S._guideStart = Date.now();
    }
    connDlgOpen((opts && opts.skipDetect) ? '正在进入 MTK 深刷握手…' : '正在检测 Fastboot / ADB…');
    if (!(opts && opts.skipDetect)) {
      // 先快速查 Fastboot / ADB：有 → 弹窗确认重启（而不是傻等 MTK 握手）。检测中也允许点按钮停止。
      S._preparing = true; S._prepAbort = false;
      setConnectedUI();
      const slow0 = setTimeout(() => {
        if (S._preparing) { const b0 = $('#btnConnect'); if (b0) b0.textContent = 'ADB 启动中… 点此停止'; }
      }, 800);
      let dj = null;
      try { dj = await rpc('fastboot', { action: 'detect' }); } catch (e) { dj = null; }
      clearTimeout(slow0);
      S._preparing = false;
      if (S._prepAbort) { S._prepAbort = false; connDlgClose(); setConnectedUI(); Log.local('[connect] 已停止（检测阶段）'); return; }
      setConnectedUI();
      const dr = (dj && isOk(dj) && dj.result) || null;
      if (dr && ((dr.fastboot || []).length || (dr.adb || []).length)) {
        Log.local('[detect] 连接前发现 Fastboot/ADB 设备 → 弹窗确认重启');
        connDlgClose();
        openRebootPrompt(dr, $('#btnConnect'), true);   // true = 确认重启后自动继续连接
        return;
      }
      if (dr) Log.local('[detect] 连接前检测：无 Fastboot/ADB 设备（' + (dr.ms || 0) + 'ms）→ 走 MTK 握手');
    }
    S.connecting = true;
    S._connStep = 0;
    setBg('connecting');
    setConnectSteps(1);          // 真实起点：等待设备（插线）；之后只按引擎日志推进
    setConnectedUI();
    Log.local('[connect] ' + S.selMode + ' · ' + S.selVia + ' · DA=' + baseName(S.selDa) + ' · auth=' + baseName(S.selAuth));
    if (!guide) {
      setTimeout(() => {
        if (S.connecting && S._connStep <= 1) toast('仍在等待设备握手… 手机已关机 → 插线（不按键）；BROM 按住音量键', 3200);
      }, 15000);
    }
    let j;
    try {
      j = await rpc('connect', {
        mode: S.selMode, via: S.selVia, port: S.selPort, da: S.selDa, auth: S.selAuth,
        preloader: S.selPre || '', timeout: guide ? 7 : (S.selTimeout || 120),
      });
    } catch (e) { j = { ok: false, error: String(e) }; }
    S.connecting = false;
    S._stopping = false;
    const r = (j && j.result) || {};
    if (r.cancelled) {
      // 用户点了「停止连接」→ 不弹失败窗，直接回到未连接
      stopGuide(); connDlgClose();
      S.connected = false;
      setBg('idle'); setConnectSteps(1); setConnectedUI();
      Log.local('[connect] 已停止连接（用户取消）');
      if (!S._forceAbort) toast('已停止连接', 1600);
      return;
    }
    // 已连接（already）时后端也返回 ok:true / state —— 同样按成功处理并同步
    const ok = !!(j && j.ok && (r.ok === true || r.already));
    if (ok) {
      stopGuide(); connDlgClose();
      S.connected = true;
      absorbDevice(r.device);
      if (r.fallback) S.selMode = 'C17';
      if (r.modeUsed) S.selMode = r.modeUsed;
      if (r.state && r.state.mode) S.selMode = r.state.mode;
      applyModeUI();
      setBg('connected');
      setConnectedUI();
      setConnectSteps(99);
      Log.local('[connect] ✓ ' + (r.already ? '会话仍在（已同步）' : '已连接') + ' · GPT ' + (r.gptLines || 0) + ' 行 · ' + (r.partitions || 0) + ' 个分区');
      toast(r.already ? '✓ 会话仍在 · 已同步为已连接'
        : ('✓ 已连接 · ' + (r.partitions || 0) + ' 个分区' + (r.fallback ? '（C16 卡 MEID → C17 回退）' : '')), 2600);
      await loadPartitions(true);
      await loadDeviceLp(true);
      if (S.total) {
        saveSettings({ lastConnect: { chip: 'MT6991', parts: S.parts.length, disk: S.total.disk, mode: S.selMode } });
        setConnectedUI();
      }
    } else {
      const msg = errText(j);
      if (S._forceAbort) { S._forceAbort = false; stopGuide(); connDlgClose(); S.connected = false; setBg('idle'); setConnectSteps(1); setConnectedUI(); return; }
      const reached = S._connStep || 1;
      S.connected = false;
      setBg('error');
      setConnectSteps(1);
      setConnectedUI();
      Log.local('[connect] ✗ ' + msg.replace(/\n/g, ' '));
      if (guide && S._guideActive && reached < 3) {
        // 7 秒内没收到设备握手 → 重新检测手机在哪（Fastboot / ADB / 还没就绪）
        Log.local('[guide] 7 秒没握手 → 重新检测手机状态');
        if (_opOn && _opMode === 'connect') opSet({ text: '7 秒没握手 → 重新检测手机状态（ADB / Fastboot / 等设备）…' });
        guideDetectAndAct();
        return;
      }
      stopGuide(); connDlgClose();
      alertDialog('连接失败', msg, $('#btnConnect'));
    }
  }
  async function stopConnect() {
    if (S._stopping) return;
    if (!S.connecting && !S._guideActive) { toast('当前没有在连接'); return; }
    S._guideStopReq = true;                // 即使此刻在自动 fastboot reboot，回来后也不要再续引导
    const wasGuide = S._guideActive;
    if (S.connecting) {
      S._stopping = true;
      stopGuide();
      if (_opOn) opSet({ text: '正在停止连接…' });
      setConnectedUI();
      Log.local('[cancel] 用户点击停止' + (wasGuide ? '（自动引导）' : '') + ' → 取消正在等待的 connect');
      try { await rpc('cancel_connect', {}); } catch (e) {}
      // 兜底：万一 connect 响应没回来，2.5s 后强制回到未连接
      setTimeout(() => {
        if (S.connecting) {
          S.connecting = false; S._stopping = false;
          S.connected = false; setBg('idle'); setConnectSteps(1); setConnectedUI();
          toast('已停止连接', 1600);
        }
      }, 2500);
    } else {
      stopGuide();
      setConnectedUI();
      Log.local('[cancel] 用户点击停止（自动引导阶段）');
      toast('已停止自动引导', 1600);
    }
  }
  $('#btnConnect').addEventListener('click', () => {
    if (S.connecting || S._guideActive || S._stopping) { stopConnect(); return; }
    if (S._preparing) {
      S._prepAbort = true; S._preparing = false; setConnectedUI();
      Log.local('[cancel] 用户点击停止（检测阶段）');
      toast('已停止连接', 1400);
      return;
    }
    doConnect();
  });
  $('#btnStop').addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); stopConnect(); });

  async function doDisconnect() {
    // 断开连接 = 先重启设备（reset）+ 关会话：不再需要「先手动重启、再手动断开」
    busyBegin({ title: '正在重启并断开…', text: '向设备发送 reset → 关闭 DA 会话 → 回到未连接' });
    let rebooted = false;
    if (S.connected) {
      Log.local('[disconnect] 先重启设备（reset）…');
      const rj = await rpc('restart', { target: 'system' });
      const rr = (rj && rj.result) || {};
      rebooted = isOk(rj) && rr.rebooted !== false;
      Log.local('[disconnect] reset ' + (rebooted ? '✓ ' + (rr.verdict || '已发送')
        : '✗ ' + errText(rj)));
    }
    const j = await rpc('disconnect');
    if (isOk(j) || !rebooted) {
      busyEnd(rebooted || isOk(j));
      markDisconnected();
      setConnectedUI();
      toast(rebooted ? '✓ 设备已重启并断开' : '已断开', 2400);
      Log.local('[disconnect] 已断开' + (rebooted ? '（设备已重启）' : ''));
      return;
    }
    // 断开失败：用 state 对账，别把 UI 清成「未连接」而后端其实还连着
    const st = await rpc('state');
    const still = !!(st && st.ok && st.result && st.result.state && st.result.state.connected);
    if (still) {
      busyEnd(false);
      toast('断开失败：' + errText(j), 3000);
      return;
    }
    busyEnd(true);
    markDisconnected();
    toast('已断开（后端无响应）', 2600);
    Log.local('[disconnect] 已断开（后端无响应）');
  }
  function resetBackupUI() {
    S.bk = { running: false, names: [], dir: '', total: 0, done: 0, ok: 0, fail: 0,
      curPct: 0, curBytes: 0, curTotal: 0, totalBytes: 0, doneBytes: 0, speed: '', eta: '' };
    setBkRing(0);
    const set = (id, txt) => { const e = $('#' + id); if (e) e.textContent = txt; };
    set('bkChip', '未开始'); set('bkBadge', '待开始'); set('bkRingState', '等待开始'); set('bkRingFile', '—'); set('bkStepNow', '0 / 0');
    set('bkMiniParts', '—'); set('bkMiniDone', '0 / 0'); set('bkMiniSize', '—'); set('bkMiniSpeed', '—');
    set('bkTickerTxt', '准备就绪'); set('bkTickerFile', '—'); set('bkListCount', '—');
    const bl = $('#bkList');
    if (bl) bl.innerHTML = '<span class="muted" style="font-size:12px">点「备份关键分区」/「备份全部分区」→ 这里显示每个分区的实时状态（待 / 当前 / ✓ / ✗），上方环形进度条 = 整体进度。</span>';
    const bs = $('#bkAllStatus'); if (bs) { bs.textContent = ''; bs.className = 'cardstatus'; }
    set('bkSub', 'manifest.json（SHA256）+ scatter.txt · 目录可自选');
    const rk = $('#bkRingKind'); if (rk) rk.textContent = '分区';
  }
  function forceResetUI() {
    const bkDone = (S.bk && S.bk.done) || 0, bkTot = (S.bk && S.bk.total) || 0, bkDir = (S.bk && S.bk.dir) || '';
    stopGuide();
    opClose();
    S.busy = false; S.connecting = false; S._stopping = false; S._preparing = false; S._prepAbort = false; S.connected = false;
    if (S.flash) S.flash.running = false;
    if (S.bk) S.bk.running = false;
    if (S.fw) S.fw.running = false;
    if (S.pl) S.pl.running = false;
    markDisconnected();          // 未连接：steps / parts / flash 页 / 背景全复位
    resetBackupUI();             // 备份页从「备份中…」彻底复位成初始态
    if (bkTot) {
      const e = $('#bkAllStatus');
      if (e) { e.textContent = '⚠ 已强制断开 · 上次备份中断（已完成 ' + bkDone + ' / ' + bkTot + (bkDir ? '，文件留在 ' + bkDir : '') + '）'; e.className = 'cardstatus bad'; }
    }
    ['#gptChip', '#supChip', '#plChip', '#lkChip'].forEach((id) => { const e = $(id); if (e && /中/.test(e.textContent)) e.textContent = '已强制停止'; });
    setBg('idle'); setConnectedUI(); setConnectSteps(1);
  }
  async function executeForceDisconnect() {
    S._forceAbort = true;
    Log.local('[force] 强制断开（卡死保护）→ force_disconnect');
    try { await rpc('force_disconnect', {}); } catch (e) {}
    forceResetUI();          // 全部功能强制复位：弹窗关、备份/刷写/连接状态清空、页面回初始态、未连接
    toast('✓ 已强制断开 · 全部功能已复位（弹窗关闭、备份已中断）', 3200);
    Log.local('[force] ✓ 已强制断开 · UI 已复位');
    setTimeout(() => { S._forceAbort = false; }, 4000);
  }
  async function doForceDisconnect() {
    confirmDialog('强制断开（卡死保护）',
      '设备卡死 / 工具还卡在绑定？\n\n将立即：\n· 杀掉 mtk.py 引擎与当前会话（不等 RPC 锁）\n· 停掉自动引导 / 备份 / 刷写\n· 清空状态回到「未连接」\n\n正在进行的备份/刷写会被中断（需重来）。\n\n继续？',
      '强制断开', true, async () => { await executeForceDisconnect(); });
  }
  $('#btnForce').addEventListener('click', doForceDisconnect);
  $('#opForce').addEventListener('click', doForceDisconnect);
  $('#opStop').addEventListener('click', () => {
    if (_opMode === 'payload') { cancelPayload(); return; }
    stopConnect();
  });
  async function syncStateFromBackend() {
    const j = await rpc('state');
    if (!isOk(j)) return false;
    const st = (j.result && j.result.state) || {};
    if (!st.connected) return false;
    S.connected = true;
    absorbDevice(j.result && j.result.device);
    if (st.mode) S.selMode = st.mode;
    if (st.via) S.selVia = st.via;
    applyModeUI();
    setConnectedUI();
    setConnectSteps(99);
    setBg('connected');
    Log.local('[state] 后端已有连接会话 → UI 已同步（' + (st.mode || '') + '）');
    await loadPartitions(true);
    await loadDeviceLp(true);
    if (S.total) {
      saveSettings({ lastConnect: { chip: 'MT6991', parts: S.parts.length, disk: S.total.disk, mode: S.selMode } });
      setConnectedUI();
    }
    return true;
  }

  /* ───────────────────────────── partitions ───────────────────────────── */
  function renderPartChips() {
    const el = $('#partChips'); if (!el) return;
    const q = ($('#partSearch') && $('#partSearch').value || '').trim().toLowerCase();
    const list = S.parts.filter((p) => !q || String(p.name).toLowerCase().includes(q));
    el.innerHTML = list.map((p) => `<button class="tchip" data-part="${esc(p.name)}" title="偏移 ${esc(p.offset)} · ${esc(p.size)}">${esc(p.name)}</button>`).join('') ||
      '<span class="muted" style="font-size:12px">没有匹配的分区</span>';
    $('#partsCount').textContent = S.parts.length ? ('共 ' + S.parts.length + ' 个 · 显示 ' + list.length) : '未读取';
  }
  function renderLpChips() {
    const el = $('#lpChips'); if (!el) return;
    el.innerHTML = S.lp.map((p) => `<button class="tchip" data-lp="${esc(p.name)}" title="${esc(p.group || '')}">${esc(p.name)}</button>`).join('') ||
      '<span class="muted" style="font-size:12px">没有读到逻辑分区（设备可能没有 super 分区）</span>';
    $('#lpCount').textContent = S.lp.length ? ('共 ' + S.lp.length + ' 个') : '未读取';
  }
  function applyDeviceInfo() {
    if (!S.total) return;
    const t = S.total;
    const ss = t.sectors ? Math.round((t.disk_size || 0) / t.sectors) : 0;
    $('#dvParts').textContent = S.parts.length + ' 个';
    $('#dvCap').textContent = t.disk || fmtSize(t.disk_size);
    $('#dvSector').textContent = ss ? (ss + ' B') : '—';
    $('#tlParts').textContent = S.parts.length + ' 个分区';
    $('#partsSub').textContent = 'MT6991 · ' + S.parts.length + ' 个分区 · ' + (t.disk || '') + (ss ? ' · ' + ss + ' B 扇区' : '');
    const p = S.ports.find((x) => x.device === S.selPort) || S.ports[0];
    $('#partsChip').textContent = 'printgpt · ' + S.parts.length + ' 个';
  }
  async function loadPartitions(quiet) {
    if (!S.connected) { if (!quiet) toast('请先连接设备'); return; }
    if (!quiet) $('#partsChip').textContent = '读取 printgpt …';
    const j = await rpc('partitions');
    const r = (j && j.result) || {};
    if (!isOk(j)) {
      const msg = errText(j);
      $('#partsChip').textContent = '读取失败';
      Log.local('[partitions] ✗ ' + msg);
      if (!quiet) toast('读取分区表失败：' + msg);
      return;
    }
    S.parts = r.partitions || [];
    S.total = r.total || null;
    renderPartChips();
    applyDeviceInfo();
    renderPartChips();
    Log.local('[partitions] ' + S.parts.length + ' 个分区' + (S.total ? ' · ' + S.total.disk : ''));
    if (!quiet && S.parts.length) toast('✓ 已读取 ' + S.parts.length + ' 个分区', 1800);
  }
  async function loadDeviceLp(quiet) {
    if (!S.connected) return;
    const j = await rpc('device_lp');
    if (isOk(j)) {
      S.lp = (j.result && j.result.partitions) || [];
      renderLpChips();
      Log.local('[super] LP metadata：' + S.lp.length + ' 个逻辑分区');
    } else {
      S.lp = [];
      const el = $('#lpChips');
      if (el) el.innerHTML = '<span class="muted" style="font-size:12px">' + esc(errText(j)) + '</span>';
      $('#lpCount').textContent = '未读到';
    }
  }
  $('#partSearch').addEventListener('input', renderPartChips);
  $('#partRefresh').addEventListener('click', () => loadPartitions(false));
  $('#lpRefresh').addEventListener('click', () => loadDeviceLp(false));
  $('#partChips').addEventListener('click', (e) => {
    const b = e.target.closest('[data-part]'); if (!b) return;
    openPartDialog(b.dataset.part, b);
  });
  $('#lpChips').addEventListener('click', (e) => {
    const b = e.target.closest('[data-lp]'); if (!b) return;
    const p = S.lp.find((x) => x.name === b.dataset.lp); if (!p) return;
    const ex = (p.extents || []).map((x) => 'extent ' + toHex(x.target_data) + ' · ' + x.sectors + ' 扇区').join('\n');
    modal('逻辑分区 · ' + p.name,
      `<div class="mrow"><span>大小</span><b>${esc(p.sizeText || fmtSize(p.size))}</b></div><div class="mrow"><span>组</span><b>${esc(p.group || '—')}</b></div><div class="mrow"><span>扇区</span><b>${esc(p.sectors || '—')}</b></div><div class="mnote" style="white-space:pre-wrap;margin-top:10px">${esc(ex || '无 extent 信息')}</div>`,
      '<button class="mbtn ghost" data-close>关闭</button>', b);
  });
  async function openPartDialog(name, trigger) {
    const p = S.parts.find((x) => x.name === name);
    if (!p) return;
    modal('分区 · ' + name,
      `<div class="mrow"><span>偏移</span><b>${esc(p.offset)}</b></div><div class="mrow"><span>大小</span><b>${esc(p.size)}</b></div><div class="mrow"><span>类型</span><b>${esc(p.type || '—')}</b></div><div class="mnote" style="margin-top:8px">读 → 保存镜像；写 → 选镜像并二次确认（镜像大于分区会被后端拒绝）；快速擦 → <code>e</code>（DA FORMAT，本机 DA 可能报 xread: Wrong length）；完整擦 → <code>es</code> 逐扇区写零（慢，真覆写数据）。</div>`,
      `<button class="mbtn ghost" data-close>关闭</button><button class="mbtn ghost" id="pdRead">读</button><button class="mbtn ghost" id="pdErase">快速擦</button><button class="mbtn ghost" id="pdEraseFull">完整擦除（写零）</button><button class="mbtn" id="pdWrite">写</button>`, trigger,
      (box) => {
        $('#pdRead', box).addEventListener('click', async () => {
          const path = await Host.pickSave('保存分区镜像 ' + name, name + '.img', '镜像 (*.img *.bin);;所有文件 (*.*)');
          if (!path) { toast('未选择保存路径'); return; }
          closeDialog(); await doPartOp('read', name, path);
        });
        $('#pdWrite', box).addEventListener('click', async () => {
          const path = await Host.pickFile('选择要写入 ' + name + ' 的镜像', '镜像 (*.img *.bin);;所有文件 (*.*)');
          if (!path) { toast('未选择镜像'); return; }
          closeDialog();
          confirmDialog('确认写入 ' + name, '将把\n' + path + '\n写入分区 ' + name + '。\n\n写错分区可能导致设备无法启动，确定继续？', '写入', true,
            () => doPartOp('write', name, path), trigger);
        });
        $('#pdErase', box).addEventListener('click', () => {
          closeDialog();
          confirmDialog('确认快速擦除 ' + name, '用 DA FORMAT 快速擦除分区 ' + name + '？\n\n秒级，只清映射 / 元数据、不逐位写零；数据不可恢复（这台 DA 的 erase 实测可能报 xread: Wrong length）。', '快速擦除', true,
            () => doPartOp('erase', name, '', 'quick'), trigger);
        });
        $('#pdEraseFull', box).addEventListener('click', () => {
          closeDialog();
          confirmDialog('确认完整擦除（写零） ' + name, '用 es 逐扇区写零整分区 ' + name + '（' + p.size + '）？\n\n真覆写全部数据，耗时较长（大分区更慢）；会先校验「大小 ÷ 扇区 = 整数」，不满足就中止。不可恢复。', '完整擦除', true,
            () => doPartOp('erase', name, '', 'full'), trigger);
        });
      });
  }
  async function doPartOp(kind, name, path, mode) {
    if (!S.connected) { toast('请先连接设备'); return; }
    const eraseFull = (kind === 'erase' && mode === 'full');
    busyBegin({ title: (kind === 'read' ? '正在读取分区…' : kind === 'write' ? '正在写入分区…' : (eraseFull ? '正在完整擦除（逐扇区写零）…' : '正在擦除分区…')), text: name });
    let j;
    if (kind === 'read') { Log.local('[read] ' + name + ' → ' + path); j = await rpc('read', { name, path }); }
    else if (kind === 'write') { Log.local('[write] ' + name + ' ← ' + path); j = await rpc('write', { name, path }); }
    else { Log.local('[erase] ' + name + (eraseFull ? '（完整写零）' : '（快速 FORMAT）')); j = await rpc('erase', { name, mode: eraseFull ? 'full' : 'quick' }); }
    if (S._forceAbort) { S._forceAbort = false; S.busy = false; opClose(); return false; }
    const r = (j && j.result) || {};
    const ok = isOk(j);
    const txt = r.text || '';
    if (txt) Log.local(txt.slice(-3000));
    Log.local('[' + kind + (eraseFull ? '·full' : '') + '] ' + (ok ? '✓ ' : '✗ ') + name + (r.rc != null ? ' rc=' + r.rc : ''));
    busyEnd(ok);
    if (ok) {
      toast(kind === 'read' ? ('✓ 已读取 ' + name + ' → ' + path) : kind === 'write' ? ('✓ 写入完成 ' + name) : (eraseFull ? ('✓ 已完整擦除（写零） ' + name) : ('✓ 已擦除 ' + name)), 2200);
    } else {
      alertDialog(kind === 'read' ? '读取失败' : kind === 'write' ? '写入失败' : '擦除失败', errText(j), $('#partChips'));
    }
    return ok;
  }

  /* ───────────── fix 28：恢复出厂 / 激活槽检测 / preloader 写激活槽 ───────────── */
  function partSlotSet(slot, source) {
    S.partSlot = slot || '';
    const el = $('#partSlotLabel'); if (!el) return;
    if (slot === 'a' || slot === '_a') {
      el.textContent = '激活槽：_a → 写 boot1'; el.className = 'slotbadge on';
    } else if (slot === 'b' || slot === '_b') {
      el.textContent = '激活槽：_b → 写 boot2'; el.className = 'slotbadge on';
    } else {
      el.textContent = '激活槽：未检测（可手动选引导区）'; el.className = 'slotbadge';
    }
  }
  async function partDetectSlot(quiet) {
    if (!S.connected) { if (!quiet) toast('请先连接设备'); return null; }
    let j; try { j = await rpc('slot_detect'); } catch (e) { j = null; }
    const r = (j && j.result) || {};
    if (isOk(j) && r.detected) {
      partSlotSet(r.slot, r.source);
      Log.local('[slot] 激活槽 _' + r.slot + '（' + (r.source || '') + ' 0x800）');
      if (!quiet) toast('当前激活槽：_' + r.slot + ' → 写 ' + (r.slot === 'a' ? 'boot1' : 'boot2'), 2200);
      return r;
    }
    partSlotSet('', '');
    Log.local('[slot] ' + ((r && r.note) || errText(j) || '未检测到 A/B 槽标志'));
    if (!quiet) alertDialog('未识别到激活槽', 'misc / para 的 0x800 没有读到 _a / _b 标志。\n\n可能是非 A/B 机型，或槽位标志不在预期偏移。\n可在「引导区」下拉里手动选 boot1（A 槽）/ boot2（B 槽）后写入。', $('#partSlotDetect'));
    return r;
  }
  $('#partSlotDetect').addEventListener('click', () => partDetectSlot(false));
  async function partFactoryRun(names, mode) {
    busyBegin({ title: (mode === 'full' ? '正在恢复出厂（完整写零）…' : '正在恢复出厂设置…'), text: names.join(' → ') + (mode === 'full' ? ' · 逐扇区写零较慢' : ' · DA FORMAT') });
    $('#partsChip').textContent = '恢复出厂中…';
    Log.local('[factory] ' + (mode === 'full' ? '完整写零' : '快速 FORMAT') + ' · ' + names.join(' → '));
    let j; try { j = await rpc('factory_reset', { names, mode }); } catch (e) { j = null; }
    if (S._forceAbort) { S._forceAbort = false; busyEnd(false); return; }
    const r = (j && j.result) || {};
    const ok = isOk(j) && r.ok !== false;
    if (r.results && r.results.length) Log.local('[factory] ' + r.results.map((x) => (x.ok ? '✓ ' : '✗ ') + x.name).join(' · '));
    const detail = ok ? ('✓ 恢复出厂完成 ' + (r.done || 0) + '/' + (r.total || 0) + '（' + names.join('、') + '）')
      : ('✗ ' + (r.error || errText(j) || '恢复出厂失败'));
    Log.local('[factory] ' + detail);
    $('#partsChip').textContent = ok ? '恢复出厂完成' : '恢复出厂失败';
    busyEnd(ok);
    if (ok) toast(detail, 2800);
    else alertDialog('恢复出厂失败', detail + '\n\n已成功的分区不会回滚；后续分区未执行。建议重连后再检查分区内容。', $('#partFactory'));
  }
  $('#partFactory').addEventListener('click', async () => {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (!(await ensureParts())) return;
    const present = ['userdata', 'cache', 'metadata'].filter((n) => S.parts.some((p) => p.name === n));
    if (!present.length) { alertDialog('无法恢复出厂', '分区表里没有 userdata / cache / metadata，无法恢复出厂。', $('#partFactory')); return; }
    const mode = ($('#partEraseMode') && $('#partEraseMode').value === 'full') ? 'full' : 'quick';
    const depth = mode === 'full' ? '完整擦除（逐扇区写零，耗时较长）' : '快速擦除（FORMAT，秒级，不逐位写零）';
    const rows = present.map((n) => {
      const p = S.parts.find((x) => x.name === n) || {};
      return `<label class="dlgitem"><input type="checkbox" data-facname="${esc(n)}" checked><span>${esc(n)}</span><span class="tag">用户数据</span><span class="sz">${esc(p.size || '')}</span></label>`;
    }).join('');
    modal('恢复出厂设置 · 选择要擦的数据分区',
      `<div class="mnote warn" style="line-height:1.75">所有用户数据、已装应用、账号将被清除，且不可恢复。metadata 一并清除后，下次开机会重新初始化加密。<br><b>只擦所选；绝不碰 persist / nvram / nvdata / 基带 / 系统分区。</b></div>` +
      `<div class="mrow"><span>擦除方式</span><b>${esc(depth)}</b></div>` +
      `<div class="dlglist" id="dlgFacList">${rows}</div>` +
      `<div class="mnote" style="margin-top:6px">可只勾其中一项（例如只清 userdata、保留 metadata）。顺序固定：userdata → cache → metadata。</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgFacGo">确认恢复出厂</button>`, $('#partFactory'),
      (box) => {
        $('#dlgFacGo', box).addEventListener('click', async () => {
          const names = $$('input[data-facname]', box).filter((c) => c.checked).map((c) => c.dataset.facname);
          if (!names.length) { toast('至少勾选一个分区'); return; }
          const order = ['userdata', 'cache', 'metadata'].filter((n) => names.includes(n));
          const txt = '将擦除：' + order.join(' → ') + '\n擦除方式：' + depth + '\n\n所有用户数据 / 已装应用 / 账号将被清除，不可恢复。\nmetadata 一并清除后，下次开机会重新初始化加密。\n\n确定继续？';
          closeDialog();
          confirmDialog('确认恢复出厂设置', txt, '恢复出厂', true, () => partFactoryRun(order, mode), $('#partFactory'));
        });
      });
  });
  $('#partWritePre').addEventListener('click', async () => {
    if (!S.connected) { toast('请先连接设备'); return; }
    const manual = ($('#partBootSel') && $('#partBootSel').value) || '';
    const det = await partDetectSlot(true);
    const detected = det && det.detected ? (det.slot === 'a' ? 'boot1' : 'boot2') : '';
    if (!manual && !detected) {
      alertDialog('尚未判定激活槽', '先点「检测当前槽」；或在「引导区」下拉里手动选 boot1（A 槽）/ boot2（B 槽）再写入。', $('#partWritePre'));
      return;
    }
    const boot = manual || detected;
    if (manual && detected && manual !== detected) {
      confirmDialog('引导区与激活槽不一致', '检测到激活槽是 _' + (detected === 'boot1' ? 'a' : 'b') + '（对应 ' + detected + '），但手动选择了 ' + manual + '。\n\n写错槽会导致设备无法启动。确定按 ' + manual + ' 写入吗？', '仍写入 ' + manual, true,
        () => partWritePrePick(boot, 'manual'), $('#partWritePre'));
      return;
    }
    await partWritePrePick(boot, manual ? 'manual' : 'slot');
  });
  async function partWritePrePick(boot, source) {
    const img = await Host.pickFile('选择 preloader 镜像（' + boot + '）', '镜像 (*.bin *.img);;所有文件 (*.*)');
    if (!img) { toast('未选择 preloader 镜像'); return; }
    const src = source === 'manual' ? '手动选择' : ('激活槽 ' + (boot === 'boot1' ? '_a' : '_b'));
    confirmDialog('危险：写入 preloader（' + boot + '）', '将把 preloader 镜像写入 ' + src + ' 对应的引导区 ' + boot + '。\n\n镜像：' + baseName(img) + '\n引导区容量：' + bootCapText(boot) + '（写入前后端都会硬校验）\n\npreloader 是 BootROM 加载的第一级，刷错或写错槽会导致设备无法启动。\n确定继续？', '写入 ' + boot, true, async () => {
      busyBegin({ title: '正在写入 preloader → ' + boot + '…', text: src + ' · w preloader <img> --parttype ' + boot });
      Log.local('[preloader] 写入 ' + boot + '（' + src + '）← ' + img);
      let j; try { j = await rpc('preloader_write', { path: img, boot: (source === 'manual' ? boot : '') }); } catch (e) { j = null; }
      if (S._forceAbort) { S._forceAbort = false; busyEnd(false); return; }
      const r = (j && j.result) || {};
      const ok = isOk(j) && r.ok !== false;
      if (r.text) Log.local(String(r.text).slice(-600));
      Log.local('[preloader] ' + (ok ? '✓ 已写入 ' : '✗ 写入失败 ') + (r.boot || boot) + '（' + (r.source || source) + '）');
      busyEnd(ok);
      if (ok) toast('✓ preloader 已写入 ' + (r.boot || boot) + '（' + (r.source === 'slot' ? '激活槽' : '手动选择') + '）', 2600);
      else alertDialog('写入 preloader 失败', (r.error || errText(j) || '未知错误'), $('#partWritePre'));
    }, $('#partWritePre'));
  }

  /* ───────────────────────────── backup / verify / restore ───────────────────────────── */
  function bkSelectedDefaults(mode) {
    const crit = new Set(CRITICAL);
    const names = new Set();
    for (const p of S.parts) {
      if (mode === 'critical') { if (crit.has(p.name)) names.add(p.name); }
      else if (mode === 'all') { if (p.name !== 'userdata' && p.name !== 'metadata') names.add(p.name); }   // fix 24：全量默认不勾 userdata / metadata
    }
    return names;
  }
  window.__mtkdl.bkSelectedDefaults = bkSelectedDefaults;
  /* fix 27：MTKFlasher 同款语义分类（重写文案）——基带 / 引导链 / 一机一码 */
  const BK_CATS = {
    baseband: ['nvram', 'nvdata', 'nvcfg', 'md_sec', 'connsys_bt', 'connsys_wifi', 'connsys_gnss'],
    bootchain: ['preloader', 'lk', 'bootloader', 'boot', 'init_boot', 'vendor_boot', 'dtbo', 'tee', 'gz', 'vbmeta', 'vbmeta_system', 'vbmeta_vendor', 'misc', 'para', 'vb', 'flashinfo'],
    onecode: ['oplus_custom', 'splash_odm', 'oplusreserve1', 'oplusreserve2', 'oplusreserve3', 'oplusreserve5', 'oplusreserve6', 'ocdt', 'seccfg', 'sec1', 'proinfo', 'frp', 'otp', 'persist', 'protect1', 'protect2', 'nvram', 'nvdata'],
  };
  function bkCatSet(cat) {
    const bases = new Set(BK_CATS[cat] || []);
    const out = new Set();
    for (const p of S.parts) {
      const b = String(p.name).replace(/_[ab]$/i, '').toLowerCase();
      if (bases.has(b)) out.add(p.name);
    }
    return out;
  }
  window.__mtkdl.bkCatSet = bkCatSet;
  async function ensureParts() {
    if (S.parts.length) return true;
    if (!S.connected) { toast('请先连接设备'); return false; }
    await loadPartitions(true);
    return S.parts.length > 0;
  }
  async function openBackupDialog(mode, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (!(await ensureParts())) return;
    const def = bkSelectedDefaults(mode === 'all' ? 'all' : 'critical');
    const rows = S.parts.map((p) => {
      const checked = def.has(p.name);
      return `<label class="dlgitem"><input type="checkbox" data-bkname="${esc(p.name)}" ${checked ? 'checked' : ''}><span>${esc(p.name)}</span>${def.has(p.name) ? '<span class="tag">关键</span>' : (p.name === 'userdata' ? '<span class="tag">数据·默认不选</span>' : (p.name === 'metadata' ? '<span class="tag">元数据·默认不选</span>' : ''))}<span class="sz">${esc(p.size)}</span></label>`;
    }).join('');
    modal(mode === 'all' ? '备份全部所选分区（默认不含 userdata / metadata）' : '备份关键分区（18）',
      dirRow('dlgBkDir', '备份目录', S.bkDir, 'manifest.json 写在这里（建议空目录）') +
      `<div class="mnote" style="margin-top:8px">按扇区 r 读 → 每分区 &lt;分区&gt;.bin + manifest.json（SHA256）+ scatter.txt。恢复前强校验。<br><b>全量默认不勾选 userdata / metadata</b>（可手动勾）；开始前核对「勾选 = 发送 = 设备分区表」，结束后再按 manifest 复核「无漏无多」。</div>` +
      `<div class="dlglist" id="dlgBkList">${rows}</div>` +
      `<div class="chips" style="margin-top:8px"><button class="tchip" type="button" data-bkset="critical">勾关键</button><button class="tchip" type="button" data-bkset="all">勾全量</button><button class="tchip" type="button" data-bkset="none">全不选</button></div>` +
      `<div class="chips" style="margin-top:4px"><span class="muted" style="font-size:11px;align-self:center">按语义分类快选：</span><button class="tchip" type="button" data-bkcat="baseband">基带</button><button class="tchip" type="button" data-bkcat="bootchain">引导链</button><button class="tchip" type="button" data-bkcat="onecode">一机一码</button></div>` +
      `<label class="ackline" style="margin-top:6px"><input type="checkbox" id="dlgBkGpt" checked> <span>同时备份 GPT（pgpt.bin / sgpt.bin / gpt.json → 备份目录；恢复时可先写回 GPT）</span></label>` +
      `<label class="ackline" style="margin-top:2px"><input type="checkbox" id="dlgBkPre" checked> <span>同时备份 preloader 引导区（boot1 / boot2 · 独立硬件区，不在 GPT 里；boot1 ${esc(bootCapText('boot1'))} / boot2 ${esc(bootCapText('boot2'))}，裸读 <code>--parttype</code>）</span></label>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgBkGo">开始备份</button>`, trigger,
      (box) => {
        $$('[data-bkset]', box).forEach((b) => b.addEventListener('click', () => {
          const sel = bkSelectedDefaults(b.dataset.bkset === 'none' ? 'none' : b.dataset.bkset);
          $$('input[data-bkname]', box).forEach((c) => { c.checked = sel.has(c.dataset.bkname); });
        }));
        $$('[data-bkcat]', box).forEach((b) => b.addEventListener('click', () => {
          const sel = bkCatSet(b.dataset.bkcat);
          $$('input[data-bkname]', box).forEach((c) => { c.checked = sel.has(c.dataset.bkname); });
          toast('已按分类勾选：' + b.textContent + '（' + sel.size + ' 个）', 1800);
        }));
        $('#dlgBkGo', box).addEventListener('click', async () => {
          const names = $$('input[data-bkname]', box).filter((c) => c.checked).map((c) => c.dataset.bkname);
          let dir = ($('#dlgBkDir', box).value || '').trim();
          if (!names.length) { toast('先勾选要备份的分区'); return; }
          if (!dir) { dir = await Host.pickFolder('选择备份目录', S.bkDir || ''); if (!dir) { toast('请选择备份目录'); return; } }
          // fix 24：开始前预检 —— 勾选 = 发送 = 设备分区表；全量模式查漏、自定义查未知/重复
          const allNames = S.parts.map((p) => p.name);
          const defAll = bkSelectedDefaults('all');
          const isAll = names.length === defAll.size && names.every((n) => defAll.has(n));
          const scope = isAll ? 'all' : 'custom';
          const unknown = names.filter((n) => !allNames.includes(n));
          const dup = names.filter((n, i) => names.indexOf(n) !== i);
          const missAll = isAll ? [...defAll].filter((n) => !names.includes(n)) : [];
          Log.local('[backup] 预检：勾选 ' + names.length + ' = 发送 ' + names.length + ' · 设备分区表命中 ' + (names.length - unknown.length) + '/' + names.length
            + ' · 漏 ' + missAll.length + ' · 多 ' + unknown.length + ' · 重复 ' + dup.length + ' · 范围 ' + (scope === 'all' ? '全量（不含 userdata/metadata）' : '自定义')
            + ((unknown.length || dup.length || missAll.length) ? ' ✗' : ' ✓'));
          if (unknown.length || dup.length || missAll.length) {
            alertDialog('备份前校验未通过',
              '勾选了 ' + names.length + ' 个分区，和工具要备份的清单不一致：\n'
              + (unknown.length ? '\n设备上没有：' + unknown.join('、') : '')
              + (dup.length ? '\n重复：' + dup.join('、') : '')
              + (missAll.length ? '\n全量漏选：' + missAll.join('、') : '')
              + '\n\n未开始备份，请检查勾选。', $('#dlgBkGo', box));
            return;
          }
          const withGpt = !!($('#dlgBkGpt', box) && $('#dlgBkGpt', box).checked);
          const withPre = !!($('#dlgBkPre', box) && $('#dlgBkPre', box).checked);
          S.bkDir = dir; saveSettings({ backupDir: dir });
          closeDialog();
          await doBackup(names, dir, scope, { withGpt, withPre });
        });
      });
  }
  /* 备份：一个总环形进度条 + 分区清单（细化：当前分区 % / 速度 / ETA / 已完成 N/M） */
  const bkRingVal = $('#bkRingVal'), bkRingPct = $('#bkRingPct'), bkRingState = $('#bkRingState'), bkStepNow = $('#bkStepNow'), bkRingFile = $('#bkRingFile'), bkRingKind = $('#bkRingKind');
  const BK_RING_C = 439.8;
  if (bkRingVal) bkRingVal.style.transition = 'stroke-dashoffset .45s cubic-bezier(.16,1,.3,1)';
  function setBkRing(pct) {
    if (!bkRingVal) return;
    pct = Math.max(0, Math.min(100, Number(pct) || 0));
    bkRingVal.style.strokeDashoffset = (BK_RING_C * (1 - pct / 100)).toFixed(1);
    bkRingPct.innerHTML = Math.round(pct) + '<small>%</small>';
  }
  function bkItemEl(name) { return $$('#bkList .bki').find((e) => e.dataset.bki === name) || null; }
  function bkPaint() {
    const b = S.bk; if (!b || !b.total) return;
    const frac = b.done + Math.min(1, Math.max(0, (b.curPct || 0) / 100));
    setBkRing(Math.min(100, frac / b.total * 100));
    bkStepNow.textContent = b.done + ' / ' + b.total;
    $('#bkMiniDone').textContent = b.done + ' / ' + b.total;
    const curName = b.names[b.done] || '';
    bkRingFile.textContent = b.running && curName ? (curName + '.bin') : '—';
    $('#bkMiniParts').textContent = b.total;
    $('#bkMiniSize').textContent = b.totalBytes
      ? (fmtSize(Math.min(b.totalBytes, (b.doneBytes || 0) + (b.curBytes || 0))) + ' / ' + fmtSize(b.totalBytes)) : '—';
    $('#bkMiniSpeed').textContent = b.running && b.speed ? (b.speed + ' MB/s' + (b.eta ? ' · 剩 ' + b.eta : '')) : '—';
    $('#bkTickerTxt').textContent = b.running ? ('正在备份 ' + (curName || '') + ' · 当前 ' + Math.round(b.curPct || 0) + '%') : (b.lastTxt || '准备就绪');
    $('#bkTickerFile').textContent = b.running && curName ? (curName + '.bin') : '—';
    $('#bkListCount').textContent = b.done + ' / ' + b.total + ' 已备份';
    if (b.running) {
      opSet({
        title: '正在备份分区…',
        text: '正在读取 ' + (curName || '') + '.bin · 当前 ' + Math.round(b.curPct || 0) + '%',
        meta: '已完成 ' + b.done + ' / ' + b.total + ' · ' + $('#bkMiniSize').textContent + (b.speed ? (' · ' + b.speed + ' MB/s') : '') + (b.eta ? (' · 剩 ' + b.eta) : ''),
        pct: Math.min(100, frac / b.total * 100),
      });
    }
  }
  function trackBackupLog(line) {
    const b = S.bk; if (!b) return;
    if (/^Progress:/.test(line)) {
      if (!b.running) return;
      const m = line.match(/(\d+(?:\.\d+)?)%\s+Read:\s*\(0x([0-9a-fA-F]+)\/(0x?[0-9a-fA-F]+)\),\s*([\d.]+)\s*MB\/s(?:\s+([^\s]+)\s+left)?/);
      if (!m) return;
      b.curPct = Number(m[1]); b.curBytes = parseInt(m[2], 16); b.speed = m[4]; b.eta = m[5] || '';
      const nm = b.names[b.done];
      if (nm) { const el = bkItemEl(nm); if (el && !el.classList.contains('done') && !el.classList.contains('bad')) el.classList.add('now'); }
      bkPaint();
      return;
    }
    let m = line.match(/^\[backup\]\s*✓\s+(\S+)\s*\((.+)\)\s*$/);
    if (m) {
      const nm = m[1];
      b.done = Math.min(b.total, b.done + 1); b.ok = (b.ok || 0) + 1;
      b.doneBytes = Math.min(b.totalBytes || 1e18, (b.doneBytes || 0) + (b.curBytes || 0));
      b.curBytes = 0; b.curPct = 0; b.speed = ''; b.eta = '';
      const el = bkItemEl(nm); if (el) { el.classList.remove('now'); el.classList.add('done'); }
      bkPaint();
      return;
    }
    m = line.match(/^\[backup\]\s*✗\s+(\S+)/);
    if (m) {
      const nm = m[1];
      b.done = Math.min(b.total, b.done + 1); b.fail = (b.fail || 0) + 1;
      const el = bkItemEl(nm); if (el) { el.classList.remove('now'); el.classList.add('bad'); }
      bkPaint();
    }
  }
  async function doBackup(names, dir, scope, opts) {
    busyBegin({ title: '正在备份分区…', text: '逐分区 r 读取 → manifest.json（SHA256）+ scatter.txt' });
    const totalBytes = names.reduce((a, n) => { const p = S.parts.find((x) => x.name === n); return a + ((p && p.size_int) || 0); }, 0);
    S.bk = { running: true, names: names.slice(), dir, total: names.length, done: 0, ok: 0, fail: 0,
             curPct: 0, curBytes: 0, curTotal: 0, totalBytes, doneBytes: 0, speed: '', eta: '' };
    $('#bkList').innerHTML = names.map((n) => `<span class="bki" data-bki="${esc(n)}">${esc(n)}</span>`).join('');
    $('#bkAllStatus').textContent = ''; $('#bkAllStatus').className = 'cardstatus';
    $('#bkBadge').textContent = '备份中…';
    bkRingState.textContent = '正在备份'; bkRingKind.textContent = '分区';
    setBkRing(0); bkStepNow.textContent = '0 / ' + names.length; bkRingFile.textContent = '—';
    bkPaint();
    $('#bkChip').textContent = '备份中…';
    $('#bkSub').textContent = '备份 ' + names.length + ' 个分区 → ' + dir;
    Log.local('[backup] ' + names.length + ' 个分区 → ' + dir);
    if (opts && opts.withGpt) {
      Log.local('[backup] 同时备份 GPT → ' + dir);
      const gj = await rpc('gpt_backup', { dir });
      if (isOk(gj)) { const gr = (gj && gj.result) || {}; Log.local('[backup] ✓ GPT 已备份（' + (gr.partitions || 0) + ' 个分区）'); }
      else { Log.local('[backup] ✗ GPT 备份失败：' + errText(gj)); toast('GPT 备份失败（分区备份继续）', 2600); }
    }
    if (opts && opts.withPre) Log.local('[backup] 同时备份 preloader 引导区 boot1 / boot2（boot1 ' + bootCapText('boot1') + ' / boot2 ' + bootCapText('boot2') + ' 裸读 --parttype）');
    const j = await rpc('backup', { names, dir, scope: scope || 'custom', selected: names,
                                    preloader: !!(opts && opts.withPre) });
    if (S._forceAbort) { S._forceAbort = false; if (S.bk) S.bk.running = false; opClose(); return; }   // 强制断开：UI 已由 forceResetUI 复位，这里别再动状态
    const r = (j && j.result) || {};
    const rc2 = r.reconcile || null;
    const ok = isOk(j) && (!rc2 || rc2.ok !== false);
    S.bk.running = false;
    S.bk.curPct = 0;
    if (ok) {
      S.bk.done = S.bk.total; S.bk.ok = S.bk.total;
      $$('#bkList .bki').forEach((e) => { e.classList.remove('now'); if (!e.classList.contains('bad')) e.classList.add('done'); });
      setBkRing(100); bkRingState.textContent = '✓ 完成'; bkRingFile.textContent = '—';
    } else {
      bkRingState.textContent = '✗ 失败';
    }
    let txt = '备份 ' + (r.okCount || 0) + '/' + (r.total != null ? r.total : names.length) + ' → ' + dir;
    if (r.preflight && r.preflight.selectionMatches !== false) txt += ' · 预检一致 ✓';
    if (rc2) txt += rc2.ok ? ' · 复核：无漏无多 ✓' : (' · 复核 ✗ 漏 ' + rc2.missing.length + ' 多 ' + rc2.extra.length);
    if (r.preloaderCount) txt += ' · preloader 引导区 ' + r.preloaderCount + ' 槽 ✓';
    else if (r.preflightFailed) txt = '⛔ 预检未通过：' + (r.error || '');
    $('#bkAllStatus').textContent = (ok ? '✓ ' : '✗ ') + txt + (r.error ? ' · ' + r.error : '');
    $('#bkAllStatus').className = 'cardstatus ' + (ok ? 'ok' : 'bad');
    $('#bkChip').textContent = ok ? '备份完成' : '备份失败';
    $('#bkBadge').textContent = ok ? '完成' : '失败';
    $('#bkSub').textContent = txt;
    S.bk.lastTxt = (ok ? '✓ ' : '✗ ') + txt;
    bkPaint();
    Log.local('[backup] ' + (ok ? '✓ ' : '✗ ') + txt + (r.error ? ' · ' + r.error : ''));
    busyEnd(ok);
    if (ok) {
      toast('✓ ' + txt, 2400);
      await doVerify(dir, true);
    } else {
      alertDialog('备份失败', r.error || errText(j), $('#bkAll'));
    }
  }
  async function doVerify(dir, quiet) {
    dir = dir || S.bkDir;
    if (!dir) { dir = await Host.pickFolder('选择备份目录', S.bkDir || ''); if (!dir) { toast('请先选择备份目录'); return false; } S.bkDir = dir; saveSettings({ backupDir: dir }); }
    busyBegin({ title: '正在校验备份…', text: 'SHA256 / size 逐个核对 → ' + dir });
    const j = await rpc('verify', { dir });
    if (S._forceAbort) { S._forceAbort = false; return false; }
    const r = (j && j.result) || {};
    const ok = isOk(j);
    const bad = r.bad || [];
    let st;
    if (ok) st = '✓ 校验通过 · ' + (r.total || 0) + ' 个文件 SHA256/size 一致';
    else if (bad.length) st = '✗ 校验失败（' + bad.length + ' 项）：' + bad.slice(0, 4).join('；') + (bad.length > 4 ? ' …' : '');
    else st = '✗ 校验失败：' + errText(j);
    { const el = $('#bkAllStatus'); if (el) { el.textContent = st + ' · ' + dir; el.className = 'cardstatus ' + (ok ? 'ok' : 'bad'); } }
    $('#bkChip').textContent = ok ? '校验通过' : '校验失败';
    Log.local('[verify] ' + st);
    busyEnd(ok);
    if (!quiet) toast(st, 2800);
    return ok;
  }
  function openVerifyDialog(trigger) {
    modal('校验备份', dirRow('dlgVfDir', '备份目录', S.bkDir, '含 manifest.json 的目录') + '<div class="mnote" style="margin-top:8px">校验 manifest.json / SHA256 / size；任一不符直接列出。</div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgVfGo">校验</button>', trigger,
      (box) => { $('#dlgVfGo', box).addEventListener('click', async () => {
        let dir = ($('#dlgVfDir', box).value || '').trim();
        if (!dir) { dir = await Host.pickFolder('选择备份目录', S.bkDir || ''); if (!dir) return; }
        S.bkDir = dir; saveSettings({ backupDir: dir }); closeDialog(); await doVerify(dir, false);
      }); });
  }
  function openRestoreDialog(trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    modal('恢复备份（强校验 + 增强预检）',
      dirRow('dlgRsDir', '备份目录', S.bkDir, '含 manifest.json 的目录') +
      '<div class="mnote warn" style="margin-top:10px;line-height:1.8">将先做恢复前预检：manifest / SHA256 / 文件大小 / 扇区 / 整盘容量 / 磁盘 GUID / 平台·机型 / 分区起始扇区 / 镜像容量 / 备份 GPT 几何。硬错误直接拒绝；提醒项列给你确认后才执行。\n写错会开不了机，确定继续？</div>' +
      '<label class="ackline" style="margin-top:8px"><input type="checkbox" id="dlgRsGpt"> <span>先用备份目录里的 GPT 重建分区表（GPT 损坏 / 分区大量缺失时勾；GPT 正常别勾）</span></label>' +
      '<div class="mnote" style="margin-top:6px">备份里的 preloader 引导区（preloader_raw_boot1/2）不会自动刷，需到「设备与分区表」页「写入 preloader 到激活槽」手动写。</div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgRsGo">恢复</button>', trigger,
      (box) => { $('#dlgRsGo', box).addEventListener('click', async () => {
        let dir = ($('#dlgRsDir', box).value || '').trim();
        if (!dir) { dir = await Host.pickFolder('选择备份目录', S.bkDir || ''); if (!dir) return; }
        const withGpt = !!($('#dlgRsGpt', box) && $('#dlgRsGpt', box).checked);
        S.bkDir = dir; saveSettings({ backupDir: dir }); closeDialog();
        await doRestore(dir, withGpt);
      }); });
  }
  function pfChecksHtml(pf) {
    const checks = (pf && pf.checks) || [];
    return '<div class="pfchecks">' + checks.map((c) => {
      const ic = c.state === 'pass' ? '✓' : c.state === 'warn' ? '⚠' : '✗';
      return `<div class="pc ${esc(c.state || '')}"><i>${ic}</i><b>${esc(c.label || '')}</b><span>${esc(c.detail || '')}</span></div>`;
    }).join('') + '</div>';
  }
  async function doRestore(dir, withGpt) {
    // fix 28：执行前先做增强预检（只读）—— 硬错误拒绝；提醒逐条列出后由用户确认
    busyBegin({ title: '正在做恢复前预检…', text: '清单 / 文件 / 扇区 / 容量 / GUID / 平台 / 偏移' });
    $('#bkChip').textContent = '恢复预检中…';
    Log.local('[restore] 预检 ← ' + dir + (withGpt ? '（先恢复 GPT）' : ''));
    let pj; try { pj = await rpc('restore_preflight', { dir, withGpt: !!withGpt }); } catch (e) { pj = null; }
    busyEnd(isOk(pj));
    if (S._forceAbort) { S._forceAbort = false; return; }
    if (!isOk(pj)) {
      const m = errText(pj); $('#bkChip').textContent = '恢复预检失败'; Log.local('[restore] ✗ 预检：' + m);
      alertDialog('恢复前预检失败', m, $('#bkRestore')); return;
    }
    const pf = (pj && pj.result) || {};
    const errs = pf.errors || [], warns = pf.warnings || [];
    Log.local('[restore] 预检：' + (pf.pass ? '通过' : '未通过') + ' · 硬错误 ' + errs.length + ' · 提醒 ' + warns.length);
    if (errs.length) {
      $('#bkChip').textContent = '恢复被拒绝';
      modal('恢复前校验未通过（已拒绝恢复）',
        `<div class="mnote warn" style="line-height:1.75;margin-bottom:8px">发现 ${errs.length} 项硬错误：未写入任何分区、未改动 GPT。请按下面提示修正后再试。</div>` + pfChecksHtml(pf) +
        `<div class="mnote" style="margin-top:8px;white-space:pre-wrap">${esc(errs.join('\n'))}</div>`,
        '<button class="mbtn ghost" data-close>关闭</button>', $('#bkRestore'));
      return;
    }
    modal('恢复前校验通过 · 确认恢复',
      `<div class="mrow"><span>备份目录</span><b style="font-size:11px;font-weight:400;max-width:68%;word-break:break-all;text-align:right">${esc(dir)}</b></div>` +
      `<div class="mrow"><span>恢复方式</span><b>${withGpt ? '先恢复备份 GPT → 再按分区名写回' : '不恢复 GPT → 直接按分区名写回'}</b></div>` +
      (warns.length ? `<div class="mnote warn" style="margin-top:8px;line-height:1.7;white-space:pre-wrap">有 ${warns.length} 项提醒：\n${esc(warns.map((w) => '· ' + w).join('\n'))}</div>`
                    : '<div class="mnote" style="margin-top:8px">无提醒项。</div>') +
      `<div style="margin-top:8px">${pfChecksHtml(pf)}</div>` +
      `<div class="mnote warn" style="margin-top:8px">将覆盖设备上同名分区；写错会开不了机，不可撤销。确定继续？</div>`,
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgRsProceed">继续恢复</button>', $('#bkRestore'),
      (box) => { $('#dlgRsProceed', box).addEventListener('click', async () => { closeDialog(); await doRestoreExec(dir, withGpt); }); });
  }
  async function doRestoreExec(dir, withGpt) {
    busyBegin({ title: '正在恢复备份…', text: '逐分区 w 写回 → ' + dir });
    Log.local('[restore] ← ' + dir);
    $('#bkChip').textContent = '恢复中…';
    if (withGpt) {
      Log.local('[restore] 先恢复 GPT ← ' + dir);
      const gj = await rpc('gpt_restore', { dir });
      if (!isOk(gj)) { const m = '先用备份 GPT 恢复失败：' + errText(gj); busyEnd(false); $('#bkChip').textContent = '恢复失败'; Log.local('[restore] ✗ ' + m); alertDialog('恢复中止', m, $('#bkAll')); return; }
      Log.local('[restore] ✓ GPT 已恢复（继续恢复分区）');
    }
    const j = await rpc('restore', { dir });
    if (S._forceAbort) { S._forceAbort = false; return; }
    const r = (j && j.result) || {};
    const ok = isOk(j);
    let st;
    if (ok) st = '✓ 恢复完成 ' + (r.okCount || 0) + '/' + (r.total || 0);
    else if (r.error) st = '✗ ' + r.error;
    else st = '✗ 恢复中断 ' + (r.okCount || 0) + '/' + (r.total || 0) + '：' + ((r.errors || [])[0] || '未知原因');
    if (ok && (r.preloaderSkipped || []).length) {
      st += ' · preloader 引导区 ' + r.preloaderSkipped.length + ' 项未自动刷';
      Log.local('[restore] 备份含 preloader 引导区（' + r.preloaderSkipped.join('、') + '），未自动写入 → 请到「设备与分区表」页用「写入 preloader 到激活槽」手动刷。');
    }
    { const el = $('#bkAllStatus'); if (el) { el.textContent = st; el.className = 'cardstatus ' + (ok ? 'ok' : 'bad'); } }
    $('#bkChip').textContent = ok ? '恢复完成' : '恢复失败';
    Log.local('[restore] ' + st);
    busyEnd(ok);
    if (ok) toast(st, 2600); else alertDialog('恢复失败', st, $('#bkAll'));
  }
  $('#bkCrit').addEventListener('click', (e) => openBackupDialog('critical', e.currentTarget));
  $('#bkCritSel').addEventListener('click', (e) => openBackupDialog('critical', e.currentTarget));
  $('#bkAll').addEventListener('click', (e) => openBackupDialog('all', e.currentTarget));
  $('#bkVerify').addEventListener('click', (e) => openVerifyDialog(e.currentTarget));
  $('#bkRestore').addEventListener('click', (e) => openRestoreDialog(e.currentTarget));

  /* ───────────────────────────── flash ───────────────────────────── */
  function updateFlashMini(plan) {
    if (!plan) return;
    const t = plan.totals || {};
    const bytes = (plan.steps || []).reduce((a, s) => a + (Number(s.size) || 0), 0);
    $('#flMiniGpt').textContent = (t.gpt != null ? t.gpt : '—');
    $('#flMiniLp').textContent = (t.logical != null ? t.logical : '—');
    $('#flMiniSize').textContent = fmtSize(bytes);
    $('#flMiniSteps').textContent = (t.steps != null ? t.steps : '—');
    const un = plan.unmatched || [], sk = plan.skipped || [];
    $('#flSub').textContent = '计划：' + (plan.images || []).length + ' 个镜像 → ' + (t.steps || 0) + ' 步（GPT ' + (t.gpt || 0) + ' · super 逻辑 ' + (t.logical || 0) + '）· LP ' + (plan.lpFound ? '已读到' : '未读到') + (un.length ? ' · 未匹配 ' + un.length : '') + (sk.length ? ' · 跳过 ' + sk.length : '');
    $('#flChip').textContent = '计划 ' + (t.steps || 0) + ' 步';
    tickerTxt.textContent = '计划就绪';
    tickerFile.textContent = (plan.images || []).length + ' 镜像 → ' + (t.steps || 0) + ' 步';
    $('#stepNow').textContent = '0 / ' + (t.steps || 0);
    ringState.textContent = '待写入';
    ringFile.textContent = '—';
    setRing(0);
  }
  function resetFlashUI() {
    S.flash.plan = null; S.flash.dir = ''; S.flash.only = [];
    S.pflash.plan = null;
    S.fw.plan = null; S.fw.running = false;
    { const t = $('#pfTag'); if (t) t.textContent = '需连接 + 已读 GPT'; }
    { const t = $('#fwTag'); if (t) t.textContent = '未解析'; }
    $('#flMiniGpt').textContent = '—'; $('#flMiniLp').textContent = '—'; $('#flMiniSize').textContent = '—'; $('#flMiniSteps').textContent = '—';
    $('#flChip').textContent = '未开始';
    $('#flSub').textContent = 'images 目录 → 生成计划 → 双槽 GPT / super 逻辑 → 写入';
    setTicker('准备就绪', '—');
    setRing(0); ringState.textContent = '等待开始'; ringFile.textContent = '—'; $('#stepNow').textContent = '0 / 0';
    setFlashSteps(1);
  }
  function openFlashPlanDialog(plan, trigger) {
    const imgs = plan.images || [];
    const t = plan.totals || {};
    const un = plan.unmatched || [], sk = plan.skipped || [];
    const tNames = (im) => (im.targets || []).map((x) => (typeof x === 'string' ? x : ((x && x.name) || ''))).filter(Boolean).join(', ');
    const list = imgs.map((im) => `<label class="dlgitem"><input type="checkbox" data-flname="${esc(im.name)}" data-fldanger="${im.danger ? 1 : 0}" ${im.danger ? '' : 'checked'}><span class="fs-name">${esc(im.name)}.img</span><span class="tag">${im.kind === 'gpt' ? 'GPT' : 'super 逻辑'}</span>${im.danger ? '<span class="tag danger">危险</span>' : ''}<span class="sz">${esc(fmtSize(im.size))} → ${esc(tNames(im))}</span></label>${im.danger ? `<div class="pfdanger" style="padding:0 9px 5px 30px">${esc(im.danger)}</div>` : ''}`).join('');
    const gptImgs = imgs.filter((i) => i.kind === 'gpt');
    const dual = gptImgs.filter((i) => (i.targets || []).length > 1).length;
    const single = gptImgs.length - dual;
    const gptText = gptImgs.length ? ('镜像 ' + gptImgs.length + ' · 双槽 ' + dual + '×2' + (single ? ' + 单槽 ' + single : '') + ' = ' + (t.gpt || 0) + ' 步') : '0 步';
    modal('系统包完整刷写 · 计划',
      `<div class="mrow"><span>images 目录</span><b style="font-size:11px;font-weight:400;max-width:68%;word-break:break-all;text-align:right">${esc(plan.dir || S.flash.dir)}</b></div>` +
      `<div class="mrow"><span>GPT 分区</span><b>${gptText}</b></div>` +
      `<div class="mrow"><span>super 逻辑</span><b>${t.logical || 0} 步</b></div>` +
      `<div class="mrow"><span>总计</span><b>${t.steps || 0} 步</b></div>` +
      (un.length ? `<div class="mnote warn" style="margin-top:6px">未匹配 ${un.length}：${esc(un.slice(0, 6).join('、'))}${un.length > 6 ? ' …' : ''}</div>` : '') +
      (sk.length ? `<div class="mnote" style="margin-top:4px">跳过：${esc(sk.join('、'))}</div>` : '') +
      `<div class="pfselrow"><button class="tchip" id="flPlanRec" type="button">选推荐（非危险）</button><button class="tchip" id="flPlanAll" type="button">全选</button><button class="tchip" id="flPlanNone" type="button">全不选</button><span class="muted" id="flPlanSum" style="margin-left:auto;font-size:11px"></span></div>` +
      `<div class="dlglist" id="dlgFlList">${list || '<div class="mnote">没有可刷写的镜像</div>'}</div>` +
      `<div class="bklinks"><span class="muted">备份联动</span><input class="minput" id="flBkDir" placeholder="备份目录（含 manifest.json）" value="${esc(S.bkDir || S.settings.backupDir || '')}"><button class="tchip" id="flBkApply" type="button">取消勾选备份已有分区</button><span class="muted" id="flBkStat"></span></div>` +
      `<label class="mcheck"><input type="checkbox" id="keepData" checked><span class="sw"></span>保留数据</label>` +
      `<div class="mnote">不勾 = 清空 userdata。此 DA 的 erase 不支持，清数据请进 Recovery。</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="goFlash">开始刷写</button>`, trigger,
      (box) => {
        const paintSum = () => {
          const n = $$('input[data-flname]', box).filter((c) => c.checked).length;
          const el = $('#flPlanSum', box); if (el) el.textContent = '已选 ' + n + ' / ' + imgs.length + ' 镜像';
        };
        paintSum();
        $$('input[data-flname]', box).forEach((c) => c.addEventListener('change', paintSum));
        $('#flPlanRec', box).addEventListener('click', () => {
          $$('input[data-flname]', box).forEach((c) => { c.checked = c.dataset.fldanger !== '1'; });
          paintSum();
        });
        $('#flPlanAll', box).addEventListener('click', () => { $$('input[data-flname]', box).forEach((c) => { c.checked = true; }); paintSum(); });
        $('#flPlanNone', box).addEventListener('click', () => { $$('input[data-flname]', box).forEach((c) => { c.checked = false; }); paintSum(); });
        $('#flBkApply', box).addEventListener('click', async () => {
          let d = ($('#flBkDir', box).value || '').trim();
          if (!d) { d = await Host.pickFolder('选择备份目录（含 manifest.json）', S.bkDir || ''); if (!d) return; $('#flBkDir', box).value = d; }
          const bj = await rpc('backup_names', { dir: d });
          if (!isOk(bj)) { alertDialog('读取备份失败', errText(bj), $('#flBkApply', box)); return; }
          const bn = (bj.result && bj.result.names) || [];
          S.pflash.backupDir = d; S.pflash.backupNames = bn;
          let k = 0; const hit = [];
          $$('input[data-flname]', box).forEach((c) => {
            if (c.checked && pfCovers(c.dataset.flname, bn)) { c.checked = false; k++; hit.push(c.dataset.flname); }
          });
          paintSum();
          const st = $('#flBkStat', box);
          if (st) st.textContent = '备份含 ' + bn.length + ' 个分区；本次取消勾选 ' + k + ' 个' + (hit.length ? '：' + hit.slice(0, 6).join('、') : '');
          Log.local('[flash] 备份联动：备份 ' + bn.length + ' 个分区，取消勾选 ' + k + ' 个（' + hit.join(',') + '）');
          if (k) toast('已取消勾选 ' + k + ' 个备份已有分区', 2200);
        });
        $('#goFlash', box).addEventListener('click', async () => {
          const only = $$('input[data-flname]', box).filter((c) => c.checked).map((c) => c.dataset.flname);
          const keep = $('#keepData', box).checked;
          if (!only.length) { toast('勾选要刷入的镜像'); return; }
          closeDialog();
          if (!keep) toast('此 DA 的 erase 不支持 → 清数据请进 Recovery；本次仍只刷写所选镜像', 3000);
          await runFlash(plan.dir || S.flash.dir, only);
        });
      });
  }
  async function doFlashPlan(dir, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (!dir) { dir = await Host.pickFolder('选择系统包 images 目录', S.flash.dir || ''); if (!dir) return; }
    S.flash.dir = dir;
    S.flash.plan = null;              // 旧计划立即作废，失败时不要残留旧统计
    busyBegin({ title: '正在生成刷入计划…', text: '扫描 images → GPT 双槽 / super 逻辑 → 写计划' }); setFlashSteps(2);
    tickerTxt.textContent = '正在生成计划…'; tickerFile.textContent = dir;
    Log.local('[flash_plan] ' + dir);
    const j = await rpc('flash_plan', { dir });
    busyEnd(isOk(j));
    if (!isOk(j)) {
      const msg = errText(j);
      Log.local('[flash_plan] ✗ ' + msg);
      resetFlashUI();
      setFlashSteps(1); tickerTxt.textContent = '计划失败'; tickerFile.textContent = msg;
      $('#flChip').textContent = '计划失败'; ringState.textContent = '计划失败';
      alertDialog('生成刷入计划失败', msg, trigger || $('#btnFlashWizard'));
      return;
    }
    const plan = j.result;
    plan.dir = dir;
    S.flash.plan = plan;
    updateFlashMini(plan);
    setFlashSteps(3);
    Log.local('[flash_plan] ✓ ' + (plan.images || []).length + ' 镜像 / ' + ((plan.totals || {}).steps || 0) + ' 步');
    openFlashPlanDialog(plan, trigger || $('#btnFlashWizard'));
  }
  async function runFlash(dir, only) {
    S.flash.only = only;
    S.flash.running = true;
    busyBegin({ title: '正在刷入分区…', text: '写入中，请勿拔线 / 关机' });
    setFlashSteps(4);
    $('#flChip').textContent = '刷入中…';
    ringState.textContent = '正在写入';
    tickerTxt.textContent = '正在写入';
    const planSteps = (S.flash.plan && S.flash.plan.steps) || [];
    const selSteps = planSteps.filter((s) => only.indexOf(s.name) >= 0);
    const total = selSteps.length || only.length;
    $('#stepNow').textContent = '0 / ' + total;
    setRing(0);
    Log.local('[flash] only=' + only.join(','));
    const j = await rpc('flash', { dir, only });
    if (S._forceAbort) { S._forceAbort = false; S.flash.running = false; opClose(); return; }
    S.flash.running = false;
    const r = (j && j.result) || {};
    const ok = isOk(j);
    const done = r.done || 0, tot = r.total != null ? r.total : only.length;
    if (ok) {
      setRing(100); ringState.textContent = '✓ 完成'; $('#stepNow').textContent = tot + ' / ' + tot;
      $('#flChip').textContent = '✓ 刷入完成'; tickerTxt.textContent = '✓ 刷入完成'; tickerFile.textContent = done + '/' + tot;
      $('#flSub').textContent = '✓ 刷入完成 ' + done + '/' + tot + ' 步';
      setFlashSteps(99);
      Log.local('[flash] ✓ ' + done + '/' + tot);
      toast('✓ 刷入完成 ' + done + '/' + tot + ' 步', 3000);
      busyEnd(true);
    } else {
      ringState.textContent = '✗ 失败';
      const f = r.failed || {};
      const s = f && f.target ? ('第 ' + f.i + ' 步 ' + f.target + ' 失败 rc=' + f.rc + '：' + String(f.text || '').slice(0, 200)) : errText(j);
      $('#flChip').textContent = '✗ 刷入失败'; tickerTxt.textContent = '✗ 刷入失败'; tickerFile.textContent = f.target || '';
      $('#flSub').textContent = '✗ 刷入失败：' + s + '（后续未写；建议重连后再试）';
      Log.local('[flash] ✗ ' + s);
      busyEnd(false);
      alertDialog('刷入失败', s + '\n\n后续步骤未写入；建议重连后再试。', $('#btnFlashWizard'));
    }
  }

  /* ───────────── fix 29：scatter 固件包刷写（is_download / 引导区 / super / sparse） ───────────── */
  function fwStatus(msg, ok) {
    const el = $('#fwStatus'); if (!el) return;
    el.textContent = msg || '';
    el.className = 'mnote' + (ok === true ? ' ok' : ok === false ? ' bad' : '');
  }
  function fwTagClass(tag) {
    if (tag === '危险') return 'danger';
    if (tag === '需合成' || tag === 'boot区') return 'warn';
    if (tag === 'super' || tag === 'sparse') return 'info';
    return '';
  }
  function fwRowHtml(r, plan) {
    const tags = [];
    if (r.tag) tags.push(`<span class="tag ${fwTagClass(r.tag)}">${esc(r.tag)}</span>`);
    if (r.parttype) tags.push(`<span class="tag">${esc(r.parttype)}</span>`);
    if (r.blocked) tags.push('<span class="tag danger">不可写</span>');
    let tgt;
    if (r.needsSynth) tgt = '需先合成 IMAGES/super.img';
    else if (r.parttype) tgt = 'boot 硬件区（wo 0x0 --parttype ' + r.parttype + '）';
    else if (plan.gptReady) tgt = r.targetExists ? ('→ ' + r.target) : '设备 GPT 无此分区';
    else tgt = '→ ' + (r.target || r.name) + '（连接后校验 GPT）';
    const desc = (r.desc || '') + (r.blocked ? (' · ' + r.blocked) : '');
    return `<label class="fwrow ${r.danger ? 'danger' : ''} ${r.blocked ? 'blocked' : ''}" data-fw-row="${esc(r.name)}">` +
      `<div class="fwmain"><input type="checkbox" data-fwname="${esc(r.name)}" data-fwdanger="${r.danger ? 1 : 0}"` +
      ` data-fwblocked="${esc(r.blocked || '')}" data-fwneedsynth="${r.needsSynth ? 1 : 0}"` +
      ` data-fwpreloader="${r.parttype ? 1 : 0}" data-fwrawsize="${Number(r.rawSize) || 0}" ${r.selected ? 'checked' : ''}>` +
      `<span class="fwn">${esc(r.name)}</span>${tags.join('')}<span class="fwg">${esc(r.group || '')}</span>` +
      `<span class="fwz">${esc(r.rawSizeText || r.sizeText || fmtSize(r.rawSize || r.size || 0))}${r.sparse ? ' raw' : ''}</span></div>` +
      `<div class="fwdesc">${esc(desc || tgt)}${desc && tgt && !r.blocked ? ' · ' + esc(tgt) : ''}</div></label>`;
  }
  function fwPaint(plan, box) {
    const cks = $$('input[data-fwname]', box);
    const checked = cks.filter((c) => c.checked);
    const danger = checked.filter((c) => c.dataset.fwdanger === '1');
    const blocked = checked.filter((c) => c.dataset.fwblocked);
    const sum = $('#fwSum', box);
    if (sum) {
      const totalRaw = checked.reduce((a, c) => a + (Number(c.dataset.fwrawsize) || 0), 0);
      sum.textContent = '已选 ' + checked.length + ' / 共 ' + cks.length + ' · 预计写入 ' + fmtSize(totalRaw);
    }
    const w = $('#fwWarn', box);
    if (w) {
      const lines = [];
      if (!plan.gptReady) lines.push('⚠ 还没读到设备 GPT：可以先解析/勾选，写入前需连接设备并刷新 printgpt。');
      if (plan.storageSource === 'default') lines.push('⚠ 未检测到存储类型，本次按 UFS 段解析；eMMC 机型请先连接设备或重选。');
      if (blocked.length) lines.push('⚠ 已选中有 ' + blocked.length + ' 项当前不可写：' + blocked.map((c) => c.dataset.fwname + '（' + c.dataset.fwblocked + '）').join('；'));
      if (danger.length) lines.push('⚠ 已选含危险 / 引导区项：' + danger.map((c) => c.dataset.fwname).join('、') + '（不可恢复，请确认镜像与槽位）');
      if ((plan.items || []).some((it) => it.needsSynth)) lines.push('ℹ 检测到 super 未合成：勾选 super 前请先到「super 重组」页生成 IMAGES/super.img。');
      w.textContent = lines.join('\n');
    }
    const sup = $('#fwGoSuper', box);
    if (sup) {
      const pendingSup = (plan.items || []).some((it) => it.name === 'super' && it.needsSynth);
      sup.style.display = pendingSup ? '' : 'none';
    }
  }
  async function fwApplyBackup(box, plan) {
    const dirEl = $('#fwBkDir', box);
    let d = ((dirEl && dirEl.value) || '').trim();
    if (!d) { d = await Host.pickFolder('选择备份目录（含 manifest.json）', S.bkDir || ''); if (!d) return; if (dirEl) dirEl.value = d; }
    const bj = await rpc('backup_names', { dir: d });
    if (!isOk(bj)) { alertDialog('读取备份失败', errText(bj), $('#fwBkApply', box)); return; }
    const bn = (bj.result && bj.result.names) || [];
    S.fw.backupDir = d; S.fw.backupNames = bn;
    let k = 0; const hit = [];
    $$('input[data-fwname]', box).forEach((c) => {
      if (c.checked && pfCovers(c.dataset.fwname, bn)) { c.checked = false; k++; hit.push(c.dataset.fwname); }
    });
    const st = $('#fwBkStat', box);
    if (st) st.textContent = '备份含 ' + bn.length + ' 个分区；取消勾选 ' + k + ' 个已备份分区' + (hit.length ? '：' + hit.slice(0, 6).join('、') : '');
    fwPaint(plan, box);
    Log.local('[firmware_scan] 备份联动：备份 ' + bn.length + ' 个，取消勾选 ' + k + ' 个（' + hit.join(',') + '）');
    if (k) toast('已取消勾选 ' + k + ' 个备份已有分区', 2200);
  }
  function openFirmwareDialog(plan) {
    const rows = (plan.items || []).map((r) => fwRowHtml(r, plan)).join('');
    const stTxt = String(plan.storage || 'ufs').toUpperCase() + (plan.storageSource === 'param' ? '（手动指定）' : plan.storageSource === 'device' ? '（设备检测）' : '（默认）');
    modal('固件包刷写 · 勾选要刷的分区',
      `<div class="mrow"><span>固件包</span><b style="font-size:11px;font-weight:400;max-width:68%;word-break:break-all;text-align:right">${esc(plan.pkg || plan.source || S.fw.pkg)}</b></div>` +
      `<div class="mrow" style="margin-top:6px"><span>解析依据</span><b style="font-size:11px;font-weight:400;text-align:right">${esc(stTxt)} · 引导区 boot1 ${esc(bootCapText('boot1'))} / boot2 ${esc(bootCapText('boot2'))}${plan.gptReady ? '' : ' · 未读 GPT'}</b></div>` +
      `<div class="bklinks"><span class="muted">备份联动</span><input class="minput" id="fwBkDir" placeholder="备份目录（含 manifest.json）" value="${esc(S.fw.backupDir || S.bkDir || S.settings.backupDir || '')}"><button class="tchip" id="fwBkApply" type="button">取消勾选备份已有分区</button><span class="muted" id="fwBkStat"></span></div>` +
      `<div class="pfselrow"><button class="tchip" id="fwRec" type="button">选推荐（非危险）</button><button class="tchip" id="fwAll" type="button">全选</button><button class="tchip" id="fwNone" type="button">全不选</button><span class="muted" id="fwSum" style="margin-left:auto;font-size:11px"></span></div>` +
      `<div class="fwlist" id="fwList">${rows || '<div class="mnote">scatter 里没有可刷分区</div>'}</div>` +
      `<div class="mnote warn" id="fwWarn" style="margin-top:6px;white-space:pre-wrap"></div>` +
      `<div class="mnote" style="margin-top:4px">普通分区按名 <code>w</code>；boot 硬件区 preloader 走 <code>wo 0x0 &lt;长度&gt; --parttype boot1|boot2</code>；sparse 在写入前展开并校验容量。危险项不会自动勾选；「选推荐」只排除危险项（sparse / super 仍会勾上）。</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn ghost" id="fwGoSuper" type="button" style="display:none">去 super 重组页</button><button class="mbtn danger" id="fwGo">刷写所选分区</button>`, $('#fwScan'),
      (box) => {
        fwPaint(plan, box);
        $$('input[data-fwname]', box).forEach((c) => c.addEventListener('change', () => fwPaint(plan, box)));
        $('#fwRec', box).addEventListener('click', () => {
          $$('input[data-fwname]', box).forEach((c) => { c.checked = c.dataset.fwdanger !== '1'; });
          fwPaint(plan, box);
        });
        $('#fwAll', box).addEventListener('click', () => {
          $$('input[data-fwname]', box).forEach((c) => { c.checked = true; });
          fwPaint(plan, box);
        });
        $('#fwNone', box).addEventListener('click', () => {
          $$('input[data-fwname]', box).forEach((c) => { c.checked = false; });
          fwPaint(plan, box);
        });
        $('#fwBkApply', box).addEventListener('click', () => fwApplyBackup(box, plan));
        $('#fwGoSuper', box).addEventListener('click', () => {
          closeDialog(); S.fw.plan = null; select('super');
          toast('在 super 页选 super_def.json 与镜像目录 → 开始合成；生成 IMAGES/super.img 后回刷入页重新解析', 3600);
        });
        $('#fwGo', box).addEventListener('click', () => {
          const cks = $$('input[data-fwname]', box).filter((c) => c.checked);
          if (!cks.length) { toast('勾选要刷入的分区'); return; }
          const blocked = cks.filter((c) => c.dataset.fwblocked);
          if (blocked.length) {
            alertDialog('这些分区当前不可写',
              blocked.map((c) => c.dataset.fwname + '：' + c.dataset.fwblocked).join('\n') +
              '\n\n若提示 super 未合成：请先到「super 重组」页生成 IMAGES/super.img，再回来重新解析。', $('#fwGo', box));
            return;
          }
          const names = cks.map((c) => c.dataset.fwname);
          const dng = cks.filter((c) => c.dataset.fwdanger === '1').map((c) => c.dataset.fwname);
          const total = cks.reduce((a, c) => a + (Number(c.dataset.fwrawsize) || 0), 0);
          const pre = cks.filter((c) => c.dataset.fwpreloader === '1').map((c) => c.dataset.fwname);
          let msg = '将按 scatter 固件包写入以下 ' + names.length + ' 个分区（' + stTxt + '）：\n' + names.join('、') +
            '\n\n预计写入 ' + fmtSize(total) + '；普通分区按名 w，boot 硬件区 preloader 走 wo --parttype。';
          if (pre.length) msg += '\n\n含引导区项：' + pre.join('、') + ' —— 写错槽位或写坏会无法启动。';
          if (dng.length) msg += '\n\n含危险分区：' + dng.join('、') + '（不可恢复）。';
          msg += '\n\n写入不可撤销；失败即停，已写部分不回滚。确定继续？';
          closeDialog();
          confirmDialog('确认刷写固件包', msg, '刷写所选分区', true, () => runFirmwareFlash(plan, names), $('#fwScan'));
        });
      });
  }
  async function runFirmwareFlash(plan, names) {
    S.fw.running = true; S.fw.total = names.length; S.fw.plan = plan;
    busyBegin({ title: '正在刷写固件包…', text: '先校验镜像 / 目标分区 / 容量 → sparse 展开 → 逐分区写入（失败即停）' });
    $('#fwTag').textContent = '刷写中…'; fwStatus('正在校验并刷写 ' + names.length + ' 个分区…');
    Log.local('[firmware_flash] ' + (plan.pkg || plan.source) + ' · ' + names.join(','));
    let j; try { j = await rpc('firmware_flash', { source: plan.pkg || plan.source, names, storage: plan.storage }); } catch (e) { j = null; }
    S.fw.running = false;
    if (S._forceAbort) { S._forceAbort = false; busyEnd(false); $('#fwTag').textContent = '已强制停止'; fwStatus('已强制停止（已写部分不回滚，建议重连检查设备）', false); return; }
    const r = (j && j.result) || {};
    const ok = isOk(j) && r.ok !== false;
    busyEnd(ok);
    if (ok) {
      $('#fwTag').textContent = '✓ 完成 ' + (r.done || 0) + '/' + (r.total || names.length);
      fwStatus('✓ 固件包刷写完成：' + (r.done || 0) + '/' + (r.total || names.length) + ' 个分区（' + names.join('、') + '）· 临时展开目录已清理', true);
      Log.local('[firmware_flash] ✓ ' + (r.done || 0) + '/' + (r.total || names.length) + ' · ' + JSON.stringify(r.targets || {}));
      toast('✓ 固件包刷写完成 ' + (r.done || 0) + '/' + (r.total || names.length) + ' 个分区', 2800);
    } else {
      let m;
      if (r.preflightFailed) m = (r.error || '刷写前预检未通过') + '\n\n未写入任何分区，设备未被改动。';
      else if (r.failed) m = (r.failed.name + ' → ' + r.failed.target + ' 失败 rc=' + r.failed.rc + '：' + String(r.failed.text || '').slice(0, 200));
      else m = r.error || errText(j);
      $('#fwTag').textContent = '✗ 失败';
      fwStatus('✗ ' + m.replace(/\n+/g, ' '), false);
      Log.local('[firmware_flash] ✗ ' + m.replace(/\n+/g, ' '));
      alertDialog(r.preflightFailed ? '刷写前预检未通过' : '固件包刷写失败',
        m + (r.failed ? '\n\n已成功的前面分区不回滚；后续未写。建议重连后检查设备。' : ''), $('#fwScan'));
    }
  }
  async function fwScanFlow(source, trigger) {
    let src = String(source || ($('#fwPkg') && $('#fwPkg').value) || '').trim();
    if (!src) { toast('先选固件包目录或 OTA ZIP'); return; }
    busyBegin({ title: '正在解析固件包…', text: '读取 IMAGES/scatter → is_download → 镜像 / 引导区 / super' });
    fwStatus('正在解析 ' + baseName(src) + ' …'); $('#fwTag').textContent = '解析中…';
    Log.local('[firmware_scan] ' + src);
    let j; try { j = await rpc('firmware_scan', { source: src }); } catch (e) { j = null; }
    busyEnd(isOk(j));
    if (S._forceAbort) { S._forceAbort = false; $('#fwTag').textContent = '已强制停止'; return; }
    if (!isOk(j)) {
      const m = errText(j);
      $('#fwTag').textContent = '解析失败'; fwStatus('✗ ' + m, false); Log.local('[firmware_scan] ✗ ' + m);
      alertDialog('解析固件包失败', m, trigger || $('#fwScan')); return;
    }
    const r = j.result || {};
    if (r.kind === 'payload') {
      const p = r.source || src;
      $('#pfPath').value = p; S.pflash.path = p;
      $('#fwTag').textContent = '→ payload 直刷';
      fwStatus('✓ 检测到含 payload.bin 的 OTA ZIP → 已填入下方「payload 直刷」。' + (S.connected ? '正在读取分区并映射目标槽…' : '连接设备并读到 GPT 后，点「读取分区并勾选」。'), true);
      pfStatus('检测到含 payload.bin 的 OTA ZIP；' + (S.connected ? '正在读取分区清单…' : '连接设备后点「读取分区并勾选」'), true);
      Log.local('[firmware_scan] ' + (r.message || 'ZIP 含 payload.bin → 转 payload 直刷'));
      const card = document.getElementById('cardPayloadFlash');
      if (card) { try { card.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {} }
      if (S.connected) await pfScanFlow(p, S.pflash.slot || 'a');
      else toast('检测到 payload.bin → 已填入 payload 直刷；请先连接设备', 2800);
      return;
    }
    const plan = Object.assign({}, r, { source: src });
    S.fw.plan = plan; S.fw.pkg = plan.pkg || src;
    const c = r.counts || {};
    $('#fwTag').textContent = '已解析 ' + (c.total || 0) + ' 项 · ' + String(r.storage || 'ufs').toUpperCase();
    fwStatus('✓ 已解析：可刷 ' + (c.total || 0) + ' 项（默认勾选 ' + (c.selected || 0) + ' · 危险 ' + (c.danger || 0) + ' · sparse ' + (c.sparse || 0) + ' · 引导区 ' + (c.preloader || 0) + ' · super 待合成 ' + (c.needsSynth || 0) + '）· ' + String(r.storage || 'ufs').toUpperCase() + (r.storageSource === 'device' ? '（设备检测）' : r.storageSource === 'default' ? '（默认）' : '（手动）'), true);
    Log.local('[firmware_scan] ✓ ' + (c.total || 0) + ' 项 · 默认勾选 ' + (c.selected || 0) + ' · sparse ' + (c.sparse || 0) + ' · 引导区 ' + (c.preloader || 0) + ' · super 待合成 ' + (c.needsSynth || 0));
    openFirmwareDialog(plan);
  }
  $('#fwPickDir').addEventListener('click', async (e) => {
    const p = await Host.pickFolder('选择 scatter 固件包目录（含 IMAGES/…scatter*.xml）', ($('#fwPkg').value || '').trim());
    if (!p) return;
    $('#fwPkg').value = p; await fwScanFlow(p, e.currentTarget);
  });
  $('#fwPickZip').addEventListener('click', async (e) => {
    const p = await Host.pickFile('选择 OTA ZIP（内含 payload.bin）', 'OTA ZIP (*.zip);;所有文件 (*.*)', ($('#fwPkg').value || '').trim());
    if (!p) return;
    $('#fwPkg').value = p; await fwScanFlow(p, e.currentTarget);
  });
  $('#fwScan').addEventListener('click', (e) => fwScanFlow('', e.currentTarget));
  $('#fwPkg').addEventListener('keydown', (e) => { if (e.key === 'Enter') fwScanFlow('', $('#fwScan')); });

  /* ───────────── fix 28：payload 直刷 / 目标槽 A/B / 备份联动 / 危险分区 ───────────── */
  function pfStatus(msg, ok) {
    const el = $('#pfStatus'); if (!el) return;
    el.textContent = msg || '';
    el.className = 'mnote' + (ok === true ? ' ok' : ok === false ? ' bad' : '');
  }
  function pfCovers(name, backupNames) {
    if (!name) return false;
    if ((backupNames || []).indexOf(name) >= 0) return true;
    for (const bn of (backupNames || [])) {
      if (String(bn).replace(/_(a|b)$/, '') === name) return true;
    }
    return false;
  }
  function pfRowHtml(r, slot) {
    const checked = !!r.selected && !r.logical;
    const tags = [];
    if (r.logical) tags.push('<span class="tag logical">逻辑 · 不可刷</span>');
    else if (r.danger) tags.push('<span class="tag danger">危险</span>');
    if (!r.logical && !r.resolved) tags.push('<span class="tag nomap">无目标</span>');
    const tgtText = r.logical ? 'super 内逻辑分区（不能按名 w）'
      : (r.target ? ('→ ' + r.target) : ('设备 GPT 无此分区（槽 ' + String(slot).toUpperCase() + '）'));
    return `<label class="pfrow ${r.logical ? 'dis' : ''}" data-pf-row="${esc(r.name)}">` +
      `<input type="checkbox" data-pfname="${esc(r.name)}" data-pfdanger="${r.danger ? 1 : 0}" data-pflogical="${r.logical ? 1 : 0}" data-pfresolved="${r.resolved ? 1 : 0}" data-pftarget="${esc(r.target || '')}" ${checked ? 'checked' : ''} ${r.logical ? 'disabled' : ''}>` +
      `<span class="pfn">${esc(r.name)}</span>${tags.join('')}` +
      `<span class="pft">${esc(tgtText)}${(r.danger && !r.logical) ? `<span class="pfdanger"> · ${esc(r.danger)}</span>` : ''}</span>` +
      `<span class="pfz">${esc(r.sizeText || fmtSize(r.size || 0))}</span></label>`;
  }
  function pfPaint(plan, box) {
    const cks = $$('input[data-pfname]', box);
    const checked = cks.filter((c) => c.checked);
    const bad = checked.filter((c) => c.dataset.pfresolved !== '1' && c.dataset.pflogical !== '1');
    const danger = checked.filter((c) => c.dataset.pfdanger === '1');
    const sum = $('#pfSum', box);
    if (sum) sum.textContent = '已选 ' + checked.length + ' / 可刷 ' + (plan.partitions || []).filter((r) => r.resolved).length + ' · 共 ' + (plan.count || 0) + ' 个';
    const w = $('#pfWarn', box);
    if (w) {
      let t = '';
      if (bad.length) t += '⚠ 已选中有 ' + bad.length + ' 个在设备 GPT 映射不到：' + bad.map((c) => c.dataset.pfname).join('、') + '（会被拒绝；请取消或换目标槽）\n';
      if (danger.length) t += '⚠ 已选含危险分区：' + danger.map((c) => c.dataset.pfname).join('、') + '（不可恢复，请确认）';
      w.textContent = t;
    }
  }
  async function pfApplyBackup(box, plan) {
    const dirEl = $('#pfBkDir', box);
    let d = ((dirEl && dirEl.value) || '').trim();
    if (!d) { d = await Host.pickFolder('选择备份目录（含 manifest.json）', S.bkDir || ''); if (!d) return; if (dirEl) dirEl.value = d; }
    const bj = await rpc('backup_names', { dir: d });
    if (!isOk(bj)) { alertDialog('读取备份失败', errText(bj), $('#pfBkApply', box)); return; }
    const bn = (bj.result && bj.result.names) || [];
    S.pflash.backupDir = d; S.pflash.backupNames = bn;
    let k = 0; const hit = [];
    $$('input[data-pfname]', box).forEach((c) => {
      if (c.dataset.pflogical === '1') return;
      if (c.checked && pfCovers(c.dataset.pfname, bn)) { c.checked = false; k++; hit.push(c.dataset.pfname); }
    });
    const st = $('#pfBkStat', box);
    if (st) st.textContent = '备份含 ' + bn.length + ' 个分区；取消勾选 ' + k + ' 个已备份分区' + (hit.length ? '：' + hit.slice(0, 6).join('、') : '');
    pfPaint(plan, box);
    Log.local('[payload_plan] 备份联动：备份 ' + bn.length + ' 个，取消勾选 ' + k + ' 个（' + hit.join(',') + '）');
    if (k) toast('已取消勾选 ' + k + ' 个备份已有分区', 2200);
  }
  function openPayloadPlanDialog(plan) {
    const rows = (plan.partitions || []).map((r) => pfRowHtml(r, plan.slot)).join('');
    const un = plan.unresolved || [];
    modal('payload 直刷 · 勾选要刷的分区（槽 ' + String(plan.slot || 'a').toUpperCase() + '）',
      `<div class="mrow"><span>payload</span><b style="font-size:11px;font-weight:400;max-width:68%;word-break:break-all;text-align:right">${esc(plan.path || S.pflash.path)}</b></div>` +
      `<div class="pfselrow"><label>目标槽位</label><select class="msel" id="pfSlot"><option value="a"${plan.slot === 'a' ? ' selected' : ''}>A 槽（boot → boot_a）</option><option value="b"${plan.slot === 'b' ? ' selected' : ''}>B 槽（boot → boot_b）</option></select>` +
      `<span class="muted" style="font-size:11px">先精确名，其次 name_槽；不跨槽；逻辑分区不可刷。</span></div>` +
      `<div class="bklinks"><span class="muted">备份联动</span><input class="minput" id="pfBkDir" placeholder="备份目录（含 manifest.json）" value="${esc(S.pflash.backupDir || S.bkDir || S.settings.backupDir || '')}"><button class="tchip" id="pfBkApply" type="button">取消勾选备份已有分区</button><span class="muted" id="pfBkStat"></span></div>` +
      `<div class="pfselrow"><button class="tchip" id="pfRec" type="button">选推荐（非危险）</button><button class="tchip" id="pfAll" type="button">全选</button><button class="tchip" id="pfNone" type="button">全不选</button><span class="muted" id="pfSum" style="margin-left:auto;font-size:11px"></span></div>` +
      (un.length ? `<div class="mnote warn" style="margin-top:4px">未匹配目标（勾选会被拒）：${esc(un.join('、'))}${un.length > 6 ? ' …' : ''}</div>` : '') +
      `<div class="pfcard" id="pfList">${rows || '<div class="mnote">payload 里没有分区</div>'}</div>` +
      `<div class="mnote warn" id="pfWarn" style="margin-top:6px;white-space:pre-wrap"></div>` +
      `<div class="mnote" style="margin-top:4px">只解勾选的分区；解包后 sparse 自动展开并校验目标容量 → 逐分区 <code>w</code>。失败即停；结束清理临时目录。危险分区默认不勾。</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="pfGo">解包并刷入所选</button>`, $('#pfScan'),
      (box) => {
        pfPaint(plan, box);
        $$('input[data-pfname]', box).forEach((c) => c.addEventListener('change', () => pfPaint(plan, box)));
        $('#pfRec', box).addEventListener('click', () => {
          $$('input[data-pfname]', box).forEach((c) => {
            c.checked = c.dataset.pflogical !== '1' && c.dataset.pfdanger !== '1' && c.dataset.pfresolved === '1';
          });
          pfPaint(plan, box);
        });
        $('#pfAll', box).addEventListener('click', () => {
          $$('input[data-pfname]', box).forEach((c) => { c.checked = c.dataset.pflogical !== '1'; });
          pfPaint(plan, box);
        });
        $('#pfNone', box).addEventListener('click', () => {
          $$('input[data-pfname]', box).forEach((c) => { c.checked = false; });
          pfPaint(plan, box);
        });
        $('#pfBkApply', box).addEventListener('click', () => pfApplyBackup(box, plan));
        $('#pfSlot', box).addEventListener('change', async () => {
          const ns = ($('#pfSlot', box).value === 'b') ? 'b' : 'a';
          S.pflash.slot = ns; closeDialog();
          await pfScanFlow(S.pflash.path, ns);
        });
        $('#pfGo', box).addEventListener('click', async () => {
          const cks = $$('input[data-pfname]', box).filter((c) => c.checked);
          if (!cks.length) { toast('勾选要刷入的分区'); return; }
          const bad = cks.filter((c) => c.dataset.pfresolved !== '1');
          if (bad.length) {
            alertDialog('目标槽位映射失败', '以下分区在设备 GPT 里找不到（目标槽 ' + String(plan.slot || 'a').toUpperCase() + '）：\n' + bad.map((c) => c.dataset.pfname).join('、') + '\n\n请取消这些分区，或切换目标槽位后重试。', $('#pfGo', box));
            return;
          }
          const names = cks.map((c) => c.dataset.pfname);
          const tgt = cks.map((c) => c.dataset.pfname + ' → ' + (c.dataset.pftarget || '?'));
          const dng = cks.filter((c) => c.dataset.pfdanger === '1').map((c) => c.dataset.pfname);
          const total = cks.reduce((a, c) => {
            const r = (plan.partitions || []).find((x) => x.name === c.dataset.pfname) || {};
            return a + (Number(r.size) || 0);
          }, 0);
          const msg = '将只解包并刷入以下 ' + names.length + ' 个分区（槽 ' + String(plan.slot || 'a').toUpperCase() + '）：\n' + tgt.join('\n') + '\n\n合计 ' + fmtSize(total) + '。' + (dng.length ? '\n\n含危险分区：' + dng.join('、') + '（不可恢复）' : '') + '\n\n写入不可撤销；失败即停。确定继续？';
          closeDialog();
          confirmDialog('确认解包并刷入 payload 分区', msg, '解包并刷入', true, () => runPayloadFlash(plan.path, names, plan.slot), $('#pfScan'));
        });
      });
  }
  async function pfScanFlow(path, slot) {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (!S.parts.length) { const okp = await ensureParts(); if (!okp) return; }
    let p = (path || '').trim();
    if (!p) p = ($('#pfPath').value || '').trim();
    if (!p) {
      p = await Host.pickFile('选择 OTA ZIP 或 payload.bin', 'OTA ZIP / payload (*.zip *.bin);;所有文件 (*.*)');
      if (!p) return;
      $('#pfPath').value = p;
    }
    const sl = (slot === 'a' || slot === 'b') ? slot : (S.pflash.slot || 'a');
    busyBegin({ title: '正在解析 payload 分区清单…', text: '只读 metadata（不整包解压）· 目标槽 ' + sl.toUpperCase() });
    pfStatus('正在解析 ' + baseName(p) + ' 的 payload 清单…');
    let j; try { j = await rpc('payload_plan', { path: p, slot: sl }); } catch (e) { j = null; }
    busyEnd(isOk(j));
    if (S._forceAbort) { S._forceAbort = false; return; }
    if (!isOk(j)) {
      const m = errText(j); pfStatus('✗ ' + m, false); Log.local('[payload_plan] ✗ ' + m);
      alertDialog('读取 payload 失败', m, $('#pfScan')); return;
    }
    const r = j.result || {};
    S.pflash.path = r.path || p; S.pflash.slot = r.slot || sl; S.pflash.plan = r;
    pfStatus('✓ 已解析 ' + (r.count || 0) + ' 个分区：可刷 ' + (r.resolvedCount || 0) + ' · 逻辑 ' + (r.logicalCount || 0) + ' · 未匹配 ' + ((r.unresolved || []).length) + ' · 槽 ' + String(r.slot || sl).toUpperCase() + ' → 在弹窗里勾选', true);
    $('#pfTag').textContent = '已解析 ' + (r.count || 0) + ' 个 · 槽 ' + String(r.slot || sl).toUpperCase();
    Log.local('[payload_plan] ✓ ' + baseName(r.path || p) + ' · ' + (r.count || 0) + ' 个分区 · 可刷 ' + (r.resolvedCount || 0) + ' · 未匹配 ' + ((r.unresolved || []).length));
    openPayloadPlanDialog(r);
  }
  async function runPayloadFlash(path, names, slot) {
    S.flash.running = true;
    busyBegin({ title: '正在 payload 解包并刷入…', text: names.join('、') + ' → 槽 ' + String(slot || 'a').toUpperCase() + '（失败即停）' });
    $('#flChip').textContent = 'payload 刷写中…'; $('#pfTag').textContent = '解包 / 刷写中…';
    pfStatus('正在解包所选 → sparse 展开 → w 写目标槽…');
    Log.local('[payload_flash] ' + baseName(path) + ' · 槽 ' + String(slot || 'a').toUpperCase() + ' · ' + names.join(','));
    let j; try { j = await rpc('payload_flash', { path, names, slot: slot || 'a', workers: 2 }); } catch (e) { j = null; }
    S.flash.running = false;
    if (S._forceAbort) { S._forceAbort = false; busyEnd(false); return; }
    const r = (j && j.result) || {};
    const ok = isOk(j) && r.ok !== false;
    busyEnd(ok);
    if (ok) {
      const tg = r.targets || {};
      $('#flChip').textContent = '✓ payload 刷写完成'; $('#pfTag').textContent = '✓ 完成 ' + (r.done || 0) + '/' + (r.total || 0);
      pfStatus('✓ payload 刷写完成：' + names.map((n) => n + ' → ' + (tg[n] || '?')).join('、') + ' · 槽 ' + String(slot || 'a').toUpperCase() + ' · 写入 ' + (r.done || 0) + '/' + (r.total || 0) + ' · 临时目录已清理', true);
      Log.local('[payload_flash] ✓ ' + (r.done || 0) + '/' + (r.total || 0) + ' · ' + JSON.stringify(tg));
      toast('✓ payload 刷写完成 ' + (r.done || 0) + '/' + (r.total || 0) + ' 个分区', 2800);
    } else {
      const f = r.failed || {};
      const m = f.name ? (f.name + ' → ' + f.target + ' 失败 rc=' + f.rc + '：' + String(f.text || '').slice(0, 160)) : (r.error || errText(j));
      $('#flChip').textContent = '✗ payload 刷写失败'; $('#pfTag').textContent = '✗ 失败';
      pfStatus('✗ ' + m, false); Log.local('[payload_flash] ✗ ' + m);
      alertDialog('payload 刷写失败', m + '\n\n已成功的前面分区不回滚；后续未写。建议重连后检查设备。', $('#pfScan'));
    }
  }
  $('#pfPickZip').addEventListener('click', async () => {
    const p = await Host.pickFile('选择 OTA ZIP 或 payload.bin', 'OTA ZIP / payload (*.zip *.bin);;所有文件 (*.*)');
    if (!p) return;
    $('#pfPath').value = p;
    await pfScanFlow(p, S.pflash.slot || 'a');
  });
  $('#pfScan').addEventListener('click', () => pfScanFlow('', S.pflash.slot || 'a'));
  $('#pfPath').addEventListener('keydown', (e) => { if (e.key === 'Enter') pfScanFlow('', S.pflash.slot || 'a'); });

  function trackConnectLog(line) {
    if (!S.connecting) return;
    const cur = S._connStep || 1;
    let next = 0;
    // 只认引擎真实输出：握手成功 → DA1 → DA2 → printgpt
    if (/自动回退|--skipmeid.*再试|skipmeid/i.test(line)) next = 1;                   // C16 卡 MEID → 重新等设备
    else if (/Handshake successful|握手成功/i.test(line)) next = 3;
    else if (/DA Stage 1 successfully loaded|Successfully uploaded stage 1/i.test(line)) next = 4;
    else if (/Successfully booted to stage 2|DA XML Extensions successfully loaded/i.test(line)) next = 5;
    else if (/@@DSH_READY@@/.test(line)) next = 5;
    if (!next) return;
    if (next === 1) { setConnectSteps(1); return; }
    if (next > cur) setConnectSteps(next);
  }

  function trackLog(line) {
    if (S.connecting) { try { trackConnectLog(line); } catch (e) {} }
    if (S.bk) { try { trackBackupLog(line); } catch (e) {} }
    if (S.fw && S.fw.running) {
      try {
        const mf = line.match(/^\[fw\] (\d+)\/(\d+)\s+(\S+)\s+(.*)$/);
        if (mf) {
          const i = Number(mf[1]), n = Number(mf[2]);
          opSet({ title: '正在刷写固件包…', text: '正在写入 ' + mf[3] + ' ' + String(mf[4] || '').slice(0, 80),
                  meta: '第 ' + i + ' / ' + n + ' 步（失败即停）', pct: Math.max(0, (i - 1) / n * 100) });
        } else if (/^\[fw\] sparse 展开/.test(line)) {
          opSet({ title: '正在展开 sparse 镜像…', text: line.replace(/^\[fw\]\s*/, ''), meta: '展开后按分区 / 引导区容量预检', indet: true });
        } else if (/^\[fw\] 开始刷写/.test(line)) {
          opSet({ title: '开始刷写固件包…', text: line.replace(/^\[fw\]\s*/, ''), pct: 0 });
        }
      } catch (e) {}
    }
    if (S.pl && S.pl.running) {
      try {
        const mp = line.match(/^\[payload\] 解包 (.+?) (\d+)\/(\d+) \((\d+)%\)/);
        if (mp) {
          opSet({ title: '正在解包 payload…', text: '正在解出 ' + mp[1], meta: mp[2] + ' / ' + mp[3] + ' ops', pct: Number(mp[4]) });
        } else if (/^\[payload\] 下载/.test(line)) {
          opSet({ title: '正在下载 payload…', text: line.replace(/^\[payload\]\s*/, ''), indet: true });
        }
      } catch (e) {}
    }
    if (!S.flash.running) return;
    let m = line.match(/^\[flash\] (\d+)\/(\d+)\s+(.*)$/);
    if (m) {
      const i = Number(m[1]), n = Number(m[2]);
      const rest = m[3].trim();
      setRing(Math.max(0, (i - 1) / n * 100));
      $('#stepNow').textContent = (i - 1) + ' / ' + n;
      const toks = rest.split(/\s+/);
      const file = toks[toks.length - 1] || '';
      tickerFile.textContent = (toks.slice(1).join(' ') || rest).slice(0, 90);
      ringFile.textContent = baseName(file) || rest.slice(0, 30);
      opSet({ title: '正在刷入分区…', text: '正在写入 ' + (baseName(file) || rest.slice(0, 40)),
              meta: '第 ' + i + ' / ' + n + ' 步 · ' + rest.slice(0, 80), pct: Math.max(0, (i - 1) / n * 100) });
      return;
    }
    m = line.match(/^\[flash\] ✓ (.+?) ← (.+)$/);
    if (m) {
      const n = S.flash.plan && S.flash.plan.totals ? S.flash.plan.totals.steps : 0;
      if (n) {
        const doneNow = Math.min(n, Math.round(parseFloat(ringVal.style.strokeDashoffset || RING_C) ? ((RING_C - parseFloat(ringVal.style.strokeDashoffset)) / RING_C * n) : 0));
      }
      tickerFile.textContent = m[1] + ' ← ' + m[2];
      ringFile.textContent = m[2] + '.img';
    }
  }
  $('#btnFlashWizard').addEventListener('click', (e) => doFlashPlan('', e.currentTarget));

  function openSingleWriteDialog(trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    const opts = S.parts.map((p) => `<option value="${esc(p.name)}">${esc(p.name)} · ${esc(p.size)}</option>`).join('') || '<option value="">（先读取分区表）</option>';
    modal('刷入所选分区',
      `<div class="mrow"><span>镜像</span><span style="display:flex;gap:8px;flex:1;justify-content:flex-end"><input class="minput" id="dlgSwImg" placeholder="boot.img" style="flex:1"><button class="tchip" type="button" data-pickfile="dlgSwImg" data-filters="镜像 (*.img *.bin);;所有文件 (*.*)" data-title="选择要刷入的镜像">浏览…</button></span></div>` +
      `<div class="mrow"><span>分区</span><select class="msel" id="dlgSwPart" style="flex:1">${opts}</select></div>` +
      `<div class="mnote" style="margin-top:8px">镜像大小 ≤ 分区容量；后端会再校验，超出直接拒绝。写入前请确认镜像与分区匹配（写错可能开不了机）。</div>`,
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgSwGo">写入</button>', trigger,
      (box) => {
        $('#dlgSwGo', box).addEventListener('click', async () => {
          const name = ($('#dlgSwPart', box).value || '').trim();
          let path = ($('#dlgSwImg', box).value || '').trim();
          if (!name) { toast('先选分区'); return; }
          if (!path) { path = await Host.pickFile('选择要刷入的镜像', '镜像 (*.img *.bin);;所有文件 (*.*)'); if (!path) return; }
          closeDialog();
          confirmDialog('确认写入 ' + name, '将把\n' + path + '\n写入分区 ' + name + '。\n\n写错分区可能导致设备无法启动，确定继续？', '写入', true,
            async () => { await doPartOp('write', name, path); }, trigger);
        });
      });
  }
  $('#cardSingle').addEventListener('click', (e) => { if (justDragged) return; if (e.target.closest('button')) return; openSingleWriteDialog(e.currentTarget); });

  /* scatter flash: parse scatter in JS (same rules as backend _parse_scatter_layout) */
  function parseScatterText(txt) {
    const out = [];
    for (const block of String(txt || '').split(/(?=- partition_index)/)) {
      const mn = block.match(/partition_name:\s*(\S+)/);
      const ma = block.match(/physical_start_addr:\s*(0x[0-9a-fA-F]+|\d+)/);
      const ms = block.match(/partition_size:\s*(0x[0-9a-fA-F]+|\d+)/);
      const mf = block.match(/file_name:\s*(\S+)/);
      if (mn && ma && ms) {
        const md = block.match(/is_download:\s*(true|false)/i);
        if (md && md[1].toLowerCase() === 'false') continue;   // 只刷 is_download=true 的条目
        let fn = mf ? mf[1].replace(/^["']|["']$/g, '') : '';
        if (fn === 'NONE' || fn === 'null') fn = '';
        out.push({ name: mn[1], addr: Number(ma[1]), size: Number(ms[1]), file: fn });
      }
    }
    if (!out.length) {
      const re = /<partition\b([^>]*?)\/?>/g;
      let mm;
      while ((mm = re.exec(txt))) {
        const a = mm[1];
        const g = (k) => { const x = a.match(new RegExp(k + '\\s*=\\s*"([^"]*)"')); return x ? x[1] : ''; };
        const addr = g('physical_start_addr') || g('physical_start') || g('linear_start_addr');
        const size = g('partition_size');
        if (addr && size) out.push({ name: g('partition_name') || g('name'), addr: Number(addr), size: Number(size), file: g('file_name') || '' });
      }
    }
    return out.filter((p) => p.addr > 0 && p.size > 0);
  }
  function openScatterDialog(trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    modal('按 Scatter 刷入',
      fileRow('dlgScFile', 'scatter.txt', '', '含 partition_name / physical_start_addr / partition_size / file_name', 'Scatter (*.txt);;所有文件 (*.*)', '选择 scatter.txt') +
      '<div class="mnote" style="margin-top:8px">解析 scatter → 对每个 file_name 非空的分区执行 <b>wo &lt;physical_start_addr&gt; &lt;partition_size&gt; &lt;镜像&gt;</b>（镜像按 scatter 所在目录解析）。不走 GPT，写错就砖。</div>' +
      '<div class="dlgscroll" id="dlgScList"><span class="muted" style="font-size:12px">先选 scatter.txt → 预览</span></div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn ghost" id="dlgScPrev">预览</button><button class="mbtn danger" id="dlgScGo">开始写入</button>', trigger,
      (box) => {
        let items = [];
        const doPrev = async () => {
          const p = ($('#dlgScFile', box).value || '').trim();
          if (!p) { toast('先选 scatter.txt'); return; }
          const txt = await Host.readText(p);
          if (txt == null) { toast('读不到 scatter.txt：' + (Host.lastError || '桌面宿主才支持本地读取'), 3000); return; }
          items = parseScatterText(txt);
          const listEl = $('#dlgScList', box);
          if (!items.length) listEl.innerHTML = '<span class="bad" style="font-size:12px">没有解析到分区（需要 - partition_index 列表格式，或 XML 属性格式）</span>';
          else listEl.innerHTML = items.map((it) => `<div class="dlgitem"><span class="fs-name">${esc(it.name)}</span>${it.file ? `<span class="tag">${esc(it.file)}</span>` : '<span class="tag">无 file_name（跳过）</span>'}<span class="sz">${toHex(it.addr)} · ${fmtSize(it.size)}</span></div>`).join('');
        };
        $('#dlgScPrev', box).addEventListener('click', doPrev);
        $('#dlgScGo', box).addEventListener('click', async () => {
          if (!items.length) await doPrev();
          const sp = ($('#dlgScFile', box).value || '').trim();
          const itemsToDo = items.filter((it) => it.file);
          if (!itemsToDo.length) { toast('没有可写的条目'); return; }
          if (!sp) { toast('先选 scatter.txt'); return; }
          S.scLast = sp;
          closeDialog();
          await runScatter(itemsToDo);
        });
      });
  }
  async function runScatter(items) {
    const sp = S.scLast || '';
    const dir = dirName(sp);
    busyBegin({ title: '正在按 Scatter 刷入…', text: 'wo 逐条写入' });
    let done = 0, failed = null, aborted = false;
    setTicker('按 Scatter 写入…', ''); 
    Log.local('[scatter] ' + items.length + ' 个分区 ← ' + sp);
    for (const it of items) {
      const file = joinPath(dir, it.file);
      const argv = ['wo', toHex(it.addr), toHex(it.size), file];
      const j = await rpc('cmd', { argv, timeout: 3600 });
      if (S._forceAbort) { S._forceAbort = false; aborted = true; break; }
      const r = (j && j.result) || {};
      const ok = isOk(j);
      if (r.text) Log.local(String(r.text).slice(-1200));
      if (!ok) { failed = it; break; }
      done++;
      Log.local('[scatter] ✓ ' + it.name + ' ← ' + it.file);
      tickerFile.textContent = it.name + ' ← ' + it.file;
    }
    if (aborted) { opClose(); return; }
    busyEnd(!failed);
    if (!failed) toast('✓ 按 Scatter 写入完成 ' + done + '/' + items.length, 3000);
    else alertDialog('Scatter 写入失败', '第 ' + (done + 1) + ' 步 ' + failed.name + ' 失败，已停止（后续未写）。详见日志。', $('#cardScatter'));
  }
  $('#cardScatter').addEventListener('click', (e) => { if (justDragged) return; if (e.target.closest('button')) return; openScatterDialog(e.currentTarget); });

  function openCustomWriteDialog(trigger) {
    // fix 29：统一走 rawaddr 对话框（单位化 / DA 容量校验 / 服务端二次校验 / 强确认）
    openRawAddrDialog(trigger, 'write');
  }
  $('#cardCustom').addEventListener('click', (e) => { if (justDragged) return; if (e.target.closest('button')) return; openCustomWriteDialog(e.currentTarget); });

  /* ───────────────────────────── GPT ───────────────────────────── */
  function gptStatus(ok, msg, target) {
    const el = $(target || '#gptOut');
    if (el) { el.textContent = msg; el.className = 'cardstatus ' + (ok ? 'ok' : 'bad'); }
  }
  function gptDirDefault() { return S.gptDir || S.bkDir || (S.settings && S.settings.backupDir) || ''; }
  $('#gptVerify').addEventListener('click', async (e) => {
    if (!S.connected) { toast('请先连接设备'); return; }
    busyBegin({ title: '正在校验 GPT…', text: '读 ro 0x0 + 盘尾备份 → 对比' }); $('#gptChip').textContent = '校验中…';
    gptStatus(true, '校验当前 GPT（ro 0x0 + 盘尾备份）…');
    const j = await rpc('gpt_verify', {});
    const r = (j && j.result) || {};
    if (isOk(j)) {
      const s = r.summary || {};
      gptStatus(true, '✓ GPT 校验通过 · 分区 ' + (s.partitions || 0) + ' · 扇区 ' + (s.sector_size || 0) + ' · 总扇区 ' + (s.total_sectors || 0) + ' · 磁盘 GUID ' + (s.disk_guid || ''));
      $('#gptChip').textContent = '主 GPT 已校验'; toast('✓ GPT 校验通过'); busyEnd(true);
    } else {
      const es = (r.errors || []).join('；') || errText(j);
      gptStatus(false, '✗ GPT 校验失败：' + es); $('#gptChip').textContent = '校验失败'; toast('✗ GPT 校验失败'); busyEnd(false);
    }
    Log.local('[gpt_verify] ' + (isOk(j) ? '✓' : '✗'));
  });
  $('#gptBackup').addEventListener('click', (e) => {
    if (!S.connected) { toast('请先连接设备'); return; }
    modal('备份 GPT', dirRow('dlgGbDir', '备份目录', gptDirDefault(), 'pgpt.bin / sgpt.bin / gpt.json 写在这里') + '<div class="mnote" style="margin-top:8px">读主 GPT + 备份 GPT → 保存 pgpt.bin / sgpt.bin / gpt.json。建议空目录。</div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgGbGo">备份</button>', e.currentTarget,
      (box) => { $('#dlgGbGo', box).addEventListener('click', async () => {
        let d = ($('#dlgGbDir', box).value || '').trim();
        if (!d) { d = await Host.pickFolder('选择 GPT 备份目录', gptDirDefault()); if (!d) return; }
        S.gptDir = d; saveSettings({ backupDir: d }); closeDialog();
        busyBegin({ title: '正在备份 GPT…', text: 'pgpt.bin / sgpt.bin / gpt.json → ' + d }); $('#gptChip').textContent = '备份中…'; gptStatus(true, '读取当前 GPT → ' + d + ' …');
        const j = await rpc('gpt_backup', { dir: d });
        const r = (j && j.result) || {};
        if (isOk(j)) { gptStatus(true, '✓ 已备份 GPT → ' + (r.out || d) + '（' + (r.partitions || 0) + ' 个分区；pgpt.bin / sgpt.bin / gpt.json）'); $('#gptChip').textContent = 'GPT 已备份'; toast('✓ GPT 备份完成'); busyEnd(true); }
        else { gptStatus(false, '✗ GPT 备份失败：' + errText(j)); $('#gptChip').textContent = '备份失败'; toast('✗ GPT 备份失败'); busyEnd(false); }
        Log.local('[gpt_backup] ' + (isOk(j) ? '✓' : '✗'));
      }); });
  });
  $('#gptVerifyDir').addEventListener('click', (e) => {
    modal('校验备份目录', dirRow('dlgGvdDir', '备份目录', gptDirDefault(), '含 pgpt.bin / sgpt.bin / gpt.json 的目录'),
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgGvdGo">校验</button>', e.currentTarget,
      (box) => { $('#dlgGvdGo', box).addEventListener('click', async () => {
        let d = ($('#dlgGvdDir', box).value || '').trim();
        if (!d) { d = await Host.pickFolder('选择 GPT 备份目录', gptDirDefault()); if (!d) return; }
        S.gptDir = d; closeDialog();
        gptStatus(true, '校验备份目录 ' + d + ' …');
        const j = await rpc('gpt_verify', { dir: d });
        const r = (j && j.result) || {};
        if (isOk(j)) { gptStatus(true, '✓ 备份 GPT 校验通过（CRC32 / 结构 / MBR） · ' + d); $('#gptChip').textContent = '备份已校验'; toast('✓ 备份 GPT 有效'); }
        else { gptStatus(false, '✗ 备份 GPT 无效：' + ((r.errors || []).join('；') || errText(j))); $('#gptChip').textContent = '备份无效'; toast('✗ 备份 GPT 无效'); }
        Log.local('[gpt_verify dir] ' + (isOk(j) ? '✓' : '✗'));
      }); });
  });
  $('#gptRestore').addEventListener('click', (e) => {
    if (!S.connected) { toast('请先连接设备'); return; }
    modal('恢复 GPT', dirRow('dlgGrDir', '备份目录', gptDirDefault(), '含 pgpt.bin / sgpt.bin / gpt.json 的目录') +
      '<div class="mnote warn" style="margin-top:10px">将按备份恢复 GPT：写备份 GPT → 主 GPT → 读回校验。写错分区表可能无法开机。确定？</div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgGrGo">恢复</button>', e.currentTarget,
      (box) => { $('#dlgGrGo', box).addEventListener('click', async () => {
        let d = ($('#dlgGrDir', box).value || '').trim();
        if (!d) { d = await Host.pickFolder('选择 GPT 备份目录', gptDirDefault()); if (!d) return; }
        closeDialog();
        busyBegin({ title: '正在恢复 GPT…', text: 'gpt_restore → ' + d }); $('#gptChip').textContent = '恢复中…'; gptStatus(true, '恢复 GPT ← ' + d + ' …');
        const j = await rpc('gpt_restore', { dir: d });
        const r = (j && j.result) || {};
        if (isOk(j)) { gptStatus(true, '✓ GPT 已恢复，读回校验通过'); $('#gptChip').textContent = 'GPT 已恢复'; toast('✓ GPT 恢复完成'); busyEnd(true); await loadPartitions(true); }
        else { gptStatus(false, '✗ GPT 恢复失败：' + errText(j)); $('#gptChip').textContent = '恢复失败'; toast('✗ GPT 恢复失败'); busyEnd(false); }
        Log.local('[gpt_restore] ' + (isOk(j) ? '✓' : '✗'));
      }); });
  });
  $('#gptRebuild').addEventListener('click', (e) => {
    if (!S.connected) { toast('请先连接设备'); return; }
    modal('从 Scatter 重建 GPT（实验性）', fileRow('dlgGrsFile', 'scatter', '', '完整 scatter.txt（必须含 pgpt / sgpt）', 'Scatter (*.txt);;所有文件 (*.*)', '选择完整 scatter.txt') +
      '<div class="mnote warn" style="margin-top:10px">将按完整 Scatter 生成新的 GPT 并写入设备。分区类型 GUID = EFI Basic Data，唯一 GUID 随机。这会覆盖当前 GPT。</div>',
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgGrsGo">重建</button>', e.currentTarget,
      (box) => { $('#dlgGrsGo', box).addEventListener('click', async () => {
        let sp = ($('#dlgGrsFile', box).value || '').trim();
        if (!sp) { sp = await Host.pickFile('选择完整 scatter.txt', 'Scatter (*.txt);;所有文件 (*.*)'); if (!sp) return; }
        closeDialog(); busyBegin({ title: '正在重建 GPT…', text: '从 scatter 重建 GPT 分区表' }); $('#gptChip').textContent = '重建中…'; gptStatus(true, '从 scatter 重建 GPT …', '#gptResult');
        const j = await rpc('gpt_rebuild', { scatter: sp });
        const r = (j && j.result) || {};
        if (isOk(j)) { gptStatus(true, '✓ GPT 重建完成 · ' + (r.partitions || 0) + ' 个分区 · 输出 ' + (r.out || ''), '#gptResult'); $('#gptChip').textContent = 'GPT 已重建'; toast('✓ GPT 重建完成'); busyEnd(true); await loadPartitions(true); }
        else { gptStatus(false, '✗ GPT 重建失败：' + errText(j), '#gptResult'); $('#gptChip').textContent = '重建失败'; toast('✗ GPT 重建失败'); busyEnd(false); }
        Log.local('[gpt_rebuild] ' + (isOk(j) ? '✓' : '✗'));
      }); });
  });

  /* ───────────────────────────── GPT 工坊（fix 28） ───────────────────────────── */
  function gptStudioStat(msg, ok) {
    const el = $('#gptStudioStat'); if (!el) return;
    el.textContent = msg || '';
    el.className = 'cardstatus ' + (ok === true ? 'ok' : ok === false ? 'bad' : '');
  }
  function gptFlashStat(msg, ok) {
    const el = $('#gptFlashStat'); if (!el) return;
    el.textContent = msg || '';
    el.className = 'cardstatus ' + (ok === true ? 'ok' : ok === false ? 'bad' : '');
  }
  function gptSetBusy(b) {
    ['#gptLayoutBtn', '#gptGenerateBtn', '#gptAnalyzeBtn', '#gptPatchBtn', '#gptFlashBtn'].forEach((id) => {
      const e = $(id); if (e) e.disabled = !!b;
    });
  }
  async function gptAutoFill(force) {
    const d = $('#gptDetect');
    if (!S.connected) {
      if (d) d.textContent = '存储类型未检测（可手选，或连接设备自动识别）';
      return;
    }
    let j; try { j = await rpc('gpt_autofill'); } catch (e) { j = null; }
    if (!isOk(j)) return;
    const r = j.result || {}; S.gpt.auto = r; absorbDevice(r);
    if (r.storage) $('#gptStorage').value = r.storage;
    if (r.diskBytes) {
      const el = $('#gptDisk'); const cur = (el.value || '').trim();
      // 仅在用户没手填过（空 / 上次自动回填值）时覆盖，避免抹掉手填容量
      if (force || !cur || cur === S.gpt._autoDisk) { el.value = String(r.diskBytes); S.gpt._autoDisk = String(r.diskBytes); }
    }
    const ps = [];
    if (r.storage) ps.push('存储类型 ' + String(r.storage).toUpperCase() + '（扇区 ' + (r.sectorSize || '?') + ' B）');
    if (r.diskBytes) ps.push('磁盘容量 ' + (r.diskText || r.diskBytes));
    if (d) d.textContent = ps.length ? ('✓ 已从设备检测：' + ps.join(' · ') + ' — 生成将据此回填') : '未从设备读出 GPT 几何（可手选存储类型并手填容量）';
  }
  function gptRenderRows(rows, mode) {
    const tb = $('#gptPreviewBody'); if (!tb) return;
    if (!rows || !rows.length) {
      tb.innerHTML = '<tr><td colspan="5" class="muted">没有分区数据</td></tr>'; return;
    }
    tb.innerHTML = rows.map((r) => {
      const first = (r.firstLba != null) ? r.firstLba : (r.first_lba != null ? r.first_lba : '—');
      const last = (r.lastLba != null) ? r.lastLba : (r.last_lba != null ? r.last_lba : '—');
      const sz = r.sizeText || fmtSize(r.size || 0);
      let note;
      if (mode === 'analyze') {
        note = `<span class="gnew">${esc(r.uniqueGuid || '—')}</span>` + (r.typeGuid ? ` · 类型 <span class="gnew">${esc(String(r.typeGuid).slice(0, 8))}…</span>` : '');
      } else if (mode === 'patch') {
        note = r.preservedGuid ? `<span class="gkeep">${esc(r.uniqueGuid || '')} · 保留原 GUID</span>` : '<span class="gnew">新生成唯一 GUID</span>';
      } else {
        note = '<span class="gnew">生成时按序分配唯一 GUID</span>';
      }
      return `<tr><td class="gname">${esc(r.name)}</td><td>${esc(String(first))}</td><td>${esc(String(last))}</td><td>${esc(sz)}</td><td>${note}</td></tr>`;
    }).join('');
  }
  function gptInputs() {
    return { scatter: ($('#gptScatter').value || '').trim(), storage: $('#gptStorage').value || 'ufs',
             diskSize: ($('#gptDisk').value || '').trim(), pgpt: ($('#gptPgpt').value || '').trim() };
  }
  $('#gptScatterPick').addEventListener('click', async () => {
    const p = await Host.pickFile('选择完整 scatter 文件（含 pgpt / sgpt）', 'Scatter (*.xml *.txt);;所有文件 (*.*)');
    if (p) { $('#gptScatter').value = p; gptStudioStat('已选 scatter：' + baseName(p)); }
  });
  $('#gptPgptPick').addEventListener('click', async () => {
    const p = await Host.pickFile('选择已有 PGPT.img', 'PGPT (*.img *.bin);;所有文件 (*.*)');
    if (p) { $('#gptPgpt').value = p; gptStudioStat('已选 PGPT：' + baseName(p)); }
  });
  $('#gptAutoBtn').addEventListener('click', async () => {
    await gptAutoFill(true);
    if (!S.connected) toast('未连接设备：可手选存储类型并手填磁盘容量');
  });
  $('#gptStorage').addEventListener('change', () => {
    const st = $('#gptStorage').value;
    const el = $('#gptDetect');
    if (el && !S.connected) el.textContent = '存储类型未检测（可手选）· 当前手选 ' + st.toUpperCase() + ' → 扇区 ' + (st === 'emmc' ? 512 : 4096) + ' B';
  });
  $('#gptLayoutBtn').addEventListener('click', async () => {
    const f = gptInputs();
    if (!f.scatter) { toast('先选 scatter 文件'); return; }
    if (!f.diskSize) { await gptAutoFill(false); }
    const g = gptInputs();
    if (!g.diskSize) { toast('先填磁盘容量，或连接设备后点「从设备回填」'); return; }
    gptSetBusy(true); gptStudioStat('正在解析 scatter 并校验几何…');
    let j; try { j = await rpc('gpt_layout', { scatter: g.scatter, storage: g.storage, diskSize: g.diskSize }); } catch (e) { j = null; }
    gptSetBusy(false);
    if (!isOk(j)) {
      const m = errText(j); gptStudioStat('✗ ' + m, false); Log.local('[gpt_layout] ✗ ' + m);
      alertDialog('解析 scatter 失败', m, $('#gptLayoutBtn')); return;
    }
    const r = j.result || {}; S.gpt.work = null;
    gptRenderRows(r.entries || [], 'layout');
    gptStudioStat('✓ 预览：' + (r.entries || []).length + ' 个分区 · ' + String(r.storage || '').toUpperCase() + ' · ' + (r.sectorSize || '?') + ' B 扇区 · ' + (r.diskText || fmtSize(r.diskSize || 0)) + ' · PGPT 保留区 ' + (r.pgptRegionLba != null ? r.pgptRegionLba : '—') + ' LBA · SGPT ' + (r.sgptRegionLba != null ? r.sgptRegionLba : '—') + ' LBA', true);
    $('#gptChip').textContent = '布局已预览';
    Log.local('[gpt_layout] ✓ ' + (r.entries || []).length + ' 个分区 · ' + (r.diskText || ''));
  });
  async function gptBuildFlow(patch) {
    const f = gptInputs();
    if (!f.scatter) { toast('先选 scatter 文件'); return; }
    if (!f.diskSize) { await gptAutoFill(false); }
    const g = gptInputs();
    if (!g.diskSize) { toast('先填磁盘容量，或连接设备后点「从设备回填」'); return; }
    if (patch && !g.pgpt) { toast('Patch 需要先选已有的 PGPT.img（GUID 来源）'); return; }
    gptSetBusy(true); gptStudioStat(patch ? '正在 Patch 生成（保留原 GUID）…' : '正在生成 PGPT / SGPT…');
    Log.local('[gpt_build] ' + (patch ? 'patch' : 'generate') + ' ' + g.scatter);
    const pr = { scatter: g.scatter, storage: g.storage, diskSize: g.diskSize };
    if (patch) pr.existing = g.pgpt;
    let j; try { j = await rpc('gpt_build', pr); } catch (e) { j = null; }
    gptSetBusy(false);
    if (!isOk(j)) {
      const m = errText(j); gptStudioStat('✗ ' + m, false); Log.local('[gpt_build] ✗ ' + m);
      alertDialog(patch ? 'Patch 生成失败' : '生成 GPT 失败', m, patch ? $('#gptPatchBtn') : $('#gptGenerateBtn')); return;
    }
    const r = j.result || {}; S.gpt.work = r;
    gptRenderRows(r.entries || [], r.mode === 'patch' ? 'patch' : 'gen');
    const extra = r.mode === 'patch' ? (' · 保留 ' + (r.preservedCount || 0) + ' 个原 GUID') : '';
    gptStudioStat('✓ ' + (r.mode === 'patch' ? 'Patch' : '生成') + ' ' + (r.entries || []).length + ' 个分区 · PGPT ' + fmtSize(r.pgptSize || 0) + ' / SGPT ' + fmtSize(r.sgptSize || 0) + extra + ' → ' + (r.out || ''), true);
    $('#gptChip').textContent = r.mode === 'patch' ? 'Patch 已生成' : 'GPT 已生成';
    Log.local('[gpt_build] ✓ ' + (r.entries || []).length + ' 个分区' + extra + ' → ' + (r.out || ''));
    toast('✓ ' + (r.mode === 'patch' ? 'Patch' : '生成') + '完成（' + (r.entries || []).length + ' 个分区）');
  }
  $('#gptGenerateBtn').addEventListener('click', () => gptBuildFlow(false));
  $('#gptPatchBtn').addEventListener('click', () => gptBuildFlow(true));
  $('#gptAnalyzeBtn').addEventListener('click', async () => {
    let p = ($('#gptPgpt').value || '').trim();
    if (!p) { p = await Host.pickFile('选择已有 PGPT.img', 'PGPT (*.img *.bin);;所有文件 (*.*)'); if (!p) return; $('#gptPgpt').value = p; }
    gptStudioStat('正在分析 PGPT.img…');
    let j; try { j = await rpc('gpt_analyze', { path: p }); } catch (e) { j = null; }
    if (!isOk(j)) {
      const m = errText(j); gptStudioStat('✗ ' + m, false); Log.local('[gpt_analyze] ✗ ' + m);
      alertDialog('分析 PGPT 失败', m, $('#gptAnalyzeBtn')); return;
    }
    const r = j.result || {}; S.gpt.analysis = r; S.gpt.work = null;
    gptRenderRows(r.entries || [], 'analyze');
    const errs = r.errors || [];
    gptStudioStat((r.valid ? '✓ 分析完成：' : ('⚠ 分析完成（有 ' + errs.length + ' 个几何问题）：')) + (r.entries || []).length + ' 个分区 · 扇区 ' + (r.sectorSize || '?') + ' · ' + (r.diskText || fmtSize(r.diskSize || 0)) + ' · 磁盘 GUID ' + (r.diskGuid || '—') + (errs.length ? ' · ' + errs.slice(0, 2).join('；') : ''), r.valid);
    $('#gptChip').textContent = r.valid ? 'PGPT 已分析' : 'PGPT 有几何问题';
    Log.local('[gpt_analyze] ' + (r.valid ? '✓' : '⚠') + ' ' + (r.entries || []).length + ' 个分区 · ' + (r.sectorSize || '?') + ' B');
  });
  async function gptFlashRun(pgpt, sgpt, mode, storage) {
    gptSetBusy(true); busyBegin({ title: '正在刷写 GPT…', text: '自动备份当前 GPT → ' + (mode === 'raw' ? '按地址 wo' : '规范 w gpt') + ' → 读回校验' });
    $('#gptChip').textContent = 'GPT 刷写中…';
    gptFlashStat('正在刷写 GPT（' + (mode === 'raw' ? '按地址' : '规范 w gpt') + '）…');
    let j; try { j = await rpc('gpt_flash', { pgpt, sgpt: sgpt || '', mode, storage }); } catch (e) { j = null; }
    if (S._forceAbort) { S._forceAbort = false; gptSetBusy(false); return; }
    gptSetBusy(false); busyEnd(isOk(j));
    const r = (j && j.result) || {};
    if (isOk(j) && r.ok) {
      const s = (r.verify && r.verify.summary) || {};
      gptFlashStat('✓ GPT 已刷写并读回校验通过 · ' + (r.done || 0) + '/' + (r.total || 0) + ' 步 · 扇区 ' + (r.sectorSize || '?') + (s.partitions != null ? ' · 分区 ' + s.partitions : '') + (r.autoBackup ? ' · 写前备份 → ' + r.autoBackup : ''), true);
      $('#gptChip').textContent = 'GPT 已刷写'; toast('✓ GPT 刷写完成，读回校验通过', 2600);
      Log.local('[gpt_flash] ✓ ' + (r.done || 0) + '/' + (r.total || 0) + ' · 写前备份 ' + (r.autoBackup || '（无）'));
      await loadPartitions(true);
    } else {
      const m = (r.failed ? ('第 ' + r.failed.i + ' 步失败：' + String(r.failed.text || r.failed.label || '').slice(0, 180)) : (r.error || errText(j)));
      gptFlashStat('✗ ' + m, false); $('#gptChip').textContent = 'GPT 刷写失败';
      Log.local('[gpt_flash] ✗ ' + m);
      alertDialog('刷写 GPT 失败', m + '\n\n后续步骤未写；建议重新连接后先「校验 GPT」确认状态。', $('#gptFlashBtn'));
    }
  }
  $('#gptFlashBtn').addEventListener('click', () => {
    if (!S.connected) { toast('请先连接设备'); return; }
    const mode = ($('#gptModeRaw') && $('#gptModeRaw').checked) ? 'raw' : 'name';
    const storage = $('#gptStorage').value || 'ufs';
    const work = S.gpt.work;
    let pgpt = (work && work.pgptPath) ? work.pgptPath : '';
    let sgpt = (work && work.sgptPath) ? work.sgptPath : '';
    if (!pgpt) pgpt = ($('#gptPgpt').value || '').trim();
    if (!pgpt) { toast(mode === 'raw' ? '按地址模式需要先生成 PGPT / SGPT' : '先生成镜像，或选一个已有 PGPT.img'); return; }
    if (mode === 'raw' && !sgpt) { toast('按地址模式需要 PGPT + SGPT；选自己的 PGPT.img 只够规范写法'); return; }
    const modeLabel = mode === 'raw' ? '按地址 wo 0x0 … --parttype（兜底）' : '规范写法 w gpt（推荐）';
    modal('确认刷写 GPT',
      `<div class="mrow"><span>写回方式</span><b>${esc(modeLabel)}</b></div>` +
      `<div class="mrow"><span>存储类型</span><b>${esc(String(storage).toUpperCase())}</b></div>` +
      `<div class="mnote" style="margin-top:8px;white-space:pre-wrap;word-break:break-all">PGPT：${esc(pgpt)}\nSGPT：${esc(sgpt || '（无 — 只写主表）')}</div>` +
      `<div class="mnote warn" style="margin-top:8px">写前自动备份当前 GPT → _data/gpt_auto_backup；写后读回校验。写错分区表可能无法开机，且不可撤销。确定继续？</div>`,
      '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgGptFlashGo">确认刷写</button>', $('#gptFlashBtn'),
      (box) => { $('#dlgGptFlashGo', box).addEventListener('click', async () => { closeDialog(); await gptFlashRun(pgpt, sgpt, mode, storage); }); });
  });

  /* ───────────────────────────── super ───────────────────────────── */
  const SUP = S.sup;
  function supRes(msg, ok, target) { const el = $(target || '#supStatus'); if (el) { el.textContent = msg; el.className = 'cardstatus ' + (ok === true ? 'ok' : ok === false ? 'bad' : ''); } }
  function supRefreshLabels() {
    const parts = [SUP.def ? 'def=' + baseName(SUP.def) : '', SUP.root ? '镜像目录=' + baseName(SUP.root) : '', SUP.full ? 'FULL_OTA=' + baseName(SUP.full) : '', SUP.img ? 'super=' + baseName(SUP.img) : '', SUP.out ? '输出=' + SUP.out : ''].filter(Boolean);
    $('#supChip').textContent = parts.length ? '已选 ' + parts.length : '未开始';
  }
  $('#supPickDef').addEventListener('click', async (e) => {
    const p = await Host.pickFile('选择 super_def.json', 'super_def.json (*.json);;所有文件 (*.*)', SUP.def || SUP.root || '');
    if (p) { SUP.def = p; SUP.root = dirName(p); supRes('已选 super_def.json：' + p); supRefreshLabels(); }
  });
  $('#supPickDir').addEventListener('click', async () => {
    const p = await Host.pickFolder('选择镜像目录（固件目录）', SUP.root || '');
    if (p) { SUP.root = p; SUP.def = ''; supRes('已选镜像目录：' + p + '（super_def.json 会从该目录自动找）'); supRefreshLabels(); }
  });
  $('#supPickFull').addEventListener('click', async () => {
    const p = await Host.pickFolder('选择 FULL_OTA 目录（可选）', SUP.full || '');
    if (p) { SUP.full = p; supRes('FULL_OTA：' + p); supRefreshLabels(); }
  });
  $('#supPickPre').addEventListener('click', async () => {
    const p = await Host.pickFile('选择 my_preload 覆盖镜像', '镜像 (*.img *.bin);;所有文件 (*.*)', SUP.preload || '');
    if (p) { SUP.preload = p; supRes('my_preload 覆盖：' + p); }
  });
  $('#supPickComp').addEventListener('click', async () => {
    const p = await Host.pickFile('选择 my_company 覆盖镜像', '镜像 (*.img *.bin);;所有文件 (*.*)', SUP.company || '');
    if (p) { SUP.company = p; supRes('my_company 覆盖：' + p); }
  });
  ['supVab', 'supSparse', 'supAbab'].forEach((id) => $('#' + id).addEventListener('click', (e) => e.currentTarget.classList.toggle('on')));
  $('#supPickImg').addEventListener('click', async () => {
    const p = await Host.pickFile('选择 super 镜像', 'super 镜像 (super*);;所有文件 (*.*)', SUP.img || '');
    if (p) { SUP.img = p; supRes('已选 super.img：' + p, null, '#supRes'); supRefreshLabels(); }
  });
  $('#supPickOut').addEventListener('click', async () => {
    const p = await Host.pickFolder('选择解包输出目录', SUP.out || '');
    if (p) { SUP.out = p; supRes('输出目录：' + p, null, '#supRes'); supRefreshLabels(); }
  });
  $('#supPack').addEventListener('click', async (e) => {
    const path = SUP.def || SUP.root;
    if (!path) { toast('先选 super_def.json 或镜像目录'); return; }
    const exArgs = [];
    if (!$('#supVab').classList.contains('on')) exArgs.push('--no-vab');
    if ($('#supSparse').classList.contains('on')) exArgs.push('--sparse');
    if ($('#supAbab').classList.contains('on')) exArgs.push('--abab');
    if (SUP.preload) exArgs.push('--preload', SUP.preload);
    if (SUP.company) exArgs.push('--company', SUP.company);
    const optTxt = '选项：' + ($('#supVab').classList.contains('on') ? 'Virtual A/B' : '无 Virtual A/B')
      + ($('#supSparse').classList.contains('on') ? ' · 输出 sparse' : '') + ($('#supAbab').classList.contains('on') ? ' · ABAB 布局' : '')
      + (SUP.preload ? ' · my_preload 覆盖' : '') + (SUP.company ? ' · my_company 覆盖' : '');
    const extra = (SUP.full ? '\nFULL_OTA: ' + SUP.full : '') + '\n' + optTxt;
    confirmDialog('确认合成 super.img', '将按 super_def.json 的布局调用 lpmake 合成 super.img（纯本地，不碰设备）。\n' + path + extra + '\n\n继续？', '开始合成', false, async () => {
      busyBegin({ title: '正在合成 super.img…', text: 'lpmake 打包（逻辑分区 / group / extent）' }); supRes('合成 super.img …（lpmake）'); $('#supChip').textContent = '合成中…';
      Log.local('[super_pack] ' + path);
      const pr = { path };
      if (SUP.out) pr.outdir = SUP.out;
      if (SUP.full) pr.fullota = SUP.full;
      if (exArgs.length) pr.extra = exArgs;
      const j = await rpc('super_pack', pr);
      const r = (j && j.result) || {};
      if (isOk(j)) {
        if (r.out) { SUP.img = r.out; supRefreshLabels(); }
        supRes('✓ super.img 合成完成 → ' + (r.out || '')); $('#supChip').textContent = '合成完成'; toast('✓ super.img 已生成', 3000); busyEnd(true);
      }
      else { const m = r.error || (r.text || '').slice(-300) || errText(j); supRes('✗ super 合成失败：' + m); $('#supChip').textContent = '合成失败'; toast('✗ super 合成失败'); busyEnd(false); alertDialog('super 合成失败', m, e.currentTarget); }
      if (r.text) Log.local(String(r.text).slice(-4000));
      Log.local('[super_pack] ' + (isOk(j) ? '✓' : '✗'));
    }, e.currentTarget);
  });
  $('#supInfo').addEventListener('click', async (e) => {
    if (!SUP.img) { const p = await Host.pickFile('选择 super 镜像', 'super 镜像 (super*);;所有文件 (*.*)'); if (!p) return; SUP.img = p; }
    supRes('解析 LP metadata …', null, '#supRes');
    const j = await rpc('super_info', { path: SUP.img });
    const r = (j && j.result) || {};
    if (!isOk(j)) { supRes('✗ ' + errText(j), false, '#supRes'); toast('super info 失败：' + errText(j)); return; }
    const arr = r.partitions || [];
    $('#supChips').innerHTML = arr.map((p) => `<span class="tchip" title="${esc(p.sizeText || '')} · ${esc(p.group || '')}" style="cursor:default">${esc(p.name)}</span>`).join('');
    supRes('super：' + arr.length + ' 个逻辑分区 · 逻辑块 ' + (r.logical_block_size || '?') + ' B · 组：' + ((r.groups || []).join(', ') || '—'), null, '#supRes');
    $('#supChip').textContent = 'super ' + arr.length + ' 逻辑分区';
    toast('super 逻辑分区 ' + arr.length + ' 个');
    Log.local('[super_info] ' + arr.length + ' 个逻辑分区');
  });
  $('#supExtract').addEventListener('click', async (e) => {
    if (!SUP.img) { const p = await Host.pickFile('选择 super 镜像', 'super 镜像 (super*);;所有文件 (*.*)'); if (!p) return; SUP.img = p; }
    if (!SUP.out) { const p = await Host.pickFolder('选择解包输出目录', ''); if (!p) return; SUP.out = p; }
    busyBegin({ title: '正在解包 super…', text: '按 LP extent 读出逻辑分区 → ' + SUP.out }); supRes('解包 super → ' + SUP.out + ' …', null, '#supRes'); $('#supChip').textContent = '解包中…';
    Log.local('[super_extract] ' + SUP.img + ' → ' + SUP.out);
    const j = await rpc('super_extract', { path: SUP.img, outdir: SUP.out });
    const r = (j && j.result) || {};
    if (isOk(j)) { supRes('✓ 已解出 ' + ((r.files || []).length) + ' 个逻辑分区镜像 → ' + (r.out || SUP.out), true, '#supRes'); $('#supChip').textContent = '解包完成'; toast('✓ super 解包完成'); busyEnd(true); }
    else { supRes('✗ super 解包失败：' + errText(j), false, '#supRes'); $('#supChip').textContent = '解包失败'; toast('✗ super 解包失败'); busyEnd(false); }
  });
  $('#supFlash').addEventListener('click', async (e) => {
    if (!S.connected) { toast('请先连接设备'); return; }
    let img = SUP.img;
    if (!img) { img = await Host.pickFile('选择要刷入设备的 super.img', 'super 镜像 (super*);;所有文件 (*.*)', ''); if (!img) return; SUP.img = img; supRefreshLabels(); }
    const part = (S.parts || []).find((p) => p.name === 'super');
    const capTxt = part && (part.size_int || part.size) ? ('设备 super 容量：' + (part.size_int ? fmtSize(part.size_int) : part.size) + '\n') : '';
    confirmDialog('危险：刷写 super 分区',
      '将把以下镜像整体写入设备 super 分区（super 含全部动态分区 system / vendor / odm / my_* 等）：\n' + img + '\n' + capTxt +
      '\n刷错或镜像不匹配会导致设备无法启动，且不可撤销。\n后端会拒绝 sparse 镜像与超过 super 分区容量的镜像。\n\n确定继续？', '刷写 super', true, async () => {
        busyBegin({ title: '正在刷写 super 分区…', text: img });
        Log.local('[super_flash] ' + img);
        let j; try { j = await rpc('super_flash', { path: img }); } catch (err) { j = null; }
        if (S._forceAbort) { S._forceAbort = false; busyEnd(false); return; }
        const r = (j && j.result) || {};
        const ok = isOk(j) && r.ok !== false;
        busyEnd(ok);
        if (ok) {
          supRes('✓ super 已写入设备（' + fmtSize(r.size || 0) + ' → super 分区）', true, '#supRes');
          $('#supChip').textContent = 'super 已刷写';
          toast('✓ super 刷写完成', 2800); Log.local('[super_flash] ✓ ' + fmtSize(r.size || 0));
        } else {
          const m = r.error || errText(j);
          supRes('✗ super 刷写失败：' + m, false, '#supRes'); Log.local('[super_flash] ✗ ' + m);
          alertDialog('super 刷写失败', m + (r.sparse ? '\n\n可改用「固件包刷写」入口（会自动展开 sparse 并校验容量），或取消「输出 sparse」重新合成 raw。' : ''), $('#supFlash'));
        }
        if (r.text) Log.local(String(r.text).slice(-1000));
      }, e.currentTarget);
  });

  /* ───────────────────────────── payload ───────────────────────────── */
  const PL = S.pl;
  function plStatus(msg, ok) { const el = $('#plStatus'); if (el) { el.textContent = msg; el.className = 'cardstatus ' + (ok === true ? 'ok' : ok === false ? 'bad' : ''); } }
  function plSource() {
    const typed = (($('#plPath') && $('#plPath').value) || '').trim();
    return typed || PL.path || '';
  }
  function plIsUrl(src) { return /^https?:\/\//i.test(String(src || '').trim()); }
  function plSelectedNames() { return (PL.parts || []).filter((p) => p.checked).map((p) => p.name); }
  function plBytes(names) {
    const by = {}; (PL.parts || []).forEach((p) => { by[p.name] = Number(p.size) || 0; });
    return (names || []).reduce((a, n) => a + (by[n] || 0), 0);
  }
  function plSizeNote(total) {
    if (total >= 1024 ** 3) return '合计约 ' + (total / 1024 ** 3).toFixed(1) + ' GB，解包为 GB 级写盘，耗时较长。';
    if (total >= 1024 ** 2) return '合计约 ' + Math.round(total / 1024 ** 2) + ' MB。';
    if (total > 0) return '合计约 ' + Math.round(total / 1024) + ' KB，体积较小，很快完成。';
    return '分区大小未知（仍按所选解包）。';
  }
  function plApplyFilter() {
    const q = String(PL.search || '').trim().toLowerCase();
    $$('#plBody tr[data-plrow]').forEach((tr) => {
      tr.style.display = (!q || String(tr.dataset.plrow || '').toLowerCase().includes(q)) ? '' : 'none';
    });
  }
  function plSyncSum() {
    const total = (PL.parts || []).length;
    const sel = plSelectedNames();
    const bytes = plBytes(sel);
    const sum = $('#plSum'); if (sum) sum.textContent = total ? ('已选 ' + sel.length + ' / 共 ' + total + ' · 合计 ' + fmtSize(bytes)) : '尚未读取分区';
    const cnt = $('#plCount'); if (cnt) cnt.textContent = total ? (total + ' 个') : '0';
  }
  function renderPlTable() {
    const tb = $('#plBody');
    if (!tb) return;
    if (!PL.parts || !PL.parts.length) {
      tb.innerHTML = '<tr><td colspan="4" class="muted plpt">先选 payload.bin / OTA ZIP，再点「读取分区列表」。</td></tr>';
      plSyncSum(); return;
    }
    tb.innerHTML = PL.parts.map((p) => {
      const h = p.sha256 || '';
      const hShort = h || '—';
      return `<tr data-plrow="${esc(p.name)}" class="${p.checked ? '' : 'off'}">` +
        `<td class="plck"><input type="checkbox" data-plname="${esc(p.name)}" ${p.checked ? 'checked' : ''}></td>` +
        `<td class="plname">${esc(p.name)}</td><td class="plsize">${esc(p.sizeText || fmtSize(p.size))}</td>` +
        `<td class="plhash" title="${esc(h || 'payload manifest 未提供哈希')}"><span>${esc(hShort)}</span></td></tr>`;
    }).join('');
    plApplyFilter(); plSyncSum();
  }
  async function doPayloadInfo(quiet) {
    const src = plSource();
    if (!src) { toast('先选 payload.bin / OTA ZIP，或填 http(s) 直链'); return false; }
    const url = plIsUrl(src);
    PL.path = src;
    if (url) { PL.running = true; busyBegin({ title: '正在下载并解析 payload…', text: '只读 metadata 清单；下载缓存到 data/tmp' }); }
    plStatus(url ? '正在从 URL 下载并解析 payload manifest …' : '解析 payload manifest …');
    $('#plChip').textContent = '解析中…';
    Log.local('[payload_info] ' + src);
    const pr = { path: src };
    if (url) pr.headers = ($('#plHeaders') && $('#plHeaders').value) || '';
    let j; try { j = await rpc('payload_info', pr); } catch (e) { j = null; }
    if (url) { PL.running = false; busyEnd(isOk(j)); }
    const r = (j && j.result) || {};
    if (!isOk(j)) {
      const m = errText(j);
      PL.parts = []; renderPlTable();
      plStatus('✗ ' + m, false); $('#plChip').textContent = '解析失败';
      if (!quiet) toast('payload 解析失败：' + m);
      Log.local('[payload_info] ✗ ' + m);
      return false;
    }
    PL.parts = (r.partitions || []).map((p) => ({ ...p, checked: true }));
    renderPlTable();
    plStatus('payload：' + PL.parts.length + ' 个分区（默认全选；可搜索过滤并取消勾选，只解所选）' +
      (r.headerCount ? ' · 已带 ' + r.headerCount + ' 个自定义请求头（仅 URL 生效）' : ''), true);
    $('#plChip').textContent = PL.parts.length + ' 分区';
    if (!quiet) toast('payload 分区 ' + PL.parts.length + ' 个');
    Log.local('[payload_info] ✓ ' + PL.parts.length + ' 个分区' + (r.headerCount ? '（headers ' + r.headerCount + '）' : ''));
    return true;
  }
  async function pickPayload(kind) {
    const start = plIsUrl(PL.path) ? '' : (PL.path || '');
    const p = await Host.pickFile(kind === 'zip' ? '选择 OTA ZIP' : '选择 payload.bin', kind === 'zip' ? 'OTA ZIP (*.zip);;所有文件 (*.*)' : 'payload (*.bin);;所有文件 (*.*)', start);
    if (!p) return;
    PL.path = p;
    $('#plPath').value = p;
    PL.parts = []; PL.search = '';
    const se = $('#plSearch'); if (se) se.value = '';
    renderPlTable();
    plStatus('已选：' + p);
    await doPayloadInfo(true);
  }
  $('#plPickBin').addEventListener('click', () => pickPayload('bin'));
  $('#plPickZip').addEventListener('click', () => pickPayload('zip'));
  $('#plInfo').addEventListener('click', () => doPayloadInfo(false));
  $('#plPath').addEventListener('keydown', (e) => { if (e.key === 'Enter') doPayloadInfo(false); });
  $('#plPath').addEventListener('input', (e) => { PL.path = (e.currentTarget.value || '').trim(); });
  $('#plSearch').addEventListener('input', (e) => { PL.search = e.currentTarget.value || ''; plApplyFilter(); });
  $('#plPickOut').addEventListener('click', async () => {
    const p = await Host.pickFolder('选择解包输出目录', PL.out || '');
    if (p) { PL.out = p; const el = $('#plOut'); if (el) el.value = p; plStatus('输出目录：' + p); }
  });
  $('#plOut').addEventListener('input', (e) => { PL.out = (e.currentTarget.value || '').trim(); });
  $('#plBody').addEventListener('change', (e) => {
    const c = e.target.closest('input[data-plname]'); if (!c) return;
    const it = PL.parts.find((x) => x.name === c.dataset.plname); if (!it) return;
    it.checked = !!c.checked;
    const tr = c.closest('tr'); if (tr) tr.classList.toggle('off', !it.checked);
    plSyncSum();
  });
  $('#plBody').addEventListener('click', (e) => {
    if (e.target.closest('input')) return;
    const tr = e.target.closest('tr[data-plrow]'); if (!tr) return;
    const it = PL.parts.find((x) => x.name === tr.dataset.plrow); if (!it) return;
    it.checked = !it.checked;
    const c = tr.querySelector('input[data-plname]'); if (c) c.checked = it.checked;
    tr.classList.toggle('off', !it.checked);
    plSyncSum();
  });
  $('#plAll').addEventListener('click', () => { PL.parts.forEach((p) => { p.checked = true; }); renderPlTable(); });
  $('#plNone').addEventListener('click', () => { PL.parts.forEach((p) => { p.checked = false; }); renderPlTable(); });
  async function cancelPayload() {
    if (!PL.running) return;
    const b = $('#opStop'); if (b) { b.disabled = true; b.textContent = '正在中止…'; }
    opSet({ title: '正在中止解包…', text: '已发送中止请求，等待当前操作结束（不会写入设备）', indet: true });
    Log.local('[payload] 中止请求 → cancel_payload');
    try { await rpc('cancel_payload'); } catch (e) {}
  }
  async function runPayloadExtract(names, out, workers, outShown) {
    PL.running = true;
    busyBegin({ title: '正在解包 payload…', text: names.length + ' 个分区 → ' + outShown, mode: 'payload' });
    $('#plChip').textContent = '解包中…';
    plStatus('正在解包 ' + names.length + ' 个分区 → ' + outShown);
    Log.local('[payload_extract] ' + PL.path + ' → ' + outShown + ' · ' + names.length + ' 个分区');
    const pr = { path: PL.path, workers: workers };
    if (out) pr.outdir = out;
    if (names.length < PL.parts.length) pr.names = names;
    const url = plIsUrl(PL.path);
    if (url) pr.headers = ($('#plHeaders') && $('#plHeaders').value) || '';
    let j; try { j = await rpc('payload_extract', pr); } catch (e) { j = null; }
    PL.running = false;
    if (S._forceAbort) { S._forceAbort = false; busyEnd(false); $('#plChip').textContent = '已强制停止'; plStatus('已强制停止', false); return; }
    const r = (j && j.result) || {};
    if (r.cancelled) {
      busyEnd(false);
      setBg(S.connected ? 'connected' : 'idle');
      $('#plChip').textContent = '已中止';
      plStatus('已中止解包：已写出的未完成文件可能留在输出目录，请勿用于刷入。', false);
      toast('已中止解包', 2400);
      Log.local('[payload_extract] 已中止');
      return;
    }
    if (isOk(j)) {
      const files = r.files || [];
      if (r.out) { PL.out = r.out; const el = $('#plOut'); if (el && !(el.value || '').trim()) el.value = r.out; }
      const where = r.out || out || outShown;
      plStatus('✓ 已解出 ' + files.length + ' 个镜像 → ' + where, true);
      $('#plChip').textContent = '解包完成';
      toast('✓ payload 解包完成（' + files.length + ' 个镜像）', 2600);
      Log.local('[payload_extract] ✓ 已解出 ' + files.length + ' 个镜像 → ' + where);
      busyEnd(true);
    } else {
      const m = errText(j);
      plStatus('✗ 解包失败：' + m, false); $('#plChip').textContent = '解包失败';
      toast('✗ payload 解包失败');
      Log.local('[payload_extract] ✗ ' + m);
      busyEnd(false);
      alertDialog('payload 解包失败', m, $('#plExtract'));
    }
  }
  $('#plExtract').addEventListener('click', async () => {
    if (!plSource()) { toast('先选 payload.bin / OTA ZIP，或填 http(s) 直链'); return; }
    PL.path = plSource();
    if (!PL.parts.length) await doPayloadInfo(true);
    if (!PL.parts.length) { toast('先读取分区列表'); return; }
    const names = plSelectedNames();
    if (!names.length) { toast('未勾选任何分区 —— 先点「全选」或勾选要解包的分区', 2800); return; }
    const out = (($('#plOut') && $('#plOut').value) || PL.out || '').trim();
    PL.out = out;
    const outShown = out || (((S.health && S.health.data) || '') ? joinPath(S.health.data, 'payload_out') : '默认 data/payload_out');
    const workers = Number($('#plWorkers') && $('#plWorkers').value) || 2;
    const total = plBytes(names);
    const srcLabel = plIsUrl(PL.path) ? PL.path : baseName(PL.path);
    const msg = '输入：' + srcLabel + '\n输出：' + outShown + '\n分区数：' + names.length + '\n并行：' + workers +
      '\n' + plSizeNote(total) + '\n\n' +
      (plIsUrl(PL.path) ? 'URL 模式会先下载缓存，并发送你填写的自定义请求头。\n\n' : '') + '确定开始解包？';
    confirmDialog('开始解包 payload', msg, '开始解包', false, () => runPayloadExtract(names, out, workers, outShown), $('#plExtract'));
  });

  /* ───────────────────────────── LK ───────────────────────────── */
  const LK = S.lk;
  function lkCats() { return (($('#lkCat1').classList.contains('on') ? 1 : 0) | ($('#lkCat2').classList.contains('on') ? 2 : 0) | ($('#lkCat8').classList.contains('on') ? 8 : 0)); }
function lkAcksOk() { return $('#lkAck1').checked && $('#lkAck2').checked && $('#lkAck3').checked; }
function lkSyncGate() { const b = $('#lkPatch'); if (b) b.disabled = !lkAcksOk(); }
['lkAck1', 'lkAck2', 'lkAck3'].forEach((id) => $('#' + id).addEventListener('change', lkSyncGate));
lkSyncGate();
  function lkStatus(msg, ok) { const el = $('#lkStatus'); if (el) { el.textContent = msg; el.className = 'cardstatus ' + (ok === true ? 'ok' : ok === false ? 'bad' : ''); } }
  function renderLkHits(hits) {
    const el = $('#lkHits');
    if (!el) return;
    el.innerHTML = (hits || []).map((h) => `<div class="hit"><b>${esc(h.name || '')}</b><span>${esc(h.desc || '')}</span><span class="hitaddr">${esc(toHex(h.at))}</span><span class="hitres">${esc(toHex(h.result))}</span></div>`).join('');
  }
  ['lkCat1', 'lkCat2', 'lkCat8'].forEach((id) => $('#' + id).addEventListener('click', (e) => e.currentTarget.classList.toggle('on')));
  $('#lkPick').addEventListener('click', async () => {
    const p = await Host.pickFile('选择 lk.img', '镜像 (*.img *.bin);;所有文件 (*.*)', LK.path || '');
    if (p) { LK.path = p; lkStatus('已选 lk.img：' + p); $('#lkChip').textContent = '已选 lk.img';
      ['lkAck1', 'lkAck2', 'lkAck3'].forEach((id) => $('#' + id).checked = false); lkSyncGate();
      const nb = $('#lkBl2Note'); if (nb) nb.textContent = '镜像含 bl2_ext 时，免授权深刷修补会自动一并执行（不在上面三个勾选项里）。'; }
  });
  $('#lkAnalyze').addEventListener('click', async (e) => {
    if (!LK.path) { toast('先选 lk.img'); return; }
    lkStatus('分析中（只读，不写文件）…'); $('#lkChip').textContent = '分析中…';
    const j = await rpc('lk_analyze', { path: LK.path });
    const r = (j && j.result) || {};
    const hits = r.hits || [];
    const stt = r.stats || {};
    const statTxt = 'ok ' + (stt.ok || 0) + ' · already ' + (stt.already || 0) + ' · skip ' + (stt.skip || 0) + ' · fail ' + (stt.fail || 0);
    renderLkHits(hits);
    const lg = $('#lkLog'); if (lg) { lg.style.display = r.text ? 'block' : 'none'; lg.textContent = r.text || ''; }
    if (!isOk(j)) {
      lkStatus('✗ ' + (r.error || '分析未成功（不是 lk.img？）') + ' · ' + statTxt, false);
      $('#lkChip').textContent = '分析失败';
      toast('LK 分析未成功：' + (r.error || errText(j)), 2800);
    } else {
      lkStatus('分析完成：命中 ' + hits.length + ' 项（未写文件）· ' + statTxt, true);
      $('#lkChip').textContent = '命中 ' + hits.length + ' 项';
      toast('LK 分析：命中 ' + hits.length + ' 项');
    }
    const bl2 = hits.some((h) => /bl2/i.test((h.name || '') + ' ' + (h.desc || '')));
    const nb = $('#lkBl2Note');
    if (nb) nb.textContent = bl2 ? '✔ 检测到 bl2_ext —— 生成时会自动执行「bl2 安全校验（免授权深刷）」，无需勾选。' : '未检测到 bl2_ext —— 本次不会执行免授权深刷修补。';
    Log.local('[lk_analyze] 命中 ' + hits.length + ' 项 · ' + statTxt + (bl2 ? ' · 含 bl2_ext（自动）' : ''));
  });
  $('#lkPatch').addEventListener('click', async (e) => {
    if (!LK.path) { toast('先选 lk.img'); return; }
    const cats = lkCats();
    if (!cats) { toast('至少勾选一个修补类别'); return; }
    if (!lkAcksOk()) { toast('请先逐条勾选「风险确认」三项，再生成修补镜像', 2800); return; }
    confirmDialog('确认修补 lk.img', '将按所选类别修补：\n\nlkw=' + cats + '\n\n生成新的 lk_patched.img（不改原镜像）。\n⚠ 刷前必须清数据。', '修补', true, async () => {
      lkStatus('修补中…'); $('#lkChip').textContent = '修补中…';
      const lg = $('#lkLog'); if (lg) { lg.style.display = 'none'; lg.textContent = ''; }
      busyBegin({ title: '正在修补 LK…', text: LK.path + ' · cats=' + cats });
      Log.local('[lk_patch] ' + LK.path + ' cats=' + cats);
      const j = await rpc('lk_patch', { path: LK.path, cats });
      const r = (j && j.result) || {};
      renderLkHits(r.hits || []);
      if (r.text) { const l = $('#lkLog'); l.style.display = 'block'; l.textContent = r.text; }
      const pst = r.stats || {};
      const pstat = 'ok ' + (pst.ok || 0) + ' · already ' + (pst.already || 0) + ' · skip ' + (pst.skip || 0) + ' · fail ' + (pst.fail || 0);
      if (isOk(j)) { lkStatus('✓ 已生成：' + (r.out || 'lk_patched.img') + ' · ' + pstat, true); $('#lkChip').textContent = '已生成 lk_patched.img'; toast('✓ LK 修补完成 → ' + (r.out || '')); busyEnd(true); ['lkAck1', 'lkAck2', 'lkAck3'].forEach((id) => $('#' + id).checked = false); lkSyncGate(); }
      else { lkStatus('✗ 修补未成功：' + (r.error || '见下方输出') + ' · ' + pstat, false); $('#lkChip').textContent = '修补失败'; toast('✗ LK 修补失败：' + (r.error || errText(j)), 2800); busyEnd(false); }
      Log.local('[lk_patch] ' + (isOk(j) ? '✓' : '✗'));
    }, e.currentTarget);
  });

  /* ───────────────────────────── tools ───────────────────────────── */
  function toolConfirm(title, msg, danger, cb, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    confirmDialog(title, msg, danger ? '执行' : '确定', danger, cb, trigger);
  }
  async function runToolCmd(label, argv, danger, dangerText, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (danger) { confirmDialog('确认 · ' + label, dangerText || ('执行 ' + argv.join(' ') + ' ？'), '执行', true, () => runToolCmd(label, argv, false, '', trigger), trigger); return; }
    busyBegin({ title: '正在执行工具命令…', text: label });
    Log.local('[tool] ' + label + ': ' + argv.join(' '));
    const j = await rpc('cmd', { argv, timeout: 600 });
    const r = (j && j.result) || {};
    const ok = isOk(j);
    if (r.text) Log.local(String(r.text).slice(-8000));
    Log.local('[tool] ' + label + (ok ? ' ✓' : ' ✗ ' + errText(j)));
    busyEnd(ok);
    toast((ok ? '✓ ' : '✗ ') + label + (ok ? ' 完成' : ' 失败：' + errText(j)), 2400);
    return ok;
  }

  /* fix 29：自定义绝对地址读写（USER / BOOT_1 / BOOT_2 · 容量校验 · 写前强确认） */
  function rawVals(box) {
    return {
      unit: ($('#rawUnit', box) && $('#rawUnit', box).value) || 'USER',
      start: (($('#rawStart', box) && $('#rawStart', box).value) || '').trim(),
      size: (($('#rawSize', box) && $('#rawSize', box).value) || '').trim(),
      mode: ($('#rawMode', box) && $('#rawMode', box).value === 'write') ? 'write' : 'read',
      file: (($('#rawFile', box) && $('#rawFile', box).value) || '').trim(),
    };
  }
  async function rawExec(vals, plan) {
    const write = vals.mode === 'write';
    busyBegin({ title: write ? '正在按绝对地址写入…' : '正在按绝对地址读取…', text: plan.desc + ' → ' + plan.plan.file });
    Log.local('[rawaddr] ' + plan.args.join(' '));
    let j; try { j = await rpc('rawaddr_run', vals); } catch (e) { j = null; }
    if (S._forceAbort) { S._forceAbort = false; busyEnd(false); return; }
    const r = (j && j.result) || {};
    const ok = isOk(j) && r.ok !== false;
    busyEnd(ok);
    if (ok) {
      const msg = '✓ 已' + (write ? '写入' : '读取') + ' ' + plan.desc + ' → ' + plan.plan.file;
      Log.local('[rawaddr] ' + msg);
      toast(msg, 2800);
    } else {
      const m = r.error || errText(j);
      Log.local('[rawaddr] ✗ ' + m);
      alertDialog('绝对地址读写失败', m, null);
    }
  }
  function openRawAddrDialog(trigger, initialMode) {
    if (!S.connected) { toast('请先连接设备'); return; }
    (async () => {
      // 取一次设备几何 / 引导区容量（gpt_autofill 也会同步存储类型与 boot1/2 容量）
      try {
        const j = await rpc('gpt_autofill');
        if (isOk(j)) absorbDevice(j.result || {});
      } catch (e) {}
      const capLine = () =>
        '容量提示：USER 不传 --parttype；BOOT_1 = ' + bootCapText('boot1') + '，BOOT_2 = ' + bootCapText('boot2') +
        '。写 boot 区按该容量硬校验（裸写不会被引擎截断）。';
      modal('自定义绝对地址读写（ro / wo）',
        `<div class="mnote warn" style="line-height:1.75">按绝对地址直接读写 flash，绕过 GPT 分区保护。USER 从 0x0 开始（含 GPT 等结构）；起始地址 / 长度 / 单元填错、写入位置不对，都可能损坏数据甚至变砖。写入会二次确认。</div>` +
        `<div class="rawgrid">` +
        `<label>单元</label><select class="msel" id="rawUnit"><option value="USER">USER（DA 默认 user 区）</option><option value="BOOT_1">BOOT_1（boot1 引导区）</option><option value="BOOT_2">BOOT_2（boot2 引导区）</option></select>` +
        `<label>起始地址</label><input class="minput" id="rawStart" value="0x0" placeholder="十六进制，如 0x0 / 0x100000">` +
        `<label>长度</label><input class="minput" id="rawSize" value="0x100000" placeholder="十六进制字节数，如 0x1000">` +
        `<label>操作</label><select class="msel" id="rawMode"><option value="read"${initialMode === 'write' ? '' : ' selected'}>读取到文件（ro）</option><option value="write"${initialMode === 'write' ? ' selected' : ''}>从文件写入（wo）</option></select>` +
        `<label>文件</label><span class="rawfilerow"><input class="minput" id="rawFile" placeholder="读取 = 保存到…；写入 = 选择源文件"><button class="tchip" id="rawPick" type="button">浏览…</button></span>` +
        `</div>` +
        `<div class="mnote" id="rawCap" style="margin-top:8px">${esc(capLine())}</div>` +
        `<div class="mnote" id="rawErr" style="margin-top:6px;color:#fb7185;white-space:pre-wrap"></div>` +
        `<div class="mnote" style="margin-top:4px">范围 &gt; 16MB 只提示耗时，不阻止；读取 / 写入都由后端再次校验，失败不会落盘 / 写入。</div>`,
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="rawGo">校验并继续</button>', trigger,
        (box) => {
          const sync = () => {
            const write = $('#rawMode', box).value === 'write';
            const unit = $('#rawUnit', box).value || 'USER';
            $('#rawFile', box).placeholder = write ? '选择要写入的源文件' : '读取结果保存到…';
            const cap = unit === 'BOOT_1' ? ('boot1：' + bootCapText('boot1')) : unit === 'BOOT_2' ? ('boot2：' + bootCapText('boot2')) : 'USER 区：不限于 boot 引导区容量（仍受设备实际存储限制）';
            $('#rawCap', box).textContent = '容量提示：' + cap + '。写 boot 区按该容量硬校验（裸写不会被引擎截断）。';
            $('#rawErr', box).textContent = '';
          };
          $('#rawUnit', box).addEventListener('change', sync);
          $('#rawMode', box).addEventListener('change', sync);
          sync();
          $('#rawPick', box).addEventListener('click', async () => {
            const write = $('#rawMode', box).value === 'write';
            const unit = $('#rawUnit', box).value || 'USER';
            const start = (($('#rawStart', box).value || '0x0').trim() || '0x0').replace(/[^0-9a-zA-Z]/g, '');
            const p = write
              ? await Host.pickFile('选择要写入的源文件', '所有文件 (*.*)')
              : await Host.pickSave('保存读取结果到文件', 'raw_' + unit + '_' + start + '.bin', '所有文件 (*.*)');
            if (p) $('#rawFile', box).value = p;
          });
          $('#rawGo', box).addEventListener('click', async () => {
            const vals = rawVals(box);
            $('#rawErr', box).textContent = '';
            const pj = await rpc('rawaddr_plan', vals);
            if (!isOk(pj)) { $('#rawErr', box).textContent = '✗ ' + errText(pj); return; }
            const plan = pj.result || {};
            const write = vals.mode === 'write';
            if (write) {
              let msg = '将按绝对地址写入：\n' + plan.desc + '\n源文件：' + plan.plan.file + '\n';
              if (plan.parttype) msg += '引导区：' + plan.parttype + ' · 容量 ' + plan.capacityText + (plan.capacitySource === 'da' ? '（DA 上报）' : '（默认 4MB 回退）') + '\n';
              msg += '\n绝对地址绕过 GPT 分区保护，起始地址或长度填错、写到错误位置都可能损坏数据甚至变砖。\n\n确定继续？';
              closeDialog();
              confirmDialog('确认按绝对地址写入', msg, '写入', true, () => rawExec(vals, plan), trigger);
            } else if (plan.large) {
              closeDialog();
              confirmDialog('读取范围较大', '读取范围：' + plan.desc + '\n超过 16MB，耗时较长，请耐心等待或缩小范围。\n\n确定继续？', '继续读取', false, () => rawExec(vals, plan), trigger);
            } else {
              closeDialog();
              await rawExec(vals, plan);
            }
          });
        });
    })();
  }
  $('#partRaw').addEventListener('click', (e) => openRawAddrDialog(e.currentTarget));

  function partSelectHtml(id, value) {
    if (!S.parts.length) return `<input class="minput" id="${id}" placeholder="分区名（如 boot_a）；连接后可从列表选" value="${esc(value || '')}">`;
    return `<select class="msel" id="${id}" style="flex:1">${S.parts.map((p) => `<option value="${esc(p.name)}" ${p.name === value ? 'selected' : ''}>${esc(p.name)} · ${esc(p.size)}</option>`).join('')}</select>`;
  }
  async function toolPartPicker(title, okLabel, danger, cb, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    if (!S.parts.length) await loadPartitions(true);
    modal(title, `<div class="mrow"><span>分区</span>${partSelectHtml('dlgTpPart', S.parts.length ? S.parts[0].name : '')}</div>` +
      `<div class="mnote" style="margin-top:8px">${danger ? '⚠ 此操作会写 / 擦设备，确认后再执行。' : '选择分区后执行。'}</div>`,
      `<button class="mbtn ghost" data-close>取消</button><button class="mbtn ${danger ? 'danger' : ''}" id="dlgTpGo">${esc(okLabel)}</button>`, trigger,
      (box) => { $('#dlgTpGo', box).addEventListener('click', async () => {
        const nm = ($('#dlgTpPart', box).value || '').trim();
        if (!nm) { toast('先填 / 选分区'); return; }
        closeDialog(); cb(nm);
      }); });
  }
  const TOOLS = {
    erase(e) {
      toolPartPicker('擦除分区', '擦除', true, (nm) => confirmDialog('确认擦除 ' + nm, '擦除分区 ' + nm + '？\n\n数据不可恢复（这台 DA 的 erase 实测可能报 xread: Wrong length）。', '擦除', true,
        () => doPartOp('erase', nm, ''), e.currentTarget), e.currentTarget);
    },
    factory(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('恢复出厂设置', '<div class="mnote" style="white-space:pre-wrap;line-height:1.8">本来要 e userdata + metadata；本机 DA 不支持 erase（会回 xread: Wrong length）。\n\n请进 Recovery 清除数据：\n关机 → 按住 电源键 + 音量下 约 5 秒 → 清除数据 → 格式化数据分区 → 输入验证码。</div>',
        '<button class="mbtn ghost" data-close>知道了</button><button class="mbtn danger" id="dlgFacTry">仍要尝试 e userdata</button>', e.currentTarget,
        (box) => { $('#dlgFacTry', box).addEventListener('click', async () => { closeDialog(); await runToolCmd('e userdata', ['e', 'userdata'], false, '', e.currentTarget); }); });
    },
    restart(e) {
      toolConfirm('重启设备', 'DA 复位并重启手机（reset）。设备会断开当前会话，继续？', false, () => doRestart('system', '重启设备'), e.currentTarget);
    },
    slot(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('A/B 槽位（misc 0x800）',
        '<div class="mnote" style="line-height:1.8">读 misc → 把 0x800 的 slot_suffix 写成 <b>_a</b> / <b>_b</b> → 写回 misc。改的是当前活动槽；写错可能开不了机。</div>' +
        '<div class="mrow"><span>目标槽</span><select class="msel" id="dlgSlSlot" style="flex:1"><option value="a">_a（slot A）</option><option value="b">_b（slot B）</option></select></div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgSlGo">写入 slot</button>', e.currentTarget,
        (box) => { $('#dlgSlGo', box).addEventListener('click', async () => {
          const slot = $('#dlgSlSlot', box).value; closeDialog();
          confirmDialog('确认切换 A/B 槽位', '将读 misc → 写 0x800 = _' + slot + ' → 写回 misc。\n改活动槽会改变下次启动的系统槽。确定？', '写入 _' + slot, true, async () => {
            busyBegin({ title: '正在切换 A/B 槽位…', text: 'misc 0x800 → _' + slot }); Log.local('[slot] → _' + slot);
            const j = await rpc('set_slot', { slot });
            const r = (j && j.result) || {};
            if (isOk(j)) { toast('✓ 已写 misc 0x800 → _' + slot, 2600); busyEnd(true); Log.local('[slot] ✓ _' + slot); }
            else { busyEnd(false); alertDialog('切换槽位失败', errText(j), e.currentTarget); }
          }, e.currentTarget);
        }); });
    },
    vbmeta(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('vbmeta 修补', '<div class="mnote" style="line-height:1.8">读 / 改 vbmeta 的 verity 标志位（da vbmeta &lt;mode&gt;）。</div>' +
        '<div class="mrow"><span>模式</span><select class="msel" id="dlgVbMode" style="flex:1"><option value="0">0 · locked</option><option value="1">1 · disable_verity</option><option value="2">2 · disable_verification</option><option value="3">3 · disable verity+verification</option></select></div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgVbGo">修补</button>', e.currentTarget,
        (box) => { $('#dlgVbGo', box).addEventListener('click', () => { const m = $('#dlgVbMode', box).value; const t = e.currentTarget; closeDialog();
          confirmDialog('确认 vbmeta 修补', '将把 vbmeta 修补为模式 ' + m + '（改 verity 标志）。确定？', '修补', true, () => runToolCmd('vbmeta 修补 ' + m, ['da', 'vbmeta', m], false, '', t), t); }); });
    },
    frp(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      confirmDialog('清除 FRP', 'e frp —— 同 erase，这台 DA 会失败（xread: Wrong length）。确定尝试？', '清除', true,
        () => runToolCmd('清除 FRP', ['e', 'frp'], false, '', e.currentTarget), e.currentTarget);
    },
    bl(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('BL 解锁 / 上锁', '<div class="mnote" style="line-height:1.8">改 seccfg 的解锁位（da seccfg unlock / lock）。改 seccfg 有变砖风险，确认后才写。</div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn danger" id="dlgBlUnlock">解锁 BL</button><button class="mbtn danger" id="dlgBlLock">上锁 BL</button>', e.currentTarget,
        (box) => {
          $('#dlgBlUnlock', box).addEventListener('click', () => { closeDialog(); confirmDialog('确认解锁 BL', 'da seccfg unlock —— 改 seccfg 有变砖风险，确定？', '解锁', true, () => runToolCmd('BL 解锁', ['da', 'seccfg', 'unlock'], false, '', e.currentTarget), e.currentTarget); });
          $('#dlgBlLock', box).addEventListener('click', () => { closeDialog(); confirmDialog('确认上锁 BL', 'da seccfg lock —— 改 seccfg 有变砖风险，确定？', '上锁', true, () => runToolCmd('BL 上锁', ['da', 'seccfg', 'lock'], false, '', e.currentTarget), e.currentTarget); });
        });
    },
    rpmb(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('RPMB 读 / 写 / 擦', '<div class="mnote" style="line-height:1.8">走 RPMB 分区（安全存储）：da rpmb r / w / e。写 / 擦有风险，确认后才执行。</div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn ghost" id="dlgRpmbR">读取 → 文件</button><button class="mbtn danger" id="dlgRpmbW">写入 ← 文件</button><button class="mbtn danger" id="dlgRpmbE">擦除</button>', e.currentTarget,
        (box) => {
          $('#dlgRpmbR', box).addEventListener('click', async () => { closeDialog(); const f = await Host.pickSave('保存 RPMB 到文件', 'rpmb.bin'); if (!f) return; await runToolCmd('RPMB 读取', ['da', 'rpmb', 'r', f], false, '', e.currentTarget); });
          $('#dlgRpmbW', box).addEventListener('click', async () => { closeDialog(); const f = await Host.pickFile('选择要写入 RPMB 的文件', '所有文件 (*.*)'); if (!f) return; confirmDialog('确认写入 RPMB', '将写 RPMB（安全存储）：\n' + f + '\n确定？', '写入', true, () => runToolCmd('RPMB 写入', ['da', 'rpmb', 'w', f], false, '', e.currentTarget), e.currentTarget); });
          $('#dlgRpmbE', box).addEventListener('click', () => { closeDialog(); confirmDialog('确认擦除 RPMB', '擦除 RPMB（安全存储）？不可恢复！', '擦除', true, () => runToolCmd('RPMB 擦除', ['da', 'rpmb', 'e'], false, '', e.currentTarget), e.currentTarget); });
        });
    },
    preloader(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('Preloader 读 / 写 / 擦', '<div class="mnote" style="line-height:1.8">r / w / e preloader。实测只读可用；写 / 擦 preloader 写错会变砖！</div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn ghost" id="dlgPlR">读取 → 文件</button><button class="mbtn danger" id="dlgPlW">写入 ← 文件</button><button class="mbtn danger" id="dlgPlE">擦除</button>', e.currentTarget,
        (box) => {
          $('#dlgPlR', box).addEventListener('click', async () => { closeDialog(); const f = await Host.pickSave('保存 Preloader 到文件', 'preloader.bin'); if (!f) return; await runToolCmd('Preloader 读取', ['r', 'preloader', f], false, '', e.currentTarget); });
          $('#dlgPlW', box).addEventListener('click', async () => { closeDialog(); const f = await Host.pickFile('选择 Preloader 镜像', '镜像 (*.img *.bin);;所有文件 (*.*)'); if (!f) return; confirmDialog('确认写入 Preloader', '写 preloader 写错会变砖！\n' + f + '\n确定？', '写入', true, () => runToolCmd('Preloader 写入', ['w', 'preloader', f], false, '', e.currentTarget), e.currentTarget); });
          $('#dlgPlE', box).addEventListener('click', () => { closeDialog(); confirmDialog('确认擦除 Preloader', '擦除 preloader 会变砖！确定？', '擦除', true, () => runToolCmd('Preloader 擦除', ['e', 'preloader'], false, '', e.currentTarget), e.currentTarget); });
        });
    },
    brom(e) { toolConfirm('导出 BROM', '把 BROM 区读出来存文件（da dumpbrom）。继续？', false, () => runToolCmd('导出 BROM', ['da', 'dumpbrom'], false, '', e.currentTarget), e.currentTarget); },
    keys(e) { toolConfirm('生成密钥', 'da generatekeys —— 生成 RSA / AES 密钥。继续？', false, () => runToolCmd('生成密钥', ['da', 'generatekeys'], false, '', e.currentTarget), e.currentTarget); },
    address(e) {
      openRawAddrDialog(e.currentTarget);
    },
    poke(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      modal('内存读写 da poke / peek',
        '<div class="mrow"><span>地址</span><input class="minput" id="dlgPkAddr" value="0x0" style="width:150px"></div>' +
        '<div class="mrow"><span>长度</span><input class="minput" id="dlgPkLen" value="0x100" style="width:150px"></div>' +
        '<div class="mrow"><span>数据（hex）</span><input class="minput" id="dlgPkData" placeholder="写内存用：如 00112233" style="flex:1"></div>' +
        fileRow('dlgPkFile', '文件', '', 'peek 读 → 保存到文件', '所有文件 (*.*)', '选择保存文件') +
        '<div class="mnote" style="margin-top:8px">peek 读内存 → 保存文件；poke 把 hex 数据写到地址（调试用，危险）。</div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgPkRead">peek 读</button><button class="mbtn danger" id="dlgPkWrite">poke 写</button>', e.currentTarget,
        (box) => {
          $('#dlgPkRead', box).addEventListener('click', async () => {
            const addr = ($('#dlgPkAddr', box).value || '').trim(), len = ($('#dlgPkLen', box).value || '').trim();
            let f = ($('#dlgPkFile', box).value || '').trim();
            if (!f) { f = await Host.pickSave('保存内存数据', 'peek_' + addr + '.bin'); if (!f) return; }
            closeDialog(); await runToolCmd('da peek ' + addr, ['da', 'peek', addr, len, '--filename', f], false, '', e.currentTarget);
          });
          $('#dlgPkWrite', box).addEventListener('click', async () => {
            const addr = ($('#dlgPkAddr', box).value || '').trim(), data = ($('#dlgPkData', box).value || '').trim();
            if (!data) { toast('先填 hex 数据'); return; }
            closeDialog(); confirmDialog('确认 poke 写内存', 'da poke ' + addr + ' ' + data + '\n\n写 DA 内存，调试用，危险。确定？', '写入', true, () => runToolCmd('da poke ' + addr, ['da', 'poke', addr, data], false, '', e.currentTarget), e.currentTarget);
          });
        });
    },
    superout(e) {
      modal('super 解包', fileRow('dlgSoImg', 'super.img', SUP.img, 'super.img / super.bin', 'super 镜像 (super*);;所有文件 (*.*)', '选择 super 镜像') + dirRow('dlgSoOut', '输出目录', SUP.out, '解包出逻辑分区 .img'),
        '<div class="mnote" style="margin-top:8px">读 LP metadata → 按 extent 把逻辑分区读出来（纯本地，不碰设备）。</div>',
        '<button class="mbtn ghost" data-close>取消</button><button class="mbtn" id="dlgSoGo">解包</button>', e.currentTarget,
        (box) => { $('#dlgSoGo', box).addEventListener('click', async () => {
          let img = ($('#dlgSoImg', box).value || '').trim(), out = ($('#dlgSoOut', box).value || '').trim();
          if (!img) { img = await Host.pickFile('选择 super 镜像', 'super 镜像 (super*);;所有文件 (*.*)'); if (!img) return; }
          if (!out) { out = await Host.pickFolder('选择解包输出目录'); if (!out) return; }
          closeDialog(); SUP.img = img; SUP.out = out;
          busyBegin({ title: '正在解包 super…', text: img }); Log.local('[super_extract] ' + img + ' → ' + out);
          const j = await rpc('super_extract', { path: img, outdir: out });
          const r = (j && j.result) || {};
          busyEnd(isOk(j));
          if (isOk(j)) { supRes('✓ 已解出 ' + ((r.files || []).length) + ' 个逻辑分区镜像 → ' + (r.out || out), true, '#supRes'); toast('✓ super 解包完成'); }
          else { supRes('✗ super 解包失败：' + errText(j), false, '#supRes'); alertDialog('super 解包失败', errText(j), e.currentTarget); }
        }); });
    },
    superpack(e) {
      select('super');
      setTimeout(() => toast('在 super 页：选 super_def.json → 开始合成', 2600), 420);
    },
    printgpt(e) {
      if (!S.connected) { toast('请先连接设备'); return; }
      select('parts');
      setTimeout(() => loadPartitions(false), 400);
    },
  };
  $('#toolList').addEventListener('click', (e) => {
    const row = e.target.closest('[data-tool]'); if (!row) return;
    const fn = TOOLS[row.dataset.tool];
    if (fn) fn(e);
  });
  $('#toolList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const row = e.target.closest('[data-tool]'); if (!row) return;
    e.preventDefault(); row.click();
  });

  /* ── fix 27：工具 16 项全部自检 + 4 项增强功能（本工具独有） ── */
  async function toolsCheck(run) {
    if (run) Log.local('[tools_check] 16 项工具全部自检…');
    let j; try { j = await rpc('tools_check', {}); } catch (e) { j = { ok: false, error: String(e) }; }
    const r = (j && j.result) || {};
    if (!isOk(j) || !r.items) { toast('工具自检失败：' + errText(j), 2600); return; }
    r.items.forEach((it) => {
      const card = document.querySelector('#toolList .toolcard[data-tool="' + it.key + '"]');
      if (!card) return;
      let b = card.querySelector('.tc-check');
      if (!b) { b = document.createElement('span'); b.className = 'tc-check'; card.querySelector('.tc-top').appendChild(b); }
      b.textContent = it.state === 'ready' ? '✓ 就绪' : (it.state === 'need_connection' ? '◌ 需连接' : '✗ 不可用');
      b.dataset.state = it.state; b.title = it.hint || '';
      card.dataset.check = it.state;
    });
    const sum = '自检 ' + r.total + ' 项：✓ 就绪 ' + r.ready + ' · ◌ 需连接 ' + r.needConnect + ' · ✗ 不可用 ' + r.unavailable
      + ' · helper ' + (r.helpers ? Object.keys(r.helpers).filter((k) => r.helpers[k]).join('/') : '—');
    const sm = $('#toolCheckSum'); if (sm) sm.textContent = sum;
    S._toolChecked = true;
    Log.local('[tools_check] ' + sum);
    if (run) toast(sum, 2800);
  }
  $('#toolCheckAll').addEventListener('click', () => toolsCheck(true));

  async function extraRun(kind) {
    const set = (id, txt, cls) => { const el = $('#' + id); if (el) { el.textContent = txt; el.className = 'xstat ' + (cls || ''); } };
    const toastE = (msg) => toast(msg, 2400);
    if (kind === 'pkg') {
      const d = await Host.pickFolder('选择固件包 / images 目录', S.bkDir || '');
      if (!d) return;
      set('exPkgStat', '体检中…');
      const j = await rpc('pkg_inspect', { dir: d });
      const r = (j && j.result) || {};
      if (!isOk(j)) { set('exPkgStat', '✗ ' + (r.error || errText(j)), 'bad'); return; }
      const txt = '图像 ' + r.count + ' 个 · 总 ' + fmtSize(r.total || 0) + ' · sparse ' + r.sparseCount + ' 个\nscatter: ' + (r.scatter || '未找到') + ' · super_def: ' + (r.superDef || '无') + ' · ZIP ' + (r.zips || []).length;
      set('exPkgStat', txt, r.count ? 'ok' : 'bad'); toastE('固件包体检：' + r.count + ' 个镜像');
      Log.local('[pkg_inspect] ' + r.count + ' 镜像 · sparse ' + r.sparseCount + ' · ' + (r.scatter || '无 scatter'));
    } else if (kind === 'diff') {
      const d = await Host.pickFolder('选择备份目录（含 manifest.json）', S.bkDir || '');
      if (!d) return;
      set('exDiffStat', '对比中…');
      const j = await rpc('backup_diff', { dir: d });
      const r = (j && j.result) || {};
      if (!isOk(j)) { set('exDiffStat', '✗ ' + (r.error || errText(j)), 'bad'); return; }
      if (!r.connected) { set('exDiffStat', '⚠ 未连接设备 —— 只读到备份 ' + r.backupCount + ' 个分区；连上设备后再跑可对比设备 GPT', 'bad'); return; }
      const txt = '备份 ' + r.backupCount + ' 个 · 设备 ' + r.deviceCount + ' 个\n设备多出 ' + r.extra.length + ' · 备份缺少 ' + r.missing.length + ' · 大小不同 ' + r.sizeDiff.length
        + (r.extra.length ? '\n设备多出：' + r.extra.slice(0, 8).join('、') : '') + (r.missing.length ? '\n备份缺少：' + r.missing.slice(0, 8).join('、') : '');
      set('exDiffStat', txt, r.same ? 'ok' : 'bad'); toastE(r.same ? '备份与设备一致 ✓' : '发现差异，见卡片');
      Log.local('[backup_diff] ' + (r.same ? '一致 ✓' : ('多出 ' + r.extra.length + ' 缺少 ' + r.missing.length + ' 大小变 ' + r.sizeDiff.length)));
    } else if (kind === 'hash') {
      const f = await Host.pickFile('选择要算 SHA256 的文件', '所有文件 (*.*)');
      if (!f) return;
      set('exHashStat', '计算中…');
      const j = await rpc('hash_file', { path: f });
      const r = (j && j.result) || {};
      if (!isOk(j)) { set('exHashStat', '✗ ' + (r.error || errText(j)), 'bad'); return; }
      const txt = '大小 ' + fmtSize(r.size || 0) + '\nSHA256: ' + r.sha256;
      set('exHashStat', txt, 'ok'); toastE('SHA256 已算出');
      Log.local('[hash_file] ' + (r.sha256 || '') + '  ' + f);
    } else if (kind === 'slot') {
      if (!S.connected) { set('exSlotStat', '⚠ 先连接设备再检测激活槽', 'bad'); toast('请先连接设备'); return; }
      set('exSlotStat', '检测中…');
      const j = await rpc('slot_detect', {});
      const r = (j && j.result) || {};
      if (!isOk(j)) { set('exSlotStat', '✗ ' + (r.error || errText(j)), 'bad'); return; }
      if (r.detected) { set('exSlotStat', '当前激活槽：' + String(r.slot).toUpperCase() + '（来源 ' + r.source + '）', 'ok'); toastE('当前激活槽：' + String(r.slot).toUpperCase()); }
      else { set('exSlotStat', '未检测到 A/B 槽标志（' + (r.note || '') + '）', 'bad'); }
      Log.local('[slot_detect] ' + (r.note || ''));
    }
  }
  $('#extraList').addEventListener('click', (e) => { const c = e.target.closest('[data-x]'); if (c) extraRun(c.dataset.x); });
  $('#extraList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const c = e.target.closest('[data-x]'); if (!c) return;
    e.preventDefault(); extraRun(c.dataset.x);
  });
  $('#restartSeg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-restart]'); if (!b) return;
    doRestart(b.dataset.restart, b.dataset.restart, e.currentTarget);
  });
  $('#diagSeg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-diag]'); if (!b) return;
    const d = b.dataset.diag;
    if (d === 'detect') { detectModes(b); return; }
    const argv = d === 'crash' ? ['crash'] : [d];
    runToolCmd(d, argv, false, '', b);
  });
  async function doRestart(target, label, trigger) {
    if (!S.connected) { toast('请先连接设备'); return; }
    confirmDialog('确认重启', '重启目标：' + label + '\n\n设备会断开当前会话，继续？', '重启', false, async () => {
      busyBegin({ title: '正在重启设备…', text: '目标：' + label + ' · 等待复位确认或设备掉线' });
      Log.local('[restart] ' + target);
      const j = await rpc('restart', { target });
      const r = (j && j.result) || {};
      const ok = isOk(j) && r.rebooted !== false;
      const why = r.verdict || '';
      const probe = r.probe || {};
      const ports = (probe.detached && probe.beforeCount != null && probe.afterCount != null)
        ? (' · 端口 ' + probe.beforeCount + '→' + probe.afterCount) : '';
      if (r.text && r.evidence !== 'device-detached') {
        const tx = String(r.text).split('\n').filter((l) => l.trim() !== '@@DSH_RESET_SENT@@').join('\n').trim();
        if (tx) Log.local(tx.slice(-2000));
      }
      if (r.evidence === 'device-detached' && r.detail) {
        Log.local('[restart] 引擎读应答中断（设备已掉线，属正常）：' + r.detail);
      }
      busyEnd(ok);
      if (ok) {
        // 设备重启/切模式后会话已失效（后端也把会话清了）→ UI 回到未连接
        markDisconnected();
        toast('✓ ' + label + '：' + (why || '设备已重启') + ' · 会话已释放，请重新连接', 3800);
        Log.local('[restart] ✓ ' + target + ' · 证据=' + (r.evidence || 'ok')
          + (why ? ' · ' + why : '') + ports + ' → 会话已释放');
      } else {
        toast('✗ 重启未确认：' + errText(j), 3600);
        Log.local('[restart] ✗ ' + target + ' · ' + errText(j));
      }
    }, trigger);
  }
  // 命令行参数切分：支持 "带 空格 的路径" / '单引号'（和 shlex 基本一致）
  function splitArgs(s) {
    const out = []; let cur = '', q = null;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (q) { if (c === q) q = null; else cur += c; }
      else if (c === '"' || c === "'") q = c;
      else if (/\s/.test(c)) { if (cur) { out.push(cur); cur = ''; } }
      else cur += c;
    }
    if (cur) out.push(cur);
    return out;
  }
  $('#cmdRun').addEventListener('click', async () => {
    if (!S.connected) { toast('请先连接设备'); return; }
    const s = ($('#cmdInput').value || '').trim();
    if (!s) return;
    const argv = splitArgs(s);
    Log.local('[cmd] ' + s);
    busyBegin({ title: '正在执行命令…', text: argv.join(' ') });
    const j = await rpc('cmd', { argv });
    const r = (j && j.result) || {};
    if (r.text) Log.local(String(r.text).slice(-60000));
    Log.local('[cmd] rc=' + (r.rc != null ? r.rc : '?'));
    const ok = isOk(j);
    busyEnd(ok);
    toast(ok ? '命令完成 rc=' + (r.rc != null ? r.rc : 0) : '命令失败：' + errText(j), 2200);
  });

  /* ───────────────────────────── catalog (功能大全) ───────────────────────────── */
  function catFiltered() {
    const d = S.cat.data; if (!d) return [];
    const q = S.cat.q.trim().toLowerCase();
    return (d.features || []).filter((f) => {
      if (S.cat.cat && f.cat !== S.cat.cat) return false;
      if (!q) return true;
      const hay = [f.title, f.one, f.what, f.when, f.risk, f.tag].join(' ').toLowerCase();
      return hay.includes(q);
    });
  }
  function renderCatList() {
    const d = S.cat.data; if (!d) return;
    const list = catFiltered();
    const el = $('#catList');
    if (!list.length) {
      el.innerHTML = '<div class="catempty">没有匹配的功能。试试别的关键词 / 分类。</div>';
      $('#catDetail').innerHTML = '<div class="catempty">没有匹配的功能。</div>';
      S.cat.sel = -1;
    } else {
      if (S.cat.sel < 0 || !list.some((f) => d.features.indexOf(f) === S.cat.sel)) S.cat.sel = d.features.indexOf(list[0]);
      el.innerHTML = list.map((f) => `<button class="catitem ${d.features.indexOf(f) === S.cat.sel ? 'on' : ''}" data-catidx="${d.features.indexOf(f)}"><span class="ctag">${esc(f.tag || f.cat || '')}</span>${esc(f.title || '')}</button>`).join('');
      showCatDetail(S.cat.sel, true);
    }
    $('#catCount').textContent = '显示 ' + list.length + ' / ' + (d.features || []).length + ' 条';
    $('#catSub').textContent = (d.features || []).length + ' 条 · ' + ((d.categories || []).length) + ' 个分类';
  }
  function showCatDetail(idx, keepScroll) {
    const d = S.cat.data; if (!d) return;
    const f = (d.features || [])[idx];
    if (!f) return;
    const el = $('#catDetail');
    const steps = (f.steps || []).map((s) => `<li><b>${esc(s.title || '')}</b> — ${esc(s.detail || '')}</li>`).join('');
    el.innerHTML = `<h2>${esc(f.title || '')}</h2><div class="ctagline">[${esc(f.tag || '')}] · ${esc(f.one || '')}</div>` +
      `<h4>这是什么</h4><div>${esc(f.what || '')}</div>` +
      `<h4>什么时候用</h4><div>${esc(f.when || '')}</div>` +
      (f.risk ? `<h4>要注意</h4><div>${esc(f.risk)}</div>` : '') +
      (steps ? `<h4>步骤</h4><ol>${steps}</ol>` : '');
    if (!keepScroll) el.scrollTop = 0;
    $$('.catitem', $('#catList')).forEach((b) => b.classList.toggle('on', Number(b.dataset.catidx) === idx));
  }
  async function loadCatalog(force) {
    if (S.cat.data && !force) { renderCatList(); return; }
    const j = await rpc('catalog');
    if (!isOk(j)) { $('#catList').innerHTML = '<div class="catempty">加载失败：' + esc(errText(j)) + '</div>'; toast('加载功能大全失败：' + errText(j)); return; }
    const d = j.result;
    S.cat.data = d;
    const cats = [{ id: '', label: '全部' }].concat((d.categories || []).map((c) => ({ id: c.id, label: c.label })));
    $('#catCats').innerHTML = cats.map((c) => `<button class="tchip ${S.cat.cat === c.id ? 'on' : ''}" data-cat="${esc(c.id)}">${esc(c.label)}</button>`).join('');
    renderCatList();
  }
  $('#catCats').addEventListener('click', (e) => {
    const b = e.target.closest('[data-cat]'); if (!b) return;
    S.cat.cat = b.dataset.cat; S.cat.sel = -1;
    $$('#catCats .tchip').forEach((x) => x.classList.toggle('on', x === b));
    renderCatList();
  });
  $('#catSearch').addEventListener('input', (e) => { S.cat.q = e.target.value || ''; S.cat.sel = -1; renderCatList(); });
  $('#catList').addEventListener('click', (e) => {
    const b = e.target.closest('[data-catidx]'); if (!b) return;
    S.cat.sel = Number(b.dataset.catidx);
    showCatDetail(S.cat.sel);
  });

  /* ───────────────────────────── settings ───────────────────────────── */
  $('#themeBtn').addEventListener('click', toggleTheme);
  $('#themeBtn2').addEventListener('click', toggleTheme);
  $('#setThemeDark').addEventListener('click', () => { applyTheme(false); saveSettings({ theme: 'dark' }); toast('已切换：深空 · 液态玻璃'); });
  $$('#perfSeg [data-perfmode]').forEach((b) => b.addEventListener('click', () => setPerfMode(b.dataset.perfmode)));
  $('#setThemeLight').addEventListener('click', () => { applyTheme(true); saveSettings({ theme: 'light' }); toast('已切换：浅色 · 液态玻璃'); });
  $('#setMode17').addEventListener('click', () => { S.selMode = 'C17'; applyModeUI(); saveSettings({ mode: 'C17' }); $('#setModeStatus').textContent = '默认连接模式：C17（跳过 GET_ME_ID）'; toast('默认模式：C17'); });
  $('#setMode16').addEventListener('click', () => { S.selMode = 'C16'; applyModeUI(); saveSettings({ mode: 'C16' }); $('#setModeStatus').textContent = '默认连接模式：C16（若卡 MEID 会自动回退 C17）'; toast('默认模式：C16'); });
  $('#setRescan').addEventListener('click', () => doScan(true));
  $('#setSelfcheck').addEventListener('click', () => doSelfCheck(true));
  $('#setOpenData').addEventListener('click', async () => {
    const data = S.health && S.health.data;
    if (!data) { toast('数据目录未知（后端 /api/health 没返回 data）'); return; }
    const r = await Host.openPath(data);
    if (r && r.error) toast('打开失败：' + r.error);
    else if (!Host.webview && !window.__mtkdlHostMock) toast(data);
  });

  /* ───────────────────────────── app update (settings) ───────────────────────────── */
  let _updBusy = false;
  function updDefaultSource() {
    return (S.health && S.health.update_source_default) || 'https://github.com/kazaf080726/MTK9400-Pro';
  }
  function updStatus(text, tone) {
    const el = $('#updStatus'); if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('ok', tone === 'ok');
    el.classList.toggle('bad', tone === 'bad');
  }
  function updSetBusy(busy) {
    _updBusy = !!busy;
    ['#updCheck', '#updReset', '#updSource'].forEach((sel) => {
      const el = $(sel); if (!el) return;
      el.disabled = !!busy;
      el.style.opacity = busy ? '.6' : '';
    });
    const b = $('#updCheck'); if (b) b.textContent = busy ? '正在检查 / 更新…' : '检查更新';
  }
  function updSaveSource() {
    const src = (($('#updSource') && $('#updSource').value) || '').trim();
    saveSettings({ updateSource: src });
    return src;
  }
  async function checkForUpdates(trigger) {
    if (_updBusy) return;
    const src = updSaveSource();
    updSetBusy(true);
    updStatus('正在检查更新…');
    let j;
    try { j = await rpc('update_check', { source: src }); }
    catch (e) { j = { ok: false, error: String(e) }; }
    updSetBusy(false);
    if (!isOk(j)) {
      const msg = errText(j) || '检查更新失败';
      updStatus('检查更新失败：' + msg, 'bad');
      alertDialog('检查更新失败', msg, trigger);
      return;
    }
    const r = j.result || {};
    const cur = r.current || ((S.health && S.health.version) || '');
    if (!r.available) {
      updStatus('已是最新版本：v' + cur, 'ok');
      toast('已是最新版本：v' + cur, 2800);
      return;
    }
    updStatus('发现新版本 v' + r.latest + '（当前 v' + cur + '）', 'ok');
    showUpdateConfirm(r, trigger);
  }
  function showUpdateConfirm(r, trigger) {
    const cur = r.current || ((S.health && S.health.version) || '');
    const notes = ((r.release && r.release.notes) || '').trim();
    const size = (r.asset && Number(r.asset.size)) ? (' · 安装包 ' + (Number(r.asset.size) / 1048576).toFixed(1) + ' MB') : '';
    const notesHtml = notes ? `<div class="updnotes"><b>更新说明</b><div>${esc(notes.slice(0, 2400)).replace(/\n/g, '<br>')}</div></div>` : '';
    const body = `<div class="updmodal">
      <div class="updvers"><span>当前版本 <b>v${esc(cur)}</b></span><i>→</i><span class="updnew">新版本 <b>v${esc(r.latest)}</b></span></div>
      <div class="mnote">发现新版本 <b>v${esc(r.latest)}</b>${esc(size)}。是否立即更新？</div>
      ${notesHtml}
      <div class="updwarn"><b>更新说明</b><span>选择「是」后：退出全部程序与引擎 → 只保留后台更新进程 → 覆盖旧程序文件 → 校验版本与文件 SHA256 → 确认没问题后自动重新打开。<br>_data 中的设置、备份与解包产物会保留。</span></div>
      <div class="updsrcview muted">更新源：${esc(r.source || '')}</div>
    </div>`;
    modal('发现新版本 v' + r.latest, body,
      '<button class="mbtn ghost" id="updNo" type="button">否</button><button class="mbtn" id="updYes" type="button">是</button>', trigger,
      (box) => {
        $('#updNo', box).addEventListener('click', () => {
          closeDialog();
          updStatus('已取消更新（发现新版本 v' + r.latest + '）');
          toast('已取消更新');
        });
        $('#updYes', box).addEventListener('click', () => { closeDialog(); runUpdateApply(r, trigger); });
      });
  }
  async function runUpdateApply(r, trigger) {
    if (_updBusy) return;
    if (!Host.webview && typeof window.__mtkdlHostMock !== 'function') {
      updStatus('当前是浏览器网页版，只能检查更新；请在桌面应用内执行更新', 'bad');
      toast('请在桌面应用内执行更新', 3200);
      return;
    }
    updSetBusy(true);
    updStatus('正在下载并校验更新包 v' + r.latest + '…');
    opOpen('正在更新 MTKPreloader Tools…', '正在下载 v' + r.latest + ' 安装包…', 'update');
    let j;
    try { j = await rpc('update_download', { source: r.source || (($('#updSource') && $('#updSource').value) || '').trim() }); }
    catch (e) { j = { ok: false, error: String(e) }; }
    if (!isOk(j)) {
      opClose(); updSetBusy(false);
      const msg = errText(j) || '下载失败';
      updStatus('更新失败：' + msg, 'bad');
      alertDialog('更新失败', msg + '\n\n本次未改动任何程序文件，可稍后重试或更换更新源。', trigger);
      return;
    }
    const d = j.result || {};
    if (!d.setup_path) {
      opClose(); updSetBusy(false);
      updStatus('更新失败：后端未返回安装包路径', 'bad');
      alertDialog('更新失败', '后端未返回安装包路径', trigger);
      return;
    }
    opSet({ text: '下载与 SHA256 校验完成，正在退出所有程序并转入后台更新…', meta: 'Setup · v' + (d.version || r.latest) });
    updStatus('校验通过，正在转入后台更新…');
    let h;
    try { h = await Host.updateApply(d.setup_path, d.version || r.latest); }
    catch (e) { h = { ok: false, error: String(e) }; }
    if (!h || !h.ok) {
      opClose(); updSetBusy(false);
      const msg = (h && h.error) || '无法启动后台更新进程';
      updStatus('更新失败：' + msg, 'bad');
      alertDialog('无法启动更新', msg, trigger);
      return;
    }
    opSet({ text: '后台更新进程已启动；窗口会自动关闭，更新校验通过后自动重新打开…' });
    updStatus('后台更新中…完成后自动重新打开', 'ok');
    setTimeout(() => {
      if (_updBusy) {
        _updBusy = false; updSetBusy(false); opClose();
        updStatus('后台更新已启动（窗口未能自动关闭，请手动关闭程序并等待更新完成）', 'ok');
      }
    }, 20000);
  }
  $('#updCheck').addEventListener('click', () => checkForUpdates($('#updCheck')));
  $('#updReset').addEventListener('click', () => {
    if (_updBusy) return;
    const d = updDefaultSource();
    const inp = $('#updSource'); if (inp) inp.value = d;
    saveSettings({ updateSource: d });
    updStatus('已恢复默认更新源', 'ok');
    toast('已恢复默认更新源');
  });
  $('#updSource').addEventListener('change', () => updSaveSource());
  $('#updSource').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !_updBusy) { e.preventDefault(); checkForUpdates($('#updCheck')); } });

  /* ───────────────────────────── connect page dialogs ───────────────────────────── */
  $('#viaSeg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-via]'); if (!b) return;
    S.selVia = b.dataset.via; applyModeUI(); saveSettings({ via: S.selVia });
  });
  $('#modeSeg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-mode]'); if (!b) return;
    S.selMode = b.dataset.mode; applyModeUI(); saveSettings({ mode: S.selMode });
  });
  $('#toSeg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-to]'); if (!b) return;
    S.selTimeout = Number(b.dataset.to) || 120; applyModeUI(); saveSettings({ timeout: S.selTimeout });
    toast('连接总超时：' + S.selTimeout + ' 秒（自动引导每轮 7 秒握手 + 状态重检）', 2200);
  });
  $('#cPortSel').addEventListener('change', (e) => {
    S.selPort = e.target.value || '';
    applyModeUI(); doScan(false);
    saveSettings({ port: S.selPort });
    toast(S.selPort === 'auto' ? '端口：自动（USB → COM 都试）'
      : (S.selPort ? ('端口：' + S.selPort + '（COM 口）') : '端口：仅 USB · WinUSB'), 1800);
  });
  $('#cDaSel').addEventListener('change', (e) => { S.selDa = e.target.value; applyModeUI(); Log.local('[opt] DA=' + baseName(S.selDa)); });
  $('#cAuthSel').addEventListener('change', (e) => { S.selAuth = e.target.value; applyModeUI(); Log.local('[opt] Auth=' + baseName(S.selAuth)); });
  $('#cPreSel').addEventListener('change', (e) => { S.selPre = e.target.value; applyModeUI(); Log.local('[opt] Preloader=' + (baseName(S.selPre) || '默认')); });
  $('#cReset').addEventListener('click', () => {
    const d = (S.options && S.options.defaults) || {};
    S.selVia = d.via || 'preloader'; S.selMode = d.mode || 'C17';
    S.selDa = d.da || ''; S.selAuth = d.auth || ''; S.selPre = d.preloader || '';
    S.selPort = 'auto'; S.selTimeout = 120;
    applyModeUI(); doScan(false);
    saveSettings({ via: S.selVia, mode: S.selMode, timeout: 120, port: 'auto' });
    toast('连接设置已恢复默认', 1800);
  });
  $('#btnScan').addEventListener('click', () => doScan(true));
  /* ── Fastboot / ADB 检测 → 弹窗确认是否重启（教程同 Fastboot 引导） ── */
  const REBOOT_TUTORIAL = [
    '① 点「重启」→ 普通重启：ADB 发 adb reboot，Fastboot 发 fastboot reboot（不是 EDL 命令）。',
    '② 手机黑屏了（可能震动）→ 不管有没有震动：看到黑屏、或最多等 5 秒，就立刻同时按住「音量上 + 音量下」（或「音量上 + 音量下 + 电源键」）别松手，直到电脑认出 MTK 设备（Preloader / BROM）。',
    '③ 重启后立刻自动握手（每轮 7 秒；总时长 = 「超时」设置，默认 120 秒）：黑屏/5 秒按住音量上下键，认出 MTK 设备就自动接上；若回到系统，会再弹这个窗 → 再点「重启」重试。',
    '④ 没进：长按电源键 10 秒关机 → 不按键插 USB = Preloader；按住音量键 = BROM。别留在 Fastboot 里刷。',
  ].join('\n');
  function rebootTutorialHtml() {
    return '<div class="mhr"></div><div class="msec">教程</div>' +
      `<div class="mnote" style="white-space:pre-wrap;line-height:1.9">${esc(REBOOT_TUTORIAL)}</div>`;
  }

  /* ── 自动引导（重启之后）：立即握手 → 7 秒没设备就重新看手机在哪 ──
     ADB（回到系统）→ 弹窗确认重启；Fastboot → 直接 fastboot reboot 并提示；都没有 → 继续下一轮 7 秒握手。 */
  function stopGuide() {
    S._guideActive = false;
    if (S._guideTimer) { clearTimeout(S._guideTimer); S._guideTimer = 0; }
    try { setConnectedUI(); } catch (e) {}       // 别留下“停止引导”的残留状态
  }
  function guideGiveUp() {
    stopGuide(); connDlgClose();
    modal('自动引导已停止',
      '<div class="mnote" style="line-height:1.85">已到「超时」设置的总时长（' + esc(String(S.selTimeout || 120)) + ' 秒；每轮 7 秒握手 + 重新检测）还没等到 MTK 设备接入。<br>手机黑屏/震动（或最多 5 秒）时，记得同时按住「音量上 + 音量下」（或 + 电源键）别松手。<br>也可以点「重试」，或回「连接」页手动点「连接设备」。</div>' + rebootTutorialHtml(),
      '<button class="mbtn ghost" data-close>关闭</button><button class="mbtn" id="dlgGuideRetry">重试</button>', $('#fbDev'),
      (box) => { $('#dlgGuideRetry', box).addEventListener('click', () => { closeDialog(); beginGuide(true); }); });
  }
  function beginGuide(reset) {
    if (S._guideOff) return;                    // 自动化测试里关闭自动引导
    if (S._guideStopReq) { S._guideStopReq = false; return; }   // 用户刚点了停止 → 不要再起一轮
    if (reset) { S._guideCount = 0; S._guideStart = Date.now(); }
    S._guideActive = true;
    Log.local('[guide] 重启后立即进入 MTK 深刷握手（7 秒没设备 → 重新检测手机状态）');
    if (!S.connected && !S.connecting) doConnect({ skipDetect: true, guide: true });
  }
  async function guideDetectAndAct() {
    if (!S._guideActive) return;
    S._guideCount = (S._guideCount || 0) + 1;
    // 总时长 = 「超时」设置（默认 120s；每轮 7s 握手 + 状态重检）
    const _budget = (Number(S.selTimeout) || 120) * 1000;
    if (Date.now() - (S._guideStart || Date.now()) > _budget || S._guideCount > 60) { guideGiveUp(); return; }
    let j = null;
    try { j = await rpc('fastboot', { action: 'detect' }); } catch (e) { j = null; }
    if (!S._guideActive) return;
    const r = (j && isOk(j) && j.result) || null;
    const fbs = r ? (r.fastboot || []) : [];
    const adbs = r ? (r.adb || []) : [];
    if (fbs.length) {
      Log.local('[guide] 7 秒没握手 → 检测到 Fastboot → 直接 fastboot reboot（不弹窗）');
      const _rok = await doFastbootReboot(true);  // 成功后 beginGuide(false) 再开一轮 7 秒握手
      if (!S._guideActive) return;
      if (!_rok) {
        // fastboot reboot 偶尔撞上设备重枚举（< waiting for any device > 超时）→ 等 1.5s 重检，别把整轮引导弄死
        setTimeout(() => { if (S._guideActive) guideDetectAndAct(); }, 1500);
      }
      return;
    }
    const good = adbs.filter((d) => d.state === 'device');
    if (good.length) {
      Log.local('[guide] 7 秒没握手 → 检测到 ADB（回到系统）→ 弹窗确认重启');
      stopGuide(); connDlgClose();
      openRebootPrompt({ fastboot: [], adb: adbs }, $('#fbDev'), true);
      return;
    }
    if (adbs.length) {
      Log.local('[guide] 7 秒没握手 → 检测到 ADB（' + adbs[0].state + '）→ 提示授权/状态');
      stopGuide(); connDlgClose();
      openRebootPrompt({ fastboot: [], adb: adbs }, $('#fbDev'), false);
      return;
    }
    // 可能还在重启 / 黑屏：继续下一轮 7 秒握手
    if (S._guideCount === 1) toast('7 秒没等到设备 → 正在重新检测手机状态…', 2400);
    if (S._guideActive && !S.connected && !S.connecting) doConnect({ skipDetect: true, guide: true });
  }
  async function doFastbootReboot(auto) {
    if (!auto) S._guideStopReq = false;         // 用户确认的重启：清掉上次停止标记
    busyBegin({ title: '正在发送 fastboot reboot…', text: '重启后在黑屏/5 秒时按住音量上下键' });
    Log.local('[fastboot] reboot' + (auto ? '（自动引导）' : ''));
    const j = await rpc('fastboot', { action: 'reboot' });
    const r = (j && j.result) || {};
    if (r.text) Log.local(String(r.text).slice(-1200));
    const ok = isOk(j);
    busyEnd(ok);
    if (ok) {
      toast((auto ? '检测到 Fastboot → 已自动 fastboot reboot' : '✓ 已发送 fastboot reboot')
        + ' · 黑屏/5 秒后按住音量上下键', 3800);
      beginGuide(!auto);                         // 自动引导保留轮次计数；用户确认的重新计时
    } else {
      toast('✗ fastboot reboot 失败：' + errText(j), 3600);
      if (!auto) stopGuide();                    // 自动引导里失败：保留引导，等 1.5s 重检再试
    }
    Log.local('[fastboot] reboot ' + (ok ? '✓' : '✗ ' + errText(j)));
    return ok;
  }
  async function doAdbReboot(serial) {
    S._guideStopReq = false;
    busyBegin({ title: '正在发送 adb reboot…', text: '重启后在黑屏/5 秒时按住音量上下键' });
    Log.local('[adb] ' + serial + ' → reboot');
    const j = await rpc('fastboot', { action: 'adb_reboot', serial });
    const r = (j && j.result) || {};
    if (r.text) Log.local(String(r.text).slice(-1200));
    const ok = isOk(j);
    busyEnd(ok);
    if (ok) {
      toast('✓ 已发送 adb reboot · 黑屏/5 秒后按住音量上下键', 3800);
      beginGuide(true);
    } else {
      const msg = errText(j);
      toast('✗ adb reboot 失败：' + msg, 3600);
      alertDialog('ADB 重启失败', msg + '\n\n备选：长按电源键 10 秒关机 → 不按键插 USB（Preloader）；按住音量键（BROM）。', $('#fbDev'));
      stopGuide();
    }
    Log.local('[adb] reboot ' + (ok ? '✓' : '✗ ' + errText(j)));
    return ok;
  }
  function openRebootPrompt(r, trigger, fromConnect) {
    const fbs = r.fastboot || [];
    const adbs = r.adb || [];
    let kind = 'fastboot', serial = '', rows = '', note = '';
    if (fbs.length) {
      kind = 'fastboot'; serial = fbs[0];
      rows += '<div class="mrow"><span>检测到</span><b>Fastboot 设备</b></div>' +
        `<div class="mrow"><span>序列号</span><b>${esc(fbs.join('、'))}</b></div>`;
      note = '设备在 Fastboot（不是 MTK 下载模式）。是否重启？\n同意 → fastboot reboot 普通重启 → 黑屏/5 秒后按住音量上下键进 MTK 深刷。';
    } else {
      kind = 'adb';
      const good = adbs.filter((d) => d.state === 'device');
      const d0 = good[0] || adbs[0] || { serial: '?', state: '?' };
      serial = d0.serial;
      rows += '<div class="mrow"><span>检测到</span><b>ADB 设备</b></div>' +
        `<div class="mrow"><span>序列号</span><b>${esc(adbs.map((d) => d.serial + ' · ' + d.state).join('；'))}</b></div>`;
      if (!good.length) {
        note = d0.state === 'unauthorized'
          ? 'ADB 已连上，但还没授权：请在手机上点「允许 USB 调试」→ 再点「检测 Fastboot / ADB」。'
          : ('ADB 状态是 ' + d0.state + '（不能重启）→ 请解锁屏幕 / 重新插线后再检测。');
      } else {
        note = '设备在 ADB（系统已开机，不是 MTK 下载模式）。是否重启？\n同意 → adb reboot 普通重启 → 黑屏/5 秒后按住音量上下键进 MTK 深刷。';
      }
    }
    const actionable = kind === 'fastboot' || adbs.some((d) => d.state === 'device');
    const okLabel = kind === 'fastboot' ? '重启（fastboot reboot）' : '重启（adb reboot）';
    const foot = '<button class="mbtn ghost" data-close>取消</button>' +
      (actionable ? `<button class="mbtn danger" id="dlgRebootGo">${esc(okLabel)}</button>` : '');
    modal(kind === 'fastboot' ? '检测到 Fastboot 设备' : '检测到 ADB 设备',
      rows + `<div class="mnote" style="margin-top:8px;white-space:pre-wrap;line-height:1.8">${esc(note)}</div>` + rebootTutorialHtml(),
      foot, trigger, (box) => {
        const b = $('#dlgRebootGo', box); if (!b) return;
        b.addEventListener('click', async () => {
          closeDialog();
          if (kind === 'fastboot') await doFastbootReboot(false);
          else await doAdbReboot(serial);
        });
      });
  }

  async function detectModes(trigger) {
    if (S._detecting) return;
    S._detecting = true;
    const btn = $('#fbDev');
    const oldLabel = btn ? btn.textContent : '检测 Fastboot / ADB';
    if (btn) { btn.disabled = true; btn.textContent = '检测中…'; }
    const slowT = setTimeout(() => {
      if (S._detecting && btn) btn.textContent = '检测中（ADB 首次启动约 5 秒）…';
    }, 800);
    let j;
    try { j = await rpc('fastboot', { action: 'detect' }); } catch (e) { j = { ok: false, error: String(e) }; }
    clearTimeout(slowT);
    S._detecting = false;
    if (btn) { btn.disabled = false; btn.textContent = oldLabel; }
    if (!isOk(j)) {
      const msg = errText(j);
      Log.local('[detect] ✗ ' + msg);
      toast('检测失败：' + msg, 3000);
      modal('检测 Fastboot / ADB', `<div class="mnote" style="white-space:pre-wrap">✗ ${esc(msg)}</div>`,
        '<button class="mbtn ghost" data-close>关闭</button>', trigger || btn);
      return;
    }
    const r = j.result || {};
    const fbs = r.fastboot || [];
    const adbs = r.adb || [];
    Log.local('[detect] fastboot=' + (fbs.join(',') || '无') + ' · adb=' +
      (adbs.map((d) => d.serial + '(' + d.state + ')').join(',') || '无') + ' · ' + (r.ms || 0) + 'ms');
    if (!fbs.length && !adbs.length) {
      const extra = r.adbTimedOut
        ? '<br><br>⚠ adb 首次启动超时（adb server 冷启动约 5 秒）→ 再点一次「检测 Fastboot / ADB」，通常 40ms 内就能查到。' : '';
      modal('没有检测到 Fastboot / ADB 设备',
        `<div class="mnote" style="line-height:1.85">${esc(String(r.ms || 0))} ms 内查完 fastboot devices / adb devices —— 都没有设备。<br><br>· ADB：手机开机 → 打开 USB 调试 → 插线 → 手机上点「允许 USB 调试」；<br>· Fastboot：关机后同时按住音量上下键再插线（或音量上下键 + 电源键）。<br>再点一次「检测 Fastboot / ADB」。</div>` + extra + rebootTutorialHtml(),
        '<button class="mbtn ghost" data-close>关闭</button>', trigger || btn);
      return;
    }
    openRebootPrompt(r, trigger || btn);
  }

  $('#fbDev').addEventListener('click', (e) => { detectModes(e.currentTarget); });
  $('#fbReboot').addEventListener('click', (e) => {
    confirmDialog('fastboot reboot', '执行 fastboot reboot：普通重启设备。\n重启后在黑屏 / 5 秒时按住音量上下键进 MTK 深刷。\n\n继续？', '重启', false, () => doFastbootReboot(), e.currentTarget);
  });
  $('#cSelfMore').addEventListener('click', (e) => openSelfcheckDialog(e.currentTarget));

  // 长操作（连接/刷入/备份/GPT/super…）进行中：挡住 #stage 的点击，避免并发排队把状态搅乱；
  // 顶栏导航 / 主题 / 弹窗按钮不受影响。
  document.addEventListener('click', (e) => {
    if (!(S.busy || S.connecting)) return;
    const t = (e.target && e.target.closest) ? e.target.closest('#stage button, #stage .tchip, #stage .trow, #stage .toolcard, #stage .card, #stage .bigbtn, #stage .cta, #stage .opt, #stage .linkbtn') : null;
    if (!t) return;
    // 连接等待中仍允许「检测 Fastboot / ADB」（后端 fastboot 不加 _rpc_lock → 可立刻返回）与停止按钮
    if (t.id === 'fbDev' || t.id === 'btnStop') return;
    if (t.id === 'btnConnect' && S.connecting) return;
    e.preventDefault(); e.stopImmediatePropagation();
    toast('正在执行其他操作，请等它结束…', 1800);
  }, true);

  /* ───────────────────────────── page hooks ───────────────────────────── */
  pageHook = (page) => {
    if (page === 'parts') {
      if (S.connected && !S.parts.length) loadPartitions(true);
    } else if (page === 'deep') {
      loadCatalog();
    } else if (page === 'logs') {
      if (logBox) logBox.scrollTop = logBox.scrollHeight;
    } else if (page === 'connect') {
      placeGlow($('.dk.active'));
    } else if (page === 'tools') {
      if (!S._toolChecked) setTimeout(() => { try { toolsCheck(false); } catch (e) {} }, 300);
    } else if (page === 'gpt') {
      setTimeout(() => { try { gptAutoFill(false); } catch (e) {} }, 120);
    }
    setTimeout(() => placeGlow($('.dk.active')), 0);
  };

  /* ───────────────────────────── boot ───────────────────────────── */
  async function boot() {
    Host.init();
    try { const lt = localStorage.getItem('mtkdl.theme'); if (lt === 'light') applyTheme(true); } catch (e) {}
    setBg('idle');
    setConnectSteps(1);
    setFlashSteps(1);
    resetFlashUI();
    placeGlow($('.dk.active'), true);
    setTicker('准备就绪', '—');
    setRing(0);
    $('#devchipTxt').textContent = '未连接';
    try {
      const h = await (await fetch('/api/health')).json();
      S.health = h;
      const env = $('#setEnv'); if (env) env.textContent = 'Python: ' + (h.python || '?') + '\nroot: ' + (h.root || '?') + '\ndata: ' + (h.data || '?');
    } catch (e) {}
    // settings first（主题 / 备份目录 / 默认模式）
    let settings = {};
    try { const j = await rpc('settings_get'); if (isOk(j)) settings = j.result.settings || {}; } catch (e) {}
    S.settings = settings;
    S.bkDir = settings.backupDir || ''; S.gptDir = S.bkDir;
    if (settings.theme === 'light') applyTheme(true); else if (settings.theme === 'dark') applyTheme(false);
    if (settings.mode === 'C16' || settings.mode === 'C17') S.selMode = settings.mode;
    if (settings.via === 'brom' || settings.via === 'preloader') S.selVia = settings.via;
    S.selPort = (typeof settings.port === 'string' && settings.port) ? settings.port : 'auto';   // '' 旧值 = 老的仅 USB 自动 → 升级后默认自动
    if ([60, 120, 180, 300].includes(Number(settings.timeout))) S.selTimeout = Number(settings.timeout);
    if (settings.lastConnect) { /* setConnectedUI renders */ }
    S.perfMode = (settings.perfMode === 'boost' || settings.perfMode === 'eco') ? settings.perfMode : 'auto';
    setPerfModeUI();
    {
      const upDef = (S.health && S.health.update_source_default) || 'https://github.com/kazaf080726/MTK9400-Pro';
      const upSrc = String(settings.updateSource || '').trim() || upDef;
      const inp = $('#updSource'); if (inp) inp.value = upSrc;
      const dt = $('#updDefaultText'); if (dt) dt.textContent = upDef;
      const cv = $('#updCurVer'); if (cv) cv.textContent = 'v' + ((S.health && S.health.version) || '15.1.0');
      updStatus('尚未检查更新');
    }
    setConnectedUI();
    resetPartsUI();
    loadInitialLogs();
    // 自检 → options → scan
    await doSelfCheck(false);
    // 页面刷新 / 重开后：后端可能还有会话 → 同步成「已连接」，避免 already 死循环
    await syncStateFromBackend();
    $('#setModeStatus').textContent = '默认连接模式：' + S.selMode;
    $('#setThemeStatus').textContent = S.theme === 'light' ? '当前：浅色 · 液态玻璃' : '当前：深空 · 液态玻璃';
    S.booted = true;
    document.documentElement.dataset.ready = '1';
    window.__appReady = true;
    try {
      const _fcp = (performance.getEntriesByName('first-contentful-paint')[0] || {}).startTime;
      if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
        window.chrome.webview.postMessage({
          cmd: 'appReady', ms: Math.round(performance.now()), fcp: _fcp ? Math.round(_fcp) : null,
          dcl: (performance.timing.domContentLoadedEventEnd || 0) - (performance.timing.navigationStart || 0)
        });
      }
    } catch (e) {}
  }

  boot().catch((e) => {
    console.error(e);
    toast('启动异常：' + (e && e.message ? e.message : e), 4000);
    document.documentElement.dataset.ready = 'error';
  });
})();
