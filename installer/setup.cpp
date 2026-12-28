// MTKPreloader Tools · 原生安装器 / 卸载器（Win32 + WebView2 + 7-Zip）
//
// 用 C++ 直接编译成原生 exe：安装界面用 WebView2 渲染同一套「液态玻璃」视觉，
// 解压由内嵌的 7-Zip 完成（不进 Python、不依赖管理员权限）。
//
// 本文件同时编译两个产物：
//   * 安装器 MTKDeepLoaderNext-Setup-15.0.exe：末尾追加 7z 载荷；界面 + 安装 + 升级
//   * 卸载器 Uninstall.exe（-DUNINSTALL_MODE）：界面 + 清理 + 自删除
//
// 作者：Kazaf-DeepSeek harness
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <objbase.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <shlwapi.h>
#include <shellapi.h>
#include <tlhelp32.h>
#include <commctrl.h>
#include <gdiplus.h>
#include <wincrypt.h>
#include <WebView2.h>

#include <algorithm>
#include <atomic>
#include <cwchar>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <string>
#include <thread>
#include <vector>

#ifndef APP_VERSION
#define APP_VERSION L"15.1.0"
#endif
#ifndef PACKAGE_MB
#define PACKAGE_MB L"38.9"
#endif
#ifndef PAYLOAD_FILES
#define PAYLOAD_FILES 3510
#endif
// 修复 33：安装 / 后台更新完成后的文件 SHA256 校验（由 _installer/build_installer.ps1 写入 build_defs.h）
#ifndef VERIFY_APP_EXE_SHA256
#define VERIFY_APP_EXE_SHA256 L""
#endif
#ifndef VERIFY_SERVER_PY_SHA256
#define VERIFY_SERVER_PY_SHA256 L""
#endif
#ifndef VERIFY_WEBSERVER_PY_SHA256
#define VERIFY_WEBSERVER_PY_SHA256 L""
#endif
#ifndef VERIFY_UPDATE_PY_SHA256
#define VERIFY_UPDATE_PY_SHA256 L""
#endif
#ifndef VERIFY_UI_INDEX_SHA256
#define VERIFY_UI_INDEX_SHA256 L""
#endif
#ifndef VERIFY_UI_APPJS_SHA256
#define VERIFY_UI_APPJS_SHA256 L""
#endif
#ifndef VERIFY_UI_SPLASH_SHA256
#define VERIFY_UI_SPLASH_SHA256 L""
#endif
#ifndef VERIFY_PYTHON_EXE_SHA256
#define VERIFY_PYTHON_EXE_SHA256 L""
#endif
#ifndef VERIFY_MTKDL_INI_SHA256
#define VERIFY_MTKDL_INI_SHA256 L""
#endif
#ifndef VERIFY_VERSION_TXT_SHA256
#define VERIFY_VERSION_TXT_SHA256 L""
#endif
#ifndef VERIFY_UNINSTALL_SHA256
#define VERIFY_UNINSTALL_SHA256 L""
#endif
#ifndef SETUP_WINDOW_W
#define SETUP_WINDOW_W 880
#endif
#ifndef SETUP_WINDOW_H
#define SETUP_WINDOW_H 600
#endif

// ---------------------------------------------------------------- resource ids
#define IDI_APP              1
#define IDR_HTML             101
#define IDR_WEBVIEW2_LOADER  102
#define IDR_7ZEXE            103
#define IDR_7ZDLL            104
#define IDR_LOGO             105
#define IDR_SPLASH           106

#define WM_APP_JSON          (WM_APP + 7)
#define WM_APP_CAPTURE       (WM_APP + 8)
#define WM_APP_CLICK         (WM_APP + 9)
#define WM_APP_CLOSE         (WM_APP + 10)
#define WM_APP_AUTOPATH      (WM_APP + 11)

// ---------------------------------------------------------------- constants
static const wchar_t *kInnoKey =
    L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{7B5C9A21-5E0B-4C2A-9A2E-2D1F7A3C9E11}_is1";
static const wchar_t *kOurKey =
    L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MTKDeepLoaderNext";
static const wchar_t *kAppSub = L"MTKDeepLoader-Next";
static const wchar_t *kOldSub = L"MTK DeepLoader";
static const wchar_t *kAppExeRel = L"MTKDeepLoader-Next\\ui\\release\\MTKDeepLoaderNext.exe";

// ---------------------------------------------------------------- globals
static HINSTANCE g_inst = nullptr;
static std::wstring g_selfPath;
static std::wstring g_tempDir;
static std::wstring g_logPath;
static std::wstring g_webviewDataDir;
static Gdiplus::Bitmap *g_logo = nullptr;
static ULONG_PTR g_gdipToken = 0;

struct CmdArgs {
    bool silent = false;
    bool desktop = true;
    bool launch = false;
    bool launchSet = false;
    bool dirSet = false;
    bool helper = false;
    bool update = false;
    std::wstring dir;
    std::wstring log;
    std::wstring helperDir;
};
static CmdArgs g_args;

struct OldInfo {
    bool found = false;
    std::wstring dir;
    std::wstring version;
};

struct InstallOptions {
    std::wstring path;
    bool desktop = true;
    bool launch = false;
};

struct Progress {
    int pct = 0;
    std::wstring phase;
    std::wstring detail;
};
using ProgressFn = std::function<void(int, const std::wstring &, const std::wstring &)>;

