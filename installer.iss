; Inno Setup script for Accio — builds Accio-Setup-<version>.exe from dist\Accio (PyInstaller output)
#define AppVersion GetEnv("ACCIO_VERSION")
#if AppVersion == ""
  #define AppVersion "1.4.0"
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
Name: "ai"; Description: "Install the local AI second reader (Ollama, free; about 1 GB download). The AI model itself (about 5 GB) is downloaded later from inside Accio, only if you use it."; GroupDescription: "Optional:"; Flags: unchecked

[Files]
Source: "dist\Accio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "samples\*"; DestDir: "{app}\samples"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\Accio"; Filename: "{app}\Accio.exe"; IconFilename: "{app}\Accio.exe"
Name: "{group}\Uninstall Accio"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Accio"; Filename: "{app}\Accio.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\OllamaSetup.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"; StatusMsg: "Installing the local AI reader (Ollama)…"; Tasks: ai; Check: OllamaDownloaded; Flags: waituntilterminated
Filename: "{app}\Accio.exe"; Description: "Launch Accio"; Flags: nowait postinstall skipifsilent
; Your profiles, settings and saved sessions in Documents\Accio are never removed by the uninstaller.

[Code]
var
  DownloadPage: TDownloadWizardPage;

function OllamaInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe'));
end;

function OllamaDownloaded: Boolean;
begin
  Result := FileExists(ExpandConstant('{tmp}\OllamaSetup.exe'));
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Downloading the local AI reader', 'Ollama is downloaded from ollama.com. Reports are never sent anywhere.', nil);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpReady) and WizardIsTaskSelected('ai') and (not OllamaInstalled) then
  begin
    DownloadPage.Clear;
    DownloadPage.Add('https://ollama.com/download/OllamaSetup.exe', 'OllamaSetup.exe', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        { no internet / blocked: install Accio anyway, the AI reader can be added later }
        if not DownloadPage.AbortedByUser then
          SuppressibleMsgBox('The AI reader could not be downloaded (' + GetExceptionMessage + ').' + #13#10 +
            'Accio will be installed without it; you can install Ollama later from ollama.com.',
            mbInformation, MB_OK, IDOK);
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
