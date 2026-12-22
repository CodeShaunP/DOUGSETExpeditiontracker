; Makes the installer from the built program: iscc /DVersion=1.0.0 packaging\installer.iss
[Setup]
; The id ties updates to the installed program. Never change it.
AppId={{6C1B7F0E-3D0A-4B0B-9D5E-2F4B8E7A91C3}
AppName=Expedition Tracker
AppVersion={#Version}
AppPublisher=CodeShaunP
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Expedition Tracker
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
SetupIconFile=packaging\icon.ico
UninstallDisplayIcon={app}\Expedition Tracker.exe
WizardStyle=modern
SourceDir=..
OutputDir=dist
OutputBaseFilename=ExpeditionTrackerSetup

[Tasks]
Name: desktop; Description: "Put a shortcut on the desktop"

[InstallDelete]
; Files that only the previous version had. The user's list and settings are in another folder.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Expedition Tracker\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Expedition Tracker"; Filename: "{app}\Expedition Tracker.exe"
Name: "{autodesktop}\Expedition Tracker"; Filename: "{app}\Expedition Tracker.exe"; Tasks: desktop

[Run]
Filename: "{app}\Expedition Tracker.exe"; Description: "Start Expedition Tracker"; Flags: nowait postinstall skipifsilent
; After an update from inside the program, which runs the installer silently.
Filename: "{app}\Expedition Tracker.exe"; Flags: nowait; Check: WizardSilent
