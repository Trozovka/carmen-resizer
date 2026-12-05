"""
Drives the real SplitVideoTab class to verify the stale-parts cleanup
fix: running Split twice on the same source, where the second run makes
FEWER parts than the first, must not leave the extra old parts behind
or let them get counted as part of the new result.

Same synchronous-.after() trick as test_gui_bulk.py; requires a real
DISPLAY (WSLg) for tkinterdnd2.
"""
import subprocess
from unittest.mock import patch

import pytest

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

from app.gui.split_tab import SplitVideoTab  # noqa: E402


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


def _make_synchronous(widget):
    widget.after = lambda _delay, fn=None, *args: (fn(*args) if fn else None)


class _ImmediateThread:
    """Stand-in for threading.Thread that runs the target synchronously
    on the caller's thread instead of spawning a real one. _on_split
    (unlike PhotoTab/ReduceVideoTab's bulk workers, which these tests
    call directly) always spawns its worker via threading.Thread, so
    the synchronous .after() patch alone isn't enough here -- the
    worker's on_progress callback would still be invoked from a real
    background thread and hit Tcl's "main thread is not in main loop"."""

    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        self._target(*self._args, **self._kwargs)

    def join(self, timeout=None):
        pass  # target already ran to completion synchronously in start()


def _make_test_video(ffmpeg_bin, out_path, duration=12):
    cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=640x360:rate=15",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_second_split_with_fewer_parts_removes_stale_higher_numbered_parts(tk_root, tmp_path, ffmpeg_bin):
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=12)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))

    # First run: 5 parts
    tab.mode_var.set("parts")
    tab.num_parts_var.set("5")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    out_dir = tmp_path / "split video"
    files_after_first = sorted(f.name for f in out_dir.iterdir())
    assert len(files_after_first) == 5
    assert "clip_part5.mp4" in files_after_first

    # Second run on the SAME source: only 2 parts
    tab.mode_var.set("parts")
    tab.num_parts_var.set("2")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    files_after_second = sorted(f.name for f in out_dir.iterdir())
    assert len(files_after_second) == 2, f"stale parts left behind: {files_after_second}"
    assert "clip_part3.mp4" not in files_after_second
    assert "clip_part4.mp4" not in files_after_second
    assert "clip_part5.mp4" not in files_after_second

    # And the reported summary must match reality -- exactly the new 2 files
    assert "Created 2 file(s)" in tab.status_var.get()

    tab.destroy()


def test_second_split_same_source_video_only_touches_its_own_parts(tk_root, tmp_path, ffmpeg_bin):
    video_a = tmp_path / "clipA.mp4"
    video_b = tmp_path / "clipB.mp4"
    _make_test_video(ffmpeg_bin, video_a, duration=9)
    _make_test_video(ffmpeg_bin, video_b, duration=9)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)

    tab._load_video(str(video_a))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("3")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    tab._load_video(str(video_b))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("3")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    out_dir = tmp_path / "split video"
    files = sorted(f.name for f in out_dir.iterdir())
    # Re-splitting clipB must not have touched clipA's parts.
    assert files == [
        "clipA_part1.mp4", "clipA_part2.mp4", "clipA_part3.mp4",
        "clipB_part1.mp4", "clipB_part2.mp4", "clipB_part3.mp4",
    ]

    tab.destroy()


def test_split_clear_output_deletes_after_confirmation(tk_root, tmp_path, ffmpeg_bin):
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=6)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("2")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    out_dir = tmp_path / "split video"
    assert len(list(out_dir.iterdir())) == 2

    with patch("app.gui.split_tab.messagebox.askyesno", return_value=False):
        tab._on_clear_output()
    assert len(list(out_dir.iterdir())) == 2  # cancel -> nothing deleted

    with patch("app.gui.split_tab.messagebox.askyesno", return_value=True):
        tab._on_clear_output()
    assert len(list(out_dir.iterdir())) == 0  # confirmed -> deleted

    tab.destroy()


def test_mode_fields_are_mutually_exclusive(tk_root, tmp_path, ffmpeg_bin):
    # Regression: only the selected mode's field is read, so the other field
    # must be greyed out (users typed into both and expected both to apply).
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=6)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))

    # Default mode is "parts" -- its field should be active, the size field disabled.
    assert str(tab.num_parts_entry.cget("state")) == "normal"
    assert str(tab.target_mb_entry.cget("state")) == "disabled"

    tab.mode_var.set("size")
    tab._on_mode_change()
    assert str(tab.num_parts_entry.cget("state")) == "disabled"
    assert str(tab.target_mb_entry.cget("state")) == "normal"

    tab.destroy()


def test_only_selected_mode_field_is_honored_when_both_are_populated(tk_root, tmp_path, ffmpeg_bin):
    # Reproduces the original bug report directly: type a value into BOTH
    # fields, confirm only the selected radio's field actually drives the
    # split (and its output lands near the requested size, not the
    # unrelated "N parts" behavior).
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=30)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))

    tab.num_parts_var.set("4")     # populated, but mode is "size" -- must be ignored
    tab.target_mb_var.set("1")
    tab.mode_var.set("size")
    tab._on_mode_change()

    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    out_dir = tmp_path / "split video"
    files = sorted(out_dir.iterdir())
    assert len(files) != 4, "size mode produced exactly 4 parts -- looks like the parts field leaked through"
    for f in files[:-1]:  # last part is the short remainder, not held to tolerance
        size_mb = f.stat().st_size / 1024 / 1024
        assert size_mb <= 1.0 * 1.5

    tab.destroy()


def test_split_clear_output_resets_loaded_video(tk_root, tmp_path, ffmpeg_bin):
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=6)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("2")
    with patch("app.gui.split_tab.threading.Thread", _ImmediateThread):
        tab._on_split()

    assert tab.video_path == str(video_path)

    with patch("app.gui.split_tab.messagebox.askyesno", return_value=True):
        tab._on_clear_output()

    assert tab.video_path is None
    assert tab.info is None
    assert tab.filename_var.get() == "No file chosen"
    out_dir = tmp_path / "split video"
    assert len(list(out_dir.iterdir())) == 0

    tab.destroy()


def test_preview_box_resizes_with_window(tk_root, sample_image_path):
    # Split must fill and expand like the Photo and Reduce tabs.
    # Reuses the shared tk_root: a second Tk root mid-session is flaky.
    tk_root.deiconify()
    try:
        tab = SplitVideoTab(tk_root)
        tab.pack(fill="both", expand=True)
        tk_root.geometry("620x760")
        tk_root.update()

        from app.imaging import load_image
        tab.canvas.set_image(load_image(sample_image_path))
        tk_root.update()
        scale_before = tab.canvas.scale

        tk_root.geometry("1400x1000")
        tab.canvas.config(width=1360, height=900)
        tk_root.update()
        scale_after = tab.canvas.scale

        assert scale_after > scale_before, (
            f"Split tab's preview did not grow when the window was resized: {scale_before} -> {scale_after}"
        )
    finally:
        tab.destroy()
        tk_root.withdraw()
