"""For the author's own screen pictures only. Not used in normal running,
and only in a run from the source: the packed program (the one the
installer puts on a computer) never looks at these variables.

CARMEN_RESIZER_SHOW=<screen>
    Opens the app straight on one screen: photo / reduce / split / menu /
    howto / licence / suggest / about.

CARMEN_RESIZER_SHOTS=<folder>
    Walks through the screens with made-up sample files,
    saves a picture of each into <folder> and closes the app. Only the
    app's OWN window rectangle is captured, never the desktop.
    CARMEN_RESIZER_PLAN=pro|free shows that plan in the pictures.
    CARMEN_RESIZER_SCREEN=1366x768 sizes the window as on that screen;
    the pictures then get "-1366x768" in their names.
    CARMEN_RESIZER_SCALE=1.25 lays the app out as on a screen set to 125 %.
    CARMEN_RESIZER_TEXT=134 stands in for the Windows text size setting.

CARMEN_RESIZER_JOB=<video file>|<MB>
    Opens that video in Reduce Video, sets the size and presses Reduce,
    with a few seconds between the steps. The window stays open.
    With a photo (.jpg, .jpeg, .png), or several photos with ";" between
    them, the same is done in the Photo tab.
"""
import os
import subprocess
import sys
import time
from pathlib import Path


def wanted() -> bool:
    """True when one of the switches is set, in a run from the source.
    Always False in the packed program (PyInstaller sets sys.frozen)."""
    if getattr(sys, "frozen", False):
        return False
    return any(os.environ.get(f"CARMEN_RESIZER_{name}") for name in ("SHOW", "SHOTS", "JOB"))


def start(app) -> None:
    if not wanted():
        return
    shots = os.environ.get("CARMEN_RESIZER_SHOTS", "").strip()
    if shots:
        _Shots(app, Path(shots)).run()
        return
    job = os.environ.get("CARMEN_RESIZER_JOB", "").strip()
    if "|" in job:
        _run_job(app, *job.rsplit("|", 1))
        return
    what = os.environ.get("CARMEN_RESIZER_SHOW", "").strip().lower()
    from app.gui.dialogs import AboutDialog, HowToDialog, SuggestDialog
    actions = {
        "reduce": lambda: app.notebook.select(1),
        "split": lambda: app.notebook.select(2),
        "menu": app._open_settings_menu,
        "howto": lambda: HowToDialog(app),
        "licence": app.show_licence,
        "suggest": lambda: SuggestDialog(app),
        "about": lambda: AboutDialog(app),
    }
    if what in actions:
        app.after(1500, actions[what])


def _run_photo_job(app, photos: list[str], size_mb: str) -> None:
    """One real Photo job through the tab's own controls."""
    tab = app.photo_tab

    def open_photos():
        app.notebook.select(0)
        tab._load_selection(photos)
        wait_loaded()

    def wait_loaded():
        if len(photos) == 1 and tab.pil_image is None:
            app.after(200, wait_loaded)
        else:
            app.after(3000, press)

    def press():
        tab.target_mb_var.set(size_mb)
        tab.reduce_btn.invoke()

    app.after(2500, open_photos)


def _run_job(app, video: str, size_mb: str) -> None:
    """One real Reduce Video job through the tab's own controls."""
    files = [f for f in video.split(";") if f]
    if files and all(f.lower().endswith((".jpg", ".jpeg", ".png")) for f in files):
        _run_photo_job(app, files, size_mb)
        return
    tab = app.reduce_tab

    def open_video():
        app.notebook.select(1)
        tab._load_selection([video])
        wait_loaded()

    def wait_loaded():
        if tab.info is None or tab.preview_image is None:
            app.after(200, wait_loaded)
        else:
            app.after(3000, pick_size)

    def pick_size():
        tab.target_mb_var.set(size_mb)
        tab.target_entry.event_generate("<<ComboboxSelected>>")
        app.after(3000, tab.encode_btn.invoke)

    app.after(2500, open_video)


