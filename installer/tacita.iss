; Tacita-Setup (Inno Setup 6). Wird in der CI gebaut: .github/workflows/release.yml
; Erwartet den fertigen Programmordner unter dist\Tacita (App, engine\, tesseract\).
#define AppVersion GetEnv("TACITA_VERSION")

[Setup]
AppId={{8B2F6C1E-5A1D-4C3B-9E2A-7F4D6A1C9B10}
AppName=Tacita
AppVersion={#AppVersion}
AppVerName=Tacita {#AppVersion}
AppPublisher=Raindancer118
AppPublisherURL=https://github.com/Raindancer118/tacita
DefaultDirName={localappdata}\Programs\Tacita
DisableProgramGroupPage=yes
; Installation pro Benutzer, ohne Adminrechte
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Tacita-Setup-{#AppVersion}
SetupIconFile=..\app\assets\tacita.ico
UninstallDisplayIcon={app}\Tacita.exe
UninstallDisplayName=Tacita
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\installer\Hinweise.txt

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Tacita\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Tacita"; Filename: "{app}\Tacita.exe"
Name: "{autodesktop}\Tacita"; Filename: "{app}\Tacita.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Tacita.exe"; Description: "{cm:LaunchProgram,Tacita}"; Flags: nowait postinstall skipifsilent
; Nach einem stillen Update aus der App (/UPDATE=1) startet Tacita wieder
Filename: "{app}\Tacita.exe"; Flags: nowait runasoriginaluser; Check: IsUpdate

[UninstallDelete]
; Python legt beim Laufen Cache-Dateien an, die das Setup nicht kennt. Der Arbeitsordner mit den
; Dokumenten liegt woanders und bleibt erhalten.
Type: filesandordirs; Name: "{app}\engine"

[Code]
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;
