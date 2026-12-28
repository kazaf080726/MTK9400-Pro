# backend/vendor — 来源与许可

本目录中的离线工具代码**大量复用自 MTKFlasher**（<https://github.com/ZXCLF/MTKFlasher>，GNU GPL v3，作者/版权：MTKFlasher contributors / ZXCLF），本仓库已按 GPLv3 公开对应源码并保留署名；完整第三方声明见仓库根目录 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) 与 [`LICENSE`](../../LICENSE)。

截至 v15.1.0（2026-12-28），安装版中本目录有 **27 个非空文件**与 MTKFlasher 上游提交 `d29b450`（2026-12-27）逐字节相同：

- `lk_patch/`（2 个文件）：`__init__.py`、`lk_universal_patch.py`
- `payload_dumper/`（13 个文件）：`dumper.py` 等；其中 `_safe_partition_name` 来自 MTKFlasher 2026-12-14 提交 `30b1d7d`
- `oplus_super_packer/`（12 个文件）：`oplus_super_packer.py`、`LICENSE`、`README.md`、`partition_tools/THIRD_PARTY_NOTICES.txt`、8 个 `partition_tools/*.exe`；其中 `super_meta` 校验不匹配非零退出修复来自 MTKFlasher 2026-12-15 提交 `b9b1bb2`

许可与来源细分：

- `lk_patch/`、`payload_dumper/`：取自 MTKFlasher 的 vendored 版本，按 **GPLv3** 使用；如基础代码另有原作者与许可，权利归原作者所有。
- `oplus_super_packer/`：基础目录保留 **Apache License 2.0** 的 `LICENSE`、`README.md` 与 AOSP `THIRD_PARTY_NOTICES.txt`；其中来自 MTKFlasher 的修改按 **GPLv3** 使用。
- 源码树另包含未装入 Windows 安装包的 `oplus_super_packer/partition_tools_linux/`（16 个 Linux 工具/库文件），与 MTKFlasher 对应文件相同。
- 本目录的 `__init__.py`、`superparse.py` 不属于上述 27 个匹配文件；`superparse.py` 为旧引擎 `app/backend/superparse.py` 的副本。

**更正**：本项目早期文档中“参考仓库只读”“代码独立重写”的表述不准确；上述文件为逐字节复用，并包含 MTKFlasher 作者的修改。特此更正并致歉。

更多信息见仓库根目录 `THIRD_PARTY_NOTICES.md` 与 `legacy/README.md`。
