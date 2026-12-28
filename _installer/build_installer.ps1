# MTK DeepLoader Next — 安装包构建脚本（原生 C++ 安装器 + 7-Zip 极速解压）
#
#   powershell -ExecutionPolicy Bypass -File _installer\build_installer.ps1
#
# 产出: dist\MTKDeepLoaderNext-Setup-15.0.exe
#   · 安装界面：C++ Win32 + WebView2（与工具同一套液态玻璃风格，不经过 Python）
#   · 解压引擎：内嵌 7-Zip（7z.exe / 7z.dll），单文件；比 Inno 逐文件解压快约 3 倍
#   · 载荷裁剪：排除 Linux 专用 super 工具、pip/tk/tcl/idlelib 等运行期不需要的组件
#   · 升级：保留 _data（同卷改名，秒级）→ 清理旧目录/快捷方式/注册表 → 解压 → 恢复
#   · 静默安装（兼容旧参数）：/VERYSILENT /SILENT /S /DIR=... /TASKS=... /NORUN /RUN /LOG=...
param(
    [string]$PythonBase = "",
    [string]$OldRepo = "",
    [string]$SevenZip = "",
    [string]$Mingw = "",
    [switch]$SkipStage
)
$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $scriptDir
$stage = Join-Path $scriptDir "payload"
$build = Join-Path $scriptDir "_build"
$dist = Join-Path $repo "dist"
$versionFile = Join-Path $repo "version.txt"
if (-not (Test-Path $versionFile)) { throw "缺少 version.txt（应用版本号）" }
$AppVersion = (Get-Content $versionFile -Raw -Encoding UTF8).Trim()
$SetupName = "MTKPreloaderTools-Setup-$AppVersion.exe"
$LogoPath = Join-Path $repo "ui\web\assets\appicon_256.png"
$IconPath = Join-Path $repo "ui\app.ico"
$LoaderPath = Join-Path $repo "_webview2\sdk\build\native\x64\WebView2Loader.dll"
$WvInclude = Join-Path $repo "_webview2\sdk\build\native\include"

function Find-Tool([string[]]$cands, [string]$what) {
    foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }
    throw "找不到 $what（试过: $($cands -join '; ')）"
}
if (-not $PythonBase) {
    $PythonBase = Find-Tool @($env:MTKDL_PY_BASE, "D:\Toolchains\Python313") "Python 3.13 基础目录（-PythonBase）"
}
if (-not $OldRepo) {
    $OldRepo = Find-Tool @($env:MTKDL_OLD, (Join-Path (Split-Path -Parent $repo) "MTK DeepLoader")) "旧 repo（-OldRepo）"
}
if (-not $SevenZip) {
    $SevenZip = Find-Tool @($env:MTKDL_7Z, "$env:ProgramFiles\7-Zip\7z.exe", "C:\Program Files\7-Zip\7z.exe") "7-Zip（-SevenZip）"
}
if (-not $Mingw) {
    $Mingw = Find-Tool @($env:MTKDL_MINGW, "D:\Qt\Tools\mingw1310_64\bin") "MinGW 工具链（-Mingw）"
}
$gxx = Join-Path $Mingw "g++.exe"
$windres = Join-Path $Mingw "windres.exe"
$objdump = Join-Path $Mingw "objdump.exe"
if (-not (Test-Path $gxx)) { throw "找不到 $gxx" }
if (-not (Test-Path $windres)) { throw "找不到 $windres" }
$env:Path = "$Mingw;$env:Path"     # windres 需要从 PATH 调 gcc 做预处理
$sevenZipDir = Split-Path -Parent $SevenZip

Write-Host "repo      : $repo"
Write-Host "old repo  : $OldRepo"
Write-Host "python    : $PythonBase"
Write-Host "7zip      : $SevenZip"
Write-Host "mingw     : $Mingw"

