; Inno Setup script for Accio Web — builds Accio-Web-Setup-<version>.exe from "dist\Accio Web" (PyInstaller output).
; Separate from the desktop installer (own AppId, folder and shortcuts): installing or removing one never touches the other.
#define AppVersion GetEnv("ACCIO_VERSION")
#if AppVersion == ""
  #define AppVersion "1.10.0"
#endif

[Setup]
AppId={{3D7E9B42-1C5A-4F8E-B2D6-ACC10EB12026}
AppName=Accio Web
AppVersion={#AppVersion}
AppPublisher=Selim Tarabeah, MBBCh
DefaultDirName={localappdata}\Programs\Accio Web
DefaultGroupName=Accio Web
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=Accio-Web-Setup-{#AppVersion}
SetupIconFile=assets\accio.ico
UninstallDisplayIcon={app}\Accio Web.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\Accio Web\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Accio Web"; Filename: "{app}\Accio Web.exe"; IconFilename: "{app}\Accio Web.exe"
Name: "{group}\Uninstall Accio Web"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Accio Web"; Filename: "{app}\Accio Web.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Accio Web.exe"; Description: "Start Accio Web"; Flags: nowait postinstall skipifsilent
; Projects, outputs and settings in Documents\Accio are never removed by the uninstaller.
