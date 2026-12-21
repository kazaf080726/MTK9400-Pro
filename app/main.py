#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTK DeepLoader 入口。

用法:
  python app/main.py                  启动界面
  python app/main.py --selftest       自检（加载 QML，检查根对象，退出码 0/1）
  python app/main.py --screenshot out.png [--page N] [--demo-connect]
                                      离屏/窗口截图（开发用）
  python app/main.py --mtk <参数...>   直接跑内置 mtkclient CLI（引擎子进程用）

源码模式要求 Python 3.13.x（见 python_pin.py）：当前解释器不是 3.13 时会自动找
`.venv` / `$MTKDL_PYTHON` 重新执行；找不到就提示怎么准备环境（uv sync / pip）。
打包后的 exe 自带解释器，不经过这一步。
"""
import os
import sys

_FROZEN = getattr(sys, "frozen", False)
_MEI = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable))) if _FROZEN else None

if _FROZEN:
    APP_DIR = os.path.join(_MEI, "app")
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

# ---- 0) 版本检查：必须在 import PySide6 之前，也必须在 --mtk 分支之前（源码模式同样受约束）----
import python_pin  # noqa: E402

_rc = python_pin.enforce(os.path.abspath(__file__))
if _rc is not None:
    sys.exit(_rc)

# ---- 打包后：`exe --mtk ...` 直接跑内置的 mtkclient CLI（等价 `python mtk.py ...`）----
# 引擎子进程（连接 / 常驻 server）走这里，不能再启动 GUI。
if "--mtk" in sys.argv[1:]:
    # 引擎子进程 stdio 强制 UTF-8：否则 Windows 上 stdin 会按 GBK 解码 →
    # 带中文的镜像路径变乱码（如 刷机 → 鍒锋満）→ "Filename doesn't exists"。
    for _sname in ("stdin", "stdout", "stderr"):
        try:
            getattr(sys, _sname).reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    _i = sys.argv.index("--mtk")
    _args = sys.argv[_i + 1:]
    _eng = os.path.join(_MEI, "engine") if _FROZEN else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine")
    if _eng not in sys.path:
        sys.path.insert(0, _eng)
    sys.argv = ["mtk.py"] + _args
    try:
        _mtk = __import__("mtk")      # 动态导入：不让 PyInstaller 静态分析把整个 engine 打进 PYZ
        sys.exit(int(_mtk.main() or 0))
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)

try:
    import mtk_deps  # noqa: E402  （打包用：让 PyInstaller 收集 mtkclient 的第三方依赖）
except Exception:
    pass

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from backend.bridge import Bridge  # noqa: E402


def main() -> int:
    args = sys.argv[1:]

    # 打包后：GUI 模式下把 PyInstaller 带的控制台窗口藏掉（--selftest / --screenshot 保留输出）
    if _FROZEN and "--selftest" not in args and "--screenshot" not in args:
        try:
            import ctypes
            hwnd = ctypes.windll.kernel32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)
        except Exception:
            pass

    def opt(name):
        if name in args:
            i = args.index(name)
            return args[i + 1] if i + 1 < len(args) else ""
        return None

    app = QApplication([sys.argv[0]])
    app.setApplicationName("MTK DeepLoader")
    app.setOrganizationName("MTK9400")

    # 统一用可自定义的 Basic 风格（默认 Windows 原生风格不允许改 TextField 背景）
    try:
        QQuickStyle.setStyle("Basic")
    except Exception:
        pass

    engine = QQmlApplicationEngine()
    bridge = Bridge()
    # 防止 Python 侧被 GC：同时挂在 app 与 engine 上
    app._bridge = bridge
    engine._bridge = bridge
    engine.rootContext().setContextProperty("backend", bridge)
    engine.addImportPath(os.path.join(APP_DIR, "qml"))
    # 关窗口时清掉还在跑的引擎子进程，避免残留占着 COM/USB 端口
    try:
        app.aboutToQuit.connect(bridge.shutdown)
    except Exception:
        pass

    page = opt("--page")
    if page is not None:
        try:
            bridge.goPage(int(page))
        except Exception:
            pass

    qml = os.path.join(APP_DIR, "qml", "Main.qml")
    engine.load(QUrl.fromLocalFile(qml))

    if not engine.rootObjects():
        sys.stderr.write("QML 加载失败: %s\n" % qml)
        return 1

    if "--selftest" in args:
        print("QML loaded: %s root objects" % len(engine.rootObjects()))
        print("python: %s" % python_pin.current_info())
        print("python-ok: %s (source mode needs Python %d.%d.x)"
              % (python_pin.is_pinned(), python_pin.SERIES[0], python_pin.SERIES[1]))
        print("SELFTEST OK")
        return 0

    shot = opt("--screenshot")
    if shot:
        if "--demo-connect" in args:
            bridge.connectDevice()
        page_arg = opt("--page")
        if page_arg is not None:
            QTimer.singleShot(600, lambda: bridge.goPage(int(page_arg)))

        def snap():
            win = engine.rootObjects()[0]
            img = win.grabWindow()
            img.save(shot)
            print("screenshot saved:", shot)
            app.quit()

        try:
            delay = int(opt("--delay") or 2200)
        except Exception:
            delay = 2200
        QTimer.singleShot(delay, snap)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