// ================================================================ 小工具
static std::wstring lower(std::wstring s) {
    for (auto &c : s) c = (wchar_t)towlower(c);
    return s;
}
static std::wstring trim(const std::wstring &s) {
    size_t a = 0, b = s.size();
    while (a < b && (s[a] == L' ' || s[a] == L'\t' || s[a] == L'\r' || s[a] == L'\n')) a++;
    while (b > a && (s[b - 1] == L' ' || s[b - 1] == L'\t' || s[b - 1] == L'\r' || s[b - 1] == L'\n')) b--;
    return s.substr(a, b - a);
}
static std::wstring stripQuotes(std::wstring s) {
    s = trim(s);
    if (s.size() >= 2 && ((s.front() == L'"' && s.back() == L'"') || (s.front() == L'\'' && s.back() == L'\'')))
        s = s.substr(1, s.size() - 2);
    return trim(s);
}
static std::wstring dirName(const std::wstring &p) {
    size_t i = p.find_last_of(L"\\/");
    return i == std::wstring::npos ? L"" : p.substr(0, i);
}
static std::wstring baseName(const std::wstring &p) {
    size_t i = p.find_last_of(L"\\/");
    return i == std::wstring::npos ? p : p.substr(i + 1);
}
static std::wstring joinPath(const std::wstring &a, const std::wstring &b) {
    if (a.empty()) return b;
    if (b.empty()) return a;
    if (a.back() == L'\\' || a.back() == L'/') return a + b;
    return a + L"\\" + b;
}
static bool startsWithI(const std::wstring &s, const std::wstring &pre) {
    if (s.size() < pre.size()) return false;
    return lower(s.substr(0, pre.size())) == lower(pre);
}
static bool endsWithI(const std::wstring &s, const std::wstring &suf) {
    if (s.size() < suf.size()) return false;
    return lower(s.substr(s.size() - suf.size())) == lower(suf);
}
static std::wstring fromUtf8(const std::string &s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
    std::wstring w(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
    return w;
}
static std::string toUtf8(const std::wstring &s) {
    if (s.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0, nullptr, nullptr);
    std::string a(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, s.data(), (int)s.size(), &a[0], n, nullptr, nullptr);
    return a;
}
static std::wstring winErr(DWORD e) {
    wchar_t *buf = nullptr;
    FormatMessageW(FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
                   nullptr, e, 0, (LPWSTR)&buf, 0, nullptr);
    std::wstring s = buf ? buf : L"";
    if (buf) LocalFree(buf);
    s = trim(s);
    return s.empty() ? (L"错误码 " + std::to_wstring(e)) : (s + L"（" + std::to_wstring(e) + L"）");
}
static bool fileExists(const std::wstring &p) {
    DWORD a = GetFileAttributesW(p.c_str());
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}
static bool dirExists(const std::wstring &p) {
    DWORD a = GetFileAttributesW(p.c_str());
    return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}
static std::wstring fullPath(const std::wstring &p) {
    wchar_t buf[32768];
    DWORD n = GetFullPathNameW(p.c_str(), 32768, buf, nullptr);
    return (n > 0 && n < 32768) ? std::wstring(buf, n) : p;
}
static std::wstring normalizeDir(std::wstring s) {
    s = stripQuotes(s);
    for (auto &c : s) if (c == L'/') c = L'\\';
    s = fullPath(s);
    while (s.size() > 3 && s.back() == L'\\') s.pop_back();
    return s;
}
static std::wstring knownDir(int csidl) {
    wchar_t buf[MAX_PATH];
    if (SUCCEEDED(SHGetFolderPathW(nullptr, csidl, nullptr, SHGFP_TYPE_CURRENT, buf))) return buf;
    return L"";
}
static std::vector<std::wstring> fixedDrives() {
    std::vector<std::wstring> out;
    wchar_t buf[512];
    DWORD n = GetLogicalDriveStringsW(511, buf);
    if (n == 0) return out;
    for (wchar_t *p = buf; p && *p; p += wcslen(p) + 1) {
        std::wstring root(p);
        if (GetDriveTypeW(root.c_str()) == DRIVE_FIXED && root.size() >= 2) {
            std::wstring letter = root.substr(0, 2);
            letter[0] = (wchar_t)towupper(letter[0]);
            if (std::find(out.begin(), out.end(), letter) == out.end()) out.push_back(letter);
        }
    }
    return out;
}
static std::wstring programFilesTarget(const std::wstring &letter) {
    return letter + L"\\Program Files\\MTKDeepLoaderNext";
}
static std::wstring oldUserInstallDir() {
    return joinPath(joinPath(knownDir(CSIDL_LOCAL_APPDATA), L"Programs"), L"MTKDeepLoaderNext");
}
static std::wstring defaultInstallDir() {
    auto drives = fixedDrives();
    for (auto &d : drives) if (lower(d) == L"c:") return programFilesTarget(d);
    if (!drives.empty()) return programFilesTarget(drives[0]);
    return programFilesTarget(L"C:");
}
static std::wstring appExePath(const std::wstring &dir) { return joinPath(dir, kAppExeRel); }
static std::wstring appDataPath(const std::wstring &dir) { return joinPath(joinPath(dir, kAppSub), L"_data"); }
static std::wstring exeDir(const std::wstring &exe) { return dirName(exe); }

static void logLine(const std::wstring &s) {
    if (g_logPath.empty()) return;
    SYSTEMTIME st;
    GetLocalTime(&st);
    wchar_t ts[48];
    swprintf(ts, 48, L"%04d-%02d-%02d %02d:%02d:%02d ", st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond);
    std::string line = toUtf8(std::wstring(ts) + s + L"\r\n");
    FILE *f = _wfopen(g_logPath.c_str(), L"ab");
    if (f) {
        fwrite(line.data(), 1, line.size(), f);
        fclose(f);
    }
}

// ---------------------------------------------------------------- resource / file ops
static bool loadResourceBytes(int id, std::string &out) {
    HRSRC r = FindResourceW(g_inst, MAKEINTRESOURCEW(id), RT_RCDATA);
    if (!r) return false;
    DWORD sz = SizeofResource(g_inst, r);
    HGLOBAL g = LoadResource(g_inst, r);
    if (!g) return false;
    const void *p = LockResource(g);
    if (!p) return false;
    out.assign((const char *)p, sz);
    return true;
}
static bool writeBytesFile(const std::wstring &path, const void *data, size_t n) {
    FILE *f = _wfopen(path.c_str(), L"wb");
    if (!f) return false;
    bool ok = fwrite(data, 1, n, f) == n;
    fclose(f);
    return ok;
}
static bool ensureDir(const std::wstring &p) {
    if (p.empty()) return false;
    if (dirExists(p)) return true;
    std::wstring parent = dirName(p);
    if (!parent.empty() && parent != p && !dirExists(parent)) ensureDir(parent);
    if (!CreateDirectoryW(p.c_str(), nullptr)) {
        DWORD e = GetLastError();
        if (e != ERROR_ALREADY_EXISTS) return false;
    }
    return dirExists(p);
}
static bool ensureTempDir() {
    if (!g_tempDir.empty() && dirExists(g_tempDir)) return true;
    wchar_t tmp[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, tmp);
    if (n == 0) return false;
    g_tempDir = joinPath(std::wstring(tmp, n), L"mtkdl_setup_" + std::to_wstring(GetCurrentProcessId()));
    return ensureDir(g_tempDir);
}
static bool removeTree(const std::wstring &path) {
    if (!dirExists(path)) {
        DWORD a = GetFileAttributesW(path.c_str());
        if (a != INVALID_FILE_ATTRIBUTES) { SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL); DeleteFileW(path.c_str()); }
        return !fileExists(path);
    }
    std::wstring pat = joinPath(path, L"*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
            std::wstring child = joinPath(path, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) removeTree(child);
            else {
                SetFileAttributesW(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileW(child.c_str());
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL);
    if (!RemoveDirectoryW(path.c_str())) return false;
    return !dirExists(path);
}
static bool copyTree(const std::wstring &src, const std::wstring &dst) {
    if (!dirExists(src)) return true;
    ensureDir(dst);
    std::wstring pat = joinPath(src, L"*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return false;
    bool ok = true;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::wstring s = joinPath(src, fd.cFileName), d = joinPath(dst, fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ok = copyTree(s, d) && ok;
        else ok = (CopyFileW(s.c_str(), d.c_str(), FALSE) != 0) && ok;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return ok;
}
static unsigned long long dirSize(const std::wstring &path) {
    unsigned long long total = 0;
    std::wstring pat = joinPath(path, L"*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::wstring child = joinPath(path, fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) total += dirSize(child);
        else total += ((unsigned long long)fd.nFileSizeHigh << 32) | fd.nFileSizeLow;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return total;
}
static bool dirEmpty(const std::wstring &path) {
    if (!dirExists(path)) return true;
    std::wstring pat = joinPath(path, L"*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return true;
    bool empty = true;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        empty = false;
        break;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return empty;
}

// ---------------------------------------------------------------- JSON (flat objects)
static bool jsonFind(const std::wstring &s, const std::wstring &key, size_t &pos) {
    std::wstring pat = L"\"" + key + L"\"";
    size_t p = s.find(pat);
    if (p == std::wstring::npos) return false;
    p += pat.size();
    while (p < s.size() && (s[p] == L' ' || s[p] == L'\t' || s[p] == L'\n' || s[p] == L'\r')) p++;
    if (p >= s.size() || s[p] != L':') return false;
    p++;
    while (p < s.size() && (s[p] == L' ' || s[p] == L'\t' || s[p] == L'\n' || s[p] == L'\r')) p++;
    if (p >= s.size()) return false;
    pos = p;
    return true;
}
static std::wstring jsonStr(const std::wstring &s, const wchar_t *key) {
    size_t p;
    if (!jsonFind(s, key, p) || s[p] != L'"') return L"";
    p++;
    std::wstring out;
    while (p < s.size()) {
        wchar_t c = s[p++];
        if (c == L'"') break;
        if (c == L'\\' && p < s.size()) {
            wchar_t e = s[p++];
            switch (e) {
                case L'\\': out += L'\\'; break;
                case L'"': out += L'"'; break;
                case L'/': out += L'/'; break;
                case L'b': out += L'\b'; break;
                case L'f': out += L'\f'; break;
                case L'n': out += L'\n'; break;
                case L'r': out += L'\r'; break;
                case L't': out += L'\t'; break;
                case L'u': {
                    if (p + 4 <= s.size()) {
                        unsigned cp = (unsigned)wcstoul(s.substr(p, 4).c_str(), nullptr, 16);
                        p += 4;
                        if (cp >= 0xD800 && cp <= 0xDBFF && p + 6 <= s.size() && s[p] == L'\\' && s[p + 1] == L'u') {
                            unsigned lo = (unsigned)wcstoul(s.substr(p + 2, 4).c_str(), nullptr, 16);
                            p += 6;
                            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                        }
                        if (cp <= 0xFFFF) out += (wchar_t)cp;
                        else { out += (wchar_t)(0xD800 + ((cp - 0x10000) >> 10)); out += (wchar_t)(0xDC00 + ((cp - 0x10000) & 0x3FF)); }
                    }
                    break;
                }
                default: out += e;
            }
        } else out += c;
    }
    return out;
}
static bool jsonBool(const std::wstring &s, const wchar_t *key, bool def = false) {
    size_t p;
    if (!jsonFind(s, key, p)) return def;
    if (s.compare(p, 4, L"true") == 0) return true;
    if (s.compare(p, 5, L"false") == 0) return false;
    return def;
}
static std::wstring jsonEscape(const std::wstring &s) {
    std::wstring out;
    for (wchar_t c : s) {
        switch (c) {
            case L'\\': out += L"\\\\"; break;
            case L'"': out += L"\\\""; break;
            case L'\n': out += L"\\n"; break;
            case L'\r': out += L"\\r"; break;
            case L'\t': out += L"\\t"; break;
            default:
                if (c < 0x20) { wchar_t b[8]; swprintf(b, 8, L"\\u%04x", (unsigned)c); out += b; }
                else out += c;
        }
    }
    return out;
}
static std::wstring num(int n) { return std::to_wstring(n); }
static std::wstring jstr(const std::wstring &s) { return L"\"" + jsonEscape(s) + L"\""; }

// ---------------------------------------------------------------- registry
static bool regGetStr(HKEY root, const std::wstring &sub, const wchar_t *name, std::wstring &out) {
    HKEY k;
    if (RegOpenKeyExW(root, sub.c_str(), 0, KEY_READ, &k) != ERROR_SUCCESS) return false;
    wchar_t buf[2048];
    DWORD sz = sizeof(buf), type = 0;
    bool ok = RegQueryValueExW(k, name, nullptr, &type, (LPBYTE)buf, &sz) == ERROR_SUCCESS && (type == REG_SZ || type == REG_EXPAND_SZ);
    RegCloseKey(k);
    if (ok) out = trim(buf);
    return ok;
}
static void regSetStr(HKEY k, const wchar_t *name, const std::wstring &val) {
    RegSetValueExW(k, name, 0, REG_SZ, (const BYTE *)val.c_str(), (DWORD)((val.size() + 1) * sizeof(wchar_t)));
}
static void regSetDword(HKEY k, const wchar_t *name, DWORD v) {
    RegSetValueExW(k, name, 0, REG_DWORD, (const BYTE *)&v, sizeof(v));
}
static void regDeleteKeyTree(HKEY root, const std::wstring &sub) {
    RegDeleteTreeW(root, sub.c_str());
    RegDeleteKeyW(root, sub.c_str());
}
static void deleteUninstallKeys() {
    regDeleteKeyTree(HKEY_CURRENT_USER, kInnoKey);
    regDeleteKeyTree(HKEY_CURRENT_USER, kOurKey);
    regDeleteKeyTree(HKEY_LOCAL_MACHINE, kInnoKey);
    regDeleteKeyTree(HKEY_LOCAL_MACHINE, kOurKey);
}
static bool hasMarker(const std::wstring &dir) {
    return !dir.empty() && (fileExists(appExePath(dir)) || fileExists(joinPath(joinPath(dir, kAppSub), L"backend\\web_server.py")));
}
// 收集所有「已安装的本工具」目录：注册表 HKCU/HKLM（新旧键）+ 旧用户目录 + 各盘 Program Files。
// 用于升级时清理旧位置并把旧 _data 迁到新位置。
static std::vector<std::wstring> collectOldDirs() {
    std::vector<std::wstring> dirs;
    auto addCand = [&](std::wstring d) {
        if (d.empty()) return;
        d = normalizeDir(d);
        if (!hasMarker(d)) return;
        std::wstring ld = lower(d);
        for (auto &x : dirs) if (lower(x) == ld) return;
        dirs.push_back(d);
    };
    std::wstring v;
    const HKEY roots[2] = {HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE};
    for (HKEY r : roots) {
        v.clear();
        if (regGetStr(r, kInnoKey, L"InstallLocation", v) || regGetStr(r, kOurKey, L"InstallLocation", v)) addCand(v);
    }
    addCand(oldUserInstallDir());
    addCand(defaultInstallDir());
    for (auto &d : fixedDrives()) addCand(programFilesTarget(d));
    return dirs;
}
static OldInfo detectOld() {
    OldInfo oi;
    auto dirs = collectOldDirs();
    if (dirs.empty()) return oi;
    std::wstring pick = dirs[0];
    for (auto &d : dirs) if (lower(d).find(L"\\program files\\") != std::wstring::npos) { pick = d; break; }
    oi.found = true;
    oi.dir = pick;
    std::wstring ver;
    const HKEY roots[2] = {HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER};
    for (HKEY r : roots) {
        if (regGetStr(r, kOurKey, L"DisplayVersion", ver) || regGetStr(r, kInnoKey, L"DisplayVersion", ver)) { oi.version = ver; break; }
    }
    return oi;
}
static std::wstring installedDir() {
    OldInfo o = detectOld();
    return o.found ? o.dir : defaultInstallDir();
}

// ---------------------------------------------------------------- processes
static std::vector<DWORD> processIds() {
    std::vector<DWORD> pids;
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return pids;
    PROCESSENTRY32W pe;
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snap, &pe)) {
        do {
            pids.push_back(pe.th32ProcessID);
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return pids;
}
static std::wstring processImage(DWORD pid) {
    HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!h) return L"";
    wchar_t buf[32768];
    DWORD n = 32768;
    std::wstring out;
    if (QueryFullProcessImageNameW(h, 0, buf, &n)) out.assign(buf, n);
    CloseHandle(h);
    return out;
}
static bool isAppName(const std::wstring &name) {
    std::wstring n = lower(name);
    return n == L"mtkdeeploadernext.exe" || n == L"mtkdeeploadernext-classic.exe";
}
static bool isAppRunning() {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return false;
    PROCESSENTRY32W pe;
    pe.dwSize = sizeof(pe);
    bool found = false;
    if (Process32FirstW(snap, &pe)) {
        do {
            if (isAppName(pe.szExeFile)) { found = true; break; }
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return found;
}
static void killApps(const std::wstring &target, const std::wstring &oldDir) {
    std::wstring t = lower(target), o = lower(oldDir);
    bool anyKilled = false;
    for (int round = 0; round < 3; round++) {
        bool roundKilled = false;
        HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (snap != INVALID_HANDLE_VALUE) {
            PROCESSENTRY32W pe;
            pe.dwSize = sizeof(pe);
            if (Process32FirstW(snap, &pe)) {
                do {
                    if (pe.th32ProcessID == GetCurrentProcessId()) continue;
                    std::wstring nm = lower(pe.szExeFile);
                    bool kill = isAppName(nm);
                    if (!kill && (nm == L"python.exe" || nm == L"pythonw.exe" || nm == L"adb.exe")) {
                        std::wstring img = lower(processImage(pe.th32ProcessID));
                        if ((!t.empty() && startsWithI(img, t + L"\\")) || (!o.empty() && startsWithI(img, o + L"\\")) ||
                            img.find(L"\\mtkdeeploadernext\\") != std::wstring::npos) kill = true;
                    }
                    if (kill) {
                        HANDLE h = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pe.th32ProcessID);
                        if (h) {
                            TerminateProcess(h, 1);
                            roundKilled = true;
                            anyKilled = true;
                            WaitForSingleObject(h, 400);
                            CloseHandle(h);
                        }
                    }
                } while (Process32NextW(snap, &pe));
            }
            CloseHandle(snap);
        }
        if (!roundKilled) break;   // 首轮没找到进程就不空等（旧逻辑固定睡 3×220ms）
        Sleep(220);
    }
    if (anyKilled) Sleep(250);
}

// ---------------------------------------------------------------- shortcuts
static bool makeShortcut(const std::wstring &lnk, const std::wstring &target, const std::wstring &workdir,
                         const std::wstring &icon, const std::wstring &desc) {
    IShellLinkW *sl = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_IShellLinkW, (void **)&sl);
    if (FAILED(hr) || !sl) return false;
    sl->SetPath(target.c_str());
    sl->SetWorkingDirectory(workdir.c_str());
    if (!icon.empty()) sl->SetIconLocation(icon.c_str(), 0);
    sl->SetDescription(desc.c_str());
    IPersistFile *pf = nullptr;
    bool ok = false;
    hr = sl->QueryInterface(IID_IPersistFile, (void **)&pf);
    if (SUCCEEDED(hr) && pf) {
        ok = SUCCEEDED(pf->Save(lnk.c_str(), TRUE));
        pf->Release();
    }
    sl->Release();
    return ok;
}
static std::wstring startMenuFolder() {
    return joinPath(knownDir(CSIDL_COMMON_PROGRAMS), L"MTKPreloader Tools");
}
static void removeShortcuts() {
    const int sms[2] = {CSIDL_PROGRAMS, CSIDL_COMMON_PROGRAMS};
    for (int cs : sms) {
        std::wstring root = knownDir(cs);
        if (root.empty()) continue;
        // 同时清理新品牌与旧品牌（升级迁移时旧快捷方式不能残留）
        const wchar_t *folders[2] = {L"MTKPreloader Tools", L"MTK DeepLoader Next"};
        for (auto f : folders) {
            std::wstring sm = joinPath(root, f);
            if (dirExists(sm)) removeTree(sm);
        }
    }
    const int desks[2] = {CSIDL_DESKTOPDIRECTORY, CSIDL_COMMON_DESKTOPDIRECTORY};
    for (int cs : desks) {
        std::wstring desk = knownDir(cs);
        if (desk.empty()) continue;
        const wchar_t *names[2] = {L"MTKPreloader Tools.lnk", L"MTK DeepLoader Next.lnk"};
        for (auto n : names) DeleteFileW(joinPath(desk, n).c_str());
    }
}
static bool createShortcuts(const std::wstring &target, bool desktop) {
    std::wstring exe = appExePath(target);
    std::wstring exeDirW = exeDir(exe);
    std::wstring un = joinPath(target, L"Uninstall.exe");
    std::wstring sm = startMenuFolder();
    bool ok = ensureDir(sm);
    std::wstring desc = L"MTKPreloader Tools · v" + std::wstring(APP_VERSION) + L" · 深刷工具箱";
    ok = makeShortcut(joinPath(sm, L"MTKPreloader Tools.lnk"), exe, exeDirW, exe, desc) && ok;
    ok = makeShortcut(joinPath(sm, L"卸载 MTKPreloader Tools.lnk"), un, target, un, L"卸载 MTKPreloader Tools") && ok;
    if (desktop) {
        std::wstring desk = knownDir(CSIDL_COMMON_DESKTOPDIRECTORY);
        if (!desk.empty()) ok = makeShortcut(joinPath(desk, L"MTKPreloader Tools.lnk"), exe, exeDirW, exe, desc) && ok;
    }
    return ok;
}
static bool writeRegistry(const std::wstring &target) {
    HKEY k;
    if (RegCreateKeyExW(HKEY_LOCAL_MACHINE, kOurKey, 0, nullptr, 0, KEY_WRITE, nullptr, &k, nullptr) != ERROR_SUCCESS) return false;
    std::wstring exe = appExePath(target);
    std::wstring un = joinPath(target, L"Uninstall.exe");
    std::wstring date;
    SYSTEMTIME st;
    GetLocalTime(&st);
    wchar_t d[16];
    swprintf(d, 16, L"%04d%02d%02d", st.wYear, st.wMonth, st.wDay);
    date = d;
    unsigned long long bytes = dirSize(target);
    regSetStr(k, L"DisplayName", L"MTKPreloader Tools");
    regSetStr(k, L"DisplayVersion", APP_VERSION);
    regSetStr(k, L"Publisher", L"Kazaf-DeepSeek harness");
    regSetStr(k, L"InstallLocation", target);
    regSetStr(k, L"DisplayIcon", exe);
    regSetStr(k, L"UninstallString", L"\"" + un + L"\"");
    regSetStr(k, L"QuietUninstallString", L"\"" + un + L"\" /S");
    regSetStr(k, L"InstallDate", date);
    regSetDword(k, L"EstimatedSize", (DWORD)(bytes / 1024));
    regSetDword(k, L"NoModify", 1);
    regSetDword(k, L"NoRepair", 1);
    RegCloseKey(k);
    return true;
}
static bool launchApp(const std::wstring &dir) {
    std::wstring exe = appExePath(dir);
    if (!fileExists(exe)) return false;
    HINSTANCE r = ShellExecuteW(nullptr, L"open", exe.c_str(), nullptr, exeDir(exe).c_str(), SW_SHOWNORMAL);
    return (INT_PTR)r > 32;
}
// 给 _data 目录树授予 BUILTIN\Users 修改权限（Program Files 下默认只读；应用本身不提权运行）
static bool grantUsersModify(const std::wstring &dir) {
    if (!ensureDir(dir)) return false;
    std::wstring cmd = L"icacls \"" + dir + L"\" /grant *S-1-5-32-545:(OI)(CI)M /T /C /Q";
    std::vector<wchar_t> cb(cmd.begin(), cmd.end());
    cb.push_back(L'\0');
    STARTUPINFOW si;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    PROCESS_INFORMATION pi;
    ZeroMemory(&pi, sizeof(pi));
    BOOL ok = CreateProcessW(nullptr, cb.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi);
    if (ok) {
        WaitForSingleObject(pi.hProcess, 30000);
        DWORD code = 1;
        GetExitCodeProcess(pi.hProcess, &code);
        ok = (code == 0);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
    logLine(L"grant _data ACL: " + std::wstring(ok ? L"ok" : L"FAILED") + L" " + dir);
    return ok == TRUE;
}

// ================================================================ 安装校验（修复 33）
// 安装 / 后台更新解压后，校验关键文件 SHA256、version.txt、注册表版本与 _data；全部通过才算成功。
static std::wstring sha256FileHex(const std::wstring &path) {
    HANDLE hf = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (hf == INVALID_HANDLE_VALUE) return L"";
    HCRYPTPROV prov = 0;
    HCRYPTHASH hash = 0;
    if (!CryptAcquireContextW(&prov, nullptr, nullptr, PROV_RSA_AES, CRYPT_VERIFYCONTEXT)) { CloseHandle(hf); return L""; }
    if (!CryptCreateHash(prov, CALG_SHA_256, 0, 0, &hash)) { CryptReleaseContext(prov, 0); CloseHandle(hf); return L""; }
    BYTE buf[65536];
    DWORD rd = 0;
    bool ok = true;
    while (true) {
        if (!ReadFile(hf, buf, sizeof(buf), &rd, nullptr)) {
            DWORD e = GetLastError();
            if (e != ERROR_HANDLE_EOF) ok = false;
            break;
        }
        if (rd == 0) break;
        if (!CryptHashData(hash, buf, rd, 0)) { ok = false; break; }
    }
    BYTE out[32];
    DWORD outLen = sizeof(out);
    if (ok && !CryptGetHashParam(hash, HP_HASHVAL, out, &outLen, 0)) ok = false;
    CryptDestroyHash(hash);
    CryptReleaseContext(prov, 0);
    CloseHandle(hf);
    if (!ok) return L"";
    static const wchar_t *hex = L"0123456789abcdef";
    std::wstring s;
    s.reserve(outLen * 2);
    for (DWORD i = 0; i < outLen; i++) {
        s.push_back(hex[(out[i] >> 4) & 15]);
        s.push_back(hex[out[i] & 15]);
    }
    return s;
}
static std::wstring readTextTrim(const std::wstring &path) {
    FILE *f = _wfopen(path.c_str(), L"rb");
    if (!f) return L"";
    std::string data;
    char buf[4096];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0) data.append(buf, n);
    fclose(f);
    if (data.size() >= 3 && (unsigned char)data[0] == 0xEF && (unsigned char)data[1] == 0xBB && (unsigned char)data[2] == 0xBF)
        data.erase(0, 3);
    return trim(fromUtf8(data));
}
static bool verifyInstalled(const std::wstring &target, std::wstring &err) {
    std::wstring app = joinPath(target, kAppSub);
    struct VItem { const wchar_t *label; const wchar_t *rel; const wchar_t *expect; bool underApp; };
    const VItem items[] = {
        {L"MTKDeepLoaderNext.exe", L"ui\\release\\MTKDeepLoaderNext.exe", VERIFY_APP_EXE_SHA256, true},
        {L"backend/server.py", L"backend\\server.py", VERIFY_SERVER_PY_SHA256, true},
        {L"backend/web_server.py", L"backend\\web_server.py", VERIFY_WEBSERVER_PY_SHA256, true},
        {L"backend/update.py", L"backend\\update.py", VERIFY_UPDATE_PY_SHA256, true},
        {L"ui/web/index.html", L"ui\\web\\index.html", VERIFY_UI_INDEX_SHA256, true},
        {L"ui/web/app.js", L"ui\\web\\app.js", VERIFY_UI_APPJS_SHA256, true},
        {L"ui/web/assets/splash.png", L"ui\\web\\assets\\splash.png", VERIFY_UI_SPLASH_SHA256, true},
        {L"mtkdl.ini", L"mtkdl.ini", VERIFY_MTKDL_INI_SHA256, true},
        {L"version.txt", L"version.txt", VERIFY_VERSION_TXT_SHA256, true},
        {L"python/python.exe", L"python\\python.exe", VERIFY_PYTHON_EXE_SHA256, false},
        {L"Uninstall.exe", L"Uninstall.exe", VERIFY_UNINSTALL_SHA256, false},
    };
    std::vector<std::wstring> bad;
    int checked = 0;
    for (const auto &it : items) {
        std::wstring expect = lower(it.expect);
        if (expect.empty()) continue;   // 未启用（手工编译安装器）
        std::wstring path = it.underApp ? joinPath(app, it.rel) : joinPath(target, it.rel);
        std::wstring got = lower(sha256FileHex(path));
        checked++;
        if (got.empty() || got != expect) bad.push_back(std::wstring(it.label) + L"（SHA256 不匹配）");
    }
    std::wstring ver = readTextTrim(joinPath(app, L"version.txt"));
    if (lower(ver) != lower(std::wstring(APP_VERSION)))
        bad.push_back(L"version.txt=" + (ver.empty() ? L"<缺失>" : ver) + L"（应为 " + std::wstring(APP_VERSION) + L"）");
    std::wstring regVer;
    if (!regGetStr(HKEY_LOCAL_MACHINE, kOurKey, L"DisplayVersion", regVer) || lower(regVer) != lower(std::wstring(APP_VERSION)))
        bad.push_back(L"注册表 DisplayVersion=" + (regVer.empty() ? L"<缺失>" : regVer));
    if (!fileExists(appExePath(target))) bad.push_back(L"主程序不存在");
    if (!fileExists(joinPath(app, L"backend\\web_server.py"))) bad.push_back(L"backend/web_server.py 不存在");
    if (!dirExists(appDataPath(target))) bad.push_back(L"_data 目录不存在");
    if (!bad.empty()) {
        std::wstring detail;
        for (size_t i = 0; i < bad.size(); i++) {
            if (i) detail += L"；";
            detail += bad[i];
        }
        err = L"安装校验未通过：" + detail;
        logLine(L"verify failed: " + err);
        return false;
    }
    logLine(L"verify ok: " + std::to_wstring(checked) + L" files sha256 + version " + ver + L" + registry + _data");
    return true;
}

// ================================================================ 安装引擎
static std::wstring g_keepDir;

static bool validateTargetPath(const std::wstring &target, std::wstring &err) {
    if (target.empty() || target.size() < 3 || target[1] != L':' || target[2] != L'\\') {
        err = L"安装目录无效：请输入完整的绝对路径（例如 C:\\Program Files\\MTKDeepLoaderNext，或 D:\\Program Files\\MTKDeepLoaderNext）。";
        return false;
    }
    if (target.size() <= 3) {
        err = L"不能直接安装到磁盘根目录，请选择一个子目录。";
        return false;
    }
    std::wstring low = lower(target);
    wchar_t windir[MAX_PATH];
    if (GetWindowsDirectoryW(windir, MAX_PATH) > 0) {
        std::wstring wl = lower(windir);
        if (low == wl || startsWithI(low, wl + L"\\")) {
            err = L"不能安装到 Windows 系统目录，请选择其他目录。";
            return false;
        }
    }
    return true;
}

static bool extractPayload(const std::wstring &target, const ProgressFn &prog, std::wstring &err) {
    std::string zexe, zdll;
    if (!loadResourceBytes(IDR_7ZEXE, zexe) || !loadResourceBytes(IDR_7ZDLL, zdll)) {
        err = L"安装包缺少解压组件（7z.exe / 7z.dll）；请重新下载安装包。";
        return false;
    }
    if (!ensureTempDir()) { err = L"无法创建临时目录：" + winErr(GetLastError()); return false; }
    std::wstring zdir = joinPath(g_tempDir, L"7z");
    if (!ensureDir(zdir)) { err = L"无法创建解压工具目录：" + winErr(GetLastError()); return false; }
    std::wstring zexePath = joinPath(zdir, L"7z.exe"), zdllPath = joinPath(zdir, L"7z.dll");
    if (!writeBytesFile(zexePath, zexe.data(), zexe.size()) || !writeBytesFile(zdllPath, zdll.data(), zdll.size())) {
        err = L"无法释放解压组件：" + winErr(GetLastError());
        return false;
    }
    SECURITY_ATTRIBUTES sa;
    ZeroMemory(&sa, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    HANDLE rd = nullptr, wr = nullptr;
    if (!CreatePipe(&rd, &wr, &sa, 0)) { err = L"无法创建管道：" + winErr(GetLastError()); return false; }
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
    HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    std::wstring cmd = L"\"" + zexePath + L"\" x -t7z -y -bsp1 -bso0 -bse1 -o\"" + target + L"\" \"" + g_selfPath + L"\"";
    STARTUPINFOW si;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES;
    si.wShowWindow = SW_HIDE;
    si.hStdInput = nul;
    si.hStdOutput = wr;
    si.hStdError = wr;
    PROCESS_INFORMATION pi;
    ZeroMemory(&pi, sizeof(pi));
    std::vector<wchar_t> cmdbuf(cmd.begin(), cmd.end());
    cmdbuf.push_back(L'\0');
    BOOL ok = CreateProcessW(nullptr, cmdbuf.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW, nullptr, zdir.c_str(), &si, &pi);
    CloseHandle(wr);
    CloseHandle(nul);
    if (!ok) {
        DWORD e = GetLastError();
        CloseHandle(rd);
        err = L"无法启动 7-Zip 解压：" + winErr(e);
        return false;
    }
    logLine(L"extract: " + cmd);
    std::string tail;
    char buf[4096];
    DWORD n = 0;
    int maxPct = -1, lastFiles = -1;
    while (ReadFile(rd, buf, sizeof(buf), &n, nullptr) && n > 0) {
        tail.append(buf, n);
        if (tail.size() > 2048) tail.erase(0, tail.size() - 2048);
        int pct = -1, files = -1;
        for (size_t i = 0; i < tail.size(); i++) {
            if (tail[i] != '%') continue;
            int j = (int)i - 1;
            while (j >= 0 && (tail[j] == ' ' || tail[j] == '\r' || tail[j] == '\n')) j--;
            int e = j;
            while (j >= 0 && tail[j] >= '0' && tail[j] <= '9') j--;
            if (e > j) {
                int v = atoi(tail.substr((size_t)j + 1, (size_t)(e - j)).c_str());
                if (v >= 0 && v <= 100) pct = v;
            }
            size_t k = i + 1;
            while (k < tail.size() && tail[k] == ' ') k++;
            size_t ks = k;
            while (k < tail.size() && tail[k] >= '0' && tail[k] <= '9') k++;
            if (k > ks) files = atoi(tail.substr(ks, k - ks).c_str());
        }
        if (pct >= 0 && (pct != maxPct || files != lastFiles)) {
            maxPct = pct;
            lastFiles = files;
            int outPct = 9 + pct * 85 / 100;
            std::wstring detail = (files > 0) ? (L"已释放 " + std::to_wstring(files) + L" / " + std::to_wstring(PAYLOAD_FILES) + L" 个文件")
                                              : L"正在写入程序文件";
            prog(outPct, L"正在释放文件…", detail);
        }
    }
    CloseHandle(rd);
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    removeTree(zdir);
    if (code != 0) {
        std::wstring t = trim(fromUtf8(tail));
        err = L"7-Zip 解压失败（退出码 " + std::to_wstring(code) + L"）" + (t.empty() ? L"" : (L"：" + t));
        logLine(L"extract failed: " + err);
        return false;
    }
    if (!fileExists(appExePath(target)) || !fileExists(joinPath(joinPath(target, kAppSub), L"backend\\web_server.py"))) {
        err = L"解压完成但缺少应用文件（MTKDeepLoader-Next\\ui\\release\\MTKDeepLoaderNext.exe 或 backend\\web_server.py）。";
        logLine(L"extract verify failed: " + err);
        return false;
    }
    return true;
}

static bool runInstall(const InstallOptions &optIn, const ProgressFn &prog, std::wstring &err) {
    InstallOptions o = optIn;
    o.path = normalizeDir(o.path);
    if (!validateTargetPath(o.path, err)) return false;
    std::wstring target = o.path;
    logLine(L"install start: target=" + target + L" desktop=" + (o.desktop ? L"1" : L"0") + L" launch=" + (o.launch ? L"1" : L"0"));
    prog(2, L"正在准备安装…", L"检查安装目录");
    OldInfo old = detectOld();
    std::vector<std::wstring> oldDirs = collectOldDirs();
    bool tExists = dirExists(target);
    bool tOurs = tExists && hasMarker(target);
    if (tExists && !tOurs && !dirEmpty(target)) {
        err = L"目标目录已存在且不是 MTKPreloader Tools 的安装目录：" + target + L"\n请选择一个空目录，或使用默认的安装位置。";
        return false;
    }
    if (!tExists) {
        std::wstring parent = dirName(target);
        if (!ensureDir(parent) || !ensureDir(target)) {
            err = L"无法创建安装目录：" + target + L"\n" + winErr(GetLastError()) + L"\n（可改用默认的 Program Files 目录，或选择有写入权限的位置；需要管理员权限）";
            return false;
        }
    } else {
        std::wstring probe = joinPath(target, L".mtkdl_write_test");
        FILE *f = _wfopen(probe.c_str(), L"wb");
        if (!f) { err = L"安装目录不可写：" + target + L"\n请选择有写入权限的目录。"; return false; }
        fclose(f);
        DeleteFileW(probe.c_str());
    }

    // 先关掉正在运行的程序，再动 _data / 旧目录（否则文件会被占用）
    prog(4, L"正在关闭正在运行的程序…", L"");
    killApps(target, old.dir);

    // 保留 _data：优先同卷改名（大文件也不耗时），失败再复制
    std::wstring keep = joinPath(dirName(target), L"_mtkdl_data_keep_" + std::to_wstring(GetCurrentProcessId()));
    std::wstring srcData;
    if (dirExists(appDataPath(target))) srcData = appDataPath(target);
    else {
        // 旧版本可能在「当前用户目录」或别的盘；依次找它的 _data 迁过来
        for (auto &od : oldDirs) {
            if (lower(od) == lower(target)) continue;
            if (dirExists(appDataPath(od))) { srcData = appDataPath(od); break; }
        }
    }
    bool dataKept = false;
    if (!srcData.empty()) {
        removeTree(keep);
        if (MoveFileExW(srcData.c_str(), keep.c_str(), MOVEFILE_COPY_ALLOWED)) dataKept = true;
        else if (copyTree(srcData, keep)) { removeTree(srcData); dataKept = true; }
        else logLine(L"WARN: keep _data failed: " + srcData + L" -> " + keep);
    }

    prog(6, L"正在清理旧版本…", L"");
    bool cleanOk = true;
    if (tOurs) cleanOk = removeTree(target) && cleanOk;
    for (auto &od : oldDirs) {
        if (lower(od) == lower(target)) continue;
        if (hasMarker(od)) cleanOk = removeTree(od) && cleanOk;
    }
    removeShortcuts();
    deleteUninstallKeys();
    if (!cleanOk) {
        if (dataKept) { ensureDir(dirName(appDataPath(target))); MoveFileExW(keep.c_str(), appDataPath(target).c_str(), MOVEFILE_COPY_ALLOWED); }
        err = L"无法清理旧版本文件（可能有进程仍在占用）：" + target + L"\n请关闭正在运行的程序后重试。";
        return false;
    }
    if (!ensureDir(target)) {
        if (dataKept) { ensureDir(dirName(appDataPath(target))); MoveFileExW(keep.c_str(), appDataPath(target).c_str(), MOVEFILE_COPY_ALLOWED); }
        err = L"无法创建安装目录：" + winErr(GetLastError());
        return false;
    }

    prog(8, L"正在释放文件…", L"原生 7-Zip 解压 · 约 3–5 秒");
    bool extOk = extractPayload(target, prog, err);
    if (dataKept) {
        std::wstring dstData = appDataPath(target);
        ensureDir(dirName(dstData));
        removeTree(dstData);
        bool restored = MoveFileExW(keep.c_str(), dstData.c_str(), MOVEFILE_COPY_ALLOWED) != 0;
        if (!restored) restored = copyTree(keep, dstData);
        if (restored) removeTree(keep);
        else {
            logLine(L"ERROR: _data restore failed; kept at " + keep);
            err = L"程序文件已写入，但旧的 _data 数据未能恢复到新安装目录（原数据保留在：" + keep + L"）。\n请不要删除该目录，并联系维护者。";
            extOk = false;
        }
    }
    if (!extOk) return false;

    // Program Files 默认只读：给 _data 授予「用户」修改权限，让未提权的应用也能写设置 / 备份 / 解包产物
    std::wstring dataDir = appDataPath(target);
    ensureDir(dataDir);
    if (!grantUsersModify(dataDir)) {
        logLine(L"WARN: granted ACL failed for " + dataDir);
    }

    prog(96, L"正在创建快捷方式…", L"");
    bool scOk = createShortcuts(target, o.desktop);
    if (!scOk) logLine(L"WARN: shortcut creation incomplete");

    prog(98, L"正在注册卸载信息…", L"");
    bool rgOk = writeRegistry(target);
    if (!rgOk) logLine(L"WARN: registry write failed");

    prog(99, L"正在校验安装完整性…", L"SHA256 · 版本 · 注册表");
    if (!verifyInstalled(target, err)) return false;

    prog(100, L"安装完成", L"");
    logLine(L"install ok: shortcuts=" + std::wstring(scOk ? L"1" : L"0") + L" registry=" + (rgOk ? L"1" : L"0"));
    return true;
}

// ================================================================ 卸载引擎
static std::wstring tempHelperPath() {
    wchar_t tmp[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, tmp);
    if (n == 0) return L"";
    std::wstring dir = joinPath(std::wstring(tmp, n), L"mtkdl_uninst_" + std::to_wstring(GetCurrentProcessId()));
    ensureDir(dir);
    return joinPath(dir, L"Uninstall.exe");
}
static bool spawnUninstallHelper(const std::wstring &installDir) {
    std::wstring helper = tempHelperPath();
    if (helper.empty()) return false;
    if (!CopyFileW(g_selfPath.c_str(), helper.c_str(), FALSE)) return false;
    std::wstring cmd = L"\"" + helper + L"\" /helper \"" + installDir + L"\"";
    std::vector<wchar_t> cb(cmd.begin(), cmd.end());
    cb.push_back(L'\0');
    STARTUPINFOW si;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi;
    ZeroMemory(&pi, sizeof(pi));
    BOOL ok = CreateProcessW(nullptr, cb.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, dirName(helper).c_str(), &si, &pi);
    if (ok) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
    return ok == TRUE;
}
static void scheduleSelfDelete(const std::wstring &self) {
    MoveFileExW(self.c_str(), nullptr, MOVEFILE_DELAY_UNTIL_REBOOT);
    std::wstring dir = dirName(self);
    std::wstring parent = dirName(dir);
    // 关键：cmd 的工作目录必须在临时目录的父目录，否则 rmdir 会因"目录正在使用"失败（helper 的 cwd 曾是自己的临时目录）。
    // 重复几次，给 helper 进程退出与文件句柄释放留出时间。
    std::wstring one = L"ping -n 2 127.0.0.1 >nul & del /f /q \"" + self + L"\" 2>nul & rmdir \"" + dir + L"\" 2>nul";
    std::wstring cmd = L"cmd.exe /c " + one + L" & " + one + L" & " + one;
    std::vector<wchar_t> cb(cmd.begin(), cmd.end());
    cb.push_back(L'\0');
    STARTUPINFOW si;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    PROCESS_INFORMATION pi;
    ZeroMemory(&pi, sizeof(pi));
    if (CreateProcessW(nullptr, cb.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, parent.c_str(), &si, &pi)) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
}
static std::wstring appWebViewProfile() {
    return joinPath(joinPath(knownDir(CSIDL_LOCAL_APPDATA), L"Kazaf-DeepSeek harness"), L"MTKDeepLoaderNext");
}
static int runUninstallHelper(const std::wstring &dirRaw) {
    std::wstring dir = normalizeDir(dirRaw);
    wchar_t tmp[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, tmp);
    if (n > 0) g_logPath = joinPath(std::wstring(tmp, n), L"MTKDeepLoaderNext-Uninstall.log");
    logLine(L"uninstall helper start: " + dir);
    Sleep(650);
    killApps(dir, L"");
    removeShortcuts();
    deleteUninstallKeys();
    std::wstring profile = appWebViewProfile();
    bool dirGone = false, profGone = false;
    for (int i = 0; i < 90; i++) {
        if (!dirGone) {
            if (!dirExists(dir)) dirGone = true;
            else { removeTree(dir); dirGone = !dirExists(dir); }
        }
        if (!profGone) {
            if (!dirExists(profile)) profGone = true;
            else { removeTree(profile); profGone = !dirExists(profile); }
        }
        if (dirGone && profGone) break;
        Sleep(400);
    }
    logLine(L"uninstall helper done: dirGone=" + std::wstring(dirGone ? L"1" : L"0") + L" profileGone=" + (profGone ? L"1" : L"0"));
    scheduleSelfDelete(g_selfPath);
    return 0;
}

// ================================================================ WebView2 COM helpers（仿 webhost.cpp）
template <class I>
class ComObject : public I {
    LONG refs_ = 1;
    IID iid_;
public:
    explicit ComObject(const IID &iid) : iid_(iid) {}
    virtual ~ComObject() = default;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void **ppv) override {
        if (!ppv) return E_POINTER;
        if (IsEqualIID(riid, IID_IUnknown) || IsEqualIID(riid, iid_)) { *ppv = static_cast<I *>(this); AddRef(); return S_OK; }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return (ULONG)InterlockedIncrement(&refs_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = (ULONG)InterlockedDecrement(&refs_);
        if (!r) delete this;
        return r;
    }
};
using CreateEnvFn = HRESULT(STDAPICALLTYPE *)(PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions *,
                                              ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *);

class NativeWindow {
public:
    using MsgFn = std::function<void(const std::wstring &)>;

    bool create(int logicalW, int logicalH, const std::wstring &title, MsgFn onMsg) {
        onMsg_ = std::move(onMsg);
        WNDCLASSW wc;
        ZeroMemory(&wc, sizeof(wc));
        wc.style = CS_DROPSHADOW;
        wc.lpfnWndProc = &NativeWindow::wndProc;
        wc.hInstance = g_inst;
        wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
        wc.hIcon = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(IDI_APP), IMAGE_ICON, 0, 0, LR_DEFAULTCOLOR);
        wc.lpszClassName = L"MTKDLSetupWindow";
        RegisterClassW(&wc);
        HDC sdc = GetDC(nullptr);
        int dpi = GetDeviceCaps(sdc, LOGPIXELSX);
        ReleaseDC(nullptr, sdc);
        if (dpi <= 0) dpi = 96;
        scale_ = dpi / 96.0;
        int W = MulDiv(logicalW, dpi, 96), H = MulDiv(logicalH, dpi, 96);
        int sw = GetSystemMetrics(SM_CXSCREEN), sh = GetSystemMetrics(SM_CYSCREEN);
        int x = (sw - W) / 2, y = (sh - H) / 2 - MulDiv(24, dpi, 96);
        hwnd_ = CreateWindowExW(WS_EX_APPWINDOW, wc.lpszClassName, title.c_str(), WS_POPUP, x, y, W, H, nullptr, nullptr, g_inst, this);
        if (!hwnd_) return false;
        int rad = MulDiv(24, dpi, 96);
        HRGN rgn = CreateRoundRectRgn(0, 0, W + 1, H + 1, rad, rad);
        SetWindowRgn(hwnd_, rgn, TRUE);
        ShowWindow(hwnd_, SW_SHOWNORMAL);
        // 安装器属于用户主动启动的窗口：置前（失败也不影响功能；否则被浏览器遮挡时 WebView2 可能不绘制）
        SetWindowPos(hwnd_, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
        SetWindowPos(hwnd_, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
        UpdateWindow(hwnd_);
        SetForegroundWindow(hwnd_);
        SetTimer(hwnd_, 1, 33, nullptr);
        return true;
    }

    HWND hwnd() const { return hwnd_; }

    bool startWebView() {
        std::string loader;
        if (!loadResourceBytes(IDR_WEBVIEW2_LOADER, loader)) return false;
        // 缓存 WebView2Loader.dll（很小）：避免每次安装都往 %TEMP% 留一个被占用的 DLL
        std::wstring cacheDir = joinPath(appWebViewProfile(), L"SetupCache");
        std::wstring dll = joinPath(cacheDir, L"WebView2Loader.dll");
        bool needWrite = true;
        WIN32_FILE_ATTRIBUTE_DATA fad;
        if (GetFileAttributesExW(dll.c_str(), GetFileExInfoStandard, &fad) &&
            (unsigned long long)fad.nFileSizeLow == loader.size()) needWrite = false;
        if (needWrite) {
            if (!ensureDir(cacheDir) || !writeBytesFile(dll, loader.data(), loader.size())) {
                if (!ensureTempDir()) return false;
                dll = joinPath(g_tempDir, L"WebView2Loader.dll");
                if (!writeBytesFile(dll, loader.data(), loader.size())) return false;
            }
        }
        HMODULE h = LoadLibraryW(dll.c_str());
        if (!h) h = LoadLibraryW(L"WebView2Loader.dll");
        if (!h) return false;
        createEnv_ = (CreateEnvFn)(void *)GetProcAddress(h, "CreateCoreWebView2EnvironmentWithOptions");
        if (!createEnv_) return false;
        ensureDir(g_webviewDataDir);
        auto *handler = new EnvHandler(this, [this](HRESULT hr, ICoreWebView2Environment *env) {
            if (FAILED(hr) || !env) { failed_ = true; onWebFailed(); return; }
            env_ = env;
            env_->AddRef();
            HRESULT hr2 = env_->CreateCoreWebView2Controller(hwnd_, new ControllerHandler(this));
            if (FAILED(hr2)) { failed_ = true; onWebFailed(); }
        });
        HRESULT hr = createEnv_(nullptr, g_webviewDataDir.c_str(), nullptr, handler);
        if (FAILED(hr)) { handler->Release(); failed_ = true; onWebFailed(); return false; }
        return true;
    }

    void setHtml(std::wstring html) { html_ = std::move(html); }

    void postJson(const std::wstring &json) {
        if (webview_) webview_->PostWebMessageAsJson(json.c_str());
    }
    // 线程安全：把 JSON 交给 UI 线程再发给页面
    void postJsonAsync(const std::wstring &json) {
        if (!hwnd_) return;
        PostMessageW(hwnd_, WM_APP_JSON, 0, (LPARAM)new std::wstring(json));
    }
    bool webReady() const { return webShown_; }
    bool installing() const { return installing_.load(); }
    void setInstalling(bool v) { installing_.store(v); }
    void setOnWebFail(std::function<void()> fn) { onWebFail_ = std::move(fn); }
    void setBeforeNavigate(std::function<void()> fn) { beforeNavigate_ = std::move(fn); }
    void setAutoClick(const std::wstring &sel) { autoClick_ = sel; }
    void enableTestHooks() {
        const wchar_t *d = _wgetenv(L"MTKDL_SETUP_SHOT_DIR");
        shotDir_ = d ? d : L"";
        const wchar_t *a = _wgetenv(L"MTKDL_SETUP_AUTOTEST");
        autoTest_ = a && wcscmp(a, L"0") != 0;
        const wchar_t *c = _wgetenv(L"MTKDL_SETUP_AUTOCLOSE_MS");
        autoCloseMs_ = c ? _wtoi(c) : 0;
        const wchar_t *drv = _wgetenv(L"MTKDL_SETUP_AUTODRIVE");
        autoDrive_ = drv ? trim(drv) : L"";
        const wchar_t *pth = _wgetenv(L"MTKDL_SETUP_AUTOPATH");
        autoPath_ = pth ? trim(pth) : L"";
        const wchar_t *dl = _wgetenv(L"MTKDL_SETUP_AUTOCLICK_DELAY_MS");
        if (dl) {
            int v = _wtoi(dl);
            if (v >= 100 && v <= 15000) autoClickDelayMs_ = v;
        }
        if (!shotDir_.empty()) ensureDir(shotDir_);
    }
    void scheduleShot(const std::wstring &name, int delayMs) {
        if (shotDir_.empty()) return;
        std::wstring path = joinPath(shotDir_, name);
        std::thread([this, path, delayMs] {
            Sleep(delayMs);
            PostMessageW(hwnd_, WM_APP_CAPTURE, 0, (LPARAM)new std::wstring(path));
        }).detach();
    }
    void afterFinished(bool ok) {
        if (!shotDir_.empty()) scheduleShot(ok ? L"03_done.png" : L"04_error.png", 700);
        if (autoCloseMs_ > 0) {
            int ms = autoCloseMs_;
            std::thread([this, ms] {
                Sleep(ms);
                PostMessageW(hwnd_, WM_APP_CLOSE, 0, 0);
            }).detach();
        }
    }

protected:
    void onControllerReady(HRESULT hr, ICoreWebView2Controller *controller) {
        if (FAILED(hr) || !controller) { failed_ = true; onWebFailed(); return; }
        controller_ = controller;
        controller_->AddRef();
        if (FAILED(controller_->get_CoreWebView2(&webview_)) || !webview_) { failed_ = true; onWebFailed(); return; }
        ICoreWebView2Settings *st = nullptr;
        if (SUCCEEDED(webview_->get_Settings(&st)) && st) {
            st->put_IsStatusBarEnabled(FALSE);
            st->put_IsZoomControlEnabled(FALSE);
            st->put_AreDefaultContextMenusEnabled(FALSE);
            st->put_AreDevToolsEnabled(FALSE);
            st->put_IsBuiltInErrorPageEnabled(FALSE);
            st->Release();
        }
        ICoreWebView2Controller2 *c2 = nullptr;
        if (SUCCEEDED(controller_->QueryInterface(IID_ICoreWebView2Controller2, (void **)&c2)) && c2) {
            COREWEBVIEW2_COLOR bg = {255, 4, 7, 15};
            c2->put_DefaultBackgroundColor(bg);
            c2->Release();
        }
        EventRegistrationToken tok{};
        auto *wm = new WebMsgHandler(this, [this](const std::wstring &json) { if (onMsg_) onMsg_(json); });
        webview_->add_WebMessageReceived(wm, &tok);
        wm->Release();
        auto *nav = new NavHandler(this, [this](HRESULT h, ICoreWebView2NavigationCompletedEventArgs *args) {
            BOOL ok = FALSE;
            if (args) args->get_IsSuccess(&ok);
            logLine(L"ui nav-completed ok=" + std::wstring(ok ? L"1" : L"0"));
            if (ok) {
                webShown_ = true;
                if (controller_) controller_->put_IsVisible(TRUE);
                KillTimer(hwnd_, 1);
                InvalidateRect(hwnd_, nullptr, TRUE);
                // 自检钩子（只在设置了 MTKDL_SETUP_* 环境变量时生效，不影响正常安装）
                if (!shotDir_.empty()) scheduleShot(L"01_ready.png", 550);
                if (autoTest_ && !autoClick_.empty()) {
                    std::wstring sel = autoClick_, drv = autoDrive_, pth = autoPath_;
                    int delay = autoClickDelayMs_;
                    std::thread([this, sel, drv, pth, delay] {
                        if (!drv.empty()) {
                            Sleep(450);
                            std::wstring ds = L".dchip[data-letter=\"" + drv + L"\"]";
                            PostMessageW(hwnd_, WM_APP_CLICK, 0, (LPARAM)new std::wstring(ds));
                            Sleep(550);
                        }
                        if (!pth.empty()) {
                            Sleep(250);
                            PostMessageW(hwnd_, WM_APP_AUTOPATH, 0, (LPARAM)new std::wstring(pth));
                            Sleep(400);
                        }
                        Sleep(delay);
                        PostMessageW(hwnd_, WM_APP_CLICK, 0, (LPARAM)new std::wstring(sel));
                        Sleep(1100);
                        if (!shotDir_.empty())
                            PostMessageW(hwnd_, WM_APP_CAPTURE, 0, (LPARAM)new std::wstring(joinPath(shotDir_, L"02_progress.png")));
                    }).detach();
                }
            } else {
                failed_ = true;
                onWebFailed();
            }
        });
        webview_->add_NavigationCompleted(nav, &tok);
        nav->Release();
        controller_->put_IsVisible(FALSE);
        syncBounds();
        if (beforeNavigate_) beforeNavigate_();
        if (html_.empty()) html_ = L"<html><body style='background:#04070f;color:#fff'>loading</body></html>";
        // 用临时 html 文件 + file:// 导航：WebView2 的 postMessage 桥在 file 页面稳定可用；
        // NavigateToString（about:blank 源）在部分运行时版本里拿不到 window.chrome.webview。
        bool navStarted = false;
        if (ensureTempDir()) {
            std::wstring htmlPath = joinPath(g_tempDir, L"ui.html");
            std::string u8 = toUtf8(html_);
            if (writeBytesFile(htmlPath, u8.data(), u8.size())) {
                wchar_t url[4096];
                DWORD n = 4096;
                if (SUCCEEDED(UrlCreateFromPathW(htmlPath.c_str(), url, &n, 0))) {
                    logLine(L"ui navigate file: " + std::wstring(url) + L" bytes=" + std::to_wstring(u8.size()));
                    webview_->Navigate(url);
                    navStarted = true;
                }
            }
        }
        if (!navStarted) {
            logLine(L"ui navigate fallback NavigateToString bytes=" + std::to_wstring(html_.size()));
            webview_->NavigateToString(html_.c_str());
        }
    }

    void syncBounds() {
        if (!controller_ || !hwnd_) return;
        RECT rc;
        GetClientRect(hwnd_, &rc);
        controller_->put_Bounds(rc);
    }
    void onWebFailed() {
        if (webFailedShown_) return;
        webFailedShown_ = true;
        if (onWebFail_) onWebFail_();
    }

    void captureTo(const std::wstring &path) {
        if (!webview_) return;
        IStream *st = nullptr;
        if (FAILED(CreateStreamOnHGlobal(nullptr, TRUE, &st)) || !st) return;
        auto *h = new CaptureHandler([st, path](HRESULT hr) {
            if (SUCCEEDED(hr)) {
                HGLOBAL g = nullptr;
                if (SUCCEEDED(GetHGlobalFromStream(st, &g)) && g) {
                    const SIZE_T n = GlobalSize(g);
                    void *p = GlobalLock(g);
                    if (p && n > 0) {
                        FILE *f = _wfopen(path.c_str(), L"wb");
                        if (f) { fwrite(p, 1, n, f); fclose(f); }
                    }
                    if (p) GlobalUnlock(g);
                }
            }
            st->Release();
        });
        webview_->CapturePreview(COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG, st, h);
        h->Release();
    }

    static LRESULT CALLBACK wndProc(HWND h, UINT m, WPARAM w, LPARAM l) {
        NativeWindow *self = (NativeWindow *)GetWindowLongPtrW(h, GWLP_USERDATA);
        if (m == WM_NCCREATE) {
            CREATESTRUCTW *cs = (CREATESTRUCTW *)l;
            self = (NativeWindow *)cs->lpCreateParams;
            SetWindowLongPtrW(h, GWLP_USERDATA, (LONG_PTR)self);
            self->hwnd_ = h;
            return DefWindowProcW(h, m, w, l);
        }
        if (!self) return DefWindowProcW(h, m, w, l);
        switch (m) {
            case WM_PAINT: {
                PAINTSTRUCT ps;
                HDC hdc = BeginPaint(h, &ps);
                if (!self->webShown_) self->paintSplash(hdc);
                EndPaint(h, &ps);
                return 0;
            }
            case WM_ERASEBKGND:
                return self->webShown_ ? 0 : 1;
            case WM_TIMER:
                if (w == 1 && !self->webShown_) InvalidateRect(h, nullptr, FALSE);
                return 0;
            case WM_APP_JSON: {
                std::wstring *s = (std::wstring *)l;
                if (s) {
                    if (self->webview_) self->webview_->PostWebMessageAsJson(s->c_str());
                    delete s;
                }
                return 0;
            }
            case WM_APP_CAPTURE: {
                std::wstring *p = (std::wstring *)l;
                if (p) {
                    self->captureTo(*p);
                    delete p;
                }
                return 0;
            }
            case WM_APP_CLICK: {
                std::wstring *p = (std::wstring *)l;
                if (p) {
                    if (self->webview_) {
                        std::wstring js = L"document.querySelector('" + *p + L"').click();";
                        logLine(L"ui auto-click: " + *p);
                        auto *h = new ScriptDone();
                        self->webview_->ExecuteScript(js.c_str(), h);
                        h->Release();
                    }
                    delete p;
                }
                return 0;
            }
            case WM_APP_AUTOPATH: {
                std::wstring *p = (std::wstring *)l;
                if (p) {
                    if (self->webview_) {
                        // 自检钩子：模拟用户在「安装到」输入框里手填路径（输入事件会让页面同步 state.path）
                        std::wstring js = L"(function(){var i=document.getElementById('pathInput');if(i){i.value=" + jstr(*p) +
                                          L";i.dispatchEvent(new Event('input',{bubbles:true}));}})();";
                        logLine(L"ui auto-type path: " + *p);
                        auto *h = new ScriptDone();
                        self->webview_->ExecuteScript(js.c_str(), h);
                        h->Release();
                    }
                    delete p;
                }
                return 0;
            }
            case WM_APP_CLOSE:
                if (!self->installing_.load()) DestroyWindow(h);
                return 0;
            case WM_CLOSE:
                if (self->installing_.load()) return 0;   // 安装中不允许关闭
                DestroyWindow(h);
                return 0;
            case WM_DESTROY:
                KillTimer(h, 1);
                PostQuitMessage(0);
                return 0;
            case WM_SIZE:
                self->syncBounds();
                return 0;
            default:
                return DefWindowProcW(h, m, w, l);
        }
    }

    void paintSplash(HDC hdc) {
        RECT rc;
        GetClientRect(hwnd_, &rc);
        int W = rc.right, H = rc.bottom;
        Gdiplus::Graphics g(hdc);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        {
            Gdiplus::LinearGradientBrush bg(Gdiplus::Point(0, 0), Gdiplus::Point(W, H), Gdiplus::Color(255, 11, 29, 60), Gdiplus::Color(255, 4, 7, 15));
            g.FillRectangle(&bg, 0, 0, W, H);
        }
        {
            // 柔和光晕（不用模糊，纯半透明渐变椭圆）
            Gdiplus::GraphicsPath path;
            path.AddEllipse(-W / 4, -H / 3, W * 3 / 4, H * 3 / 4);
            Gdiplus::PathGradientBrush pgb(&path);
            pgb.SetCenterColor(Gdiplus::Color(110, 40, 90, 200));
            Gdiplus::Color surround[1] = {Gdiplus::Color(0, 40, 90, 200)};
            int cnt = 1;
            pgb.SetSurroundColors(surround, &cnt);
            g.FillPath(&pgb, &path);
        }
#if !defined(UNINSTALL_MODE)
        std::wstring title = L"MTKPreloader Tools";
        std::wstring sub = L"正在准备安装…";
        std::wstring tip = L"原生安装器 · 7-Zip 极速解压";
#else
        std::wstring title = L"MTKPreloader Tools";
        std::wstring sub = L"正在准备卸载…";
        std::wstring tip = L"卸载程序";
#endif
        int logoSize = MulDiv(108, (int)(scale_ * 96 + 0.5), 96);
        if (g_logo) {
            int lx = (W - logoSize) / 2, ly = (int)(H * 0.27);
            g.DrawImage(g_logo, lx, ly, logoSize, logoSize);
        }
        Gdiplus::FontFamily fam(L"Microsoft YaHei UI");
        {
            Gdiplus::Font f(&fam, (Gdiplus::REAL)(26 * scale_), Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
            Gdiplus::StringFormat sf;
            sf.SetAlignment(Gdiplus::StringAlignmentCenter);
            sf.SetLineAlignment(Gdiplus::StringAlignmentCenter);
            Gdiplus::SolidBrush br(Gdiplus::Color(255, 238, 244, 255));
            g.DrawString(title.c_str(), -1, &f, Gdiplus::PointF((Gdiplus::REAL)(W / 2), (Gdiplus::REAL)(H * 0.56)), &sf, &br);
        }
        {
            Gdiplus::Font f(&fam, (Gdiplus::REAL)(13 * scale_), Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
            Gdiplus::StringFormat sf;
            sf.SetAlignment(Gdiplus::StringAlignmentCenter);
            sf.SetLineAlignment(Gdiplus::StringAlignmentCenter);
            Gdiplus::SolidBrush br(Gdiplus::Color(255, 157, 176, 208));
            g.DrawString(sub.c_str(), -1, &f, Gdiplus::PointF((Gdiplus::REAL)(W / 2), (Gdiplus::REAL)(H * 0.56 + 44 * scale_)), &sf, &br);
            Gdiplus::Font f2(&fam, (Gdiplus::REAL)(10.5 * scale_), Gdiplus::FontStyleRegular, Gdiplus::UnitPixel);
            Gdiplus::SolidBrush br2(Gdiplus::Color(255, 111, 130, 163));
            g.DrawString(tip.c_str(), -1, &f2, Gdiplus::PointF((Gdiplus::REAL)(W / 2), (Gdiplus::REAL)(H * 0.56 + 70 * scale_)), &sf, &br2);
        }
        {
            // 不确定进度条（与工具同一套青蓝渐变）
            int bw = MulDiv(240, (int)(scale_ * 96 + 0.5), 96), bh = MulDiv(6, (int)(scale_ * 96 + 0.5), 96);
            int bx = (W - bw) / 2, by = (int)(H * 0.80);
            Gdiplus::GraphicsPath track;
            track.AddArc(bx, by, bh, bh, 90, 180);
            track.AddArc(bx + bw - bh, by, bh, bh, 270, 180);
            track.CloseFigure();
            Gdiplus::SolidBrush tb(Gdiplus::Color(255, 14, 24, 48));
            g.FillPath(&tb, &track);
            ULONGLONG t = GetTickCount64() % 1600;
            int pos = (int)(t * (bw + 90) / 1600) - 90;
            int sx = std::max(bx, bx + pos), ex = std::min(bx + bw, bx + pos + 90);
            if (ex > sx) {
                Gdiplus::GraphicsPath fill;
                fill.AddArc(sx, by, bh, bh, 90, 180);
                fill.AddArc(ex - bh, by, bh, bh, 270, 180);
                fill.CloseFigure();
                Gdiplus::LinearGradientBrush fb(Gdiplus::Point(bx, 0), Gdiplus::Point(bx + bw, 0), Gdiplus::Color(255, 124, 196, 255), Gdiplus::Color(255, 94, 234, 212));
                g.FillPath(&fb, &fill);
            }
        }
    }

public:
    class EnvHandler : public ComObject<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler> {
        NativeWindow *w_;
        std::function<void(HRESULT, ICoreWebView2Environment *)> fn_;
    public:
        EnvHandler(NativeWindow *w, std::function<void(HRESULT, ICoreWebView2Environment *)> fn)
            : ComObject(IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Environment *env) override {
            if (fn_) fn_(hr, env);
            return S_OK;
        }
    };
    class ControllerHandler : public ComObject<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler> {
        NativeWindow *w_;
    public:
        explicit ControllerHandler(NativeWindow *w)
            : ComObject(IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler), w_(w) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Controller *c) override {
            w_->onControllerReady(hr, c);
            return S_OK;
        }
    };
    class WebMsgHandler : public ComObject<ICoreWebView2WebMessageReceivedEventHandler> {
        NativeWindow *w_;
        std::function<void(const std::wstring &)> fn_;
    public:
        WebMsgHandler(NativeWindow *w, std::function<void(const std::wstring &)> fn)
            : ComObject(IID_ICoreWebView2WebMessageReceivedEventHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2 *, ICoreWebView2WebMessageReceivedEventArgs *args) override {
            LPWSTR js = nullptr;
            if (args && SUCCEEDED(args->get_WebMessageAsJson(&js)) && js) {
                if (fn_) fn_(js);
                CoTaskMemFree(js);
            }
            return S_OK;
        }
    };
    class NavHandler : public ComObject<ICoreWebView2NavigationCompletedEventHandler> {
        NativeWindow *w_;
        std::function<void(HRESULT, ICoreWebView2NavigationCompletedEventArgs *)> fn_;
    public:
        NavHandler(NativeWindow *w, std::function<void(HRESULT, ICoreWebView2NavigationCompletedEventArgs *)> fn)
            : ComObject(IID_ICoreWebView2NavigationCompletedEventHandler), w_(w), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2 *, ICoreWebView2NavigationCompletedEventArgs *args) override {
            if (fn_) fn_(S_OK, args);
            return S_OK;
        }
    };
    class CaptureHandler : public ComObject<ICoreWebView2CapturePreviewCompletedHandler> {
        std::function<void(HRESULT)> fn_;
    public:
        explicit CaptureHandler(std::function<void(HRESULT)> fn)
            : ComObject(IID_ICoreWebView2CapturePreviewCompletedHandler), fn_(std::move(fn)) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr) override {
            if (fn_) fn_(hr);
            return S_OK;
        }
    };
    class ScriptDone : public ComObject<ICoreWebView2ExecuteScriptCompletedHandler> {
    public:
        ScriptDone() : ComObject(IID_ICoreWebView2ExecuteScriptCompletedHandler) {}
        HRESULT STDMETHODCALLTYPE Invoke(HRESULT, LPCWSTR) override { return S_OK; }
    };

private:
    HWND hwnd_ = nullptr;
    MsgFn onMsg_;
    std::function<void()> onWebFail_, beforeNavigate_;
    std::wstring html_;
    CreateEnvFn createEnv_ = nullptr;
    ICoreWebView2Environment *env_ = nullptr;
    ICoreWebView2Controller *controller_ = nullptr;
    ICoreWebView2 *webview_ = nullptr;
    bool webShown_ = false, failed_ = false, webFailedShown_ = false;
    double scale_ = 1.0;
    std::atomic<bool> installing_{false};
    std::wstring shotDir_, autoClick_, autoDrive_, autoPath_;
    int autoClickDelayMs_ = 900;
    bool autoTest_ = false;
    int autoCloseMs_ = 0;
};

// ================================================================ 界面 ↔ 逻辑
static std::wstring g_html;
static std::wstring g_logoData; // not used; logo embedded by build into html
static std::wstring g_initPath;
static OldInfo g_old;
static std::atomic<bool> g_uiBusy{false};
static std::atomic<bool> g_fallbackShown{false};

static std::wstring humanBytes(unsigned long long b) {
    wchar_t t[64];
    if (b >= (1ULL << 30)) swprintf(t, 64, L"%.1f GB", b / 1073741824.0);
    else swprintf(t, 64, L"%.0f MB", b / 1048576.0);
    return t;
}
static std::wstring drivesJson() {
    std::wstring out = L"[";
    bool first = true;
    for (auto &d : fixedDrives()) {
        std::wstring root = d + L"\\";
        ULARGE_INTEGER avail{}, total{}, totalFree{};
        if (!GetDiskFreeSpaceExW(root.c_str(), &avail, &total, &totalFree)) continue;
        wchar_t label[128] = {0};
        wchar_t fs[32] = {0};
        GetVolumeInformationW(root.c_str(), label, 128, nullptr, nullptr, nullptr, fs, 32);
        if (!first) out += L",";
        first = false;
        out += L"{\"letter\":" + jstr(d) + L",\"label\":" + jstr(label) + L",\"freeBytes\":" + std::to_wstring((unsigned long long)avail.QuadPart) +
               L",\"totalBytes\":" + std::to_wstring((unsigned long long)total.QuadPart) +
               L",\"freeText\":" + jstr(humanBytes(avail.QuadPart)) + L",\"totalText\":" + jstr(humanBytes(total.QuadPart)) +
               L",\"path\":" + jstr(programFilesTarget(d)) + L"}";
    }
    out += L"]";
    return out;
}
static void sendInit(NativeWindow &win, const std::wstring &path) {
    std::wstring j = L"{\"type\":\"init\",\"path\":" + jstr(path) + L",\"version\":" + jstr(APP_VERSION) +
                     L",\"hasOld\":" + (g_old.found ? L"true" : L"false") + L",\"oldVersion\":" + jstr(g_old.version) +
                     L",\"oldDir\":" + jstr(g_old.dir) + L",\"running\":" + (isAppRunning() ? L"true" : L"false") +
                     L",\"logPath\":" + jstr(g_logPath) + L",\"drives\":" + drivesJson() +
                     L",\"defaultPath\":" + jstr(defaultInstallDir()) + L"}";
    win.postJson(j);
}
static void sendProgress(NativeWindow &win, int pct, const std::wstring &phase, const std::wstring &detail) {
    std::wstring j = L"{\"type\":\"progress\",\"pct\":" + num(pct) + L",\"phase\":" + jstr(phase) + L",\"detail\":" + jstr(detail) + L"}";
    win.postJsonAsync(j);
}
static void sendDone(NativeWindow &win, const std::wstring &path, bool launched) {
    std::wstring j = L"{\"type\":\"done\",\"path\":" + jstr(path) + L",\"launched\":" + (launched ? L"true" : L"false") + L"}";
    win.postJsonAsync(j);
}
static void sendError(NativeWindow &win, const std::wstring &msg) {
    std::wstring j = L"{\"type\":\"error\",\"message\":" + jstr(msg) + L",\"logPath\":" + jstr(g_logPath) + L"}";
    win.postJsonAsync(j);
}

static bool pickFolder(HWND owner, const std::wstring &initial, std::wstring &out) {
    IFileOpenDialog *dlg = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_FileOpenDialog, nullptr, CLSCTX_INPROC_SERVER, IID_IFileOpenDialog, (void **)&dlg);
    if (FAILED(hr) || !dlg) return false;
    DWORD opts = 0;
    dlg->GetOptions(&opts);
    dlg->SetOptions(opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST);
    dlg->SetTitle(L"选择 MTKPreloader Tools 的安装目录");
    if (!initial.empty()) {
        IShellItem *it = nullptr;
        if (SUCCEEDED(SHCreateItemFromParsingName(initial.c_str(), nullptr, IID_IShellItem, (void **)&it)) && it) {
            dlg->SetFolder(it);
            it->Release();
        }
    }
    bool ok = false;
    if (SUCCEEDED(dlg->Show(owner))) {
        IShellItem *it = nullptr;
        if (SUCCEEDED(dlg->GetResult(&it)) && it) {
            PWSTR p = nullptr;
            if (SUCCEEDED(it->GetDisplayName(SIGDN_FILESYSPATH, &p)) && p) {
                out = p;
                CoTaskMemFree(p);
                ok = true;
            }
            it->Release();
        }
    }
    dlg->Release();
    return ok;
}

// ================================================================ 程序入口
static void readHtmlFromResource() {
    std::string bytes;
    if (loadResourceBytes(IDR_HTML, bytes)) g_html = fromUtf8(bytes);
}

static void initGlobals() {
    g_selfPath = [] {
        wchar_t b[32768];
        DWORD n = GetModuleFileNameW(nullptr, b, 32768);
        return std::wstring(b, n);
    }();
    wchar_t tmp[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, tmp);
    std::wstring tmpdir = (n > 0) ? std::wstring(tmp, n) : L"";
    if (g_args.log.empty()) g_logPath = joinPath(tmpdir, g_args.update ? L"MTKPreloaderTools-Update.log" : L"MTKDeepLoaderNext-Setup.log");
    else { g_logPath = g_args.log; if (!g_logPath.empty() && g_logPath.find(L':') == std::wstring::npos) g_logPath = fullPath(g_logPath); }
    g_webviewDataDir = joinPath(appWebViewProfile(), L"WebView2");
}

static void parseArgs() {
    int argc = 0;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return;
    for (int i = 1; i < argc; i++) {
        std::wstring a = argv[i], al = lower(a);
        if (al == L"/verysilent" || al == L"/silent" || al == L"/s" || al == L"/quiet" || al == L"/suppressmsgboxes" ||
            al == L"/norestart" || al == L"/sp-" || al == L"/closeapplications") {
            g_args.silent = true;
        } else if (al.rfind(L"/dir=", 0) == 0) {
            g_args.dir = normalizeDir(a.substr(5));
            g_args.dirSet = !g_args.dir.empty();
        } else if (al.rfind(L"/log=", 0) == 0) {
            g_args.log = stripQuotes(a.substr(5));
        } else if (al.rfind(L"/tasks=", 0) == 0) {
            std::wstring t = lower(a.substr(7));
            if (t.find(L"!desktopicon") != std::wstring::npos) g_args.desktop = false;
            else if (t.find(L"desktopicon") != std::wstring::npos) g_args.desktop = true;
        } else if (al == L"/norun") {
            g_args.launch = false; g_args.launchSet = true;
        } else if (al == L"/run") {
            g_args.launch = true; g_args.launchSet = true;
        } else if (al == L"/update") {
            // 应用内更新：后台静默模式，目标 = 已安装目录；校验通过后重新打开
            g_args.update = true; g_args.silent = true; g_args.launch = true; g_args.launchSet = true;
            g_args.desktop = true;
        } else if (al == L"/helper" && i + 1 < argc) {
            g_args.helper = true;
            g_args.helperDir = argv[++i];
        } else if (al.rfind(L"/helper=", 0) == 0) {
            g_args.helper = true;
            g_args.helperDir = stripQuotes(a.substr(8));
        }
    }
    LocalFree(argv);
}

#ifndef UNINSTALL_MODE
// ---------------------------------------------------------------- 安装器 UI
static void showClassicFallback();

static int runSetupUi() {
    readHtmlFromResource();
    logLine(L"ui start: html bytes=" + std::to_wstring(g_html.size()) + L" log=" + g_logPath);
    g_old = detectOld();
    bool oldInPF = g_old.found && lower(g_old.dir).find(L"\\program files\\") != std::wstring::npos;
    g_initPath = g_args.dirSet ? g_args.dir : (oldInPF ? g_old.dir : defaultInstallDir());
    NativeWindow win;
    bool webOk = false;
    win.setOnWebFail([&] { showClassicFallback(); });
    win.enableTestHooks();
    {
        const wchar_t *ac = _wgetenv(L"MTKDL_SETUP_AUTOCLICK");
        win.setAutoClick(ac && *ac ? trim(ac) : L"#btnInstall");
    }
    win.create(SETUP_WINDOW_W, SETUP_WINDOW_H, L"MTKPreloader Tools · 安装程序", [&](const std::wstring &json) {
        std::wstring cmd = jsonStr(json, L"cmd");
        logLine(L"ui cmd: " + cmd);
        if (cmd == L"ready") {
            sendInit(win, g_initPath);
        } else if (cmd == L"changePath") {
            std::wstring cur = normalizeDir(jsonStr(json, L"path"));
            if (cur.empty()) cur = g_initPath;
            std::wstring picked;
            if (pickFolder(win.hwnd(), cur, picked) && !picked.empty()) {
                g_initPath = normalizeDir(picked);
                win.postJson(L"{\"type\":\"path\",\"path\":" + jstr(g_initPath) + L"}");
            }
        } else if (cmd == L"selectDrive") {
            std::wstring letter = trim(jsonStr(json, L"letter"));
            if (letter.size() == 1) letter += L":";
            if (letter.size() >= 2) {
                letter[0] = (wchar_t)towupper(letter[0]);
                letter = letter.substr(0, 2);
            }
            bool ok = false;
            for (auto &d : fixedDrives()) if (lower(d) == lower(letter)) ok = true;
            if (ok) {
                g_initPath = programFilesTarget(letter);
                logLine(L"ui selectDrive: " + letter + L" -> " + g_initPath);
                win.postJson(L"{\"type\":\"path\",\"path\":" + jstr(g_initPath) + L",\"letter\":" + jstr(letter) + L"}");
            }
        } else if (cmd == L"drag") {
            ReleaseCapture();
            SendMessageW(win.hwnd(), WM_NCLBUTTONDOWN, HTCAPTION, 0);
        } else if (cmd == L"close") {
            if (!win.installing()) DestroyWindow(win.hwnd());
        } else if (cmd == L"openPath") {
            std::wstring p = normalizeDir(jsonStr(json, L"path"));
            if (!p.empty() && dirExists(p)) ShellExecuteW(nullptr, L"open", p.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        } else if (cmd == L"launch") {
            std::wstring p = normalizeDir(jsonStr(json, L"path"));
            if (p.empty()) p = g_initPath;
            if (!launchApp(p)) sendError(win, L"无法启动 MTKPreloader Tools（找不到程序文件）。");
        } else if (cmd == L"install") {
            if (win.installing()) return;
            InstallOptions o;
            o.path = jsonStr(json, L"path");
            o.desktop = jsonBool(json, L"desktop", true);
            o.launch = jsonBool(json, L"launch", true);
            if (o.path.empty()) o.path = g_initPath;
            win.setInstalling(true);
            g_uiBusy.store(true);
            std::wstring logPathSnap = g_logPath;
            std::thread([&win, o, logPathSnap] {
                std::wstring err;
                bool ok = false;
                try {
                    ok = runInstall(o, [&](int p, const std::wstring &ph, const std::wstring &de) { sendProgress(win, p, ph, de); }, err);
                } catch (const std::exception &e) {
                    err = L"安装异常：" + fromUtf8(e.what());
                } catch (...) {
                    err = L"安装异常（未知错误）";
                }
                if (ok) {
                    bool launched = false;
                    if (o.launch) launched = launchApp(o.path);
                    win.setInstalling(false);
                    sendDone(win, o.path, launched);
                    win.afterFinished(true);
                } else {
                    logLine(L"install failed: " + err);
                    win.setInstalling(false);
                    sendError(win, err);
                    win.afterFinished(false);
                }
                g_uiBusy.store(false);
            }).detach();
        }
    });
    // 先读资源、再开 WebView2；窗口立刻显示原生启动画面
    win.setHtml(g_html);
    webOk = win.startWebView();
    if (!webOk) { showClassicFallback(); }
    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return 0;
}

static int silentInstall() {
    InstallOptions o;
    if (g_args.update) {
        OldInfo oi = detectOld();
        if (!oi.found) {
            logLine(L"update failed: no existing installation found");
            MessageBoxW(nullptr, L"未找到已安装的 MTKPreloader Tools，无法执行后台更新。\n请重新运行安装包安装。",
                        L"MTKPreloader Tools 更新失败", MB_OK | MB_ICONERROR);
            return 1;
        }
        o.path = oi.dir;
        o.desktop = true;
        o.launch = true;
        logLine(L"update mode: target=" + o.path + L" oldVersion=" + oi.version);
    } else {
        o.path = g_args.dirSet ? g_args.dir : defaultInstallDir();
        o.desktop = g_args.desktop;
        o.launch = g_args.launch;
    }
    std::wstring err;
    ProgressFn prog = [](int, const std::wstring &, const std::wstring &) {};
    bool ok = false;
    try { ok = runInstall(o, prog, err); }
    catch (const std::exception &e) { err = fromUtf8(e.what()); }
    catch (...) { err = L"unknown error"; }
    if (!ok) {
        logLine(L"silent install failed: " + err);
        if (g_args.update) {
            std::wstring msg = L"后台更新失败：\n" + err + L"\n\n日志：" + g_logPath + L"\n\n程序尚未重新打开；请查看日志，或重新运行最新安装包。";
            MessageBoxW(nullptr, msg.c_str(), L"MTKPreloader Tools 更新失败", MB_OK | MB_ICONERROR);
        }
        return 1;
    }
    if (g_args.update) logLine(L"update ok: verify passed; relaunching " + o.path);
    if (o.launch) launchApp(o.path);
    return 0;
}

static void showClassicFallback() {
    // WebView2 缺失时的极简兜底：原生对话框 + 直接安装
    if (g_fallbackShown.exchange(true)) return;
    std::wstring err, tip = L"无法启动 WebView2 安装界面。\n\n是否改用精简模式，直接安装到默认目录：\n" + defaultInstallDir() + L"？";
    logLine(L"webview2 unavailable; fallback to classic install");
    if (MessageBoxW(nullptr, tip.c_str(), L"MTKPreloader Tools 安装程序", MB_YESNO | MB_ICONQUESTION) != IDYES) {
        PostQuitMessage(0);
        return;
    }
    InstallOptions o;
    o.path = defaultInstallDir();
    o.desktop = true;
    o.launch = true;
    bool ok = runInstall(o, [](int, const std::wstring &, const std::wstring &) {}, err);
    if (!ok) {
        MessageBoxW(nullptr, (L"安装失败：\n" + err + L"\n\n日志：" + g_logPath).c_str(), L"MTKPreloader Tools 安装程序", MB_OK | MB_ICONERROR);
    } else if (o.launch) {
        launchApp(o.path);
        MessageBoxW(nullptr, L"安装完成，已启动 MTKPreloader Tools。", L"MTKPreloader Tools 安装程序", MB_OK | MB_ICONINFORMATION);
    } else {
        MessageBoxW(nullptr, L"安装完成。", L"MTKPreloader Tools 安装程序", MB_OK | MB_ICONINFORMATION);
    }
    PostQuitMessage(0);
}
#else
// ---------------------------------------------------------------- 卸载器 UI
static int runUninstallUi() {
    readHtmlFromResource();
    std::wstring dir = installedDir();
    NativeWindow win;
    auto fallback = [&] {
        if (g_fallbackShown.exchange(true)) return;
        if (MessageBoxW(nullptr, L"无法启动 WebView2 卸载界面。\n\n是否直接卸载 MTKPreloader Tools？", L"卸载 MTKPreloader Tools", MB_YESNO | MB_ICONQUESTION) == IDYES) {
            killApps(dir, L"");
            removeShortcuts();
            deleteUninstallKeys();
            bool ok = spawnUninstallHelper(dir);
            MessageBoxW(nullptr, ok ? L"卸载程序已启动，文件将在后台清理完成。" : L"无法创建卸载辅助程序，请关闭程序后重试。",
                        L"卸载 MTKPreloader Tools", MB_OK | (ok ? MB_ICONINFORMATION : MB_ICONERROR));
        }
        PostQuitMessage(0);
    };
    win.setOnWebFail(fallback);
    win.enableTestHooks();
    {
        const wchar_t *ac = _wgetenv(L"MTKDL_SETUP_AUTOCLICK");
        win.setAutoClick(ac && *ac ? trim(ac) : L"#btnUninstall");
    }
    win.create(SETUP_WINDOW_W, SETUP_WINDOW_H, L"卸载 MTKPreloader Tools", [&](const std::wstring &json) {
        std::wstring cmd = jsonStr(json, L"cmd");
        if (cmd == L"ready") {
            win.postJson(L"{\"type\":\"init\",\"path\":" + jstr(dir) + L",\"version\":" + jstr(APP_VERSION) + L"}");
        } else if (cmd == L"drag") {
            ReleaseCapture();
            SendMessageW(win.hwnd(), WM_NCLBUTTONDOWN, HTCAPTION, 0);
        } else if (cmd == L"close") {
            if (!win.installing()) DestroyWindow(win.hwnd());
        } else if (cmd == L"uninstall") {
            if (win.installing()) return;
            win.setInstalling(true);
            g_uiBusy.store(true);
            std::thread([&win, dir] {
                auto prog = [&](int p, const std::wstring &ph, const std::wstring &de) { sendProgress(win, p, ph, de); };
                prog(15, L"正在关闭程序…", L"");
                killApps(dir, L"");
                prog(40, L"正在移除快捷方式…", L"");
                removeShortcuts();
                prog(58, L"正在清理卸载信息…", L"");
                deleteUninstallKeys();
                prog(72, L"正在准备清理文件…", L"");
                bool ok = spawnUninstallHelper(dir);
                if (!ok) {
                    win.setInstalling(false);
                    sendError(win, L"无法创建卸载辅助程序，请关闭程序后重试。");
                    win.afterFinished(false);
                } else {
                    prog(100, L"卸载完成", L"");
                    win.setInstalling(false);
                    sendDone(win, dir, false);
                    win.afterFinished(true);
                }
                g_uiBusy.store(false);
            }).detach();
        }
    });
    win.setHtml(g_html);
    if (!win.startWebView()) fallback();
    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return 0;
}
#endif

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, PWSTR, int) {
    g_inst = hInst;
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    parseArgs();
    initGlobals();
    struct TempCleanup {
        ~TempCleanup() { if (!g_tempDir.empty()) removeTree(g_tempDir); }
    } tempCleanup;
    Gdiplus::GdiplusStartupInput gi;
    GdiplusStartup(&g_gdipToken, &gi, nullptr);
    {
        std::string png;
        if (loadResourceBytes(IDR_LOGO, png)) {
            HGLOBAL hm = GlobalAlloc(GMEM_MOVEABLE, png.size());
            if (hm) {
                memcpy(GlobalLock(hm), png.data(), png.size());
                GlobalUnlock(hm);
                IStream *st = nullptr;
                if (SUCCEEDED(CreateStreamOnHGlobal(hm, TRUE, &st)) && st) {
                    g_logo = Gdiplus::Bitmap::FromStream(st);
                    st->Release();
                }
                if (!g_logo) GlobalFree(hm);
            }
        }
    }
#ifdef UNINSTALL_MODE
    if (g_args.helper) {
        int rc = runUninstallHelper(g_args.helperDir);
        if (g_logo) delete g_logo;
        Gdiplus::GdiplusShutdown(g_gdipToken);
        CoUninitialize();
        return rc;
    }
    if (g_args.silent) {
        // 静默卸载：立刻用辅助进程清理（本进程退出后它才能删掉 Uninstall.exe）
        std::wstring dir = installedDir();
        // 先建日志并清空
        {
            wchar_t tmp[MAX_PATH];
            DWORD n = GetTempPathW(MAX_PATH, tmp);
            if (n > 0) g_logPath = joinPath(std::wstring(tmp, n), L"MTKDeepLoaderNext-Uninstall.log");
            FILE *f = _wfopen(g_logPath.c_str(), L"wb");
            if (f) fclose(f);
        }
        bool ok = spawnUninstallHelper(dir);
        if (g_logo) delete g_logo;
        Gdiplus::GdiplusShutdown(g_gdipToken);
        CoUninitialize();
        return ok ? 0 : 1;
    }
    int rc = runUninstallUi();
    if (g_logo) delete g_logo;
    Gdiplus::GdiplusShutdown(g_gdipToken);
    CoUninitialize();
    return rc;
#else
    // 安装包日志：每次安装开始清空
    if (g_args.silent) {
        FILE *f = _wfopen(g_logPath.c_str(), L"wb");
        if (f) fclose(f);
        int rc = silentInstall();
        if (g_logo) delete g_logo;
        Gdiplus::GdiplusShutdown(g_gdipToken);
        CoUninitialize();
        return rc;
    }
    {
        FILE *f = _wfopen(g_logPath.c_str(), L"wb");
        if (f) fclose(f);
    }
    int rc = runSetupUi();
    if (g_logo) delete g_logo;
    Gdiplus::GdiplusShutdown(g_gdipToken);
    CoUninitialize();
    return rc;
#endif
}