if (-not $SkipStage) {
    Write-Host "== 1/5 拷贝应用 + 引擎 + Python 运行时 -> payload"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null

    $dstApp = Join-Path $stage "MTKDeepLoader-Next"
    robocopy $repo $dstApp /E /XD __pycache__ _ui_mocktest _ui_boottest _ui_boottest2 _installer dist _data debug _webview2 installer /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy app failed ($LASTEXITCODE)" }

    $dstOld = Join-Path $stage "MTK DeepLoader"
    New-Item -ItemType Directory -Force -Path $dstOld | Out-Null
    foreach ($sub in @("engine", "tools")) {
        robocopy (Join-Path $OldRepo $sub) (Join-Path $dstOld $sub) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy $sub failed ($LASTEXITCODE)" }
    }
    robocopy (Join-Path $OldRepo "app\backend") (Join-Path $dstOld "app\backend") /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy app\backend failed ($LASTEXITCODE)" }
    Set-Content -Path (Join-Path $dstOld "app\__init__.py") -Value "" -Encoding utf8

    $dstPy = Join-Path $stage "python"
    robocopy $PythonBase $dstPy /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy python failed ($LASTEXITCODE)" }

    # 清掉应用副本里不该进安装包的东西
    $junk = @(
        (Join-Path $dstApp "_data"), (Join-Path $dstApp "_ui_mocktest"), (Join-Path $dstApp "_ui_boottest"),
        (Join-Path $dstApp "ui\debug"), (Join-Path $dstApp "ui\Makefile"), (Join-Path $dstApp "ui\Makefile.Debug"),
        (Join-Path $dstApp "ui\Makefile.Release"), (Join-Path $dstApp "ui\.qmake.stash"),
        (Join-Path $dstApp "ui\release\main.o"), (Join-Path $dstApp "ui\release\main.moc"), (Join-Path $dstApp "ui\release\webhost.o"),
        (Join-Path $dstApp "ui\release\moc_predefs.h"), (Join-Path $dstApp "ui\release\app_res.o")
    )
    foreach ($j in $junk) { if (Test-Path $j) { Remove-Item $j -Recurse -Force } }
    Get-ChildItem $dstApp -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem $dstApp -File -Filter "ui_*.png" | Remove-Item -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $dstApp "ui_selftest.txt") -Force -ErrorAction SilentlyContinue

    # 安装后布局的 Python 配置：相对 mtkdl.ini 的路径
    Set-Content -Path (Join-Path $dstApp "mtkdl.ini") -Encoding utf8 -Value @(
        "# MTK DeepLoader Next — 安装版配置（双击 exe 时读取）",
        "# python 路径相对本 ini 文件；环境变量 MTKDL_PYTHON 优先。",
        "python=..\python\python.exe"
    )

    Write-Host "== 2/5 给内置 Python 装运行依赖，并裁剪开发组件"
    $pyExe = Join-Path $dstPy "python.exe"
    & $pyExe -m pip install --no-warn-script-location --disable-pip-version-check --quiet `
        pyusb pyserial pycryptodome pycryptodomex colorama protobuf bsdiff4 zstd brotli
    if ($LASTEXITCODE -ne 0) { throw "pip install 失败 ($LASTEXITCODE)" }
    & $pyExe -c "import usb, serial, Crypto, Cryptodome, colorama, google.protobuf, bsdiff4, zstd, brotli; print('bundle deps ok')"
    if ($LASTEXITCODE -ne 0) { throw "bundle deps import 失败" }

    # 裁剪（Windows 运行期不需要的组件；安装更快、体积更小）
    $prune = @(
        # Linux 专用 super 打包工具（Windows 走 partition_tools）
        (Join-Path $dstApp "backend\vendor\oplus_super_packer\partition_tools_linux"),
        # Python 开发/示例/未使用 GUI 组件
        (Join-Path $dstPy "tcl"), (Join-Path $dstPy "Lib\tkinter"), (Join-Path $dstPy "Lib\idlelib"),
        (Join-Path $dstPy "Lib\ensurepip"), (Join-Path $dstPy "Lib\site-packages\pip"),
        (Join-Path $dstPy "Scripts"), (Join-Path $dstPy "include"), (Join-Path $dstPy "libs"),
        (Join-Path $dstPy "NEWS.txt"), (Join-Path $dstPy "Lib\pydoc_data"),
        (Join-Path $dstPy "Lib\turtle.py"), (Join-Path $dstPy "Lib\turtledemo"), (Join-Path $dstPy "Lib\venv"),
        (Join-Path $dstPy "DLLs\_tkinter.pyd"), (Join-Path $dstPy "DLLs\tcl86t.dll"), (Join-Path $dstPy "DLLs\tk86t.dll")
    )
    foreach ($p in $prune) { if (Test-Path $p) { Remove-Item $p -Recurse -Force -ErrorAction SilentlyContinue } }
    Get-ChildItem (Join-Path $dstPy "Lib\site-packages") -Directory -Filter "pip-*.dist-info" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    # 预热字节码：跑一次 selftest，让「启动自检用到的模块」生成 .pyc 随包发布。
    # 首次启动免去现场编译（实测 trimmed Python 首次 import ~0.6s → ~0.33s）。
    New-Item -ItemType Directory -Force -Path $build | Out-Null
    $env:MTKDL_NO_ADB = "1"
    & $pyExe (Join-Path $dstApp "backend\web_server.py") --selftest *> (Join-Path $build "stage_selftest.log")
    $env:MTKDL_NO_ADB = $null
    if (Test-Path (Join-Path $dstApp "_data")) { Remove-Item (Join-Path $dstApp "_data") -Recurse -Force -ErrorAction SilentlyContinue }
}

if (-not (Test-Path (Join-Path $stage "MTKDeepLoader-Next\mtkdl.ini"))) {
    throw "payload 未准备好（缺少 mtkdl.ini）——请去掉 -SkipStage 重新构建"
}

Write-Host "== 3/5 编译原生安装器 / 卸载器（C++ · Win32 + WebView2）"
if (Test-Path $build) { Remove-Item $build -Recurse -Force }
New-Item -ItemType Directory -Force -Path $build | Out-Null
Copy-Item $SevenZip (Join-Path $build "7z.exe") -Force
Copy-Item (Join-Path $sevenZipDir "7z.dll") (Join-Path $build "7z.dll") -Force
Copy-Item (Join-Path $scriptDir "..\installer\setup.cpp") (Join-Path $build "setup.cpp") -Force
Copy-Item (Join-Path $scriptDir "..\installer\setup.manifest") (Join-Path $build "app.manifest") -Force
[IO.File]::WriteAllText((Join-Path $build "build_defs.h"),
    "#define APP_VERSION L`"$AppVersion`"`n#define PACKAGE_MB L`"0.0`"`n#define PAYLOAD_FILES 0`n",
    (New-Object System.Text.UTF8Encoding($false)))
