; IM 搬运工具 v0.1 — Inno Setup 离线安装脚本
; 在 GitHub Actions 的 Windows runner 上用 ISCC.exe 编译，不要在 Linux VM 上跑。
; 安装时不需要联网：IM-Mover.exe（含 Python 运行时与第三方包）与 dws.exe 都已随包附带，
; 安装程序只做复制文件 + 建快捷方式。首次使用仍需在钉钉侧跑 dws auth login 扫码，
; 且组织管理员需先在 open-dev.dingtalk.com 开通 CLI Access（那是账号权限，不是安装步骤）。
;
; 【重要：安装程序不装 Python】
; IM-Mover.exe 是 PyInstaller 单文件程序，Python 3.12 和 pyautogui /
; pyperclip / pynput / opencv 都打在它里面，安装时不会在系统里装 Python
; 或任何类库，也不会动用户已有的 Python / conda 环境。所以重复安装时
; 没有“Python/类库跳过安装”这一步可做——下面真正做跳过判断的是：
;   1) 本程序本身（同版本重复安装时询问是否跳过）；
;   2) dws.exe（已装同版本时跳过复制）。
;
; 【用户数据不会被安装/卸载动】
; 配置、录制、结果、日志存在 %APPDATA%\IM-Mover\data（见 storage.py），
; 安装脚本不写这个目录，也不删它：这里没有任何 [UninstallDelete]，
; 重装和卸载都不会删用户的配置和结果。

#define AppName "IM搬运工具"
#define AppVersion "0.1.0"
#define AppPublisher "IM-Mover"
#define AppExeName "IM-Mover.exe"
#define DwsVersion "1.0.74"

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
UsePreviousAppDir=yes

[Languages]
; NOTE: choco 安装的 Inno Setup 6.7.1 不带 ChineseSimplified.isl，
; 用它会在编译时报错 "Couldn't open include file ... ChineseSimplified.isl"。
; 改用默认英文语言文件，安装界面是英文，程序名仍是中文，不影响使用。
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "dist\IM-Mover.exe"; DestDir: "{app}"; Flags: ignoreversion
; dws.exe：已装同版本时跳过复制（见 [Code] 里的 ShouldInstallDws）。
; 注意：dws 的登录 token 存在本机，跳过复制不会影响已登录状态。
Source: "vendor\dws.exe"; DestDir: "{app}"; Flags: ignoreversion; Check: ShouldInstallDws
; 只随包带一个空 data 目录骨架（构建机上 data/ 可能根本不存在，
; 所以有 skipifsourcedoesntexist）。用户真正的数据在 %APPDATA%\IM-Mover\data，
; 不在这里，安装程序不会覆盖它。
Source: "data\*"; DestDir: "{app}\data"; Flags: recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Run]
Filename: "{app}\{#AppExeName}"; Description: "现在运行 {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
const
  { 随包 dws 的版本（与 vendor/dws-VERSION.txt 一致）。改版本时两边一起改。 }
  BundledDwsVersion = '{#DwsVersion}';

var
  { 已装 dws 与随包版本相同时为 True，[Files] 里的 dws.exe 就跳过复制。 }
  SkipDwsCopy: Boolean;
  InstalledVersion: String;

{ 从卸载注册表读已安装的本程序版本；没装过返回 ''。 }
function GetInstalledVersion: String;
var
  Ver: String;
  Key: String;
begin
  Result := '';
  Key := 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{3F2A1B4C-7D8E-4A1B-9C2D-5E6F70819283}_is1';
  if RegQueryStringValue(HKLM, Key, 'DisplayVersion', Ver) then
    Result := Ver
  else if RegQueryStringValue(HKCU, Key, 'DisplayVersion', Ver) then
    Result := Ver;
end;

{ 从一段文本里宽松提取第一个版本号（如 "dws version 1.0.74" -> "1.0.74"）。
  dws --version 的输出格式没有核实过，所以不假设任何格式：
  只找第一个带点的数字串；找不到返回 ''。 }
function ExtractVersionToken(const S: String): String;
var
  I, Start, Dots: Integer;
  Tok: String;
