"""Target size: a video is made to stay under a size in MB."""
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from tkinterdnd2 import TkinterDnD

from app import video as video_mod
from app.video import (
    CropBox,
    SIZE_CHOICES_MB,
    build_fit_commands,
    describe_plan,
    fit_video,
    plan_fit,
    probe,
    too_long_message,
)


# --- the plan ---------------------------------------------------------------

def test_sizes_offered():
    assert SIZE_CHOICES_MB == (3, 6, 10, 25)


def test_plan_for_a_one_minute_full_hd_video():
    p3 = plan_fit(3, 66, True, 1920, 1080, 30)
    p6 = plan_fit(6, 66, True, 1920, 1080, 30)
    p10 = plan_fit(10, 66, True, 1920, 1080, 30)
    # 3 MB: smaller picture, fewer pictures a second, less sound
    assert (p3["width"], p3["height"], p3["fps"]) == (1280, 720, 15)
    assert (p3["audio_kbps"], p3["audio_channels"]) == (48, 1)
    assert (p6["width"], p6["height"], p6["fps"]) == (1280, 720, None)
    assert p6["audio_kbps"] == 64
    assert (p10["width"], p10["height"], p10["fps"]) == (1920, 1080, None)
    assert p10["audio_kbps"] == 96
    assert not (p3["too_long"] or p6["too_long"] or p10["too_long"])


@pytest.mark.parametrize("mb,seconds", [(3, 66), (6, 66), (10, 66), (25, 600), (3, 3000), (0.5, 20)])
def test_plan_never_asks_for_more_bits_than_the_size_holds(mb, seconds):
    p = plan_fit(mb, seconds, True, 1920, 1080, 30)
    if not p["too_long"]:
        assert (p["video_kbps"] + p["audio_kbps"]) * 1000 * seconds / 8 <= mb * 1024 * 1024 * 0.97


def test_plan_says_too_long_under_100_kbit_video():
    assert plan_fit(3, 50 * 60, True, 1920, 1080, 30)["too_long"]
    assert not plan_fit(3, 60, True, 1920, 1080, 30)["too_long"]
    far = plan_fit(3, 50 * 60, True, 1920, 1080, 30)
    assert far["audio_kbps"] < 32 and far["video_kbps"] >= 10  # the sound gives way too


def test_plan_never_makes_the_picture_bigger_and_keeps_even_numbers():
    p = plan_fit(0.2, 60, False, 640, 360, 25)
    assert p["width"] <= 640 and p["height"] <= 360
    assert p["width"] % 2 == 0 and p["height"] % 2 == 0
    assert p["audio_kbps"] == 0 and p["audio_channels"] == 0
    upright = plan_fit(3, 66, True, 1080, 1920, 30)
    assert (upright["width"], upright["height"]) == (720, 1280)


def test_plan_leaves_a_slow_video_at_its_own_rate():
    p = plan_fit(3, 66, True, 1920, 1080, 10)
    assert p["fps"] is None and p["out_fps"] == 10


def test_describe_plan():
    assert describe_plan(plan_fit(3, 66, True, 1920, 1080, 30)) == "1280 x 720, 15 pictures a second"


def test_too_long_message_says_what_works():
    text = too_long_message(3, 50 * 60, True, 1920, 1080)
    assert "50 min long" in text
    assert "At 3 MB the picture would be too poor to watch" in text
    # the size that works holds 132 kbit/s for 50 minutes
    assert "50 MB or more" in text
    assert plan_fit(50, 50 * 60, True, 1920, 1080)["too_long"] is False
    assert plan_fit(49, 50 * 60, True, 1920, 1080)["too_long"] is True
    parts = len(video_mod.compute_size_based_split(50 * 60, 3, True, video_mod.reasonable_default_kbps(1920, 1080)))
    assert f"Split Video: {parts} parts of about 3 MB each" in text
    assert text.endswith("Resize to 3 MB anyway?")
    assert "mail" not in text.lower()


# --- the commands -------------------------------------------------------------

def test_two_pass_commands():
    plan = plan_fit(3, 66, True, 1920, 1080, 30)
    first, second = build_fit_commands("ffmpeg", "in.mp4", "out.mp4", plan, "log")
    for cmd in (first, second):
        assert cmd[cmd.index("-c:v") + 1] == "libx264"
        assert cmd[cmd.index("-b:v") + 1] == f"{plan['video_kbps']}k"
        assert cmd[cmd.index("-vf") + 1] == "fps=15,scale=1280:720:flags=lanczos"
        assert cmd[cmd.index("-passlogfile:v") + 1] == "log"
    assert first[first.index("-pass:v") + 1] == "1" and "-an" in first and first[-1] == os.devnull
    assert second[second.index("-pass:v") + 1] == "2" and second[-1] == "out.mp4"
    assert second[second.index("-b:a") + 1] == "48k" and second[second.index("-ac") + 1] == "1"
    assert "in.mp4" not in (first[-1], second[-1])


