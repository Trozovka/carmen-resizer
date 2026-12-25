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

pytestmark = pytest.mark.usefixtures("background_inline")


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


def _make_test_video(ffmpeg_bin, out_path, duration=12):
    cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=640x360:rate=15",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_second_split_never_overwrites_or_removes_the_first(tk_root, tmp_path, ffmpeg_bin):
    video_path = tmp_path / "clip.mp4"
    _make_test_video(ffmpeg_bin, video_path, duration=12)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_video(str(video_path))

    tab.mode_var.set("parts")
    tab.num_parts_var.set("3")
    tab._on_split()
    out_dir = tmp_path / "split video"
    first = {f.name: f.read_bytes() for f in out_dir.iterdir()}
    assert sorted(first) == ["clip_part1.mp4", "clip_part2.mp4", "clip_part3.mp4"]

    # Second run on the SAME source: 2 parts. The first three stay as
    # they are; the new parts get their own name and stay together.
    tab.num_parts_var.set("2")
    tab._on_split()

    names = sorted(f.name for f in out_dir.iterdir())
    assert names == ["clip (2)_part1.mp4", "clip (2)_part2.mp4",
                     "clip_part1.mp4", "clip_part2.mp4", "clip_part3.mp4"]
    for name, data in first.items():
        assert (out_dir / name).read_bytes() == data
    assert "Created 2 file(s)" in tab.status_var.get()

    tab.destroy()


def test_split_of_two_videos_keeps_both_sets(tk_root, tmp_path, ffmpeg_bin):
    video_a = tmp_path / "clipA.mp4"
    video_b = tmp_path / "clipB.mp4"
    _make_test_video(ffmpeg_bin, video_a, duration=9)
    _make_test_video(ffmpeg_bin, video_b, duration=9)

    tab = SplitVideoTab(tk_root)
    _make_synchronous(tab)
    for video in (video_a, video_b):
        tab._load_video(str(video))
        tab.mode_var.set("parts")
        tab.num_parts_var.set("3")
        tab._on_split()

    files = sorted(f.name for f in (tmp_path / "split video").iterdir())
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
    tab.target_mb_var.set("0.2")  # the file is about 0.44 MB
    tab.mode_var.set("size")
    tab._on_mode_change()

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