begin
  Result := '';
  I := 1;
  while I <= Length(S) do
  begin
    if (S[I] >= '0') and (S[I] <= '9') then
    begin
      Start := I;
      Dots := 0;
      while (I <= Length(S)) and (((S[I] >= '0') and (S[I] <= '9')) or (S[I] = '.')) do
      begin
        if S[I] = '.' then
          Inc(Dots);
        Inc(I);
      end;
      Tok := Copy(S, Start, I - Start);
      while (Length(Tok) > 0) and (Tok[Length(Tok)] = '.') do
        Delete(Tok, Length(Tok), 1);
      if Dots >= 1 then
      begin
        Result := Tok;
        Exit;
      end;
    end
    else
      Inc(I);
  end;
end;

{ 跑已安装的 dws.exe --version，解析出版本号；跑不起来或解析不出来返回 ''。 }
function GetInstalledDwsVersion(const DwsPath: String): String;
var
  TmpFile, Cmd: String;
  Output: AnsiString;  { LoadStringFromFile 要求第二个参数是 AnsiString，
                         传 String 会报 Type mismatch（#17 失败原因） }
  S: String;
  ResultCode: Integer;
begin
  Result := '';
  if not FileExists(DwsPath) then
    Exit;
  TmpFile := ExpandConstant('{tmp}\dws-version.txt');
  Cmd := '/c ""' + DwsPath + '" --version > "' + TmpFile + '" 2>&1"';
  if Exec(ExpandConstant('{cmd}'), Cmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    if LoadStringFromFile(TmpFile, Output) then
    begin
      S := Output;  { AnsiString -> String 显式转换，避免参数类型不匹配 }
      Result := ExtractVersionToken(S);
    end;
  end;
  DeleteFile(TmpFile);
end;

{ 决定本次安装要不要复制 dws.exe：只有已装版本能解析出来、
  且与随包版本完全相同，才跳过。版本缺失、解析失败、版本不同，
  一律覆盖安装（安全默认值，绝不把“解析不出来”当成“相同，跳过”）。 }
procedure ComputeSkipDwsCopy;
var
  InstalledDws, Ver: String;
begin
  SkipDwsCopy := False;
  InstalledDws := ExpandConstant('{app}\dws.exe');
  if not FileExists(InstalledDws) then
    Exit;
  Ver := GetInstalledDwsVersion(InstalledDws);
  if (Ver <> '') and (Ver = BundledDwsVersion) then
  begin
    SkipDwsCopy := True;
    Log('dws already installed, same version ' + Ver + ', skipping copy.');
  end
  else
    Log('dws installed version "' + Ver + '" differs from bundled ' +
      BundledDwsVersion + ', will overwrite.');
end;

function ShouldInstallDws: Boolean;
begin
  Result := not SkipDwsCopy;
end;

{ 安装开始前的重复安装判断。
  静默安装（/VERYSILENT 等）时不弹任何提示，直接覆盖安装，
  因为静默调用方已经明确要求装。 }
function InitializeSetup: Boolean;
var
  InstalledExe: String;
  Res: Integer;
begin
  Result := True;
  InstalledVersion := GetInstalledVersion();
  ComputeSkipDwsCopy();
  if WizardSilent() then
  begin
    Log('Silent install, skipping reinstall prompts.');
    Exit;
  end;
  if InstalledVersion = '' then
    Exit;
  InstalledExe := ExpandConstant('{app}\{#AppExeName}');
  if InstalledVersion = '{#AppVersion}' then
  begin
    Res := MsgBox(
      '本机已安装 IM搬运工具 ' + InstalledVersion + '（与本次安装包版本相同）。' + #13#10#13#10 +
      '点“是”：跳过安装，直接打开已安装的程序。' + #13#10 +
      '点“否”：重新安装一遍（覆盖安装）。' + #13#10 +
      '点“取消”：什么也不做，直接退出。',
      mbConfirmation, MB_YESNOCANCEL);
    if Res = IDYES then
    begin
      if FileExists(InstalledExe) then
      begin
        Exec(InstalledExe, '', '', SW_SHOW, ewNoWait, Res);
        Result := False;
      end;
      { 注册表有记录但 exe 文件已不在：不退出，继续安装（补装）。 }
    end
    else if Res = IDCANCEL then
      Result := False;
  end
  else
  begin
    Res := MsgBox(
      '本机已安装 IM搬运工具 ' + InstalledVersion + '，本次安装包是 {#AppVersion}。' + #13#10#13#10 +
      '点“是”：覆盖安装（旧版本会被新版本替换）。' + #13#10 +
      '点“否”：取消安装，保留已安装的旧版本。',
      mbConfirmation, MB_YESNO);
    if Res = IDNO then
      Result := False;
  end;
end;
