; Inno Setup: jeden súbor Aviora-Setup.exe. Nainštaluje sa len pre prihláseného používateľa, preto netreba správcu.
[Setup]
AppId={{6E1C7B52-0E0B-4D1C-9B55-4A7C2F0D9A31}
AppName=Aviora
AppVersion={#Version}
AppVerName=Aviora
AppPublisher=Aviora
VersionInfoVersion={#Version}
VersionInfoDescription=Aviora
DefaultDirName={localappdata}\Programs\Aviora
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17134
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
WizardStyle=modern
SetupIconFile={#Root}\frontend\img\aviora.ico
UninstallDisplayIcon={app}\Aviora.exe
UninstallDisplayName=Aviora
Compression=lzma2/max
SolidCompression=yes
OutputDir={#Output}
OutputBaseFilename=Aviora-Setup
CloseApplications=no

[Languages]
Name: "sk"; MessagesFile: "compiler:Languages\Slovak.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
sk.Desktop=Ikona na ploche
en.Desktop=Desktop icon
sk.Start=Spustiť Aviora
en.Start=Start Aviora
sk.About=Najlacnejšie letenky v pružných termínoch
en.About=The cheapest flights on flexible dates
sk.DeleteData=Vymazať aj uložené hľadania, ceny a obľúbené?%n%nAk si chceš appku neskôr nainštalovať znova, vyber Nie.
en.DeleteData=Also delete your saved searches, prices and favourites?%n%nChoose No if you may install the app again later.

[Tasks]
Name: "desktop"; Description: "{cm:Desktop}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Build}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Aviora"; Filename: "{app}\Aviora.exe"; Comment: "{cm:About}"; AppUserModelID: "Aviora.Letenky"
Name: "{autodesktop}\Aviora"; Filename: "{app}\Aviora.exe"; Comment: "{cm:About}"; AppUserModelID: "Aviora.Letenky"; Tasks: desktop

[Run]
Filename: "{app}\Aviora.exe"; Description: "{cm:Start}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Aviora.exe"; Flags: nowait; Check: Updating

[UninstallRun]
Filename: "{app}\Aviora.exe"; Parameters: "--quit"; RunOnceId: "Zavriet"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
function Updating: Boolean;
begin
  // Aktualizácia spustená z appky ju po výmene znova otvorí.
  Result := ExpandConstant('{param:update|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer;
begin
  // Bežiaca appka by držala súbory, ktoré sa majú vymeniť.
  if FileExists(ExpandConstant('{app}\Aviora.exe')) then
    Exec(ExpandConstant('{app}\Aviora.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step <> usPostUninstall then Exit;
  RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Aviora');
  if DirExists(ExpandConstant('{localappdata}\Aviora')) then
    if SuppressibleMsgBox(CustomMessage('DeleteData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{localappdata}\Aviora'), True, True, True);
end;
