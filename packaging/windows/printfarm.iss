; PrintFarm installer for Windows (Inno Setup 6). Built by packaging/windows/build.ps1:
;   iscc /DAppVersion=0.3.0 /DSrc=<staged folder> /O<dist> printfarm.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Src
  #define Src "..\..\build\windows\stage"
#endif

[Setup]
AppId={{6F2C9C41-3E7B-4D8A-9B6E-2D5A7C1F8E30}
AppName=PrintFarm
AppVersion={#AppVersion}
AppVerName=PrintFarm {#AppVersion}
AppPublisher=PrintFarm
AppPublisherURL=https://github.com/Nielsen2211/printfarm
DefaultDirName={autopf}\PrintFarm
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableWelcomePage=no
OutputBaseFilename=PrintFarm-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
UninstallDisplayName=PrintFarm
UninstallDisplayIcon={app}\python\python.exe
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "da"; MessagesFile: "compiler:Languages\Danish.isl"

[CustomMessages]
en.Starting=Starting PrintFarm …
da.Starting=Starter PrintFarm …
en.OpenNow=Open PrintFarm in my browser
da.OpenNow=Åbn PrintFarm i min browser

[Messages]
en.WelcomeLabel2=This installs PrintFarm {#AppVersion} on your computer.%n%nPrintFarm runs in the background and starts by itself when the computer starts. Afterwards, open it from the Start menu, or go to http://printfarm.local on any phone or computer on your network.
da.WelcomeLabel2=Dette installerer PrintFarm {#AppVersion} på din computer.%n%nPrintFarm kører i baggrunden og starter af sig selv, når computeren tænder. Bagefter åbner du den fra Start-menuen eller på http://printfarm.local fra en hvilken som helst telefon eller computer på dit netværk.

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PrintFarm"; Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; IconFilename: "{app}\printfarm.ico"
Name: "{autodesktop}\PrintFarm"; Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; IconFilename: "{app}\printfarm.ico"

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" install"; Flags: runhidden waituntilterminated; StatusMsg: "{cm:Starting}"
Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\service.ps1"" open"; Flags: postinstall nowait runhidden skipifsilent; Description: "{cm:OpenNow}"

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "RemovePrintFarm"

[UninstallDelete]
; files Python made after installing (compiled caches); your data in C:\ProgramData\PrintFarm is kept
Type: filesandordirs; Name: "{app}"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Rc: Integer;
  Script: String;
begin
  { An update: stop the running PrintFarm first, so its files can be replaced }
  Script := ExpandConstant('{autopf}\PrintFarm\service.ps1');
  if FileExists(Script) then
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + Script + '" stop', '', SW_HIDE, ewWaitUntilTerminated, Rc);
  Result := '';
end;
