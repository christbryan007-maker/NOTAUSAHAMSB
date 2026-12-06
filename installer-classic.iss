#define MyAppName "Nota Usaha Klasik"
#define MyAppVersion "3.2"
[Setup]
SetupIconFile=assets\nota-usaha.ico
AppId={{2D1C5733-53E7-4E2C-8604-F553841A145D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\NotaUsahaClassic
DefaultGroupName=Nota Usaha Klasik
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=outputs
OutputBaseFilename=Setup-Nota-Usaha-Klasik-Customer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\NotaUsaha.exe
[Files]
Source: "dist\NotaUsaha\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{autoprograms}\Nota Usaha Klasik"; Filename: "{app}\NotaUsaha.exe"
Name: "{autodesktop}\Nota Usaha Klasik"; Filename: "{app}\NotaUsaha.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Buat ikon di Desktop"; Flags: unchecked
[Run]
Filename: "{app}\NotaUsaha.exe"; Description: "Buka Nota Usaha Klasik"; Flags: nowait postinstall skipifsilent
