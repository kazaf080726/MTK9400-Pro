# Third-party notices / 来源与许可声明

本仓库（**MTKPreloader Tools**，原 MTK9400-Pro / MTK DeepLoader Next）自 **2026-12-28** 起以 **GNU GPL v3** 开源发布；根目录 [`LICENSE`](LICENSE) 为 GPLv3 全文。以下说明第三方组件、代码来源、版权归属与修改情况。分发本工具或其衍生作品时，请保留本文件、`LICENSE` 以及随包的各组件许可文件。

## 1. MTKFlasher（重要来源与致谢）

- 项目：**MTKFlasher** — <https://github.com/ZXCLF/MTKFlasher>
- 作者/版权：MTKFlasher contributors（GitHub: **ZXCLF**）
- 许可：**GNU GPL v3**（上游仓库根目录 `LICENSE`）
- 本工具对 MTKFlasher 的复用情况（截至 v15.1.0 / 2026-12-28）：
  - `backend/vendor/lk_patch/`、`backend/vendor/payload_dumper/`、`backend/vendor/oplus_super_packer/`（含 `partition_tools/`）下的 **27 个文件（安装版；非空文件）** 与 MTKFlasher 上游提交 `d29b450`（2026-12-27）**逐字节相同**。其中包含 MTKFlasher 作者 2026-12-14 的 payload 安全校验（`_safe_partition_name`）、2026-12-15 的 `super_meta` 校验不匹配非零退出修复，以及 2026-12-20 的 LK 修补器集成。
  - `backend/rawaddr.py`、`backend/gptstudio.py`、`backend/firmware.py`、`backend/server.py` 与 `ui/web/` 中的部分实现、常量、报错文案与界面文字，复用或改写自 MTKFlasher 的对应模块（`ui/rawaddr.py`、`mtk_gpt/`、`ui/flash_plan.py`、`ui/backup.py`、`ui/pages/*.py` 等）。
  - 本项目的集成、修改与新增部分同样以 GPLv3 发布；上述来自 MTKFlasher 的原始代码及作者修改，版权归 MTKFlasher 作者所有。
- **更正与致歉**：此前 README、交付文档与 Release 说明中的“参考仓库只读”“全部文案重写、代码独立实现”“实现与文案均为本工具独立重写”等表述不准确；特此更正并致歉。历史文档正文保留以存证，相关来源与许可以本声明及根目录 `LICENSE` 为准。
- 上游完整源码：<https://github.com/ZXCLF/MTKFlasher>。本仓库中与 MTKFlasher 对应的源码已按 GPLv3 一并公开。

## 2. mtkclient / mtk.py（底层引擎）

- **上游基线**：[bkerler/mtkclient](https://github.com/bkerler/mtkclient)，GPL-3.0；本工具所用引擎基于提交 `f591dcffa90684ea6e6973c373dd06a8a0a5c640`（2026-11-25）。
- **本工具修改版（独立 fork）**：[kazaf080726/mtkclient](https://github.com/kazaf080726/mtkclient) — 分支/标签 `mtkpreloader-tools-15.1.0`（<https://github.com/kazaf080726/mtkclient/tree/mtkpreloader-tools-15.1.0>）。相对上游修改 23 个文件、新增 10 个文件；保留上游 `LICENSE`、`tests/` 与完整源码；修改清单见该 fork 的 `MTKPRELOADER_TOOLS_MODIFICATIONS.md`。
- **版权/维护**：B.Kerler 与 mtkclient 贡献者；其中 DA1 HeapBait / `heapbait_sram` 相关内容来自 Xyzstk fork（PR #414）；本项目修改由 MTKPreloader Tools 维护者完成。
- **许可**：GNU GPL v3；`legacy/MTK DeepLoader/engine/LICENSE` 为上游许可全文。
- **本仓库构建快照**：`legacy/MTK DeepLoader/engine/`（与 fork 分支的引擎文件一致；构建时复制到 `MTK DeepLoader/engine`）。
- 旧仓库 v2.1.1 的完整源码（含 engine 原始版本）已恢复到 tag `v2.1.1`；本地修改同样按 GPLv3 提供。

## 3. 其他随包 / 构建组件

- **oplus_super_packer**：Apache License 2.0（`backend/vendor/oplus_super_packer/LICENSE` 已保留）；`partition_tools/` 内的 AOSP 工具为 Apache-2.0（`THIRD_PARTY_NOTICES.txt` 已保留）。该目录中来自 MTKFlasher 的修改按 GPLv3 发布。
- **payload_dumper / lk_patch**：取自 MTKFlasher 的 vendored 版本（见 §1）；其基础代码如另有原作者与许可，权利归原作者所有，本仓库中的副本同样受 GPLv3 约束。
- **Android platform-tools**（`legacy/MTK DeepLoader/tools/platform-tools/`）：Apache License 2.0；原始 `NOTICE.txt` 已保留。
- **7-Zip**（安装包构建 / 解压）：LGPL-2.1+（部分组件 BSD）；<https://www.7-zip.org/>
- **Python 3.13**：PSF License；<https://www.python.org/>（安装包内附 Python 许可文件）。
- **Qt 6 / MinGW 运行时**：Qt 以 LGPLv3 / GPLv3 等许可提供（<https://www.qt.io/licensing/>）；MinGW/GCC 运行时按其各自许可。构建工具链由使用者自行安装，不随源码仓库分发。
- **Microsoft Edge WebView2**：运行时由系统提供，SDK 由使用者自行获取并安装到 `_webview2/sdk`（不随源码仓库分发）；使用受 Microsoft 许可条款约束。
- **Python 依赖**（`_installer/build_installer.ps1` 会将其安装进安装包）：`pyusb`（BSD）、`pyserial`（BSD）、`pycryptodome` / `pycryptodomex`（BSD / Public Domain）、`colorama`（BSD）、`protobuf`（BSD）、`bsdiff4`（BSD）、`zstd`（BSD）、`brotli`（MIT）。
- **AOSP liblp / UEFI GPT 规范**：`legacy/MTK DeepLoader/app/backend/superparse.py`、`gptimg.py` 等按 AOSP / UEFI GPT 规范实现。
- **旧版 PySide6 / Qt for Python**：仅存在于历史 tag `v1.0.0`–`v2.1.1` 的源码 / 旧安装包中（LGPLv3）；旧版发布时的第三方说明见对应 tag 中的 `THIRD_PARTY_NOTICES.md`。

## 4. 历史版本与源码获取

- 旧仓库 v1.0.0–v2.1.1 曾以 GPLv3 发布；本次开源已将 `v1.0.0`、`v2.0.0`、`v2.0.1`、`v2.1.0`、`v2.1.1` 的 tag 恢复到原始提交，源码与 GPLv3 `LICENSE` 重新可从对应 tag 获取；旧 Release 的二进制与 SHA256 资产保持原样。
- 当前 v15.1.0 的完整源码位于 `main` / `v15.1.0` tag；旧引擎快照位于 `legacy/MTK DeepLoader/`。
- 如对来源、署名或对应源码有疑问，请通过本仓库 GitHub Issues 联系维护者；我们会按 GPLv3 的要求补正。

---

*本声明不构成法律意见；具体许可适用与合规义务请以各许可证原文为准。*
