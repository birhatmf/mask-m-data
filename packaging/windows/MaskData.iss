; Mask Data Windows Kurulum Sihirbazı (Inno Setup 6)
; Derleme komutu (Windows):
;   iscc packaging\windows\MaskData.iss
; Ön koşul: dist\MaskData\ (scripts\build_portable.py ile üretilmiş)

#define MyAppName "Mask Data"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Mask Data"
#define MyAppExeName "MaskData.exe"

[Setup]
AppId={{8F3B9C1A-4D2E-4C7A-9B6E-1E5D8A2C4F90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\..\downloads
OutputBaseFilename=MaskData-Setup-{#MyAppVersion}-win64
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Masaüstü kısayolu oluştur"; GroupDescription: "Ek görevler:"
Name: "contextmenu"; Description: "Sağ tık 'Mask Data ile filtrele' menüsünü kur"; GroupDescription: "Ek görevler:"

[Files]
Source: "..\..\dist\MaskData\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-integration"; Flags: runhidden waituntilterminated; Tasks: contextmenu
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} uygulamasını başlat"; Flags: nowait postinstall skipifsilent
