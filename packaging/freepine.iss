; Inno Setup script for the Freepine installer (ADR-0030, issue #155).
; Build with: python packaging/installer.py (it passes the defines below to ISCC).
; Per-user install by default, without administrator rights. The first page offers an
; install for all users, which asks for administrator rights.

#ifndef AppVersion
  #error Define AppVersion, NumericVersion, AppDir, IconFile, WebView2Setup and OutputDir.
#endif

[Setup]
; Never change AppId: Windows uses it to find an installed Freepine to update.
AppId={{997EF7D1-C7EB-4AE2-8912-EDDBAAE8D1D3}
AppName=Freepine
AppVersion={#AppVersion}
AppVerName=Freepine {#AppVersion}
AppPublisher=Jeremy Bechen
VersionInfoVersion={#NumericVersion}
VersionInfoProductName=Freepine
VersionInfoDescription=Freepine installer
DefaultDirName={autopf}\Freepine
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
UsedUserAreasWarning=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\Freepine.exe
UninstallDisplayName=Freepine
ChangesAssociations=yes
#ifdef Fast
; installer.py --fast, for CI builds: quicker to make, larger.
Compression=lzma2/fast
#else
Compression=lzma2
#endif
SolidCompression=yes
OutputDir={#OutputDir}
OutputBaseFilename=Freepine-{#AppVersion}-setup
#ifdef Sign
; installer.py defines Sign and the sign tool "signtool" when WINDOWS_SIGNING_SHA1 is set.
SignTool=signtool
SignedUninstaller=yes
#endif

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; The folder has LICENSE.txt and THIRD-PARTY-NOTICES.txt (freepine.spec).
; Microsoft's WebView2 bootstrapper. It runs only when the runtime is missing, and
; downloads the runtime from Microsoft.
Source: "{#WebView2Setup}"; DestDir: "{tmp}"; DestName: "MicrosoftEdgeWebview2Setup.exe"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{autoprograms}\Freepine"; Filename: "{app}\Freepine.exe"
Name: "{autodesktop}\Freepine"; Filename: "{app}\Freepine.exe"; Tasks: desktopicon

[Registry]
; .fpine documents open in Freepine. HKA is the current user's classes for a
; per-user install, and the machine's classes for an install for all users.
Root: HKA; Subkey: "Software\Classes\.fpine"; ValueType: string; ValueName: ""; ValueData: "Freepine.Document"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.fpine\OpenWithProgids"; ValueType: string; ValueName: "Freepine.Document"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Freepine.Document"; ValueType: string; ValueName: ""; ValueData: "Freepine label"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Freepine.Document\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\Freepine.exe,0"
Root: HKA; Subkey: "Software\Classes\Freepine.Document\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Freepine.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Applications\Freepine.exe\SupportedTypes"; ValueType: string; ValueName: ".fpine"; ValueData: ""; Flags: uninsdeletekey

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing the Microsoft Edge WebView2 runtime..."; Check: NeedsWebView2; AfterInstall: CheckWebView2; Flags: waituntilterminated
Filename: "{app}\Freepine.exe"; Description: "{cm:LaunchProgram,Freepine}"; Flags: nowait postinstall skipifsilent
; After an update from the app (/relaunch=1, src/freepine/update_install.py).
Filename: "{app}\Freepine.exe"; Flags: nowait runasoriginaluser; Check: RelaunchRequested

[Code]
const
  WebView2Client = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasWebView2(RootKey: Integer; SubKey: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, SubKey, 'pv', Version)
    and (Version <> '') and (Version <> '0.0.0.0');
end;

{ The registry keys that Microsoft documents for an installed WebView2 runtime. }
function NeedsWebView2: Boolean;
begin
  Result := not (HasWebView2(HKLM32, 'SOFTWARE\' + WebView2Client)
    or HasWebView2(HKCU, 'Software\' + WebView2Client));
end;

{ The app started this installer to update itself: start it again at the end. }
function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;

{ After the bootstrapper ran. }
procedure CheckWebView2;
begin
  if NeedsWebView2 then
    SuppressibleMsgBox('Freepine needs the Microsoft Edge WebView2 runtime, which could '
      + 'not be installed. Install it from https://developer.microsoft.com/microsoft-edge/webview2/',
      mbError, MB_OK, IDOK);
end;
