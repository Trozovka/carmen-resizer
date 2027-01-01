# Third-party notices

Carmen Resizer contains the free software listed below.
Each part stays under its own licence. Thank you to the people who
made it.

Questions: hello@captainmunar.com

## FFmpeg (ffmpeg.exe, ffprobe.exe)

- Used for: reading, reducing and splitting videos, and showing the
  video preview when you press Play. The two programs are separate
  files in the install folder (in `_internal`). The app starts them as
  separate programs.
- Version: FFmpeg 9.1, 64-bit Windows, GPL v3, "essentials" release
  build.
- Built by: Gyan Doshi, https://www.gyan.dev/ffmpeg/builds/ , file
  `ffmpeg-9.1-essentials_build.zip` (also at
  https://github.com/GyanD/codexffmpeg/releases/tag/9.1 ).
- Licence: GNU General Public License, version 3. This build includes
  GPL parts such as x264 and x265. The full licence text is in
  `FFMPEG-LICENSE.txt` in the install folder and at
  https://www.gnu.org/licenses/gpl-3.0.html
- Where its source is: https://git.ffmpeg.org/ffmpeg.git (also
  https://github.com/FFmpeg/FFmpeg ), commit `74e4393595`. The sources
  of the libraries built into it are listed by the builder at
  https://www.gyan.dev/ffmpeg/builds/ (README of the build).
  If you cannot get the source there, write to hello@captainmunar.com
  and it will be sent to you.
- FFmpeg is a trademark of Fabrice Bellard. This app is not made or
  endorsed by the FFmpeg project.
- The Linux program has no FFmpeg inside. It starts the `ffmpeg` and
  `ffprobe` programs of the Linux system (on Ubuntu and Linux Mint: the
  package `ffmpeg`, installed with `sudo apt install ffmpeg`). That
  FFmpeg comes from the system under its own licence (GPL for the
  Ubuntu build); its source is offered by the Linux system
  (`apt source ffmpeg`).

## Pillow (13.0.0)

- Used for: opening, cropping and saving photos, and drawing the gear
  and the logo.
- Licence: MIT-CMU (the "HPND" licence).
  https://github.com/python-pillow/Pillow/blob/main/LICENSE
- Source: https://github.com/python-pillow/Pillow

## tkinterdnd2 (0.6.2)

- Used for: dragging files from Windows Explorer (or the Linux file
  manager) into the app.
- Licence: MIT. Source: https://github.com/Eliav2/tkinterdnd2
- It contains tkdnd (BSD-style licence), https://github.com/petasis/tkdnd

## requests (2.34.2)

- Used for: the update check and the one-time licence key check.
- Licence: Apache License 2.0. Source: https://github.com/psf/requests
- It needs: urllib3 (MIT), certifi (Mozilla Public License 2.0),
  idna (BSD 3-Clause), charset-normalizer (MIT).

## IBM Plex Sans (font)

- Used for: all text in the app.
- Copyright © 2017 IBM Corp. with Reserved Font Name "Plex".
- Licence: SIL Open Font License 1.1. The full text is in
  `IBM-PLEX-SANS-LICENSE.txt` in the install folder (in the source:
  `assets/fonts/OFL.txt`). Source: https://github.com/IBM/plex

## Nunito (font)

- Used for: the word "Resizer" in the logo. The font file is not inside
  the program. The word was drawn with it once and is kept as a picture.
- Copyright 2014 The Nunito Project Authors
  (https://github.com/googlefonts/nunito).
- Licence: SIL Open Font License 1.1. The full text is in
  `NUNITO-LICENSE.txt` in the install folder (in the source:
  `assets/logo/NUNITO-OFL.txt`). Source:
  https://github.com/google/fonts/tree/main/ofl/nunito

## Python and Tcl/Tk

- The app is written in Python 3.12 (Python Software Foundation
  License, https://docs.python.org/3/license.html ) and uses Tcl/Tk for
  its windows (BSD-style licence, https://www.tcl-lang.org/software/tcltk/license.html ).
- It is packed with PyInstaller (GPL 2 or later, with an exception that
  allows packing programs of any licence), https://pyinstaller.org
