# Simple Photo & Video Resizer: make photos and videos smaller on Windows

Downloads for Simple Photo & Video Resizer (Windows 10/11). It makes a photo or a video small enough to send by email or chat. It works on your own computer: no account, and nothing is uploaded.

Keywords: reduce photo size, resize photo to MB, compress video, reduce video size, video too large for email, crop video, trim video, split video into parts, offline, Windows.

---

## Download
Open [Releases](https://github.com/Trozovka/simple-photo-video-resizer-releases/releases/latest) and take the file `SimplePhotoVideoResizerSetup.exe`. If Windows shows "Windows protected your PC", press More info, then Run anyway.

## How to use
1. Run `SimplePhotoVideoResizerSetup.exe` and start Simple Photo & Video Resizer.
2. Pick a tab: Photo, Reduce Video or Split Video.
3. Drag a file into the grey box, or press the Choose button in it.
4. Type the size you want in MB and press Reduce (or Split).
5. The new file is saved in a folder beside the original: "resized photo", "resized video" or "split video". The original is not changed.
6. Settings is the gear at the top right: Licence, Check for updates, Suggest an improvement, About.

## What it does
- Photo: reduce a JPG or PNG to the size in MB that you type. Crop first if you want.
- Reduce Video: reduce a video to the size in MB that you type. Crop the picture and trim the length if you want.
- Split Video (Pro): cut one long video into equal parts, or into parts of about the size you choose.
- Many files in one go (Pro): choose several photos or several videos and reduce them all.

## Free and Pro
Free for good: one photo or one video at a time, with crop and trim. Pro adds many files in one go, and Split Video. Every new install has all of Pro for 30 days.

Pro is one payment, no subscription. To buy, open Settings > Licence in the app and press the buy button. After buying, paste the licence key there. Questions: hello@captainmunar.com.

---

## For developers
The whole source code is in this repository. Python with Tkinter, Pillow and OpenCV; video work is done by ffmpeg. Packed with PyInstaller and Inno Setup (`installer.iss`, `.github/workflows/build.yml`).

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python main.py
venv\Scripts\python -m pytest tests
```

Parts by others keep their own licences: ffmpeg and ffprobe (the installer carries a GPL build from https://github.com/BtbN/FFmpeg-Builds; ffmpeg's source is at https://ffmpeg.org), OpenCV (Apache-2.0), Pillow (MIT-CMU), tkinterdnd2 (MIT), requests (Apache-2.0), IBM Plex Sans (SIL Open Font License, `assets/fonts/OFL.txt`).

---

## Licence
GNU General Public License, version 3. See [LICENSE](LICENSE) for the full text.

```
Copyright (c) 2026 John Winsome Munar
```

In plain words: you may read, build, change and share this code. If you pass on or publish a changed version, you must publish your source code under the same licence and keep the copyright notice above.

**Name and icon.** The licence covers the code. The name "Simple Photo & Video Resizer" and the app icon are not part of it. A changed version must use its own name and its own icon.

---

By John Winsome Munar, Master Mariner. [captainmunar.com](https://captainmunar.com) · [GitHub](https://github.com/Trozovka). This program is not maritime; it is one of the small Windows tools I wrote for everyday work.
