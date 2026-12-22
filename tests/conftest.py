import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The fence. Before any part of the app is loaded, the place where the
# app keeps its settings (APPDATA on Windows, XDG_CONFIG_HOME elsewhere)
# is pointed at a throw-away folder. So no test can read or write the
# real settings, licence or trial of the person running the tests, and
# the one-time copy from the old folder never sees a real old folder.
# Every test also gets its own folder (isolated_licence_folder below).
FENCE_DIR = Path(tempfile.mkdtemp(prefix="carmen-resizer-tests-"))
os.environ["APPDATA"] = str(FENCE_DIR)
os.environ["XDG_CONFIG_HOME"] = str(FENCE_DIR)
# The tests lay the app out the same on every computer, whatever the
# Windows "Text size" of the person running them. The text size rule
# has its own tests (tests/test_text_size.py).
os.environ["CARMEN_RESIZER_TEXT"] = "100"
atexit.register(shutil.rmtree, FENCE_DIR, ignore_errors=True)


# A second fence: nothing in a test run may wait on the screen for a
# press. Every Tk message box and every file chooser is opened by
# tkinter.commondialog.Dialog.show, so that one door is shut for the whole
# run, whatever a test does or forgets to stand in for (the fixture
# no_real_message_boxes below covers the usual calls and gives the text).
def _no_dialog(self, **options):
    raise AssertionError(f"a real dialog in a test: {type(self).__name__} {getattr(self, 'options', '')!r}"[:1500])


import tkinter.commondialog  # noqa: E402

tkinter.commondialog.Dialog.show = _no_dialog

if os.name == "nt":
    # Windows itself must not put up an error box either (a program that
    # stops, a missing file): errors go back to the caller. Programs
    # started by the tests (ffmpeg) get the same setting.
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)

from app import license as _license_mod  # noqa: E402

# The real function, kept for the few tests of the copy from the old
# folder. They run it on their own temp folder.
_license_mod.REAL_APP_DATA_DIR_FOR_TESTS = _license_mod.app_data_dir

from app.ffmpeg_locate import get_ffmpeg_path, get_ffprobe_path  # noqa: E402


@pytest.fixture(scope="session")
def ffmpeg_bin():
    return get_ffmpeg_path()


@pytest.fixture(scope="session")
def ffprobe_bin():
    return get_ffprobe_path()


@pytest.fixture
def sample_image_path(tmp_path):
    """A simple but non-uniform JPEG (gradient + shapes), so JPEG
    compression at different quality levels actually produces
    different file sizes (a flat color would compress to near-nothing
    at any quality and defeat the target-size tests)."""
    img = Image.new("RGB", (1600, 1200))
    pixels = img.load()
    for y in range(1200):
        for x in range(0, 1600, 4):
            r = (x * 255) // 1600
            g = (y * 255) // 1200
            b = (x + y) % 255
            for dx in range(4):
                if x + dx < 1600:
                    pixels[x + dx, y] = (r, g, b)
    out = tmp_path / "sample.jpg"
    img.save(out, format="JPEG", quality=95)
    return str(out)


@pytest.fixture
def sample_png_path(tmp_path):
    img = Image.new("RGB", (800, 600), color=(30, 120, 200))
    out = tmp_path / "sample.png"
    img.save(out, format="PNG")
    return str(out)


@pytest.fixture
def invalid_image_path(tmp_path):
    out = tmp_path / "not_an_image.jpg"
    out.write_bytes(b"this is definitely not image data, just some text bytes")
    return str(out)


def _make_video(ffmpeg_bin, out_path, duration=6, width=1280, height=720, with_audio=True,
                 rotate_tag=None):
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={width}x{height}:rate=30",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    if rotate_tag is not None:
        cmd += ["-metadata:s:v:0", f"rotate={rotate_tag}"]
    cmd += [str(out_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"ffmpeg fixture generation failed:\n{result.stderr}"


@pytest.fixture
def sample_video_path(ffmpeg_bin, tmp_path):
    out = tmp_path / "sample.mp4"
    _make_video(ffmpeg_bin, out, duration=6, width=1280, height=720, with_audio=True)
    return str(out)


@pytest.fixture
def sample_video_no_audio_path(ffmpeg_bin, tmp_path):
    out = tmp_path / "sample_no_audio.mp4"
    _make_video(ffmpeg_bin, out, duration=4, width=960, height=540, with_audio=False)
    return str(out)


@pytest.fixture
def sample_video_short_path(ffmpeg_bin, tmp_path):
    out = tmp_path / "sample_short.mp4"
    _make_video(ffmpeg_bin, out, duration=1, width=640, height=360, with_audio=True)
    return str(out)


@pytest.fixture
def sample_video_rotated_path(ffmpeg_bin, tmp_path):
    """A landscape-encoded video tagged rotate=90, simulating a phone's
    vertical recording (played back rotated 90 degrees)."""
    out = tmp_path / "sample_rotated.mp4"
    _make_video(ffmpeg_bin, out, duration=3, width=1280, height=720, with_audio=True, rotate_tag=90)
    return str(out)


@pytest.fixture
def sample_video_long_path(ffmpeg_bin, tmp_path):
    out = tmp_path / "sample_long.mp4"
    _make_video(ffmpeg_bin, out, duration=20, width=960, height=540, with_audio=True)
    return str(out)


@pytest.fixture
def invalid_video_path(tmp_path):
    out = tmp_path / "not_a_video.mp4"
    out.write_bytes(b"this is definitely not video data, just some text bytes")
    return str(out)


@pytest.fixture(autouse=True)
def isolated_licence_folder(tmp_path, monkeypatch):
    """The licence and trial files go to a temp folder, never to the
    developer's own settings folder. A fresh folder = a fresh trial, so
    the Pro tools are allowed unless a test says otherwise."""
    from app import license as license_mod

    fake_dir = tmp_path / "isolated_appdata"
    fake_dir.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    # what an earlier test remembered about the clock does not carry over
    monkeypatch.setattr(license_mod, "_seen", None)
    monkeypatch.setattr(license_mod, "_clock_back", False)


@pytest.fixture
def background_inline(monkeypatch):
    """Work that the app hands to a worker thread runs at once on the
    test's own thread, so its result can be checked on the next line."""
    from app.gui import ui_queue
    monkeypatch.setattr(ui_queue, "SYNCHRONOUS", True)


def pump(root, condition, timeout=20.0):
    """Runs the Tk event loop until condition() is true. For tests that
    use real worker threads and the real hand-over queue."""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(autouse=True)
def no_real_message_boxes(monkeypatch):
    """A test must never put a real message box on the screen (it would
    wait there for a press). A box that a test does not stand in for
    fails the test with its text."""
    from tkinter import messagebox

    def refuse(kind):
        def box(*args, **kwargs):
            raise AssertionError(f"real message box in a test ({kind}): {args!r}"[:1500])
        return box

    for kind in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel", "askquestion",
                 "askretrycancel", "askyesnocancel"):
        monkeypatch.setattr(messagebox, kind, refuse(kind))


@pytest.fixture(autouse=True)
def windows_update_entry(monkeypatch):
    """The tests of the update check describe the Windows program, also
    when they run on Linux. tests/test_linux.py sets this back itself."""
    from app import update_check

    monkeypatch.setattr(update_check, "LINUX", False)
