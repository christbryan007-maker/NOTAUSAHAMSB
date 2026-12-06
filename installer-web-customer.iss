#define MyAppName "Nota Usaha"
#define MyAppVersion "4.0"
[Setup]
SetupIconFile=assets\nota-usaha.ico
AppId={{ABF85E19-8D14-4B09-B64E-0ED4DDEAC285}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\NotaUsaha
DefaultGroupName=Nota Usaha
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=outputs
OutputBaseFilename=Setup-Nota-Usaha-Modern-Customer
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\NotaUsahaWeb.exe
[Files]
Source: "dist\NotaUsahaWeb\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "MicrosoftEdgeWebView2StandaloneX64.exe"; Flags: dontcopy
[Icons]
Name: "{autoprograms}\Nota Usaha"; Filename: "{app}\NotaUsahaWeb.exe"
Name: "{autodesktop}\Nota Usaha"; Filename: "{app}\NotaUsahaWeb.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Buat ikon di Desktop"; Flags: unchecked
[Run]
Filename: "{app}\NotaUsahaWeb.exe"; Description: "Buka Nota Usaha"; Flags: nowait postinstall skipifsilent; Check: WebViewInstalled
[Code]
function WebViewInstalled: Boolean;
var Version: String;
begin
  Result := (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0')) or
            (RegQueryStringValue(HKLM32, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;
procedure CurStepChanged(CurStep: TSetupStep);
var ResultCode: Integer;
begin
  if (CurStep = ssPostInstall) and not WebViewInstalled then begin
    ExtractTemporaryFile('MicrosoftEdgeWebView2StandaloneX64.exe');
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebView2StandaloneX64.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      MsgBox('Komponen Microsoft WebView2 tidak dapat dijalankan. Instal WebView2 Runtime untuk membuka Nota Usaha.', mbError, MB_OK)
    else if not WebViewInstalled then
      MsgBox('Komponen Microsoft WebView2 belum terpasang. Instal WebView2 Runtime untuk membuka Nota Usaha.', mbError, MB_OK);
  end;
end;
