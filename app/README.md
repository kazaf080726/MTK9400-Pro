# MTK DeepLoader · app（PySide6 + Qt Quick）

## Python 版本锁（3.13.14，写死）

- 固定解释器：`D:\Toolchains\venvs\mtk9400\Scripts\python.exe`（base = `D:\Toolchains\Python313`，3.13.14）
- 本机 PATH 上的 `python` 是 **3.15.3** —— 不兼容，不要用
- 入口 `main.py` 的第一件事：`python_pin.enforce()`（只用标准库，在 import PySide6 之前）
  - 已经是固定 venv → 继续
  - 不是 → 自动用固定 python 重新启动自己（打印 `[python_pin] … 自动切换到 …`）
  - 固定环境缺失 → 报错并退出码 2（提示看 `D:\Toolchains\README.md`）
- 根目录 `run.cmd` 直接调用固定 venv 的 python，最省事；`.python-version` = `3.13.14`
- 以后 PyInstaller 打包也从同一个 venv 出，内嵌 3.13.14 运行时

## 结构

```text
app/
  main.py                 入口：QGuiApplication + QQmlApplicationEngine + Bridge
  backend/
    bridge.py             QObject 桥：页面、连接状态机（C16/C17 演示）、日志、设置
    catalog.py            功能大全数据（67 功能 / 240 步）
    mockdata.py           演示用设备与分区样例
    paths.py              DA / auth 默认路径
  qml/
    Main.qml              窗口壳：极光背景、侧栏、页面栈、toast
    theme/Theme.qml       色板、圆角、动效时长、字号（Aurora Dark）
    components/           AppButton · Card · Segmented · StepList · SideNav ·
                          Dropdown · Tag · Toggle · PageHeader
    pages/                Connect · Device · Backup · Flash · DeepFlash ·
                          Gpt · Tools · Catalog · Log · Settings
```

## 设计要点

- **主题**：深蓝黑 + 极光青→紫；毛玻璃 Card；背景两团极光 blob 缓慢漂移。
- **动效**（全局 `Theme.durFast/Normal/Slow` = 110/200/320ms）：
  - `AppButton`：hover 提亮 + 1.035 放大；press 0.965 + 点击点水波纹；松开 OutBack 回弹。
  - `SideNav`：选中块 OutBack 滑动 340ms；hover 图标 x 位移 + 颜色渐变。
  - 页面切换：旧页淡出、新页 opacity + ±30px 位移（Main.pageHost）。
  - `StepList`：状态颜色过渡；running 呼吸环；done 勾放大弹一下。
  - `Segmented`：滑块 OutBack 滑动；文字颜色渐变。
  - `Card`：hover 抬升 1.008 + 边框提亮；`Toggle`：knob OutBack；`Dropdown`：箭头旋转。
  - 页面加载：窗口淡入 420ms；卡片列表随内容出现。
- **减少动效**：设置页开关 → `backend.reduceMotion`，关闭循环动画（极光/呼吸灯）。
- **连接逻辑**：C16 = 先试 0xE1 MEID、失败/超时回退跳过；C17 = 直接跳过 0xE1（`mtk_preloader.py:237`
  的 `get_meid()` 会卡）。UI 是显式选择，连接步骤时间线会按模式生成不同步骤。

## 与真机引擎的对接（2026-12-18 已打通）

- `backend/bridge.py::connectDevice` → 后台线程 → `backend/engine_runner.py` → `engine/mtk.py`
- 真实流程：`scan_devices()`（COM+USB 同时）→ `run_printgpt()` → `parse_gpt()` → `_on_engine_done()`
- `_on_engine_line()` 把引擎输出实时写进日志，并按关键字推进步骤时间线
- 已真机实测：97 个分区、476.69 GB。**注意**：`--loader/--skipmeid` 必须放在子命令之后
  （`printgpt --loader … --skipmeid`），放前面会被 argparse 子 parser 默认值重置
- 尚未真机验证：C16 读 MEID 路径、COM 串口通道
- `mockdata.py` 已不再用于连接（留作参考样例）

## 自检 / 截图

```powershell
D:\Toolchains\venvs\mtk9400\Scripts\python.exe app\main.py --selftest
D:\Toolchains\venvs\mtk9400\Scripts\python.exe app\main.py --screenshot out.png --page 0
# --demo-connect --delay 5200 可以截「已连接」的设备页
```
