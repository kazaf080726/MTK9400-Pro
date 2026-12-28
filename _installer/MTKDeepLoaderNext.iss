; MTK DeepLoader Next — Inno Setup 6 安装脚本
; 由 _installer\build_installer.ps1 调用（/DMyStage=... /DMyOutput=...）

#ifndef MyStage
  #define MyStage AddBackslash(SourcePath) + "payload"
#endif
#ifndef MyOutput
  #define MyOutput AddBackslash(SourcePath) + "..\dist"
#endif

#define MyAppName "MTK DeepLoader Next"
#define MyAppVersion "15.0"
#define MyAppPublisher "Kazaf-DeepSeek harness"
#define MyAppExeName "MTKDeepLoaderNext.exe"
#define MyAppExeDir "MTKDeepLoader-Next\ui\release"

[Setup]
AppId={{7B5C9A21-5E0B-4C2A-9A2E-2D1F7A3C9E11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\MTKDeepLoaderNext
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#MyOutput}
OutputBaseFilename=MTKDeepLoaderNext-Setup-15.0
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeDir}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
SetupLogging=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
Source: "{#MyStage}\MTKDeepLoader-Next\*"; DestDir: "{app}\MTKDeepLoader-Next"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#MyStage}\MTK DeepLoader\*"; DestDir: "{app}\MTK DeepLoader"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#MyStage}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}\{#MyAppName}"; Filename: "{app}\{#MyAppExeDir}\{#MyAppExeName}"; WorkingDir: "{app}\{#MyAppExeDir}"; Comment: "MTK DeepLoader Next · v15 · 12 页"
Name: "{autoprograms}\{#MyAppName}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeDir}\{#MyAppExeName}"; WorkingDir: "{app}\{#MyAppExeDir}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeDir}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\MTKDeepLoader-Next\_data"
Type: filesandordirs; Name: "{app}\MTKDeepLoader-Next\ui\release\mtkdl.ini"
