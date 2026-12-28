# Third-party notices

本工具包含或使用以下第三方组件，遵循各自的许可证：

- **mtkclient / mtk.py**（Xyzstk fork，含 DA1 HeapBait，PR #414）— GPLv3
  位于 `engine/`，其原始许可见 `engine/LICENSE`
- **PySide6 / Qt for Python** — LGPLv3
- **pyusb**（BSD）、**pyserial**（BSD）、**pycryptodome / pycryptodomex**（BSD / Public Domain）、
  **colorama**（BSD）
- **Android platform-tools**（`fastboot.exe` 等）— Apache License 2.0
- **OPLUS_DA_mt6991.bin / OPLUS_mt6991.auth / preloader / payloads**
  — 来自设备资源，仅用于设备维护
- **AOSP liblp / GPT 规范**：super LP metadata 解析（`app/backend/superparse.py`）、
  GPT 解析 / 校验（`app/backend/gptimg.py`）按 AOSP / UEFI GPT 标准实现
- 界面与流程参考 SP Flash Tool、旧版 MTK9400-Pro 等老工具

分发本工具时请保留以上说明，并遵守各组件许可证。
