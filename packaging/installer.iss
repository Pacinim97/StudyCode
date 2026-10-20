; Installer di StudyCode (Inno Setup 6). Installa solo per l'utente corrente,
; senza diritti di amministratore, in %LOCALAPPDATA%\Programs\StudyCode.
; Si compila da build_exe.bat, che passa la versione con /DAppVersion=...

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6B0E3F52-1C7A-4E8D-9B1F-5D2A7C3E9F10}
AppName=StudyCode
AppVersion={#AppVersion}
AppVerName=StudyCode {#AppVersion}
AppPublisher=StudyCode contributors
DefaultDirName={autopf}\StudyCode
DefaultGroupName=StudyCode
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=studycode.ico
UninstallDisplayIcon={app}\StudyCode.exe
UninstallDisplayName=StudyCode {#AppVersion}
OutputDir=..\dist
OutputBaseFilename=StudyCode-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\StudyCode\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\StudyCode"; Filename: "{app}\StudyCode.exe"
Name: "{autodesktop}\StudyCode"; Filename: "{app}\StudyCode.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\StudyCode.exe"; Description: "{cm:LaunchProgram,StudyCode}"; Flags: nowait postinstall skipifsilent
