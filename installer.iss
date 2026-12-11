; Inno Setup script: wraps the PyInstaller --onedir build into one
; installer .exe. This installer is the ONLY file that goes to a release.
; An installed onedir app starts in a second or two.
;
; Until 1.2.0 the program was called Simple Photo & Video Resizer. The
; AppId below is the same as then and must never change: it is what makes
; this installer an update of the old program and not a second copy.
[Setup]
AppId={{7B6C2B0E-51D4-4D0B-8E57-3A0C5D2E91A4}}
AppName=Carmen Resizer
AppVersion=1.4.0
AppVerName=Carmen Resizer 1.4.0
AppPublisher=John Winsome Munar
AppPublisherURL=https://captainmunar.com
AppSupportURL=https://captainmunar.com
AppContact=hello@captainmunar.com
; A new install goes to "Carmen Resizer". An update stays in the folder
; the user already has (UsePreviousAppDir is yes by default).
DefaultDirName={autopf}\Carmen Resizer
; The Start menu folder always takes the new name, also on an update.
DefaultGroupName=Carmen Resizer
UsePreviousGroup=no
UninstallDisplayName=Carmen Resizer
UninstallDisplayIcon={app}\CarmenResizer.exe
Compression=lzma2
SolidCompression=yes
OutputDir=installer_output
OutputBaseFilename=CarmenResizerSetup
SetupIconFile=assets\carmen.ico
WizardSmallImageFile=assets\installer\carmen-icon-light-55.bmp,assets\installer\carmen-icon-light-69.bmp,assets\installer\carmen-icon-light-83.bmp,assets\installer\carmen-icon-light-110.bmp,assets\installer\carmen-icon-light-138.bmp
VersionInfoVersion=1.4.0
VersionInfoProductName=Carmen Resizer
VersionInfoDescription=Carmen Resizer Setup
VersionInfoCompany=John Winsome Munar
VersionInfoCopyright=Copyright (c) 2026 John Winsome Munar
PrivilegesRequired=admin
DisableProgramGroupPage=yes
; The folder page is shown, so the user can pick another drive (D:).
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[InstallDelete]
; What the old program (Simple Photo & Video Resizer, up to 1.2.0) left:
; its program file, its Start menu folder and its desktop shortcut.
Type: files; Name: "{app}\SimplePhotoVideoResizer.exe"
Type: filesandordirs; Name: "{autoprograms}\Simple Photo & Video Resizer"
Type: files; Name: "{autodesktop}\Simple Photo & Video Resizer.lnk"
; The program's own parts folder is put in new, so no file of an older
; version stays behind in it. No user file is ever kept there.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\CarmenResizer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Licences of the free software inside the program, in the install folder.
Source: "THIRD-PARTY-NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "assets\fonts\OFL.txt"; DestDir: "{app}"; DestName: "IBM-PLEX-SANS-LICENSE.txt"; Flags: ignoreversion
Source: "assets\logo\NUNITO-OFL.txt"; DestDir: "{app}"; DestName: "NUNITO-LICENSE.txt"; Flags: ignoreversion
; Made by the build workflow from the ffmpeg download. Not there in a hand build.
Source: "FFMPEG-LICENSE.txt"; DestDir: "{app}"; Flags: skipifsourcedoesntexist ignoreversion

[Icons]
Name: "{group}\Carmen Resizer"; Filename: "{app}\CarmenResizer.exe"
Name: "{autodesktop}\Carmen Resizer"; Filename: "{app}\CarmenResizer.exe"

[Run]
Filename: "{app}\CarmenResizer.exe"; Description: "Start Carmen Resizer"; Flags: nowait postinstall skipifsilent
