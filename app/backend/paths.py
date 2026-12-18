# -*- coding: utf-8 -*-
"""路径常量：DA / auth 默认值等。

- 源码运行：PROJECT_DIR = 仓库根（engine/ tools/ app/ 都在这里）
- 打包后（PyInstaller onefile）：PROJECT_DIR = sys._MEIPASS（内置资源解包目录）
  可写数据（日志 / 备份）放到 exe 旁边的 MTKDeepLoader_Data\，不写临时目录。
"""
import os
import sys

if getattr(sys, "frozen", False):
    _MEI = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    APP_DIR = os.path.join(_MEI, "app")
    PROJECT_DIR = _MEI
    DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "MTKDeepLoader_Data")
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # .../app
    PROJECT_DIR = os.path.dirname(APP_DIR)                                    # .../MTK DeepLoader
    DATA_DIR = os.path.join(PROJECT_DIR, "_ai-workspace")

ENGINE_DIR = os.path.join(PROJECT_DIR, "engine")
LOADER_DIR = os.path.join(ENGINE_DIR, "mtkclient", "Loader")

DEFAULT_DA = os.path.join(LOADER_DIR, "OPLUS_DA_mt6991.bin")
DEFAULT_AUTH = os.path.join(LOADER_DIR, "OPLUS_mt6991.auth")