def _make_samples(folder: Path, ffmpeg: str) -> tuple[list[str], str]:
    """Made-up files: three drawn photos and a 4 second test video."""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    photos = []
    for n, (sky, sea) in enumerate((((120, 170, 215), (20, 70, 110)), ((235, 170, 110), (40, 60, 90)),
                                    ((150, 160, 170), (60, 80, 90))), start=1):
        img = Image.new("RGB", (2400, 1600), sky)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 900, 2400, 1600), fill=sea)
        d.ellipse((1700, 200, 2000, 500), fill=(250, 240, 200))
        d.polygon([(500, 900), (700, 700), (1500, 700), (1700, 900)], fill=(45, 45, 50))
        d.rectangle((1150, 480, 1400, 700), fill=(235, 235, 230))
        d.rectangle((1220, 380, 1290, 480), fill=(200, 60, 40))
        for y in range(950, 1600, 60):
            d.line((0, y, 2400, y + 12), fill=tuple(min(255, c + 25) for c in sea), width=5)
        path = folder / f"sample photo {n}.jpg"
        img.save(path, quality=92)
        photos.append(str(path))
    video = folder / "sample video.mp4"
    if not video.is_file():
        kwargs = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
        subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=duration=4:size=1280x720:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", str(video)], capture_output=True, timeout=120, **kwargs)
    return photos, str(video)


