; BELAP NeuroLab Desktop — Official Windows Installer (Inno Setup 6)
#ifndef AppVersion
  #define AppVersion "2.1.0"
#endif
#ifndef StageDir
  #define StageDir "..\dist\stage\BELAP-NeuroLab"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{9F4E8A31-7B2C-4E12-A8D5-3C6F2B91E40A}
AppName=BELAP NeuroLab Desktop
AppVersion={#AppVersion}
AppVerName=BELAP NeuroLab Desktop {#AppVersion}
AppPublisher=BELAP — Universidad Andina del Cusco
AppPublisherURL=https://github.com/Alfart18/belap-neurolab
AppSupportURL=https://github.com/Alfart18/belap-neurolab/issues
AppUpdatesURL=https://github.com/Alfart18/belap-neurolab/releases
DefaultDirName={autopf}\BELAP NeuroLab
DefaultGroupName=BELAP NeuroLab Desktop
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
SetupIconFile=..\assets\neurolab.ico
UninstallDisplayIcon={app}\assets\neurolab.ico
OutputDir={#OutputDir}
OutputBaseFilename=BELAP-NeuroLab-Setup-{#AppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: ".installed"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\BELAP NeuroLab Desktop"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I ""{app}\NeuroLab.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\neurolab.ico"
Name: "{group}\BELAP NeuroLab (Diagnostic Console)"; Filename: "{app}\runtime\python.exe"; Parameters: "-I ""{app}\NeuroLab.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\neurolab.ico"
Name: "{group}\{cm:UninstallProgram,BELAP NeuroLab Desktop}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BELAP NeuroLab Desktop"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I ""{app}\NeuroLab.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\neurolab.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I ""{app}\NeuroLab.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,BELAP NeuroLab Desktop}"; Flags: nowait postinstall skipifsilent