def test_commands_with_crop_and_trim_and_no_sound():
    plan = plan_fit(10, 20, False, 800, 600, 30)
    first, second = build_fit_commands("ffmpeg", "in.mp4", "out.mp4", plan, "log",
                                       crop_box=CropBox(10, 20, 810, 620), trim_start=2.5, trim_duration=20)
    assert second[second.index("-ss") + 1] == "2.500" and second.index("-ss") < second.index("-i")
    assert second[second.index("-t") + 1] == "20.000"
    assert second[second.index("-vf") + 1].startswith("crop=800:600:10:20,scale=800:600")
    assert "-an" in second and "-c:a" not in second


# --- real runs ------------------------------------------------------------------

def test_fit_video_lands_under_the_size(ffmpeg_bin, ffprobe_bin, sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)
    plan = plan_fit(0.3, info.duration, info.has_audio, info.display_width, info.display_height, info.fps)
    out = tmp_path / "out" / "small.mp4"
    out.parent.mkdir()
    seen = []
    before = Path(sample_video_path).read_bytes()
    result = fit_video(ffmpeg_bin, sample_video_path, str(out), plan, 0.3, info.duration,
                       on_progress=lambda pct, again: seen.append(pct))
    assert result["under"] and result["size_bytes"] == out.stat().st_size <= 0.3 * 1024 * 1024
    assert out.stat().st_size > 0.3 * 1024 * 1024 * 0.6      # the room is used, not wasted
    assert seen and seen[-1] == 100.0 and min(seen) < 50 < max(seen)
    made = probe(ffprobe_bin, str(out))
    assert (made.display_width, made.display_height) == (plan["width"], plan["height"])
    assert made.has_audio and abs(made.duration - info.duration) < 0.5
    assert Path(sample_video_path).read_bytes() == before     # the original is not touched
    assert [f.name for f in out.parent.iterdir()] == ["small.mp4"]   # no pass files left behind


def _fake_runs(sizes):
    """Stands in for ffmpeg: every second pass writes a file of the next size."""
    calls = []

    def fake(cmd, duration_s, on_progress=None, stop_event=None):
        calls.append(cmd)
        if cmd[cmd.index("-pass:v") + 1] == "2":
            Path(cmd[-1]).write_bytes(b"0" * sizes.pop(0))

    return calls, fake


def test_a_file_over_the_size_is_done_once_more_lower(tmp_path, monkeypatch):
    mb = 1024 * 1024
    calls, fake = _fake_runs([int(3.2 * mb), int(2.9 * mb)])
    monkeypatch.setattr(video_mod, "run_ffmpeg_with_progress", fake)
    plan = plan_fit(3, 66, True, 1920, 1080, 30)
    result = fit_video("ffmpeg", "in.mp4", str(tmp_path / "o.mp4"), plan, 3, 66)
    assert result["runs"] == 2 and result["under"] and result["size_bytes"] == int(2.9 * mb)
    assert len(calls) == 4
    assert result["video_kbps"] < plan["video_kbps"]
    assert calls[3][calls[3].index("-b:v") + 1] == f"{result['video_kbps']}k"


def test_still_over_after_the_second_run_is_said_honestly(tmp_path, monkeypatch):
    mb = 1024 * 1024
    calls, fake = _fake_runs([int(3.5 * mb), int(3.1 * mb)])
    monkeypatch.setattr(video_mod, "run_ffmpeg_with_progress", fake)
    result = fit_video("ffmpeg", "in.mp4", str(tmp_path / "o.mp4"), plan_fit(3, 66, True, 1920, 1080, 30), 3, 66)
    assert result["runs"] == 2 and not result["under"] and len(calls) == 4


def test_under_the_size_at_once_means_one_run(tmp_path, monkeypatch):
    calls, fake = _fake_runs([1000])
    monkeypatch.setattr(video_mod, "run_ffmpeg_with_progress", fake)
    result = fit_video("ffmpeg", "in.mp4", str(tmp_path / "o.mp4"), plan_fit(3, 66, True, 1920, 1080, 30), 3, 66)
    assert result["runs"] == 1 and result["under"] and len(calls) == 2


# --- the Reduce Video tab ---------------------------------------------------------

@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"no display: {e}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def tab(tk_root, background_inline):
    from app.gui.reduce_tab import ReduceVideoTab
    t = ReduceVideoTab(tk_root)
    yield t
    t.destroy()


def _labels(widget):
    out = []
    for child in widget.winfo_children():
        try:
            out.append(str(child.cget("text")))
        except Exception:
            pass
        out += _labels(child)
    return out


