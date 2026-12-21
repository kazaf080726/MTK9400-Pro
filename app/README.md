# MTK DeepLoader · app（PySide6 + Qt Quick）

运行 / 环境准备 / 构建 / 自检 见仓库根目录的 `README.md`。

## 入口

- `main.py`
  - 无参数：启动 GUI（`QApplication` + `QQmlApplicationEngine`）
  - `--selftest`：加载 QML 检查根对象，退出码 0/1
  - `--screenshot out.png [--page N] [--delay ms]`：截图（开发用）
  - `--mtk <参数...>`：直接跑内置 mtkclient CLI（引擎子进程用；打包后 = `exe --mtk ...`）

## Python 环境（源码模式）

- 需要 **Python 3.13.x**（打包后的 exe 自带解释器）。
- `python_pin.py` 在 `import PySide6` 之前、`--mtk` 分支之前做检查：
  当前不是 3.13 → 依次尝试 `$MTKDL_PYTHON`、`<root>/.venv`、`<root>/venv` 的 python 并自动重跑；
  都没有 → 打印准备环境的指引（`uv sync` / venv + `requirements.txt`）。
- 不写死任何绝对路径。

## 结构

```text
main.py                 入口（GUI / --selftest / --screenshot / --mtk）
python_pin.py           Python 3.13 环境检查与自动切换（便携）
mtk_deps.py             打包用第三方依赖清单（让 PyInstaller 收集 mtkclient 的依赖）
probe.py                命令行连接测试（开发用）
backend/
  bridge.py             QObject 桥：连接状态机、备份/恢复/刷入/GPT/工具/系统包/日志…
  engine_runner.py      引擎命令构造、扫描端口、解析 printgpt
  session.py            常驻 mtkclient server 会话（@@DSH_*@@ 协议）
  superparse.py         super LP metadata 解析 / 按 extent 解包
  gptimg.py             GPT 解析 / 校验 / 备份 / 恢复计划
  catalog.py            功能大全（95 条）
  paths.py              路径常量（源码 / PyInstaller 冻结两种模式）
qml/
  Main.qml              主窗口 / 侧栏 / 操作日志弹窗 / 锁屏遮罩
  pages/                连接、设备与分区表、备份与恢复、刷入分区、GPT 分区表、
                        工具、深度刷机·功能大全、日志、设置
  components/           按钮、卡片、标签、步骤列表等
  theme/                配色与字体
```

打包 / 自检从仓库根目录：
`python build_exe.py` → `dist\MTKDeepLoader.exe`；`python selfcheck.py`。
