# 构建说明（MTKPreloader Tools v15.1.0）

本文说明如何从本仓库源码构建 `MTKPreloaderTools-Setup-15.1.0.exe`。**本仓库以 GNU GPLv3 发布**；构建或分发时请保留 [`LICENSE`](LICENSE) 与 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 1. 仓库结构

| 路径 | 说明 |
|---|---|
| `backend/` | Python 后端：`server.py`（JSON-RPC 方法）、`web_server.py`（HTTP/SSE/静态资源）、`update.py`（应用内更新）、`rawaddr.py`、`gptstudio.py`、`firmware.py`、`offline.py` 等 |
| `backend/vendor/` | 离线工具：`lk_patch`、`payload_dumper`、`oplus_super_packer`、`superparse.py`（来源与许可见该目录 `README.md` 与根目录 `THIRD_PARTY_NOTICES.md`） |
| `ui/` | Qt 6 + WebView2 宿主（`webhost.cpp`、`ui.pro`、`app.manifest` 等）与 Web 前端（`ui/web/`） |
| `installer/` | 原生安装器 / 卸载器 C++ 源码与界面（`setup.cpp`、`ui_install.html`、`ui_uninstall.html` 等） |
| `_installer/` | 打包脚本 `build_installer.ps1`、Inno 脚本；`payload/`、`_build/` 为构建产物，**不在仓库中** |
| `tests/` | 后端、Web UI、按钮、更新专项与完整 `test_deep` 自检 |
| `legacy/MTK DeepLoader/` | v15.1.0 打包使用的旧引擎源码快照（`engine/`、`tools/`、`app/`），含本地修改；其完整原始版本见 tag `v2.1.1` |
| `version.txt` | 版本号单一来源（`15.1.0`） |

`legacy/MTK DeepLoader/` 是为了让 v15.1.0 可以完整重建而加入的源码快照；`_installer/build_installer.ps1` 会从其 `engine/`、`tools/`、`app/backend/` 拷贝旧引擎与 platform-tools 到安装包。

## 2. 构建前置

在 Windows 10 / 11 x64 上准备（路径可自定义，通过参数传入）：

- **PowerShell 7**（`pwsh`）
- **Python 3.13 x64**：使用一份可复制的 Python 3.13 基础目录（构建脚本会把它复制到 payload，并在副本内 `pip install` 运行依赖，不会改动你的源码环境）。原构建使用 `D:\Toolchains\Python313`。
- **Qt 6.8.3 MinGW 64-bit**（`qmake.exe`、`Qt6Widgets` 等）与 **MinGW 13.1 64-bit**（`g++.exe`、`windres.exe`）。原构建路径为 `D:\Qt\6.8.3\mingw_64\bin` 与 `D:\Qt\Tools\mingw1310_64\bin`。
- **7-Zip**（`7z.exe` 与 `7z.dll`）。
- **Microsoft Edge WebView2 SDK**：下载 NuGet 包 `Microsoft.Web.WebView2`，解压到仓库根目录的 `_webview2\sdk\`，使其包含：
  - `_webview2\sdk\build\native\include\WebView2.h`（及同目录头文件）
  - `_webview2\sdk\build\native\x64\WebView2Loader.dll`
  （`_webview2/` 为第三方 SDK，不随本仓库分发；`ui.pro` 与 `_installer/build_installer.ps1` 默认从该路径读取。）
- 安装包运行时目标机需要 **WebView2 Runtime**（Windows 11 与多数 Windows 10 已内置）。

## 3. 构建宿主 exe

```powershell
$env:Path = 'D:\Qt\6.8.3\mingw_64\bin;D:\Qt\Tools\mingw1310_64\bin;' + $env:Path
cd ui
qmake ui.pro
mingw32-make -j4
# 产物：ui\release\MTKDeepLoaderNext.exe
```

## 4. 打包单文件 Setup

在仓库根目录执行（按你的实际路径替换参数）：

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File _installer\build_installer.ps1 `
  -OldRepo "legacy\MTK DeepLoader" `
  -PythonBase "D:\Toolchains\Python313" `
  -Mingw "D:\Qt\Tools\mingw1310_64\bin" `
  -SevenZip "C:\Program Files\7-Zip\7z.exe"
```

脚本流程（详见 `_installer/build_installer.ps1`）：

1. 把当前仓库（排除 `dist`、`_data`、`_installer` 等）、`legacy/MTK DeepLoader/{engine,tools,app/backend}`、Python 3.13 运行时装进 `_installer/payload`；
2. 在 payload 的 Python 中安装：`pyusb pyserial pycryptodome pycryptodomex colorama protobuf bsdiff4 zstd brotli`，并裁剪运行期不需要的开发组件；
3. 编译安装器/卸载器（C++ Win32 + WebView2），用 7-Zip 生成载荷；
4. 组装单文件 Setup 到 `dist\MTKPreloaderTools-Setup-<version>.exe`，并生成 `dist\MTKPreloaderTools-Setup-<version>_SHA256.txt`；
5. 将 11 个关键文件的 SHA256 写入安装器进行安装后校验。

> 注意：`_installer/payload/`、`_installer/_build/`、`ui/release/`、`dist/` 是构建产物，已由 `.gitignore` 排除。

## 5. 运行测试

测试使用 mock 设备与本地真实固件夹具，不需要连接真机：

```powershell
# 后端 + 离线工具（186 项）
python tests\test_deep.py --skip-ui --root .

# Web UI 全流程（141 项）
python tests\test_webui.py --root .

# 全部按钮逐一点击（287 项）
python tests\test_ui_buttons.py --root .

# 应用内更新专项（38 项）
python tests\test_update.py --root .

# 完整自检（193 项，含 exe 启动/截图与 host bridge；约 9 分钟）
python tests\test_deep.py --root .
```

测试需要从已安装版本或源码目录运行；具体环境变量与依赖见 `tests/` 内各脚本头部注释。

## 6. 许可与来源

- 本仓库源码以 **GNU GPL v3** 发布，全文见 [`LICENSE`](LICENSE)。
- 第三方组件、MTKFlasher 等来源/版权/修改说明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- 特别说明：`backend/vendor/` 下部分文件与 `rawaddr`、`gptstudio`、`firmware`、`server`、Web UI 中的部分实现/文案来自 **MTKFlasher**（<https://github.com/ZXCLF/MTKFlasher>，GPLv3）；此前“仅参考/独立重写”的文档表述已更正。
- 旧版本 v1.0.0–v2.1.1 的源码与 GPLv3 `LICENSE` 已恢复到各自 tag。