$logoB64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($LogoPath))
function Build-Html([string]$src, [string]$dst, [string]$packageMB) {
    $h = Get-Content -Raw -Encoding UTF8 $src
    $h = $h.Replace("__LOGO_DATA__", "data:image/png;base64,$logoB64").Replace("__VERSION__", $AppVersion).Replace("__PACKAGE_MB__", $packageMB)
    [IO.File]::WriteAllText($dst, $h, (New-Object System.Text.UTF8Encoding($false)))
}
function Res-Rc([string]$name, [string]$rcBody) {
    $rc = Join-Path $build "$name.rc"
    [IO.File]::WriteAllText($rc, $rcBody, (New-Object System.Text.UTF8Encoding($false)))
    Push-Location $build
    try {
        & $windres --codepage=65001 -i "$name.rc" -O coff -o "$name.o"
        if ($LASTEXITCODE -ne 0) { throw "windres $name 失败 ($LASTEXITCODE)" }
    } finally { Pop-Location }
}
function Compile-Native([string]$name, [string]$obj, [string]$out, [string[]]$extra) {
    $gargs = @("-std=c++17", "-O2", "-s", "-municode", "-mwindows", "-DUNICODE", "-D_UNICODE",
               "-I", $WvInclude, "-include", (Join-Path $build "build_defs.h"),
               (Join-Path $build "setup.cpp"), (Join-Path $build $obj), "-o", (Join-Path $build $out),
               "-lole32", "-loleaut32", "-luuid", "-lshell32", "-lshlwapi", "-luser32",
               "-ladvapi32", "-lgdi32", "-lgdiplus", "-static") + $extra
    & $gxx @gargs
    if ($LASTEXITCODE -ne 0) { throw "g++ $name 失败 ($LASTEXITCODE)" }
}

# 3a. 卸载器（界面 + 清理；不含载荷）
Build-Html (Join-Path $scriptDir "..\installer\ui_uninstall.html") (Join-Path $build "ui_uninstall.html") "0"
Res-Rc "res_uninstall" @"
#include <windows.h>
1 ICON "..\\..\\ui\\app.ico"
1 24 "app.manifest"
101 RCDATA "ui_uninstall.html"
102 RCDATA "..\\..\\_webview2\\sdk\\build\\native\\x64\\WebView2Loader.dll"
105 RCDATA "..\\..\\ui\\web\\assets\\appicon_256.png"
"@
Compile-Native "uninstall" "res_uninstall.o" "Uninstall.exe" @("-DUNINSTALL_MODE", "-DSETUP_WINDOW_W=680", "-DSETUP_WINDOW_H=430")
Copy-Item (Join-Path $build "Uninstall.exe") (Join-Path $stage "Uninstall.exe") -Force

