# Third-party notices

Carmen Resizer contains the free software listed below.
Each part stays under its own licence. Thank you to the people who
made it.

Questions: hello@captainmunar.com

## FFmpeg (ffmpeg.exe, ffprobe.exe)

- Used for: reading, reducing and splitting videos. The two programs
  are separate files in the install folder. The app starts them as
  separate programs.
- Version: FFmpeg 9.1, release branch (n9.1-7-gb19b76de55), 64-bit
  Windows, GPL build.
- Built by: BtbN, https://github.com/BtbN/FFmpeg-Builds , build
  `autobuild-2026-11-30-12-45`, file
  `ffmpeg-n9.1-7-gb19b76de55-win64-gpl-9.1.zip`.
- Licence: GNU General Public License, version 3 or later. This build
  includes GPL parts such as x264 and x265. The full licence text is in
  `FFMPEG-LICENSE.txt` in the install folder and at
  https://www.gnu.org/licenses/gpl-3.0.html
- Where its source is: https://git.ffmpeg.org/ffmpeg.git (also
  https://github.com/FFmpeg/FFmpeg ), commit `b19b76de55`. The build
  scripts, with the sources of the libraries built into it, are in
  https://github.com/BtbN/FFmpeg-Builds at the build named above.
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

## OpenCV (opencv-python-headless 5.0.0.93)

- Used for: showing the video preview when you press Play.
- Licence: Apache License 2.0. https://www.apache.org/licenses/LICENSE-2.0
- Source: https://github.com/opencv/opencv and
  https://github.com/opencv/opencv-python
- The OpenCV package carries its own copy of FFmpeg libraries, built
  under the LGPL 2.1 or later, and other libraries. Their notices are
  in the file `LICENSE-3RD-PARTY.txt` of that package:
  https://github.com/opencv/opencv-python/blob/4.x/LICENSE-3RD-PARTY.txt
- It needs NumPy (BSD 3-Clause licence), https://github.com/numpy/numpy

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
