<div align="center">

# MTKPreloader Tools

**MTK9400 / MT6991 · Windows 深刷与维护工具箱**

液态玻璃界面 · 单文件一次安装 · 应用内更新 · 离线可用

[![Release](https://img.shields.io/badge/release-v15.1.0-5eead4?style=for-the-badge&logo=github)](https://github.com/kazaf080726/MTK9400-Pro/releases)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011%20x64-7cc4ff?style=for-the-badge&logo=windows)](https://github.com/kazaf080726/MTK9400-Pro/releases)
[![Built with](https://img.shields.io/badge/UI-WebView2%20%2B%20Qt%20%2B%20Python-c4b5fd?style=for-the-badge)](https://github.com/kazaf080726/MTK9400-Pro/releases)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue?style=for-the-badge&logo=gnu)](LICENSE)

</div>

> [!IMPORTANT]
> **本仓库已完整开源（GNU GPL v3）。** 当前 v15.1.0 的完整源码位于 `main` / `v15.1.0` tag；历史版本 `v1.0.0`–`v2.1.1` 的源码与 GPLv3 `LICENSE` 也已恢复到对应 tag。  
> 对应源码、构建说明、第三方声明与来源致谢见 [`LICENSE`](LICENSE)、[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)、[`BUILDING.md`](BUILDING.md)。  
> 本工具部分代码/文案复用或改写自 **MTKFlasher**（<https://github.com/ZXCLF/MTKFlasher>，GPLv3）；此前“仅参考 / 独立重写”的表述不准确，已更正并致歉。

---

## ✨ 这是什么

**MTKPreloader Tools** 是一款面向 **MTK9400 / MT6991（C16 / C17）** 等 MediaTek 设备的 Windows 桌面深刷与维护工具箱。  
它使用 **WebView2 + 液态玻璃界面**，内置 Python 3.13、mtkclient 引擎、DA / Auth 资源与离线工具——**下载安装包、安装、打开即用，不需要配置 Python 环境**。

| 你得到什么 | 说明 |
|---|---|
| 🖥️ **现代界面** | 12 个页面 · 液态玻璃视觉 · 状态驱动背景 · 真实日志 / 进度 / 确认弹窗 |
| ⚡ **单文件一次性安装** | 一个 Setup 完成全部释放；之后启动直接读取已安装文件，不再解压 |
| 🔄 **应用内更新** | 设置页点「检查更新」→ 有更新询问「是 / 否」→ 后台覆盖 → 校验 → 自动重开 |
| 🛡️ **完整自检** | 后端 186 项、Web UI 141 项、按钮 287 项、更新 38 项、安装版完整 193 项全部通过 |
| 📦 **离线可用** | 安装后不依赖网络；只有「检查更新 / 下载更新」需要联网 |
| 🧰 **工具齐全** | 连接 / 分区 / 备份 / 刷入 / GPT / super / payload / LK / 16 张工具卡 / 95 条功能大全 |

---

## 📥 下载与安装

1. 打开 **[Releases](https://github.com/kazaf080726/MTK9400-Pro/releases)**，下载最新版本的：
   - `MTKPreloaderTools-Setup-15.1.0.exe`
   - `MTKPreloaderTools-Setup-15.1.0_SHA256.txt`（校验文件）
2. （推荐）校验 SHA256：

   ```powershell
   Get-FileHash .\MTKPreloaderTools-Setup-15.1.0.exe -Algorithm SHA256
   # 与 _SHA256.txt 里的 64 位值比对，一致再安装
   ```

3. 双击 `MTKPreloaderTools-Setup-15.1.0.exe` → Windows 弹出 UAC 提示时点 **「是」**。
4. 安装器会扫描本机固定磁盘并显示 **C / D / E 盘**（卷标 + 可用空间）：
   - 默认安装到 `C:\Program Files\MTKDeepLoaderNext`；
   - 点击其他磁盘 chip 切换到 `<盘>:\Program Files\MTKDeepLoaderNext`；
   - 也可以直接在路径框里手填，或点「更改…」选择目录。
5. 点「立即安装」，约 5–8 秒释放完成，自动启动 MTKPreloader Tools。
6. 桌面与开始菜单会创建 **MTKPreloader Tools** 快捷方式（以及卸载入口）。

> **升级旧版**：直接运行新安装包即可。安装器会自动结束正在运行的程序、保留 `_data`（设置 / 备份 / 解包产物）并清理旧快捷方式与旧注册表项；旧版 `MTK DeepLoader Next` / `MTKDeepLoaderNext` 安装可平滑迁移。

### 系统要求

- Windows 10 / 11（64 位），管理员账户
- Microsoft Edge WebView2 Runtime（Win11 与多数 Win10 已内置；缺失时安装器会给出提示）
- 磁盘空间约 200 MB；安装包约 39 MB
- 无需安装 Python、Qt 或 mtkclient

---

## 🔄 应用内更新

打开 **设置 → 应用更新**：

1. 默认更新源：`https://github.com/kazaf080726/MTK9400-Pro`（本仓库的 GitHub Release）
2. 点 **「检查更新」**：
   - 没有新版本 → 直接显示 **「已是最新版本：v15.1.0」**
   - 有新版本 → 弹窗显示当前版本 → 新版本、更新说明，并询问 **「是 / 否」**
3. 选 **「否」**：关闭弹窗，不做任何改动
4. 选 **「是」**：
   - 下载最新 Setup 到临时目录并校验 **SHA256**
   - **退出全部程序与引擎**（主程序、Python 后端、adb / fastboot / mtkclient 等），只保留一个后台更新进程
   - 后台 Setup 以 `/UPDATE` 模式覆盖旧程序文件（保留 `_data`、快捷方式与卸载信息）
   - 安装完成后校验 **11 个关键文件 SHA256 + `version.txt` + 注册表版本 + `_data`**
   - 全部通过才自动重新打开；校验失败不会重开，并提示错误与日志位置

### 自定义更新源

「更新源」输入框可填：

- GitHub 仓库地址：`https://github.com/<owner>/<repo>`（或 releases 页面 / API 地址）
- 任意 HTTP(S) JSON 地址，支持：
  - GitHub Releases API 数组 / `{ "releases": [...] }`
  - 简单清单：

    ```json
    {
      "version": "15.2.0",
      "url": "https://example.com/MTKPreloaderTools-Setup-15.2.0.exe",
      "sha256": "<64位 SHA256>",
      "size": 40754194,
      "notes": "更新说明（可选）",
      "page_url": "https://example.com/releases"
    }
    ```

- 资产命名约定：`MTKPreloaderTools-Setup-<版本>.exe`，并附 `MTKPreloaderTools-Setup-<版本>_SHA256.txt`（或清单内 `sha256`）。
- 旧产品 Release（`MTKDeepLoader.exe` 等）会被自动忽略，不会误更新。
- 点 **「恢复默认」** 可随时回到默认 GitHub Release 源。
- 更新日志：`%TEMP%\MTKPreloaderTools-Update.log`

### 更新安全说明

- 更新包必须先通过 SHA256 校验，校验失败会删除临时文件并中止。
- 后台更新完成后还会逐项校验安装文件、版本号、注册表与 `_data`；**确认没问题才重新打开**。
- 数据目录 `_data`（设置、备份、解包产物）在升级 / 更新中保留。
- 无代码签名证书：首次运行可能出现 Windows SmartScreen 提示，请核对 SHA256 与来源后再运行。

---

## 🔐 权限与 UAC

MTKPreloader Tools 的 **安装器、卸载器、主程序全部内嵌 `requireAdministrator`**，始终以管理员高完整性运行；主程序拉起的 Python 后端、mtkclient、adb、fastboot、7z 等全部子进程都继承管理员令牌。

- UAC 处于 **「通知」** 级别时，双击安装器或主程序会弹出 **「用户账户控制」确认框**——这是 Windows 的正常提权确认，点「是」即可。
- 安装完成后由安装器拉起主程序时，因为安装器已是提权进程，不会再弹第二次 UAC。
- 若希望双击完全不弹 UAC，只能将 UAC 调为「从不通知」（会降低系统安全性，**不建议**）。
- 本工具不会修改你的 UAC 设置。

---

## 🧭 功能一览

| # | 页面 | 能做什么 |
|---|---|---|
| 0 | **连接** | 自检（19 项）· DA / Auth / Preloader / 端口 / 协议 / 超时 · 自动 USB → COM 握手 · 扫描 · 连接 / 断开 · Fastboot / ADB 检测与重启教程 · 5 步时间线 |
| 1 | **分区** | 读取 GPT 分区表 · 搜索 · 读写 / 擦除分区 · super 逻辑分区 · 恢复出厂 / 写 preloader / 绝对地址读写 |
| 2 | **备份** | 关键分区 / 全量备份 · manifest + SHA256 · 自动校验 · 恢复（强校验）|
| 3 | **刷入** | 分区选择刷写 · A/B 槽 · scatter 固件包 · OTA ZIP / payload 直刷 · 逐步预检 |
| 4 | **GPT** | 校验 / 备份 / 恢复 / 重建 · scatter 自动布局 · PGPT / SGPT 分析 · 生成 · Patch · 刷写 |
| 5 | **super** | super 信息 / 解包 / 重组（lpmake）/ 直接刷写 · sparse / VAB / A-B 模式 |
| 6 | **解包** | payload.bin / OTA ZIP / URL 解包 · 分区勾选 · SHA256 · 中止 |
| 7 | **LK** | LK 分析 · 伪装回锁 / 去黄字 / 去写保护 补丁 |
| 8 | **工具** | 16 张工具卡：擦除 / 恢复出厂 / 重启 / A/B 槽 / vbmeta / FRP / BL / RPMB / Preloader / dumpbrom / keys / ro·wo / da peek·poke / super 解包 / 打包 / printgpt；8 个重启目标、6 个只读诊断、白名单命令 |
| 9 | **大全** | 95 条功能 / 术语 / 错误码 · 搜索 · 13 分类 · 详情与步骤 |
| 10 | **日志** | 实时 SSE 日志 · 复制 / 导出 / 清空 |
| 11 | **设置** | 深浅主题 · 性能调度 · 连接默认 · 自检 · 数据目录 · **应用更新** |

- 后端共 **63 个 JSON-RPC 方法**；前端 12 页全部接线。
- 自检：`selfcheck 19/19`、`tools_check 16/16`。
- 支持 **MTK9400 / MT6991** 的 C16 / C17 连接模式（C17 跳过 `GET_ME_ID`，推荐 MT6991；C16 卡住自动回退 C17）。

---

## 🧪 质量自检（v15.1.0 · 2026-12-28）

| 项目 | 结果 |
|---|---|
| 后端 / 离线 / 工具（`test_deep --skip-ui`） | **186 / 186 PASS**（含 `test_backend` 68/68、`test_offline` 8/8、63/63 方法覆盖） |
| Web UI 全流程（`test_webui`） | **141 / 141 PASS**（63/63 方法覆盖，控制台错误 0） |
| 全部 UI 按钮逐一点击（`test_ui_buttons`） | **287 / 287 PASS**（12 导航 + 260 控件 + 15 项专项，0 失败 / 0 JS 错误） |
| 应用内更新专项（`test_update`） | **38 / 38 PASS**（检查 / 已是最新 / 否 / 是 / 下载校验 / 失败保护 / 恢复默认源） |
| 完整 `test_deep`（开发版） | **193 / 193 PASS** |
| 完整 `test_deep`（最终安装版） | **193 / 193 PASS** |
| 安装器 / 后台 `/UPDATE` 实测 | C 盘全新安装、D 盘安装、手填路径、运行中 C→D 迁移、`/UPDATE` 覆盖、卸载清理全部通过 |

> 测试基于 mock 设备与真实离线固件夹具，**不触碰真机**；真机连接 / 刷写仍需按实际设备环境验证（见下方免责声明）。

---

## 📂 源码、许可与致谢

- **完整源码**：`main` 分支为 v15.1.0 源码（`backend/`、`ui/`、`installer/`、`_installer/`、`tests/`、`legacy/MTK DeepLoader/` 等）；`v15.1.0` tag 对应同一提交。
- **旧版本源码**：`v1.0.0`、`v2.0.0`、`v2.0.1`、`v2.1.0`、`v2.1.1` 的源码与 GPLv3 `LICENSE` 已恢复到各自 tag；旧 Release 二进制与 SHA256 资产保留。
- **底层引擎（mtkclient）**：基于 [bkerler/mtkclient](https://github.com/bkerler/mtkclient)（GPL-3.0，基线提交 `f591dcf`，2026-11-25）的修改版；完整修改版源码、上游 tests 与 LICENSE 已公开在独立 fork [kazaf080726/mtkclient](https://github.com/kazaf080726/mtkclient)，分支/标签 `mtkpreloader-tools-15.1.0`；修改清单见该 fork 的 `MTKPRELOADER_TOOLS_MODIFICATIONS.md`。
- **许可证**：本仓库以 **GNU GPL v3** 发布，全文见 [`LICENSE`](LICENSE)；第三方组件与来源声明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- **来源与致谢**：本工具的部分实现与文案复用/改写自 **MTKFlasher**（<https://github.com/ZXCLF/MTKFlasher>，GPL-3.0，版权归其作者 ZXCLF 等所有）。包括 `backend/vendor/` 下的 `lk_patch`、`payload_dumper`、`oplus_super_packer`（含 `partition_tools`），以及 `rawaddr`、`gptstudio`、`firmware`、`server` 与 Web UI 中的部分逻辑/文案。
- **更正声明**：此前 README、交付文档与 Release 说明中“参考仓库只读”“全部文案重写、代码独立实现”等表述不准确，特此更正并致歉。历史正文保留以存证，相关来源与许可以 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 为准。
- **构建**：步骤、依赖与测试见 [`BUILDING.md`](BUILDING.md)。

---

## 🗂️ 数据与卸载

- **数据目录**：`_data`（设置 `settings.json`、备份默认目录、GPT/super 临时文件、解包产物等）
  - 安装版位置：`C:\Program Files\MTKDeepLoaderNext\MTKDeepLoader-Next\_data`（或你选择盘符下的同名路径）
- **卸载**：Windows 设置 → 应用 → **MTKPreloader Tools** → 卸载；或运行安装目录的 `Uninstall.exe`（支持 `/S` 静默卸载）。
- 卸载会移除程序文件、`_data`、WebView2 配置缓存、快捷方式与卸载注册表项；**设备上的数据不受影响**。卸载前如需保留备份，请先复制 `_data` 中的文件。

---

## 📝 版本记录

### v15.1.0 — 2026-12-28
- ✨ **应用内更新**：设置页检查更新；无更新提示已是最新；有更新询问「是 / 否」；后台覆盖 + 多重校验 + 自动重开；更新源可自定义
- 🏷️ 用户可见品牌更名为 **MTKPreloader Tools**（内部 exe / 安装目录保持兼容旧版升级）
- 🔐 全链路管理员权限：安装器 / 卸载器 / 主程序均 `requireAdministrator`
- 📦 单文件安装器（C/D/E 盘选择 + 手填路径 + 一次性 7z 释放 + 启动加载动画）
- 🧪 全量自检：后端 186、Web UI 141、UI 按钮 287、更新 38、完整 193（开发版 / 安装版）
- 📂 **开源**：完整源码以 GPLv3 公开；旧版源码恢复到各自 tag；部分代码/文案复用自 MTKFlasher，详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)

### 历史存档（旧产品 Release，保留不删；源码已恢复至对应 tag）
- `v2.1.1`、`v2.1.0`、`v2.0.1`、`v2.0.0`、`v1.0.0`：旧版 MTK DeepLoader / MTK9400 Pro 单文件 exe（**已停止维护**，仅作历史存档，与本仓库当前版本不通用）；GPLv3 源码位于对应 tag。

---

## ❓ FAQ

**Q：为什么双击会弹 UAC？**  
A：本工具的安装器、卸载器和主程序都要求管理员权限（操作 MTK 底层分区 / 刷写需要）。UAC「通知」级别下 Windows 会显示确认框，点「是」即可；详情见[权限与 UAC](#-权限与-uac)。

**Q：检查更新提示「更新源里没有找到 MTKPreloader Tools 安装包」？**  
A：说明当前更新源只有旧产品 Release 或资产命名不符。默认 GitHub 源已发布 v15.1.0；若仍失败请检查网络 / API 限流；自定义源请确认 Release 资产名为 `MTKPreloaderTools-Setup-x.y.z.exe` 且附 SHA256 校验。

**Q：检查更新提示 GitHub API 限流 / 无法连接？**  
A：GitHub API 未登录访问有每小时次数限制，部分网络也可能无法直连 GitHub。可稍后重试，或在「更新源」填自己的镜像 / 自定义 JSON 地址，再点检查更新。

**Q：更新失败 / 没有重新打开怎么办？**  
A：先查看 `%TEMP%\MTKPreloaderTools-Update.log`（后台 Setup 日志）和 `%TEMP%\MTKDeepLoaderNext-Setup.log`；安装目录未通过校验时不会强行打开旧程序。也可重新下载最新 Setup 覆盖安装，`_data` 会保留。

**Q：安装目录为什么仍叫 `MTKDeepLoaderNext`？**  
A：为保证从旧版 `MTKDeepLoaderNext` 自动迁移与升级不丢数据，内部目录 / 进程名保持兼容；所有界面、快捷方式、注册表显示名与发布名称均为 **MTKPreloader Tools**。

**Q：源码在哪里？可以自己构建吗？**  
A：源码已完整开源：`main` / `v15.1.0` 为 v15.1.0 源码，旧版源码位于 `v1.0.0`–`v2.1.1` tag；构建步骤见 [`BUILDING.md`](BUILDING.md)。本仓库以 GPLv3 发布，部分代码/文案复用自 MTKFlasher，详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

**Q：支持哪些机型？**  
A：面向 MTK9400 / MT6991（C16 / C17）与同系列 MediaTek 设备；具体分区布局、DA / Auth 与固件包需匹配你的机型。**刷机前请自行确认固件与设备型号，风险自负。**

---

## ⚠️ 免责声明

- 本工具涉及设备底层分区读写、擦除、刷写与 GPT 修改，**操作有风险**；请先完整备份，并只在**你拥有或获授权的设备**上使用。
- 因误操作、固件不匹配、断电、驱动 / 环境问题等导致的设备故障或数据丢失，作者与贡献者不承担责任。
- 本工具为社区维护，与 MediaTek / OPPO / OnePlus / vivo 等厂商无关联；文中提及的商标与组件归各自权利人所有。
- 第三方组件（7-Zip、mtkclient、payload_dumper、lk_patch、oplus_super_packer、superparse、Python、Qt、WebView2 等）遵循其各自许可；底层引擎基于 [bkerler/mtkclient](https://github.com/bkerler/mtkclient) 的修改版（fork：[kazaf080726/mtkclient](https://github.com/kazaf080726/mtkclient)，tag `mtkpreloader-tools-15.1.0`）；其中 `lk_patch`、`payload_dumper`、`oplus_super_packer` 及部分模块/文案来自 MTKFlasher（GPLv3，作者 ZXCLF），详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

---

<div align="center">

**MTKPreloader Tools** · Made with ❤️ by **Kazaf-DeepSeek harness**

[⬆ 回到顶部](#mtkpreloader-tools) · [📥 下载最新版](https://github.com/kazaf080726/MTK9400-Pro/releases)

</div>