Write-Host "== 4/5 7-Zip 压缩载荷（固实 LZMA2）+ 生成安装器界面"
$payloadFiles = (Get-ChildItem $stage -Recurse -File -Force | Measure-Object).Count
$arc = Join-Path $build "payload.7z"
if (Test-Path $arc) { Remove-Item $arc -Force }
Push-Location $stage
try {
    & $SevenZip a -t7z -mx=9 -mmt=on -bso0 -bsp0 $arc "*" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "7z 压缩失败 ($LASTEXITCODE)" }
} finally { Pop-Location }
$arcSize = (Get-Item $arc).Length
# 安装器界面显示的「安装包 xx MB」：载荷 + SetupUI（约 3.2MB）+ WebView2Loader/资源/追加头（约 0.2MB）
$packageMB = [math]::Round(($arcSize + 3400000) / 1MB, 1)
$packageMBText = $packageMB.ToString("0.0", [Globalization.CultureInfo]::InvariantCulture)
# 修复 33：安装 / 后台更新完成后的校验哈希（Setup 内置，解压后逐文件比对）
$verifyFiles = [ordered]@{
    VERIFY_APP_EXE_SHA256      = "MTKDeepLoader-Next\ui\release\MTKDeepLoaderNext.exe"
    VERIFY_SERVER_PY_SHA256    = "MTKDeepLoader-Next\backend\server.py"
    VERIFY_WEBSERVER_PY_SHA256 = "MTKDeepLoader-Next\backend\web_server.py"
    VERIFY_UPDATE_PY_SHA256    = "MTKDeepLoader-Next\backend\update.py"
    VERIFY_UI_INDEX_SHA256     = "MTKDeepLoader-Next\ui\web\index.html"
    VERIFY_UI_APPJS_SHA256     = "MTKDeepLoader-Next\ui\web\app.js"
    VERIFY_UI_SPLASH_SHA256    = "MTKDeepLoader-Next\ui\web\assets\splash.png"
    VERIFY_PYTHON_EXE_SHA256   = "python\python.exe"
    VERIFY_MTKDL_INI_SHA256    = "MTKDeepLoader-Next\mtkdl.ini"
    VERIFY_VERSION_TXT_SHA256  = "MTKDeepLoader-Next\version.txt"
    VERIFY_UNINSTALL_SHA256    = "Uninstall.exe"
}
$verifyDefs = @()
foreach ($k in $verifyFiles.Keys) {
    $fp = Join-Path $stage $verifyFiles[$k]
    if (-not (Test-Path $fp)) { throw "校验文件缺失：$fp" }
    $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $fp).Hash.ToLower()
    $verifyDefs += "#define $k L`"$h`""
}
$defs = @(
    "#define APP_VERSION L`"$AppVersion`"",
    "#define PACKAGE_MB L`"$packageMBText`"",
    "#define PAYLOAD_FILES $payloadFiles"
) + $verifyDefs
[IO.File]::WriteAllText((Join-Path $build "build_defs.h"), (($defs -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
Build-Html (Join-Path $scriptDir "..\installer\ui_install.html") (Join-Path $build "ui_install.html") $packageMBText
Res-Rc "res_install" @"
#include <windows.h>
1 ICON "..\\..\\ui\\app.ico"
1 24 "app.manifest"
101 RCDATA "ui_install.html"
102 RCDATA "..\\..\\_webview2\\sdk\\build\\native\\x64\\WebView2Loader.dll"
103 RCDATA "7z.exe"
104 RCDATA "7z.dll"
105 RCDATA "..\\..\\ui\\web\\assets\\appicon_256.png"
"@
Compile-Native "setup" "res_install.o" "SetupUI.exe" @()

Write-Host "== 5/5 组装单文件安装包（SetupUI.exe + 载荷）"
New-Item -ItemType Directory -Force -Path $dist | Out-Null
$setup = Join-Path $dist $SetupName
$setupUI = Join-Path $build "SetupUI.exe"
if (Test-Path $setup) { Remove-Item $setup -Force }
cmd /c copy /b "$setupUI"+"$arc" "$setup" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "组装安装包失败 ($LASTEXITCODE)" }
$fi = Get-Item $setup
$setupSum = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLower()
$SumName = "MTKPreloaderTools-Setup-${AppVersion}_SHA256.txt"
$sumPath = Join-Path $dist $SumName
Set-Content -LiteralPath $sumPath -Encoding ascii -Value "$setupSum  $SetupName"
$deps = @()
if (Test-Path $objdump) { $deps = & $objdump -p $setupUI 2>$null | Select-String 'DLL Name:' | ForEach-Object { $_.Line.Trim() } }
"payload files : $payloadFiles"
"payload arc   : $([math]::Round($arcSize/1MB,1)) MB"
"uninstaller   : $([math]::Round((Get-Item (Join-Path $build 'Uninstall.exe')).Length/1KB,1)) KB"
"setup UI exe  : $([math]::Round((Get-Item $setupUI).Length/1MB,2)) MB"
"dependencies  : $($deps -join ' | ')"
"SETUP: $setup  ($([math]::Round($fi.Length/1MB,1)) MB, $($fi.Length) bytes)"
"SHA256: $sumPath  ($setupSum)"
Set-Content -Path (Join-Path $dist "_installer_build_info.txt") -Encoding utf8 -Value @(
    "built=$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))",
    "version=$AppVersion",
    "setup=$setup",
    "setup_bytes=$($fi.Length)",
    "setup_mb=$([math]::Round($fi.Length/1MB,1))",
    "archive_bytes=$arcSize",
    "package_mb=$packageMBText",
    "payload_files=$payloadFiles",
    "setup_sha256=$setupSum",
    "sha256_file=$sumPath",
    "ui_dependencies=$($deps -join '; ')"
)
