; Script de Inno Setup para NEXORA Desktop (Windows 10/11 x64)
; Instala por usuario en %LOCALAPPDATA%\Programs\NEXORA (sin requerir UAC/admin).
; Preserva al 100% %APPDATA%\NEXORA\nexora_config.json, %LOCALAPPDATA%\NEXORA\data\nexora.db y keyring.
; Registra los 3 puntos de entrada del desinstalador propio (Settings, Win+S y Panel de Control/Aplicaciones).

#ifndef MyAppVersion
  #define MyAppVersion "1.4.6"
#endif

#define MyAppName "NEXORA"
#define MyAppPublisher "NEXORA Project"
#define MyAppURL "https://github.com/JDavid374/NEXORA"
#define MyAppExeName "NEXORA.exe"
#define MyAppUpdaterExe "NEXORA-Updater.exe"

[Setup]
AppId={{8F9B3B41-64E2-4C19-9A55-NEX0RA140000}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist_payload
OutputBaseFilename=NEXORA-Payload
SetupIconFile=..\src\nexora\resources\branding\nexora.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
; Nunca borrar ni sobrescribir datos de usuario en actualizaciones

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"
Name: "startmenuicon"; Description: "Crear accesos directos en el menú Inicio"; GroupDescription: "Accesos directos:"
Name: "autostart"; Description: "Iniciar NEXORA automáticamente al encender el equipo"; GroupDescription: "Inicio del sistema:"; Flags: unchecked

[Files]
Source: "..\dist\NEXORA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon; AppUserModelID: "NEXORA.Desktop"
Name: "{autoprograms}\Desinstalar {#MyAppName}"; Filename: "{app}\{#MyAppUpdaterExe}"; Parameters: "--mode uninstall --install-dir ""{app}"""; IconFilename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; AppUserModelID: "NEXORA.Desktop"

[Registry]
; Inicio automatico opcional con Windows (se limpia automaticamente al desinstalar)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "NEXORA"; ValueData: """{app}\{#MyAppExeName}"" --autostart"; Tasks: autostart; Flags: uninsdeletevalue
; Registrar DisplayName e IconUri para notificaciones limpias de Windows ('NEXORA')
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\NEXORA.Desktop"; ValueType: string; ValueName: "DisplayName"; ValueData: "NEXORA"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\NEXORA.Desktop"; ValueType: string; ValueName: "IconUri"; ValueData: "{app}\_internal\nexora\resources\branding\nexora.png"; Flags: uninsdeletekey
; Punto de entrada 3: Configuracion -> Aplicaciones instaladas / Panel de control -> Desinstalar o cambiar
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Uninstall\{{8F9B3B41-64E2-4C19-9A55-NEX0RA140000}_is1"; ValueType: string; ValueName: "UninstallString"; ValueData: """{app}\{#MyAppUpdaterExe}"" --mode uninstall --install-dir ""{app}"""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Uninstall\{{8F9B3B41-64E2-4C19-9A55-NEX0RA140000}_is1"; ValueType: string; ValueName: "QuietUninstallString"; ValueData: """{app}\unins000.exe"" /VERYSILENT /NORESTART"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Iniciar {#MyAppName}"; Flags: nowait postinstall skipifsilent
