; MusicDock Windows 安装包（Inno Setup 6）
; 编译：ISCC.exe MusicDock.iss
; 产物：dist\installer\MusicDock-Setup-<版本>.exe
;
; 装到 %LOCALAPPDATA%\Programs\MusicDock，单用户安装，不需要管理员权限。

#define AppName "MusicDock"
#define AppNameCn "音乐坞"
#define AppVersion "1.0.0"
#define AppPublisher "HRuiCcc"
#define AppUrl "https://github.com/HRuiCcc/RuiC-MusicDock"
#define AppExe "MusicDock.exe"

[Setup]
AppId={{9C4E2F71-3B58-4A0D-8E27-6F1B5D9A4C63}
AppName={#AppName} {#AppNameCn}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppNameCn} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}
AppUpdatesURL={#AppUrl}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
SetupIconFile=musicdock.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppNameCn}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
; 中文语言文件取自 Inno Setup 官方仓库 Files/Languages（本地内嵌一份，编译时不必联网）
Name: "chinesesimp"; MessagesFile: "Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce
Name: "autostart"; Description: "开机自动启动（可选）"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName} {#AppNameCn}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"
Name: "{group}\停止 {#AppName}"; Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /F"; IconFilename: "{app}\{#AppExe}"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName} {#AppNameCn}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "立即启动 {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /F"; Flags: runhidden; RunOnceId: "StopApp"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
