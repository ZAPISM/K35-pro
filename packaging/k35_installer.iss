; K35 installer (Inno Setup 6).
; Build through packaging\build_installer.ps1, or directly:
;   ISCC.exe /DMyAppVersion=1.0.0 packaging\k35_installer.iss
; Expects build\pyinstaller\dist\K35\* from packaging\k35.spec and docs\K35-Setup-Guide.html.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "K35"
#define MyAppPublisher "K35"
#define MyAppExeName "K35.exe"

[Setup]
AppId={{7C1E4B0E-3C5D-4A6F-9B2E-5D8A1F0C6E42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=K35 Setup
; Per-user install by default (no UAC prompt): {autopf} resolves to
; %LOCALAPPDATA%\Programs when setup runs without elevation.
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=K35-Setup-{#MyAppVersion}
SetupIconFile=k35.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Let the Restart Manager close a running K35 (the launcher stops its server
; gracefully on WM_CLOSE) before files are replaced or removed.
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build\pyinstaller\dist\K35\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\K35-Setup-Guide.html"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\K35"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "Start K35"
Name: "{group}\K35 Setup Guide"; Filename: "{app}\docs\K35-Setup-Guide.html"; Comment: "Open the K35 setup and settings guide"
Name: "{group}\Uninstall K35"; Filename: "{uninstallexe}"
Name: "{autodesktop}\K35"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch K35"; Flags: nowait postinstall skipifsilent
Filename: "{app}\docs\K35-Setup-Guide.html"; Description: "Open the K35 setup guide"; Flags: shellexec nowait postinstall skipifsilent unchecked

[UninstallRun]
; Politely close a running K35 first (WM_CLOSE lets the launcher stop SQLite cleanly).
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "StopK35"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  DeleteData: Boolean;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\K35');
    if DirExists(DataDir) then
    begin
      // Unattended wipe for IT: unins000.exe /VERYSILENT /DELETEDATA=1
      if ExpandConstant('{param:DELETEDATA|0}') = '1' then
        DeleteData := True
      else
        DeleteData := SuppressibleMsgBox(
           'Also delete your local K35 data?' + #13#10#13#10 +
           'This permanently removes your conversations, runs, knowledge and any saved API keys from:' + #13#10 +
           DataDir + #13#10#13#10 +
           'Choose No to keep your data for a future reinstall.',
           mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
      if DeleteData then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
