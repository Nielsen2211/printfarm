; Spoolmill installer for Windows (Inno Setup 6). Built by packaging/windows/build.ps1:
;   iscc /DAppVersion=0.3.0 /DSrc=<staged folder> /O<dist> spoolmill.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Src
  #define Src "..\..\build\windows\stage"
#endif

[Setup]
AppId={{6F2C9C41-3E7B-4D8A-9B6E-2D5A7C1F8E30}
AppName=Spoolmill
AppVersion={#AppVersion}
AppVerName=Spoolmill {#AppVersion}
AppPublisher=Spoolmill
AppPublisherURL=https://github.com/Nielsen2211/printfarm
DefaultDirName={autopf}\Spoolmill
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableWelcomePage=no
OutputBaseFilename=Spoolmill-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
UninstallDisplayName=Spoolmill
UninstallDisplayIcon={app}\python\python.exe
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "da"; MessagesFile: "compiler:Languages\Danish.isl"

[CustomMessages]
en.Starting=Starting Spoolmill …
da.Starting=Starter Spoolmill …
en.OpenNow=Open Spoolmill in my browser
da.OpenNow=Åbn Spoolmill i min browser

[Messages]
en.WelcomeLabel2=This installs Spoolmill {#AppVersion} on your computer.%n%nSpoolmill runs in the background and starts by itself when the computer starts. Afterwards, open it from the Start menu, or go to http://spoolmill.local on any phone or computer on your network.
da.WelcomeLabel2=Dette installerer Spoolmill {#AppVersion} på din computer.%n%nSpoolmill kører i baggrunden og starter af sig selv, når computeren tænder. Bagefter åbner du den fra Start-menuen eller på http://spoolmill.local fra en hvilken som helst telefon eller computer på dit netværk.

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Spoolmill"; Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; IconFilename: "{app}\spoolmill.ico"
Name: "{autodesktop}\Spoolmill"; Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; IconFilename: "{app}\spoolmill.ico"

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" install"; Flags: runhidden waituntilterminated; StatusMsg: "{cm:Starting}"
Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; Flags: postinstall nowait runhidden skipifsilent; Description: "{cm:OpenNow}"

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveSpoolmill"

[InstallDelete]
; shortcuts from before the rename (legacy-name)
Type: files; Name: "{autoprograms}\Spoolmill.lnk"
Type: files; Name: "{autodesktop}\Spoolmill.lnk"

[UninstallDelete]
; files Python made after installing (compiled caches); your data in C:\ProgramData\Spoolmill is kept
Type: filesandordirs; Name: "{app}"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Rc: Integer;
  Script: String;
begin
  { An update: stop the running Spoolmill first, so its files can be replaced }
  Script := ExpandConstant('{autopf}\Spoolmill\service.ps1');
  if not FileExists(Script) then
    Script := ExpandConstant('{autopf}\PrintFarm\service.ps1');  { legacy-name: installed before the rename }
  if FileExists(Script) then
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + Script + '" stop', '', SW_HIDE, ewWaitUntilTerminated, Rc);
  Result := '';
end;
