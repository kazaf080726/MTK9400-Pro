@echo off
setlocal
rem MTK DeepLoader launcher - always use the pinned Python 3.13.14 (D:\Toolchains).
rem Do not rely on any python from PATH (PATH has 3.15.3 here; do not use it).
set "PY=D:\Toolchains\venvs\mtk9400\Scripts\python.exe"
if not exist "%PY%" (
  echo [run.cmd] Pinned Python not found: %PY%
  echo          This app requires Python 3.13.14. See D:\Toolchains\README.md
  exit /b 2
)
"%PY%" "%~dp0app\main.py" %*
exit /b %ERRORLEVEL%
