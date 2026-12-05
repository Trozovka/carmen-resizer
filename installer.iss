; Inno Setup script: wraps the PyInstaller --onedir build into one
; installer .exe. This installer is the ONLY file that goes to a GitHub
; Release or to Gumroad. An installed onedir app starts in a second or
; two; the old single-file .exe unpacked itself on every start and took
; much longer.
[Setup]
AppId={{7B6C2B0E-51D4-4D0B-8E57-3A0C5D2E91A4}}
AppName=Simple Photo & Video Resizer
AppVersion=1.2.0
AppPublisher=John Winsome Munar
AppPublisherURL=https://captainmunar.com
DefaultDirName={autopf}\Simple Photo & Video Resizer
DefaultGroupName=Simple Photo & Video Resizer
UninstallDisplayIcon={app}\SimplePhotoVideoResizer.exe
Compression=lzma2
SolidCompression=yes
OutputDir=installer_output
OutputBaseFilename=SimplePhotoVideoResizerSetup
SetupIconFile=assets\app.ico
PrivilegesRequired=admin
DisableProgramGroupPage=yes
; The folder page is shown, so the user can pick another drive (D:).
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "dist\SimplePhotoVideoResizer\*"; DestDir: "{app}"; Flags: recursesubdirs
; Licences of the free software inside the program, in the install folder.
Source: "THIRD-PARTY-NOTICES.md"; DestDir: "{app}"
Source: "assets\fonts\OFL.txt"; DestDir: "{app}"; DestName: "IBM-PLEX-SANS-LICENSE.txt"
; Made by the build workflow from the ffmpeg download. Not there in a hand build.
Source: "FFMPEG-LICENSE.txt"; DestDir: "{app}"; Flags: skipifsourcedoesntexist

[Icons]
Name: "{group}\Simple Photo & Video Resizer"; Filename: "{app}\SimplePhotoVideoResizer.exe"
Name: "{autodesktop}\Simple Photo & Video Resizer"; Filename: "{app}\SimplePhotoVideoResizer.exe"

[Run]
Filename: "{app}\SimplePhotoVideoResizer.exe"; Description: "Start Simple Photo & Video Resizer"; Flags: nowait postinstall skipifsilent
