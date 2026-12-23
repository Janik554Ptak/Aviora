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
DisableDirPage=auto
UsePreviousAppDir=yes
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
sk.StartMenu=Odkaz v ponuke Štart
en.StartMenu=Start menu shortcut
sk.Shortcuts=Kam pridať Avioru:
en.Shortcuts=Add Aviora to:
sk.CannotWrite=Do tohto priečinka sa nedá zapisovať. Vyber iný, napríklad vo svojom profile alebo na inom disku.
en.CannotWrite=This folder is not writable. Choose another one, for example in your profile or on another drive.
sk.Pin=Ak chceš mať Avioru stále poruke, klikni pravým tlačidlom na jej ikonu na paneli úloh alebo v ponuke Štart a vyber Pripnúť.
en.Pin=To keep Aviora at hand, right-click its icon on the taskbar or in the Start menu and choose Pin.
sk.Start=Spustiť Aviora
en.Start=Start Aviora
sk.About=Najlacnejšie letenky v pružných termínoch
en.About=The cheapest flights on flexible dates
sk.DeleteData=Vymazať aj uložené hľadania, ceny a obľúbené?%n%nAk si chceš appku neskôr nainštalovať znova, vyber Nie.
en.DeleteData=Also delete your saved searches, prices and favourites?%n%nChoose No if you may install the app again later.

[Tasks]
Name: "desktop"; Description: "{cm:Desktop}"; GroupDescription: "{cm:Shortcuts}"
Name: "startmenu"; Description: "{cm:StartMenu}"; GroupDescription: "{cm:Shortcuts}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Build}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Aviora"; Filename: "{app}\Aviora.exe"; Comment: "{cm:About}"; AppUserModelID: "Aviora.Letenky"; Tasks: startmenu
Name: "{autodesktop}\Aviora"; Filename: "{app}\Aviora.exe"; Comment: "{cm:About}"; AppUserModelID: "Aviora.Letenky"; Tasks: desktop

[Run]
Filename: "{app}\Aviora.exe"; Description: "{cm:Start}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Aviora.exe"; Flags: nowait; Check: Updating

[UninstallRun]
Filename: "{app}\Aviora.exe"; Parameters: "--quit"; RunOnceId: "Zavriet"

[UninstallDelete]
; Len vlastné súbory. Priečinok si človek vyberá sám a môže v ňom mať aj iné veci.
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[Code]
function Updating: Boolean;
begin
  // Aktualizácia spustená z appky ju po výmene znova otvorí.
  Result := ExpandConstant('{param:update|0}') = '1';
end;

function HasOtherFiles(Dir: String): Boolean;
var Found: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Dir) + '*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then Result := True;
    until Result or not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function CanWrite(Dir: String): Boolean;
var Test, Parent: String;
begin
  // Skúša sa najbližší priečinok, ktorý už existuje.
  Parent := RemoveBackslashUnlessRoot(Dir);
  while not DirExists(Parent) and (ExtractFileDir(Parent) <> Parent) do Parent := ExtractFileDir(Parent);
  Test := AddBackslash(Parent) + 'aviora-test.tmp';
  Result := SaveStringToFile(Test, '', False);
  if Result then DeleteFile(Test);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var Dir: String;
begin
  Result := True;
  if CurPageID <> wpSelectDir then Exit;
  Dir := RemoveBackslashUnlessRoot(Trim(WizardDirValue));
  // Do koreňa disku ani medzi cudzie súbory sa neinštaluje, appka dostane vlastný priečinok.
  if (ExtractFileDir(Dir) = Dir) or (HasOtherFiles(Dir) and not FileExists(AddBackslash(Dir) + 'Aviora.exe')) then begin
    Dir := AddBackslash(Dir) + 'Aviora';
    WizardForm.DirEdit.Text := Dir;
  end;
  if not CanWrite(Dir) then begin
    SuppressibleMsgBox(CustomMessage('CannotWrite'), mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpFinished then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + CustomMessage('Pin');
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
