"""
Split Video: no parts shorter than about a second, a question before
very many parts, a Stop that really stops and says which files stay,
and a question before the program closes in the middle of the work.
"""
import subprocess
import threading
import time
from unittest.mock import patch

import pytest

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

from app import video as video_mod  # noqa: E402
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


def _video(ffmpeg_bin, out, duration=12, size="640x360"):
    cmd = [ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={size}:rate=15",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)]
    subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True)
    return out


def _tab(tk_root, path):
    tab = SplitVideoTab(tk_root)
    tab._load_video(str(path))
    return tab


def _written(tmp_path):
    d = tmp_path / "split video"
    return sorted(f.name for f in d.iterdir()) if d.is_dir() else []


def test_999_parts_of_a_12_second_video_are_refused(tk_root, tmp_path, ffmpeg_bin, background_inline):
    tab = _tab(tk_root, _video(ffmpeg_bin, tmp_path / "clip.mp4"))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("999")
    with patch("app.gui.split_tab.messagebox.showerror") as err:
        tab._on_split()
    text = err.call_args[0][1]
    assert "at least 1 second" in text and "12 parts at most" in text
    assert _written(tmp_path) == []
    tab.destroy()


def test_many_parts_are_asked_about_first(tk_root, tmp_path, ffmpeg_bin, background_inline):
    tab = _tab(tk_root, _video(ffmpeg_bin, tmp_path / "clip.mp4", duration=24))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("22")
    with patch("app.gui.split_tab.messagebox.askyesno", return_value=False) as ask:
        tab._on_split()
    assert "22 parts" in ask.call_args[0][1]
    assert _written(tmp_path) == []
    assert tab.status_var.get() == "Not started."
    tab.destroy()


def test_ffmpeg_is_ended_at_once_when_stop_is_pressed(ffmpeg_bin, tmp_path):
    out = tmp_path / "long.mp4"
    cmd = [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=600:size=1280x720:rate=30",
           "-c:v", "libx264", "-preset", "veryslow", str(out)]
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    with pytest.raises(video_mod.VideoStopped):
        video_mod.run_ffmpeg_with_progress(cmd, 600, stop_event=stop)
    assert time.monotonic() - started < 10


def test_stop_removes_the_part_being_made_and_names_the_parts_kept(tk_root, tmp_path, ffmpeg_bin,
                                                                   background_inline):
    tab = _tab(tk_root, _video(ffmpeg_bin, tmp_path / "clip.mp4", duration=6))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("3")
    real = video_mod.run_ffmpeg_with_progress
    calls = []

    def run(cmd, duration, on_progress=None, stop_event=None):
        calls.append(cmd)
        if len(calls) == 2:
            tab._on_stop()  # pressed while part 2 is being made
        return real(cmd, duration, on_progress=on_progress, stop_event=stop_event)

    with patch.object(video_mod, "run_ffmpeg_with_progress", run):
        tab._on_split()
    assert _written(tmp_path) == ["clip_part1.mp4"]
    status = tab.status_var.get()
    assert status.startswith("Stopped.") and "clip_part1.mp4" in status
    assert not tab._busy and str(tab.split_btn["state"]) == "normal"
    tab.destroy()


def test_stop_button_is_shown_only_while_working(tk_root, tmp_path, ffmpeg_bin, background_inline):
    tab = _tab(tk_root, _video(ffmpeg_bin, tmp_path / "clip.mp4", duration=2))
    assert not tab.stop_btn.winfo_ismapped() and tab.stop_btn.winfo_manager() == ""
    tab.set_busy(True)
    assert tab.stop_btn.winfo_manager() == "pack"
    tab.set_busy(False)
    assert tab.stop_btn.winfo_manager() == ""
    tab.destroy()


def test_parts_keep_about_the_quality_and_size_of_the_original(tk_root, tmp_path, ffmpeg_bin, background_inline):
    """HQ: 18.6 MB into parts gave 3.7 MB. The parts are now stored at the
    bitrate of the original, so together they are about its size."""
    src = tmp_path / "sharp.mp4"
    cmd = [ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=duration=6:size=1280x720:rate=30",
           "-vf", "noise=alls=40:allf=t", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "5000k",
           "-maxrate", "5000k", "-bufsize", "5000k", "-x264-params", "nal-hrd=cbr", "-pix_fmt", "yuv420p", str(src)]
    subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=True)
    tab = _tab(tk_root, src)
    tab.mode_var.set("parts")
    tab.num_parts_var.set("2")
    tab._on_split()
    total = sum(f.stat().st_size for f in (tmp_path / "split video").iterdir())
    assert total > 0.75 * src.stat().st_size, (total, src.stat().st_size)
    assert "quality of the original" in tab.quality_note["text"]
    tab.destroy()


@pytest.mark.parametrize("typed", ["1", "0", "-3", "two"])
def test_one_part_or_no_number_is_refused(tk_root, tmp_path, ffmpeg_bin, background_inline, typed):
    tab = _tab(tk_root, _video(ffmpeg_bin, tmp_path / "clip.mp4", duration=3))
    tab.mode_var.set("parts")
    tab.num_parts_var.set(typed)
    with patch("app.gui.split_tab.messagebox.showerror") as err:
        tab._on_split()
    assert "2 parts or more" in err.call_args[0][1] or "2 or more" in err.call_args[0][1]
    assert _written(tmp_path) == []
    tab.destroy()


def _sharp_video(ffmpeg_bin, out, duration=12, kbps=6000):
    """About kbps * duration / 8 bytes: 12 s at 6000k is about 9 MB."""
    cmd = [ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
           "-i", f"testsrc2=duration={duration}:size=1280x720:rate=30",
           "-vf", "noise=alls=40:allf=t", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", f"{kbps}k",
           "-maxrate", f"{kbps}k", "-bufsize", f"{kbps}k", "-x264-params", "nal-hrd=cbr", "-pix_fmt", "yuv420p",
           str(out)]
    subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)
    return out


def test_split_by_size_reckons_with_the_size_of_the_file(tk_root, tmp_path, ffmpeg_bin, background_inline):
    """HQ: 12 MB, 12 s, "each part about 4 MB" gave one file of 1.85 MB."""
    src = _sharp_video(ffmpeg_bin, tmp_path / "big.mp4")
    file_mb = src.stat().st_size / 1024 / 1024
    part_mb = 3
    tab = _tab(tk_root, src)
    tab.mode_var.set("size")
    tab._on_mode_change()
    tab.target_mb_var.set(str(part_mb))
    tab._on_split()
    parts = sorted((tmp_path / "split video").iterdir())
    import math
    assert len(parts) == math.ceil(file_mb / (part_mb * 0.95))
    for part in parts:
        assert part.stat().st_size <= part_mb * 1024 * 1024
        assert part.stat().st_size >= 0.5 * part_mb * 1024 * 1024  # about the size asked, not far under
    tab.destroy()


def test_split_by_size_says_before_writing_when_one_part_is_enough(tk_root, tmp_path, ffmpeg_bin,
                                                                   background_inline):
    src = _video(ffmpeg_bin, tmp_path / "small.mp4", duration=4)
    tab = _tab(tk_root, src)
    tab.mode_var.set("size")
    tab._on_mode_change()
    tab.target_mb_var.set("25")
    with patch("app.gui.split_tab.messagebox.showinfo") as info:
        tab._on_split()
    assert "One part would be the whole video" in info.call_args[0][1]
    assert _written(tmp_path) == []
    tab.destroy()
