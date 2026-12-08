; NexusBI Enterprise - Standalone Windows x64 Server & Desktop Installer (Inno Setup 6)
; Produces a single offline setup.exe requiring zero external user prerequisites.

#define MyAppName "NexusBI Enterprise"
#define MyAppVersion "1.4.0"
#define MyAppPublisher "NexusBI Contributors"
#define MyAppURL "https://github.com/aftabcollege-gif/Dashboard"
#define MyAppExeName "NexusBI.exe"

[Setup]
AppId={{8D6B4F7A-91C2-4E47-9D15-7B4E23D1B019}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} (x64)
VersionInfoVersion={#MyAppVersion}.0
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\NexusBI
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=License.txt
InfoAfterFile=PostInstallNotes.txt
OutputDir=..\dist
OutputBaseFilename=setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
UninstallDisplayIcon={app}\{#MyAppExeName}
AppMutex=Local\NexusBI_Desktop_Instance
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Native supervisor launcher & Windows Service host
Source: "..\stage\NexusBI.exe"; DestDir: "{app}"; Flags: ignoreversion

; Bundled Python 3.11 x64 runtime + pre-installed site-packages
Source: "..\stage\runtime\python\*"; DestDir: "{app}\runtime\python"; Flags: ignoreversion recursesubdirs createallsubdirs

; Bundled Node.js x64 binary + runtime gateway
Source: "..\stage\runtime\node\*"; DestDir: "{app}\runtime\node"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\stage\runtime\web_gateway.mjs"; DestDir: "{app}\runtime"; Flags: ignoreversion

; FastAPI backend application source (no dev data or .venv)
Source: "..\stage\backend\*"; DestDir: "{app}\backend"; Flags: ignoreversion recursesubdirs createallsubdirs

; Next.js standalone production build + static assets
Source: "..\stage\frontend\*"; DestDir: "{app}\frontend"; Flags: ignoreversion recursesubdirs createallsubdirs

; Microsoft VC++ x64 Redistributable (installed silently if missing)
Source: "..\stage\prereqs\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall skipifsourcedoesntexist; Check: ShouldInstallVcRedist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\NexusBI Server Manager"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--manager"; Check: IsServerModeSelected
Name: "{group}\NexusBI Data Folder"; Filename: "{code:GetEffectiveDataFolder}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{autodesktop}\NexusBI Server Manager"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--manager"; Tasks: desktopicon; Check: IsServerModeSelected

[Run]
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Installing Microsoft Visual C++ Runtime..."; Flags: waituntilterminated skipifdoesntexist; Check: ShouldInstallVcRedist
Filename: "{app}\{#MyAppExeName}"; Parameters: "{code:GetConfigureParams}"; StatusMsg: "Writing NexusBI deployment configuration..."; Flags: runhidden waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-service"; StatusMsg: "Installing NexusBIServer Windows Service (Auto-Start)..."; Flags: runhidden waituntilterminated; Check: ShouldInstallService
Filename: "{app}\{#MyAppExeName}"; Parameters: "--configure-firewall"; StatusMsg: "Configuring Windows Defender Firewall for LAN access..."; Flags: runhidden waituntilterminated; Check: ShouldConfigureFirewall
Filename: "{app}\{#MyAppExeName}"; Parameters: "--start-service"; StatusMsg: "Starting NexusBI Enterprise Server (waiting for health check)..."; Flags: runhidden waituntilterminated; Check: ShouldInstallService
Filename: "{app}\{#MyAppExeName}"; Parameters: "--open-portal"; Description: "Open NexusBI Web Portal (First-Time Admin Setup)"; Flags: nowait postinstall skipifsilent; Check: IsServerModeSelected
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent; Check: IsDesktopModeSelected

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--uninstall-service"; Flags: runhidden waituntilterminated; RunOnceId: "UninstallNexusBIService"
Filename: "{app}\{#MyAppExeName}"; Parameters: "--stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopNexusBIServices"
Filename: "{app}\{#MyAppExeName}"; Parameters: "--remove-firewall"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveNexusBIFirewall"

[Code]
var
  ServerModePage: TInputOptionWizardPage;
  ServerNetPage: TInputQueryWizardPage;
  FirewallCheckBox: TNewCheckBox;
  DetectedServerIp: String;
  CachedUninstallDataDir: String;

function StripTrailingSlash(Path: String): String;
begin
  Result := Trim(Path);
  while (Length(Result) > 3) and (Result[Length(Result)] = '\') do
    Delete(Result, Length(Result), 1);
end;

function IsServerModeSelected(): Boolean;
var
  ParamMode: String;
begin
  if not IsAdminInstallMode then
  begin
    Result := False;
    Exit;
  end;
  ParamMode := Lowercase(Trim(ExpandConstant('{param:MODE|}')));
  if ParamMode = 'desktop' then
  begin
    Result := False;
    Exit;
  end;
  if ParamMode = 'server' then
  begin
    Result := True;
    Exit;
  end;
  if ServerModePage <> nil then
    Result := (ServerModePage.SelectedValueIndex = 0)
  else
    Result := True;
end;

function IsDesktopModeSelected(): Boolean;
begin
  Result := not IsServerModeSelected();
end;

function ShouldInstallService(): Boolean;
begin
  Result := IsServerModeSelected() and (Trim(ExpandConstant('{param:SKIPSERVICE|0}')) <> '1');
end;

function ShouldConfigureFirewall(): Boolean;
begin
  if not IsServerModeSelected() then
  begin
    Result := False;
    Exit;
  end;
  if Trim(ExpandConstant('{param:SKIPFIREWALL|0}')) = '1' then
  begin
    Result := False;
    Exit;
  end;
  if Trim(ExpandConstant('{param:FIREWALL|}')) = '0' then
  begin
    Result := False;
    Exit;
  end;
  if FirewallCheckBox <> nil then
    Result := FirewallCheckBox.Checked
  else
    Result := True;
end;

function GetEffectiveDataRoot(Param: String): String;
var
  ParamDir: String;
begin
  ParamDir := StripTrailingSlash(ExpandConstant('{param:DATADIR|}'));
  if IsServerModeSelected() then
  begin
    if ParamDir <> '' then
      Result := ParamDir
    else if (ServerNetPage <> nil) and (Trim(ServerNetPage.Values[3]) <> '') then
      Result := StripTrailingSlash(ServerNetPage.Values[3])
    else
      Result := StripTrailingSlash(ExpandConstant('{commonappdata}\NexusBI'));
  end
  else
  begin
    if ParamDir <> '' then
      Result := ParamDir
    else
      Result := StripTrailingSlash(ExpandConstant('{localappdata}\NexusBI'));
  end;
end;

function GetEffectiveDataFolder(Param: String): String;
begin
  Result := GetEffectiveDataRoot('') + '\data';
end;

function GetServerIp(): String;
var
  ParamIp: String;
begin
  ParamIp := Trim(ExpandConstant('{param:SERVERIP|}'));
  if ParamIp <> '' then
    Result := ParamIp
  else if (ServerNetPage <> nil) and (Trim(ServerNetPage.Values[0]) <> '') then
    Result := Trim(ServerNetPage.Values[0])
  else if DetectedServerIp <> '' then
    Result := DetectedServerIp
  else
    Result := '127.0.0.1';
end;

function GetPrimaryPort(): String;
var
  ParamPort: String;
  PortNum: Integer;
begin
  ParamPort := Trim(ExpandConstant('{param:PORT|}'));
  if ParamPort <> '' then
    PortNum := StrToIntDef(ParamPort, 3000)
  else if ServerNetPage <> nil then
    PortNum := StrToIntDef(Trim(ServerNetPage.Values[1]), 3000)
  else
    PortNum := 3000;

  if (PortNum < 1) or (PortNum > 65535) then PortNum := 3000;
  Result := IntToStr(PortNum);
end;

function GetSecondaryPort(): String;
var
  ParamPort: String;
  PortNum: Integer;
begin
  ParamPort := Trim(ExpandConstant('{param:SECONDARYPORT|}'));
  if ParamPort <> '' then
    PortNum := StrToIntDef(ParamPort, 80)
  else if ServerNetPage <> nil then
    PortNum := StrToIntDef(Trim(ServerNetPage.Values[2]), 80)
  else
    PortNum := 80;

  if (PortNum < 0) or (PortNum > 65535) then PortNum := 80;
  Result := IntToStr(PortNum);
end;

function GetConfigureParams(Param: String): String;
var
  FwFlag: String;
begin
  if IsServerModeSelected() then
  begin
    if ShouldConfigureFirewall() then FwFlag := '1' else FwFlag := '0';
    Result :=
      '--configure --mode server' +
      ' --data-root "' + GetEffectiveDataRoot('') + '"' +
      ' --port ' + GetPrimaryPort() +
      ' --secondary-port ' + GetSecondaryPort() +
      ' --server-ip "' + GetServerIp() + '"' +
      ' --firewall ' + FwFlag;
  end
  else
  begin
    Result :=
      '--configure --mode desktop' +
      ' --data-root "' + GetEffectiveDataRoot('') + '"';
  end;
end;

function ShouldInstallVcRedist: Boolean;
var
  Installed: Cardinal;
begin
  Result := False;
  if not IsAdminInstallMode then
    Exit;
  if RegQueryDWordValue(HKLM, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64', 'Installed', Installed) then
  begin
    Result := (Installed <> 1);
  end
  else
  begin
    Result := True;
  end;
end;

procedure DetectLanIpFromLauncher();
var
  TempExe, OutTxt: String;
  Rc: Integer;
  RawAnsi: AnsiString;
begin
  DetectedServerIp := '127.0.0.1';
  try
    ExtractTemporaryFile('NexusBI.exe');
    TempExe := ExpandConstant('{tmp}\NexusBI.exe');
    OutTxt := ExpandConstant('{tmp}\detected_ip.txt');
    if Exec(TempExe, '--detect-ip "' + OutTxt + '"', ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Rc) then
    begin
      if FileExists(OutTxt) and LoadStringFromFile(OutTxt, RawAnsi) then
      begin
        if Trim(String(RawAnsi)) <> '' then
          DetectedServerIp := Trim(String(RawAnsi));
      end;
    end;
  except
    DetectedServerIp := '127.0.0.1';
  end;
end;

procedure InitializeWizard();
var
  DefaultMode: String;
begin
  DetectLanIpFromLauncher();

  ServerModePage := CreateInputOptionPage(
    wpLicense,
    'Deployment Mode (Server vs. Desktop)',
    'Choose how NexusBI Enterprise should run on this Windows machine.',
    'For Windows Server 2022, select "Windows Server Service" so NexusBI starts automatically on boot and is accessible over the network.',
    True, False
  );
  ServerModePage.Add('Windows Server Service (Recommended - Auto-start on boot, LAN access, 0 manual steps)');
  ServerModePage.Add('Desktop Tray Application Only (Current user session, localhost 127.0.0.1 only)');

  DefaultMode := Lowercase(Trim(ExpandConstant('{param:MODE|server}')));
  if (DefaultMode = 'desktop') or (not IsAdminInstallMode) then
    ServerModePage.SelectedValueIndex := 1
  else
    ServerModePage.SelectedValueIndex := 0;

  ServerNetPage := CreateInputQueryPage(
    ServerModePage.ID,
    'Windows Server Network & Storage Settings',
    'Pre-configured defaults are ready to use — click Next unless you want to customize.',
    'NexusBI will bind all interfaces (0.0.0.0), tune DuckDB for your server CPU/RAM, and configure Windows Firewall automatically.'
  );
  ServerNetPage.Add('Server IP Address (auto-detected on this server, e.g. 10.128.3.35):', False);
  ServerNetPage.Add('Primary Web Port (default 3000):', False);
  ServerNetPage.Add('Secondary HTTP Port (80 allows access without port number, 0 to disable):', False);
  ServerNetPage.Add('Database, Warehouse & Uploads Folder (preserved on upgrade/uninstall):', False);

  if Trim(ExpandConstant('{param:SERVERIP|}')) <> '' then
    ServerNetPage.Values[0] := Trim(ExpandConstant('{param:SERVERIP|}'))
  else
    ServerNetPage.Values[0] := DetectedServerIp;

  ServerNetPage.Values[1] := ExpandConstant('{param:PORT|3000}');
  ServerNetPage.Values[2] := ExpandConstant('{param:SECONDARYPORT|80}');

  if StripTrailingSlash(ExpandConstant('{param:DATADIR|}')) <> '' then
    ServerNetPage.Values[3] := StripTrailingSlash(ExpandConstant('{param:DATADIR|}'))
  else
    ServerNetPage.Values[3] := StripTrailingSlash(ExpandConstant('{commonappdata}\NexusBI'));

  FirewallCheckBox := TNewCheckBox.Create(ServerNetPage);
  FirewallCheckBox.Parent := ServerNetPage.Surface;
  FirewallCheckBox.Top := ServerNetPage.Edits[3].Top + ServerNetPage.Edits[3].Height + ScaleY(12);
  FirewallCheckBox.Left := 0;
  FirewallCheckBox.Width := ServerNetPage.SurfaceWidth;
  FirewallCheckBox.Caption := 'Automatically open Windows Defender Firewall port(s) for LAN browser access';
  FirewallCheckBox.Checked := (Trim(ExpandConstant('{param:FIREWALL|1}')) <> '0');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if not IsAdminInstallMode then
  begin
    if (ServerModePage <> nil) and (PageID = ServerModePage.ID) then Result := True;
    if (ServerNetPage <> nil) and (PageID = ServerNetPage.ID) then Result := True;
    Exit;
  end;
  if (ServerNetPage <> nil) and (PageID = ServerNetPage.ID) then
  begin
    Result := not IsServerModeSelected();
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  P1, P2: Integer;
begin
  Result := True;
  if (ServerNetPage <> nil) and (CurPageID = ServerNetPage.ID) and IsServerModeSelected() then
  begin
    P1 := StrToIntDef(Trim(ServerNetPage.Values[1]), -1);
    if (P1 < 1) or (P1 > 65535) then
    begin
      MsgBox('Please enter a valid Primary Web Port between 1 and 65535 (recommended: 3000).', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    P2 := StrToIntDef(Trim(ServerNetPage.Values[2]), -1);
    if (P2 < 0) or (P2 > 65535) then
    begin
      MsgBox('Please enter a valid Secondary HTTP Port (0 to disable, or 1-65535; recommended: 80).', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Trim(ServerNetPage.Values[3]) = '' then
    begin
      MsgBox('Please specify a valid Data & Storage folder (recommended: C:\ProgramData\NexusBI).', mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

procedure StopExistingInstanceIfPresent(ExePath: string);
var
  ResultCode: Integer;
begin
  if FileExists(ExePath) then
  begin
    Exec(ExePath, '--stop', ExtractFileDir(ExePath), SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(800);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopExistingInstanceIfPresent(ExpandConstant('{app}\{#MyAppExeName}'));
  Result := '';
end;

function InitializeUninstall(): Boolean;
var
  ExePath: String;
  ResultCode: Integer;
begin
  if DirExists(ExpandConstant('{commonappdata}\NexusBI')) then
    CachedUninstallDataDir := ExpandConstant('{commonappdata}\NexusBI')
  else
    CachedUninstallDataDir := ExpandConstant('{localappdata}\NexusBI');

  ExePath := ExpandConstant('{app}\{#MyAppExeName}');
  if FileExists(ExePath) then
  begin
    Exec(ExePath, '--uninstall-service', ExtractFileDir(ExePath), SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExePath, '--stop', ExtractFileDir(ExePath), SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExePath, '--remove-firewall', ExtractFileDir(ExePath), SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(800);
  end;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if (CachedUninstallDataDir <> '') and DirExists(CachedUninstallDataDir) and not UninstallSilent then
    begin
      MsgBox(
        'NexusBI application files and Windows Service were removed.' + #13#10 + #13#10 +
        'Your databases, dashboards, uploads, and settings were preserved at:' + #13#10 +
        CachedUninstallDataDir + #13#10 + #13#10 +
        'You may back up or manually delete that folder at any time.',
        mbInformation, MB_OK
      );
    end;
  end;
end;
