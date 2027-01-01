# Carmen Resizer

Photo and video resizer. Passport, visa and ID photo maker.

A program for Windows and Linux that makes photos and videos smaller, down
to the file size in MB an email or a form allows. It crops photos and
videos, trims a video and splits a long one into parts. It makes passport
and visa photos, photos for seafarer's documents, and ID photos of
1 x 1 inch, 2 x 2 inch and 35 x 45 mm, with a sheet to print. It works on
your own computer. Nothing is uploaded, there is no account and no
adware.

<img src="docs/what-it-does.png" width="520" alt="What Carmen Resizer does: photos and videos made smaller to a size in MB, crop, trim, split, passport, visa and seafarer's document photos, ID photos 1x1, 2x2 and 35 x 45 mm.">

Carmen Resizer is one of the Carmen Tools, the programs for land and
office on [captainmunar.com/carmen](https://captainmunar.com/carmen/).
Earlier versions had another name.

Keywords: photo resizer, video resizer, reduce video size, compress
video to a size in MB, shrink photos for WhatsApp, crop video, trim video,
split video into parts, video size for email, passport photo, visa photo,
2x2 ID photo, offline, Windows, Linux, ffmpeg.

**Open source under GPLv3, free to use with a paid Pro part.** The
source code is in this repository,
[github.com/Trozovka/carmen-resizer](https://github.com/Trozovka/carmen-resizer).
The installer is under
[Releases](https://github.com/Trozovka/carmen-resizer/releases/latest).
The licence text is in the file [LICENSE](LICENSE). Pro is bought on
[captainmunar.com/carmen](https://captainmunar.com/carmen/#buy) (PayPal,
USD 12, one payment).

Website: [captainmunar.com](https://captainmunar.com). Email:
hello@captainmunar.com. GitHub: [github.com/Trozovka](https://github.com/Trozovka).

## How to use it

1. Run `CarmenResizerSetup.exe` and start Carmen Resizer. On Linux
   (64-bit) unpack `CarmenResizer-linux-x86_64.tar.gz` and run
   `bash install.sh`; for videos it uses your system's FFmpeg
   (`sudo apt install ffmpeg`).
2. Pick a tab: Resize Photo, Resize Video, Split Video or Passport Photo.
3. Drag a file into the box, or press the Choose button in it.
4. Type the size you want in MB and press Resize (or Split). For a
   video, pick 3, 6, 10 or 25 MB under "Size", or type another number.
   The new file is no bigger than that number.
5. The new file is saved in a folder beside the original: "resized
   photo", "resized video" or "split video". The original is not changed.
   Nothing is overwritten: if the name is taken, the new file gets (2),
   (3) and so on.
6. Settings is the gear at the top right: How to use, Licence, Check for
   updates, Suggest an improvement, About.

## What it does

Four tabs in one window: Resize Photo, Resize Video, Split Video, Passport Photo.

- **Resize Photo.** Pick one photo, or many at once. Each photo is made
  smaller to the size in MB you typed ("Target size" is the plain size of the file).
  With one photo you can crop: drag on the picture to mark a part, then
  press Crop. Clear Crop brings the whole picture back. With many photos
  there is no crop. A photo that is already under the size is copied as
  it is, in its own format; the status line says "Already small enough:
  copied as it is, without the GPS position." No result is bigger than its original: if the new
  JPEG would be bigger, the original's own bytes are kept. A cropped
  photo is saved again (a PNG stays a PNG when that is small enough) and
  is held under the size of its original too. The clear (see-through)
  parts of a PNG become white in a new file, and the status line says
  so (a JPG cannot have clear parts). The program reads JPG and
  PNG. It does not read HEIC; the message says to save the photo as JPG
  first.
- **Resize Video.** The same for videos: one or many, the same Crop and
  Clear Crop. Trim cuts the length: drag the two handles under the
  preview. The preview shows the frame at the handle while you drag.
  Play shows the video in the preview box, picture only, no sound.
  The size you pick under "Size (MB)" (step 4 above) is the size of the
  new file, as Windows Explorer shows it (1 MB = 1024 x 1024 bytes). The
  program works out the bitrate from the size and the length, gives the
  sound less when the size is small, and steps the picture size (1080, 720, 480, 360, 240) and the pictures a second
  (30, 15, 12) down until the picture stays readable. Picking a size
  shows at once what the video will be, for example "3 MB: 854 x 480,
  15 pictures a second". The file is measured after the work. If it is
  over the size, it is done once more, lower, so the result is under the
  size. If the video is too long for the size (under about 100 kbit/s
  for the picture), a question says so before the work starts, with the
  size that would work and how many parts Split Video would make. A
  progress bar shows the real progress of ffmpeg. With many files it
  also says which file is running.
  HDR video of a newer phone (HLG or HDR10) is turned into normal
  colours, in Split Video too, so it does not look pale on an older
  phone or a ship's computer. A normal video is not touched by this.
- **Split Video (Pro).** Cuts one video into a number of equal parts, or
  into parts of about a size in MB. Only one of the two can be chosen at
  a time. Every part is encoded again, so the cuts are exact, at the
  bitrate of the original, so the parts keep about its quality and
  together are about its size. The page says so. A part
  must be at least 1 second long. "Split so each part is about N MB"
  reckons with the size of the file: a 12 MB video at 4 MB makes 4
  parts of equal length, each under 4 MB. When the video is already
  under the size, it says that one part is enough, before anything is
  written. More than 20 parts are asked about
  first. Stop ends the work at once: the part being made is removed and
  the finished parts are named on the status line and kept. Closing the
  program while a file is being made asks first.

**Sizes on the screen.** A size under 1 MB is shown in KB (for example
640 KB), a larger one in MB with two decimals.

**Target that cannot be reached.** If the size you ask for is too small
for the photo or the video, a message says why and gives the closest
size that was reached. With many files there is one message for all.

**Where the new files go.** There is no "save as" step (see step 5
above). Files from different folders each go beside their own
original. The parts of a second split of the same video are named
"name (2)_part1" and so on, so the parts of one run stay together.

**The place where it was taken.** A phone writes the GPS position into
each photo and video. No new file of this program has it: a resized
photo, a photo copied as it is, a resized video, and every part of Split
Video. The date the photo was taken or the video was filmed stays. A
photo copied as it is keeps its picture and all its other details; only
the GPS part is cut out. A photo stored again keeps only the date. The
original is never changed and keeps everything.

**Clear.** The Clear button on each tab removes only the files this
program wrote itself, in the output folder beside the open file. It
keeps a list of them for that. Other files in the folder stay.
The question says how many files go and how many stay. On Windows the
files go to the Recycle Bin.

**Many files at once (Pro).** The size you type is used for each file on
its own. At the end there is one summary with the result for each file.

**All photos together under one size (Pro).** With many photos, tick
"The size is for all the photos together": then the size
is for all of them together, for example 12 photos in 5 MB. The size is
shared by need, not equally: the photos go from the smallest file to the
largest, each gets an equal share of what is still free, and a photo
that is already under its share is copied as it is, so the room it does
not use goes to the larger photos. If the photos cannot be made that
small together, a message says how big they are together, and that a
larger size or fewer photos will do.

**Works offline.** No internet is needed to work on files. It is needed
once to check a Pro key, and for the update check.

## Passport, visa and seaman's book photo (Pro)

For seafarers who need a photo for a visa, a passport or a seaman's
book: the right photo size in mm, the right head height, a file for
upload and a sheet to print.

1. Open the Passport Photo tab. Choose one photo (JPG or PNG), taken
   straight from the front against a plain light wall.
2. Choose the document. The tab shows its size, head height,
   background, the rule for an uploaded file, and the page of the
   authority where this was read, with the month it was checked.
   For an ID photo choose one of the ID photo sizes: 1 x 1 inch,
   2 x 2 inch, or passport size 35 x 45 mm. These are common sizes
   without rules of an authority: ask the office that wants the photo
   for its own rules.
   For any other document choose "Own size" and type the width and
   height in mm (and the head height, if the document names one).
   Philippine passport: the photo is taken at the office.
3. Drag the photo and turn the mouse wheel to zoom at the pointer, until the top of
   the head is on the top line and the chin is between the two lower
   lines. The buttons beside the photo and the arrow keys move in small
   steps. A larger window shows a larger photo. The frame
   is always filled. The tab says where the head is measured from: for
   the United States visa from the top of the hair, for the United
   States passport from the top of the head, not the hair. The United
   States visa also has two dotted lines for the eyes.
4. Choose the sheet, 10 x 15 cm (4 x 6 in) or A4, and press Make Photo.

You get, in a folder "passport photo" beside the original:

- the photo at the exact print size, 600 dpi, JPG;
- a file for upload, where the document has a rule for it (pixel size
  and KB). If the photo cannot be made to fit, the program says so;
- a print sheet at 300 dpi with as many copies as fit, with thin cut
  marks. Print it at 100 % (no "fit to page") at a photo shop or on
  the ship's printer, and measure the print with a ruler.

Australia does not take a print from an inkjet printer: it must be a
dye sublimation print on glossy paper of 200 gsm or more. The tab shows
this when you choose the Australia passport.

For the upload of a United States visa photo, go by the limits on the
form itself: the program makes no upload file for it.

The picture itself is not changed: no new background, no retouching,
because authorities refuse edited photos. A photo with too few pixels
for the size is refused, not enlarged. The files carry no GPS position
and no camera details. The office that receives the photo decides
whether it accepts it.

**Why no ready-made uniform or background change?**
Visa and passport offices want a true photo of you, not an edited one. A
photo with a ready-made uniform, suit or other added clothing, or with a
changed background, is an edited photo. It can be refused. A refused
photo can mean a new appointment, a delayed visa or passport, and for a
seafarer a missed joining date. So this tool only places, crops and
sizes your own photo. Wear your own uniform, suit or shirt for real, and
stand in front of a plain light wall. Several of the official pages
named in the list say it in plain words: the photo must not be altered.

Documents in the list (each with its official source in the program):
Bahamas, Liberia, Marshall Islands and Panama seafarer documents,
Singapore MPA Certificate of Endorsement, United Kingdom MCA seafarer
documents, Canada visitor visa, China visa, Schengen visa (Germany),
India visa, United States visa, Australia passport, Netherlands
passport, United Kingdom passport, United States passport (printed
photo, and the file of 600 x 600 to 1200 x 1200 pixels, 240 KB or
less). Rules change: check the page named in the program before you send a photo.

Keywords: 1x1 ID photo, 2x2 ID photo, passport size photo, ID photo
maker, seaman's book photo, seafarer visa photo, passport photo
size, visa photo size in mm, 35 x 45 mm photo, 2 x 2 inch photo, crew
visa photo, US visa photo 2 x 2 inch, US passport photo 600 x 600
pixels, Australia passport photo size, print passport photos on
10 x 15 or A4.

## Free and Pro (one program)

The program always opens. There is no key screen at the door.

- **Free for good:** one photo or one video at a time: reduce to a size
  in MB, crop, trim. In Passport Photo: choose the document, place the
  photo and see the result.
- **Pro:** many photos or many videos in one go, all the photos together
  under one size, Split Video, and Make Photo in Passport Photo (the
  photo, the file for upload and the print sheet).
- **Trial:** every new install has all of Pro for 30 days, counted from
  the first start. After that a
  free user who picks several files gets the first one opened and a
  short "part of Pro" note. Split shows the same note.

How to unlock Pro: Settings > Licence, paste the key from the purchase
email, press "Unlock Pro".

- Keys from the captainmunar.com shop look like
  CR-XXXXX-XXXXX-XXXXX-XXXXX. The key is checked once, online, by the
  licence server at licence.captainmunar.com. The server sends back a
  signed licence for this computer. Every later start checks that
  signature offline.
- One computer. Move it to a new computer yourself, up to 3 times a
  year (at least 30 days apart). On the new computer enter the key: the
  program asks "Move it here", then for the 6-digit code that is
  emailed to the address used for the purchase (good for 24 hours;
  look under Updates, Promotions or Spam too; the subject is "Your code
  to move Carmen Resizer Pro"). The first time a key is entered no code
  is needed. Or on the old computer: Settings > Licence > Move to
  another computer. More than that: write to hello@captainmunar.com
  with your key. (The same rules as in TrimStab, PassPlan and Carmen
  PDF.)
- If the computer's clock is set back more than 48 hours, Pro pauses
  and the program says so. Set the date and time right and start the
  program again. If they are right, go online once.
- Pro works 12 months offline. From 60 days before the end the licence
  screen says "Pro needs to go online once in the next N days."
- When the signed licence is 30 days old or more, the program renews it
  quietly in the background. When online it also checks once a day, in
  the background, that the licence is still active. It sends only the
  licence key and a scrambled code made from this computer's ID (a
  SHA-256 of the Windows MachineGuid, never the ID itself). Pro ends
  only when the server clearly answers that the licence was refunded or
  moved to another computer, and then only from the next start of the
  program. No answer, an error or a blocked line changes nothing.
- Lost your key? On captainmunar.com press "Send email in case you lost
  your keys" (link in Settings > Licence).
- Nothing the program writes into your photos and videos carries your
  name or email.
- A Pro key bought for an earlier version works as before.
- A licence problem never stops the program: it falls back to Free.

## New in 1.7.0

- **Passport Photo (Pro).** A new tab for visa, passport and seaman's book photos. Choose the document, put the head between the lines, and get the photo at print size, a file for upload where the document asks for one, and a print sheet with cut marks. Each document shows the official page its sizes come from. The picture itself is not changed.
- In the list: seafarer documents of the Bahamas, Liberia, the Marshall Islands, Panama, Singapore (MPA) and the United Kingdom (MCA); visas for Canada, China, Schengen (Germany), India and the United States; passports of Australia, the Netherlands, the United Kingdom and the United States; and the ID photo sizes 1 x 1 inch, 2 x 2 inch and 35 x 45 mm.
- United States: the visa photo is measured from the top of the hair and has lines for the eyes; the passport photo is measured from the top of the head. The passport file for upload is square, 600 to 1200 pixels, 240 KB or less.
- Australia passport: the tab says that a print from an inkjet printer is refused.
- HDR video of a newer phone is turned into normal colours. Before, the new file looked pale on many screens.

## New in 1.6.0

- **The place where it was taken no longer stays in your photos and videos.** A phone can store the GPS position inside a photo or video, so one taken on board can show where the ship was. Before, a resized video, every part of Split Video and a photo could keep it. Now no photo or video keeps the place, and every one keeps its date. A file made with an earlier version still holds it: make it again if you are going to pass it on. A photo whose place cannot be taken out is refused, with a line that says to save it as JPG first.
- A resized photo lost the date taken; now it keeps it.
- The size is for all the photos together (Pro): with many photos, tick it and the whole set stays under the size you type, like 12 photos in 5 MB.
- Split Video took any number of parts and could not be stopped. Now a part is at least 1 second, more than 20 parts are asked about first, and a Stop button ends the work.
- Split Video made the parts much worse than the video. Now they keep about the quality of the video.
- Split into 1 part stored the whole video again. Now it says to type 2 or more.
- Split by size gave one small file. Now it gives parts, each under the size.
- Closing the program while a file was being made gave no question. Now it asks first, in the program's own box.
- A PNG with clear parts came out on white without a word. Now the status line says so.
- After a crop the size lines still gave the old size. Now they give the cropped size.
- A small result showed 0.00 MB. Now small sizes are in KB.
- A damaged licence file stopped a new activation being saved. Now it can always be saved.

## New in 1.5.1

- Pro from the old shop works until 31 March 2027; for a key from the
  new shop, write to hello@captainmunar.com.
- The free trial keeps its start date safely. A key bought in the shop
  works as before.

## New in 1.5.0

- Pro can move to a new computer when the old one is lost: the program
  asks for a 6-digit code that is sent to you by email.
- Pro pauses if the computer's clock is set back more than 48 hours.
  Set the date right and it is back.
- New program icon.
- The old shop's key check is gone. Nothing changes for buyers.

## New in 1.4.1

- New program icon.
- The licence check is tidied. Nothing changes for buyers.

## New in 1.4.0

- One computer per licence key. Enter the key on a new computer and the
  program asks if the licence should move there ("Move it here"), up to
  3 times a year. Settings > Licence has "Move to another computer".
- Pro works 12 months offline; the licence screen warns 60 days before.
- A quiet daily check when online. It never blocks opening or saving
  and never ends Pro in the middle of your work.
- "Lost your key?" line in Settings > Licence.

## New in 1.3.0

- New name: Carmen Resizer. New logo in the top bar and in About, new
  icon.
- One look only. The Day / Night switch is gone.
- The program follows the Windows "Text size" setting (Settings >
  Accessibility). At 134 % the text, the buttons and the window are a
  third bigger. The window is never bigger than the screen.
- About says "Open source, GPLv3." and has a link to the source code.
- An update from the old program keeps everything: the
  installer replaces the old program in the same folder and removes the
  old shortcuts. The Pro licence, the trial date and the settings are
  copied once from the old settings folder to the new one. The old
  folder is left as it is.

## For developers

The sections below are for whoever builds or changes the code.

### Where the rules are in the code

- Photo size: `reduce_photo` in `app/imaging.py`, tests in
  `tests/test_photo_never_bigger.py`.
- Video size: Resize Video encodes in two passes of x264 with AAC sound
  (`plan_fit` and `fit_video` in `app/video.py`, tests in
  `tests/test_target_size.py`). Split Video uses one fast pass with a
  tight bitrate limit.
- Free and Pro: `status` and `pro_allowed` in `app/license.py`, asked
  through `require_pro` in `app/gui/dialogs.py`.
- Licence server: `app/licence_server.py`. The signed licence is saved
  in `activation.json`. The trial start is in `trial.json`.
- A licence key is a key from the captainmunar.com shop and nothing
  else; any other text is refused on the spot, without a call.
- Test builds only: started with the variable
  `CARMEN_LICENCE_SERVER=sandbox` the program talks to the sandbox copy
  of the licence server. Without it, always the live server.

### Settings folder

`%APPDATA%\CarmenResizer` holds `activation.json` (Pro), `trial.json`,
`written_files.json` (the files the program wrote, with the size and
time of each, for Clear) and `debug.log`. A `settings.json` of an older
version is copied too and kept, but the program has had no saved
choices since version 1.3.0.

On the first start, the files of the older version's folder are copied
into the new one (`carry_over_old_settings` in `app/license.py`):

```
%APPDATA%\SimplePhotoVideoResizer
```

This is done once; the file `carried-over.json` marks it. A file already
in the new folder is never replaced. The old folder is only read and
stays where it is.

`debug.log` lists every ffmpeg command the program ran (Reduce and
Split) with the real bitrate values, to check what a target size gave.

### How the update check works

`app/version.py` holds `APP_NAME` and `APP_VERSION`. The program looks
for a newer version:

- once at each start, silently unless there is a newer version;
- from Settings > Check for updates, which always gives an answer.

`app/update_check.py` reads `versions.json` of the small
public repo [Trozovka/app-versions](https://github.com/Trozovka/app-versions).
It reads the entry `"carmen-resizer"`. If that entry is not there, it
reads the entry of the older versions.

**On each release:** raise `APP_VERSION` here (also in
`version_info.txt` and `installer.iss`) and update the entry in
`app-versions`. This is done by hand.

### Building the installer

A Windows `.exe` cannot be built on Linux or WSL. Build on Windows with
Python 3.12, with `ffmpeg.exe` and `ffprobe.exe` in the project folder
(from the `bin` folder of the ffmpeg build named in the workflow):

```
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --onedir --noconsole --name "CarmenResizer" ^
  --icon assets\carmen.ico --version-file version_info.txt ^
  --add-binary "ffmpeg.exe;." --add-binary "ffprobe.exe;." ^
  --add-data "assets\fonts;assets\fonts" --add-data "assets\carmen.ico;assets" ^
  --add-data "assets\logo\*.png;assets\logo" ^
  --add-data "assets\passport_documents.json;assets" ^
  --collect-all tkinterdnd2 --exclude-module numpy main.py
iscc installer.iss
```

The result is `installer_output\CarmenResizerSetup.exe`. The workflow
`.github/workflows/build.yml` does the same on GitHub when it is started
by hand. It downloads a fixed ffmpeg build (version and checksum are
written in the workflow).

- `--onedir`, not `--onefile`: a one-file program unpacks itself on
  every start and opens slowly.
- `--collect-all tkinterdnd2` is needed, or drag and drop does nothing.
- `--exclude-module numpy` keeps NumPy out (28 MB). The program does not
  use it; without the switch it is packed only because Pillow can work
  with it.
- The installer keeps the AppId of the old program. Never change it. It
  makes the installer an update, not a second copy. `[InstallDelete]`
  removes the old program file and the old shortcuts.

### Local development (Linux/WSL)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install pytest

python3 -m pytest tests/    # the tests
python3 main.py             # the program (needs a display)
```

Local work uses a Linux `ffmpeg` and `ffprobe` in `.devtools/bin/` (not
in git), see `app/ffmpeg_locate.py`.

The tests never touch your real settings: `tests/conftest.py` points
the settings base (APPDATA, XDG_CONFIG_HOME) at a throw-away folder
before the program is loaded, and each test gets its own folder.

### Threads

Tkinter is touched from the window's own thread only. Slow work (opening
a photo, ffprobe, ffmpeg frame grabs, saving, encoding, playing) runs on
worker threads. A worker never calls a widget and never calls `after()`.
It puts the call into a queue (`app/gui/ui_queue.py`), and the window
empties that queue on its own timer. Tests: `tests/test_ui_queue.py`.

Play shows frames that the app's own ffmpeg sends through a pipe
(picture only), see `app/video_player.py`. ffmpeg turns phone videos the
right way up itself, so a played frame is the same picture as the still
preview. There is no OpenCV and no NumPy in the program since 1.7.0.

HDR: `read_hdr` in `app/video.py` takes a video for HDR only when its
curve (arib-std-b67 or smpte2084), BT.2020 colours and matrix are all
marked, and a Dolby Vision file only when its base layer is that HDR.
`hdr_filters` converts with zscale and tonemap (mobius, white at 203
nits) after the picture was made smaller, and the file is marked bt709.
An ffmpeg without these filters makes the video as it is. Tests with
measured values: `tests/test_hdr_video.py`.

### Look and logo

All colours, font sizes, the drawn gear and the Pro pill are in
`app/gui/theme.py`. There is one look. The colours and the 52 px top bar
are the same as in Carmen PDF.

Sizes are given for a 100 % screen and multiplied by the display scaling
of Windows and by the Windows "Text size" setting (100 to 225 %, read
from the registry in `theme.windows_text_scale`). The first window grows
by the same factor but stays inside the free area of the screen
(`fit_window_size` in `app/gui/main.py`). At 100 % it fits a 1366 x 768
laptop. Tests: `tests/test_text_size.py`.

The logo files are in `assets/logo`:

- `carmen-logo-on-teal.svg`, `carmen-logo-on-light.svg`,
  `carmen-icon.svg`, `carmen-icon-light.svg` and `assets/carmen.ico` are
  the given Carmen files, unchanged.
- `carmen-resizer-header-on-teal.svg` and `-on-light.svg` are the given
  logo with the word "Resizer" added in Nunito Medium, as outlines. The
  PNG files beside them are the same picture at 1200 px wide and at the
  heights the program shows (30 px at 100 % screen scaling, up to 90 px
  at 300 %).
- `tools/make_header.py` makes them again. It needs the Nunito font file
  from github.com/google/fonts (folder ofl/nunito). The font file is not
  kept here and not shipped.

Do not redraw or recolour the C or the word "carmen".

## Third-party software

See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). The installer puts
that file and the licence texts into the install folder.