class _Shots:
    def __init__(self, app, out_dir: Path):
        self.app = app
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        forced = os.environ.get("CARMEN_RESIZER_SCREEN", "").strip()
        self.suffix = f"-{forced}" if forced else ""
        scale = os.environ.get("CARMEN_RESIZER_SCALE", "").strip()
        if scale:
            self.suffix += f"-scale{scale}"
        plan = os.environ.get("CARMEN_RESIZER_PLAN", "").strip().lower()
        if plan in ("pro", "free"):
            from app import license as license_mod
            license_mod.status = lambda now=None: {"plan": plan, "trial_days_left": 0}
            app.refresh_plan()
        self.log: list[str] = []

    def run(self):
        self._gen = self._script()
        self.app.after(1200, self._step)

    def _step(self):
        try:
            wait = next(self._gen)
        except StopIteration:
            (self.out / f"info{self.suffix}.txt").write_text("\n".join(self.log), encoding="utf-8")
            self.app.destroy()
            return
        except Exception as e:  # keep the reason, then close
            self.log.append(f"ERROR: {e!r}")
            (self.out / f"info{self.suffix}.txt").write_text("\n".join(self.log), encoding="utf-8")
            self.app.destroy()
            raise
        if callable(wait):
            self._wait_for(wait, time.monotonic() + 30)
        else:
            self.app.after(int(wait), self._step)

    def _wait_for(self, cond, deadline):
        if cond() or time.monotonic() > deadline:
            self.app.after(350, self._step)
        else:
            self.app.after(100, lambda: self._wait_for(cond, deadline))

    def _grab(self, win, name: str):
        """Saves a picture of exactly this window's own rectangle."""
        from PIL import ImageGrab
        win.update()
        x, y, w, h = win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()
        path = self.out / f"{name}{self.suffix}.png"
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(path)
        self.log.append(f"{path.name}: inside {w}x{h} at {x},{y}")

    def _outer_size(self):
        """Whole window with title bar and frame, as Windows sees it."""
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = ctypes.windll.user32.GetParent(self.app.winfo_id())
            rect = wintypes.RECT()
            DWMWA_EXTENDED_FRAME_BOUNDS = 9
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect),
                                                       ctypes.sizeof(rect))
            return rect.right - rect.left, rect.bottom - rect.top, rect.top
        except Exception:
            return None

    def _script(self):
        from app.gui import theme
        from app.gui.dialogs import AboutDialog, HowToDialog, LicenceDialog, SuggestDialog
        app = self.app
        app.attributes("-topmost", True)
        app.lift()
        photos, video = _make_samples(self.out / "samples", app.reduce_tab.ffmpeg)
        self.log.append(f"scale {theme.SCALE}, screen {app.winfo_screenwidth()}x{app.winfo_screenheight()}, "
                        f"outer window (w, h, top) {self._outer_size()}")
        # Photo: empty, one photo, many photos
        app.photo_tab._reset_to_empty()
        app.photo_tab.set_status("")
        app.notebook.select(0)
        yield 500
        self._grab(app, "photo-empty")
        app.photo_tab._load_selection(photos[:1])
        yield lambda: app.photo_tab.pil_image is not None
        self._grab(app, "photo-one")
        # A real run on this system, with the real worker thread.
        app.photo_tab.target_mb_var.set("0.3")
        app.photo_tab._on_reduce()
        yield lambda: not app.photo_tab._busy
        self._grab(app, "photo-saved")
        self.log.append("photo status: " + app.photo_tab.status_var.get().replace("\n", " / "))
        app.photo_tab._load_selection(photos)
        yield 400
        app.photo_tab._on_bulk_done([(os.path.basename(p), True, "0.48 MB") for p in photos], [], 0.5)
        yield 300
        self._grab(app, "photo-many-done")
        # Reduce Video
        app.notebook.select(1)
        app.reduce_tab._reset_to_empty()
        yield 400
        self._grab(app, "reduce-empty")
        app.reduce_tab._load_selection([video])
        yield lambda: app.reduce_tab.preview_image is not None
        self._grab(app, "reduce-one")
        self.log.append(f"reduce-one: middle scrolls: {app.reduce_tab.scroll.needs_scroll()}")
        app.reduce_tab.target_mb_var.set("0.5")
        app.reduce_tab._on_encode()
        yield lambda: not app.reduce_tab._busy
        self._grab(app, "reduce-saved")
        self.log.append("reduce status: " + app.reduce_tab.status_var.get().replace("\n", " / "))
        app.reduce_tab._on_toggle_play()
        yield 1200
        self._grab(app, "reduce-playing")
        self.log.append(f"playing: {app.reduce_tab.player is not None and app.reduce_tab.player.is_playing}")
        app.reduce_tab._pause_player_if_playing()
        # Split Video
        app.notebook.select(2)
        app.split_tab._reset_to_empty()
        yield 400
        self._grab(app, "split-empty")
        app.split_tab._load_video(video)
        yield lambda: app.split_tab.preview_image is not None
        self._grab(app, "split-one")
        self.log.append(f"split-one: middle scrolls: {app.split_tab.scroll.needs_scroll()}")
        app.split_tab._on_split()
        yield lambda: not app.split_tab._busy
        self._grab(app, "split-done")
        self.log.append("split status: " + app.split_tab.status_var.get().replace("\n", " / "))
        # Settings menu
        app.notebook.select(0)
        app._open_settings_menu()
        yield 300
        if app._menu is not None and app._menu.winfo_exists():
            app._menu.attributes("-topmost", True)  # only after it is on screen, or Windows moves it
            app._menu.lift()
        yield 400
        self.log.append(f"menu: open {app._menu is not None and bool(app._menu.winfo_exists())}")
        self._grab(app, "menu")
        if app._menu is not None and app._menu.winfo_exists():
            app._menu.destroy()
        # Dialogs: each is captured by its own rectangle
        for name, make in (("howto", lambda: HowToDialog(app)), ("about", lambda: AboutDialog(app)),
                           ("licence", lambda: LicenceDialog(app)), ("suggest", lambda: SuggestDialog(app))):
            d = make()
            d.attributes("-topmost", True)
            d.lift()
            yield 500
            self._grab(d, f"{name}")
            self.log.append(f"{name}: dialog top {d.winfo_rooty()}, bottom "
                            f"{d.winfo_rooty() + d.winfo_height()}")
            d.destroy()
            yield 200
