@echo off
setlocal
rem MTK DeepLoader launcher (portable - no absolute paths).
rem Finds a Python 3.13 environment:  .venv -> venv -> MTKDL_PYTHON -> py -3.13 -> python
set "ROOT=%~dp0"
set "PY="
if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
if not defined PY if exist "%ROOT%venv\Scripts\python.exe" set "PY=%ROOT%venv\Scripts\python.exe"
if not defined PY if defined MTKDL_PYTHON set "PY=%MTKDL_PYTHON%"

if not defined PY (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3.13 -c "import PySide6" >nul 2>nul
        if not errorlevel 1 set "PY=py -3.13"
    )
)
if not defined PY (
    python -c "import PySide6" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)

if not defined PY (
    echo [run.cmd] No usable Python 3.13 environment found ^(with PySide6 installed^).
    echo.
    echo   Prepare one from the project folder:
    echo     uv sync                     then:  uv run python app\main.py
    echo     python -m venv .venv
    echo     .venv\Scripts\python -m pip install -r requirements.txt
    echo   Or set MTKDL_PYTHON to a Python 3.13 python.exe.
    exit /b 2
)

if /i "%PY%"=="py -3.13" (
    py -3.13 "%ROOT%app\main.py" %*
) else (
    "%PY%" "%ROOT%app\main.py" %*
)
exit /b %ERRORLEVEL%
