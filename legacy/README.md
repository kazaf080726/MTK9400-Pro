# legacy/MTK DeepLoader — v15.1.0 构建使用的旧引擎源码快照

本目录是 **MTK DeepLoader（旧仓库 v2.1.x 时代）** 的源码快照，v15.1.0 安装包构建时从其中拷贝 `engine/`、`tools/`、`app/backend/` 到 `MTK DeepLoader/` 目录，作为旧引擎 / platform-tools 运行时使用。包含本项目对旧引擎的本地修改：

- `engine/mtkclient/Library/DA/mtk_da_handler.py`
- `engine/mtkclient/Library/DA/xmlflash/xml_lib.py`
- `engine/mtkclient/Library/mtk_main.py`
- `app/backend/`（`catalog.py`、`engine_runner.py`、`mockdata.py`、`paths.py`、`session.py`、`superparse.py` 等）

## 来源与许可

- 旧仓库 v2.1.1 曾以 **GNU GPL v3** 发布；原始完整源码（含 `app/`、`engine/`、`tools/`、`LICENSE`、`THIRD_PARTY_NOTICES.md`）已恢复到本仓库 tag **`v2.1.1`**（以及 `v1.0.0`、`v2.0.0`、`v2.0.1`、`v2.1.0`）。
- 本快照中的 `engine/LICENSE` 为 **mtkclient** 的 GPLv3 许可全文（B.Kerler 等；Xyzstk fork）。本目录根 `LICENSE` 为旧项目 GPLv3 许可；`THIRD_PARTY_NOTICES_legacy.md` 为旧版第三方声明（历史文本）。
- 本项目的修改同样按 GPLv3 提供。旧版第三方声明中“界面与流程参考……”等描述不代表代码复用情况；**当前源码的完整来源/许可说明以仓库根目录 `THIRD_PARTY_NOTICES.md` 为准**。

## 未包含的运行期文件

为避免把运行状态或个人数据提交到仓库，以下内容被排除：`.venv/`、`dist/`、`_build_stage/`、`_build_work/`、`backups/`、`deliverables/`、`.tmp-lk-build/`、`aqtinstall.log`、`engine/logs/`、`engine/.state*`、`engine/hwparam.json`、`__pycache__/`、`*.pyc`。`tools/platform-tools/` 为 Android platform-tools（Apache-2.0，`NOTICE.txt` 保留）。

## 构建使用

`_installer/build_installer.ps1` 支持 `-OldRepo` 参数：

```powershell
pwsh -File _installer\build_installer.ps1 -OldRepo "legacy\MTK DeepLoader" ...
```

详见仓库根目录 `BUILDING.md`。