def test_tab_offers_the_sizes_and_a_free_number(tab):
    assert "Size (MB):" in _labels(tab)
    assert not any("mail" in t.lower() for t in _labels(tab))
    assert list(tab.target_entry.cget("values")) == ["3", "6", "10", "25"]
    assert tab.target_mb_var.get() == "3"
    assert str(tab.target_entry.cget("state")) == "normal"   # a number can be typed
    tab.target_mb_var.set("4,5")
    assert tab._read_target_mb() == 4.5


def test_picking_a_size_says_what_the_video_will_be(tab, sample_video_path):
    tab._load_selection([sample_video_path])
    tab.target_mb_var.set("6")
    tab.target_entry.event_generate("<<ComboboxSelected>>")
    tab.update()
    assert tab.status_var.get().startswith("6 MB: ") and tab.status_var.get().endswith("pictures a second.")
    tab.target_mb_var.set("abc")
    tab._show_plan()
    assert "number above 0" in tab.status_var.get()


def test_too_long_is_said_before_the_work_and_no_starts_nothing(tab, sample_video_path, tmp_path):
    tab._load_selection([sample_video_path])
    tab.target_mb_var.set("0.02")          # 6 seconds into 20 KB
    with patch("app.gui.reduce_tab.messagebox.askyesno", return_value=False) as ask:
        tab._on_encode()
    ask.assert_called_once()
    assert ask.call_args[0][0] == "Too long for 0.02 MB"
    assert "What works" in ask.call_args[0][1]
    assert "At 0.02 MB the picture would be too poor" in ask.call_args[0][1]
    assert not (tmp_path / "resized video").exists()
    assert tab.status_var.get() == "Not started."


def test_reduce_through_the_tab_saves_under_the_size_beside_the_original(tab, sample_video_path, tmp_path):
    tab._load_selection([sample_video_path])
    tab.target_mb_var.set("0.3")
    with patch("app.gui.reduce_tab.messagebox.askyesno") as ask, \
            patch("app.gui.reduce_tab.messagebox.showwarning") as warn:
        tab._on_encode()
    ask.assert_not_called()
    warn.assert_not_called()
    out = tmp_path / "resized video" / "sample.mp4"
    size = out.stat().st_size
    assert 0 < size <= 0.3 * 1024 * 1024               # the number is the size of the file
    lines = tab.status_var.get().split("\n")
    assert lines[0] == "Saved: resized video/sample.mp4"
    from app.gui.widgets import size_text
    assert lines[1].startswith(f"{size_text(size / 1024 / 1024)}, ") and lines[1].endswith("pictures a second.")
    assert len(lines) == 2
    assert not tab._busy


def test_a_file_over_the_size_is_said(tab, sample_video_path, tmp_path, monkeypatch):
    tab._load_selection([sample_video_path])
    tab.target_mb_var.set("3")
    seen = {}

    def fake_fit(ffmpeg, input_path, output_path, plan, target_mb, duration_s, **kw):
        seen["target_mb"] = target_mb
        return {"size_bytes": 2_500_000, "under": False, "runs": 2, "video_kbps": 100}

    monkeypatch.setattr(video_mod, "fit_video", fake_fit)
    with patch("app.gui.reduce_tab.messagebox.showwarning") as warn:
        tab._on_encode()
    assert seen["target_mb"] == 3
    warn.assert_called_once()
    text = warn.call_args[0][1]
    assert "as small as 3 MB" in text and "2.38 MB" in text and "mail" not in text.lower()


def test_many_videos_use_the_same_size(tab, sample_video_short_path, monkeypatch):
    seen = {}

    def fake_fit(ffmpeg, input_path, output_path, plan, target_mb, duration_s, **kw):
        seen["target_mb"] = target_mb
        return {"size_bytes": 2_100_000, "under": True, "runs": 1, "video_kbps": 100}

    monkeypatch.setattr(video_mod, "fit_video", fake_fit)
    done = {}
    monkeypatch.setattr(tab, "_on_bulk_done", lambda results, missed, mb: done.update(r=results, mb=mb))
    tab._bulk_worker([sample_video_short_path], 3)
    tab.update()
    assert seen["target_mb"] == 3
    assert done["mb"] == 3
    assert done["r"][0][1] is True and done["r"][0][2].startswith("2.00 MB, ") and "mail" not in done["r"][0][2]


def test_how_to_use_says_the_number_is_the_file_size_and_never_mentions_email():
    from app.gui.dialogs import HOW_TO_USE
    text = dict(HOW_TO_USE)["Resize Video"]
    assert "The new video is made no bigger than that number." in text
    assert not any("mail" in (h + t).lower() for h, t in HOW_TO_USE)
