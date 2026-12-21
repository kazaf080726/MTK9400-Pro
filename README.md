# MTK DeepLoader（MTK9400 Pro · 重构版 v2.1.0）

面向 MediaTek **MT6991（天玑 9400 / 9400+，OPPO / OnePlus 等机型）** 的 Windows 图形化维护 / 刷机工具。

本仓库是 **MTK9400 Pro 的下一代版本**：上一代（v1.0.0）的源码已全部替换为重写后的新实现
（PySide6 + Qt Quick / QML 现代化 UI）。旧的 v1.0.0 Release 保留，新版本按 v2.0.x / v2.1.0 迭代发布。

> ⚠️ 社区维护版本，不是 OPPO、OnePlus、MediaTek 官方工具。刷机、写分区、擦除都有风险，
> 请先备份 nvram / nvdata / persist / proinfo / seccfg / frp / misc 等关键分区。
> 作者不对变砖、数据丢失、IMEI 或校准丢失负责。

**作者：Kazaf-DeepSeek harness**

---

## 功能

- **连接**：C16 / C17 两档（ColorOS 16/17 的 Preloader 差异，C17 跳过 0xE1 GET_ME_ID），
  COM + WinUSB 自动检测；Fastboot 弹窗引导（确认后 `fastboot reboot` 进入 MTK 深刷）
- **设备与分区表**：`printgpt` 读分区表（MT6991 实测：97 分区 / 476.69 GB / 4096 B 扇区）
- **备份与恢复**：关键分区备份（18 个）、全部分区备份（manifest + SHA256 + 回读校验 + scatter.txt 导出）、
  恢复备份、校验备份；每条写入路径都先询问「保留数据」
- **刷入分区**：刷入所选分区（先选镜像 → 再选分区 → 确认）、按 Scatter 刷入、
  自定义地址读写（实验性）、**系统包完整刷写（救砖）**
  - 系统包完整刷写：选官方系统包 `images` 目录 → 自动映射：
    A/B GPT 分区写双槽（`boot_a`+`boot_b` …），super 逻辑分区按 LP metadata 的 extent 直接写进 super
    （`system_a`、`vendor_a` …），跳过 preloader
- **GPT 分区表**：备份 / 校验 / 恢复（`ro` / `wo` 原命令，写前留备份、写后读回校验）、
  从 Scatter 重建 GPT（实验性）
- **工具页**：擦除分区（实验性）、恢复出厂设置（当前工具无法实现）、A/B 槽位、vbmeta 修补、
  清除 FRP（实验性）、BL 解锁 / 上锁、RPMB 读 / 写 / 擦、Preloader 读 / 写 / 擦、导出 BROM、
  生成密钥、自定义地址读写、内存读写 da poke、super 解包 / 打包、重启设备
- **深度刷机 · 功能大全**：95 条功能 / 术语 / 错误码手册
- **体验**：双进度条（总进度 + 当前分区）、操作日志弹窗、**■ 停止** 按钮、只读自检
- **super**：AOSP LP metadata 解析（18 个逻辑分区 + extents）、按 extent 解包到目录

## 目录结构

```text
app/                 新版 UI + 后端（PySide6 + Qt Quick / QML）
  main.py            入口（GUI；`--mtk` 时转发到内置 mtkclient CLI）
  backend/           bridge.py（状态机 / 全部功能）、engine_runner.py、session.py、
                     superparse.py、gptimg.py、catalog.py、paths.py
  qml/               Main.qml、pages/*（9 页）、components/*、theme/
  python_pin.py      源码模式的 Python 3.13 环境检查 / 自动切换（不写死路径）
  mtk_deps.py        打包用第三方依赖清单
engine/              底层引擎：Xyzstk/mtkclient（bkerler fork，含 DA1 HeapBait，PR #414）
                      + Loader（OPLUS_DA_mt6991.bin / auth / 其它 DA）+ payloads
tools/platform-tools 内置 fastboot 等（官方 platform-tools）
pyproject.toml       项目声明 + 依赖（uv sync 用）；uv.lock 锁版本
requirements.txt     等价的 pip 依赖清单
build_exe.py         一键打包单文件 exe（PyInstaller onefile）
selfcheck.py         全量自检脚本（QML/命令/内置文件/exe 实测）
run.cmd              源码启动（自动找 .venv / py -3.13 / PATH 的 python）
```

## 环境准备（源码运行）

要求 **Python 3.13.x**。任选一种方式：

**方式 A：uv（推荐，可复现）**

```text
uv sync
uv run python app/main.py
```

**方式 B：venv + pip**

```text
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
run.cmd
```

**方式 C**：用你自己已装好依赖的 Python 3.13：

```text
pip install -r requirements.txt
python app/main.py        （或 run.cmd）
```

- `run.cmd` 会依次找 `.venv`、`%MTKDL_PYTHON%`、`py -3.13`、PATH 里的 python —— 不需要改任何路径。
- `python_pin.py` 在源码模式下做 3.13 检查：不是 3.13 时自动切到 `.venv` / `MTKDL_PYTHON` 的 python
  （`--mtk` 子进程也走这个检查）；找不到会打印上面三种准备方式的指引。
- **不想装环境**：直接下载 Release 里的 `MTKDeepLoader.exe`（单文件、全部依赖内置）。

## 构建 & 自检

```text
pip install pyinstaller            （或 uv sync --extra dev，或 pip install -r requirements-dev.txt）
python build_exe.py                →  dist\MTKDeepLoader.exe
python selfcheck.py                →  自检（应全 PASS）
```

## 说明

- 所有设备命令均来自 mtkclient 原有子命令（`printgpt` `r` `w` `e` `es` `ro` `wo` `reset` `da …`），
  不自定义命令；界面与流程参考 SP Flash Tool / 旧版 MTK9400-Pro 等老工具。
- 已知限制：
  - 该机 DA 的 erase（`e` / `es`）会回 `xread: Wrong length` → 擦除 / 恢复出厂 / 清除 FRP 均标注为**实验性**
  - **清除数据（不保留数据 / 恢复出厂设置）当前工具无法实现**（DA erase 不支持）→ 请用 Recovery：清除数据 → 格式化数据分区
  - 从 Scatter 重建 GPT 标注为**实验性**（需要含 pgpt/sgpt 的完整 scatter）
  - 仅支持 MT6991 / 天玑 9400 系列（内置 DA 为 OPLUS_DA_mt6991）
- 设备读写依赖 `engine/mtkclient/Loader/OPLUS_DA_mt6991.bin` 与 `OPLUS_mt6991.auth`。

## 更新记录

- **v2.1.0**：工程化修复 —— 新增 `pyproject.toml` + `uv.lock` + `requirements.txt`；
  `run.cmd` / `python_pin.py` 去掉所有绝对路径与「固定死某台机器的 venv」；源码模式 `--mtk` 也走 3.13 版本检查；
  自检补充「无绝对路径硬编码」检查。
- **v2.0.1**：清除数据标注为「当前工具无法实现」；「保留数据」默认勾上；恢复出厂设置改为提示并给 Recovery 步骤。
- **v2.0.0**：全新 QML 界面 + 全功能（备份/恢复/刷入/系统包完整刷写/GPT/工具/深度刷机·功能大全）。

## 许可

GPLv3（见 `LICENSE`）。第三方组件见 `THIRD_PARTY_NOTICES.md`。
