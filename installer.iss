; Inno Setup script for Accio — builds Accio-Setup-<version>.exe from dist\Accio (PyInstaller output)
#define AppVersion GetEnv("ACCIO_VERSION")
#if AppVersion == ""
  #define AppVersion "1.10.0"
#endif

[Setup]
AppId={{8F3C2A61-6B1E-4C1D-9A37-ACC10A1A2026}
AppName=Accio
AppVersion={#AppVersion}
AppPublisher=Selim Tarabeah, MBBCh
DefaultDirName={localappdata}\Programs\Accio
DefaultGroupName=Accio
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=Accio-Setup-{#AppVersion}
SetupIconFile=assets\accio.ico
UninstallDisplayIcon={app}\Accio.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\Accio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "samples\*"; DestDir: "{app}\samples"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\Accio"; Filename: "{app}\Accio.exe"; IconFilename: "{app}\Accio.exe"
Name: "{group}\Uninstall Accio"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Accio"; Filename: "{app}\Accio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Accio.exe"; Description: "Launch Accio"; Flags: nowait postinstall skipifsilent
; Your profiles, settings and saved sessions in Documents\Accio are never removed by the uninstaller.

