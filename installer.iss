; IM 搬运工具 v0.1 — Inno Setup 离线安装脚本
; 在 GitHub Actions 的 Windows runner 上用 ISCC.exe 编译，不要在 Linux VM 上跑。
; 安装时不需要联网：IM-Mover.exe（含 Python 运行时与第三方包）与 dws.exe 都已随包附带，
; 安装程序只做复制文件 + 建快捷方式。首次使用仍需在钉钉侧跑 dws auth login 扫码，
; 且组织管理员需先在 open-dev.dingtalk.com 开通 CLI Access（那是账号权限，不是安装步骤）。

#define AppName "IM搬运工具"
#define AppVersion "0.1.0"
#define AppPublisher "IM-Mover"
#define AppExeName "IM-Mover.exe"

[Setup]
AppId={{3F2A1B4C-7D8E-4A1B-9C2D-5E6F70819283}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\IM-Mover
DefaultGroupName={#AppName}
OutputDir=dist
OutputBaseFilename=IM-Mover-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
WizardStyle=modern
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName} {#AppVersion}

[Languages]
; NOTE: choco 安装的 Inno Setup 6.7.1 不带 ChineseSimplified.isl，
; 用它会在编译时报错 "Couldn't open include file ... ChineseSimplified.isl"。
; 改用默认英文语言文件，安装界面是英文，程序名仍是中文，不影响使用。
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "dist\IM-Mover.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "vendor\dws.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "data\*"; DestDir: "{app}\data"; Flags: recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Run]
Filename: "{app}\{#AppExeName}"; Description: "现在运行 {#AppName}"; Flags: nowait postinstall skipifsilent
