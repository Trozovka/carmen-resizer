"""
Drives the real PhotoTab/ReduceVideoTab classes (not reimplemented test
doubles) to verify bulk-processing behavior end to end: correct per-file
output folder placement (including the "files from different source
folders each get their own output subfolder" case), and correct
success/failure accounting in the summary.

`.after(delay, fn, *args)` is monkeypatched to call fn immediately so the
worker threads' UI-update callbacks run synchronously and deterministically
without a live Tk mainloop -- this test calls the worker methods directly
on the main thread rather than via threading.Thread, which is what makes
that safe here.

Requires a real DISPLAY (WSLg) since tkinterdnd2 needs a live Tk/Tcl
interpreter with the DND extension loaded, same as the real app.
"""
import os
from unittest.mock import patch

import pytest

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

from app.gui.photo_tab import PhotoTab  # noqa: E402
from app.gui.reduce_tab import ReduceVideoTab  # noqa: E402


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
    """Replaces widget.after with an immediate call, so worker completion
    callbacks run synchronously and are observable right after the worker
    method returns."""
    widget.after = lambda _delay, fn=None, *args: (fn(*args) if fn else None)


def test_bulk_photo_places_each_output_in_its_own_source_folder(tk_root, tmp_path, sample_image_path):
    from PIL import Image

    folder_a = tmp_path / "folderA"
    folder_b = tmp_path / "folderB"
    folder_a.mkdir()
    folder_b.mkdir()

    img = Image.open(sample_image_path)
    path_a = folder_a / "photoA.jpg"
    path_b = folder_b / "photoB.jpg"
    img.save(path_a)
    img.save(path_b)

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)

    tab._load_selection([str(path_a), str(path_b)])
    assert len(tab.selected_paths) == 2  # entered bulk mode (not single-photo mode)

    tab._bulk_worker([str(path_a), str(path_b)], target_mb=0.2)

    out_a = folder_a / "resized photo" / "photoA.jpg"
    out_b = folder_b / "resized photo" / "photoB.jpg"
    assert out_a.is_file()
    assert out_b.is_file()
    assert os.path.getsize(out_a) / 1024 / 1024 <= 0.2 * 1.1
    assert "2/2 succeeded" in tab.status_var.get()

    tab.destroy()


def test_bulk_photo_reports_per_file_failure_without_stopping_batch(tk_root, tmp_path, sample_image_path):
    from PIL import Image

    good_path = tmp_path / "good.jpg"
    bad_path = tmp_path / "bad_not_really_an_image.jpg"
    Image.open(sample_image_path).save(good_path)
    bad_path.write_bytes(b"not an image at all")

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([str(good_path), str(bad_path)])
    tab._bulk_worker([str(good_path), str(bad_path)], target_mb=0.2)

    assert (tmp_path / "resized photo" / "good.jpg").is_file()
    assert "1/2 succeeded" in tab.status_var.get()
    assert "FAILED" in tab.status_var.get()

    tab.destroy()


def test_single_photo_mode_when_one_file_selected(tk_root, sample_image_path):
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    assert tab.pil_image is not None  # single mode loads a working image
    assert tab.original_pil_image is not None
    tab.destroy()


def test_bulk_photo_rerun_overwrites_not_accumulates(tk_root, tmp_path, sample_image_path):
    # Reproduces the original bug report directly: run the same batch
    # twice with different target sizes and confirm (a) the output
    # folder doesn't grow extra files and (b) the reported/actual size
    # reflects only the second run.
    from PIL import Image

    img = Image.open(sample_image_path)
    path = tmp_path / "photo.jpg"
    img.save(path)

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)

    tab._bulk_worker([str(path)], target_mb=1.0)
    out_dir = tmp_path / "resized photo"
    assert len(list(out_dir.iterdir())) == 1
    first_run_size = os.path.getsize(out_dir / "photo.jpg")

    tab._bulk_worker([str(path)], target_mb=0.05)  # much smaller target, second run
    assert len(list(out_dir.iterdir())) == 1  # still exactly one file, not two
    second_run_size = os.path.getsize(out_dir / "photo.jpg")

    assert second_run_size < first_run_size
    assert second_run_size / 1024 / 1024 <= 0.05 * 1.1

    tab.destroy()


def test_photo_clear_output_deletes_after_confirmation(tk_root, tmp_path, sample_image_path):
    from PIL import Image

    img = Image.open(sample_image_path)
    path = tmp_path / "photo.jpg"
    img.save(path)

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([str(path)])
    tab._reduce_single(1.0)
    out_dir = tmp_path / "resized photo"
    assert (out_dir / "photo.jpg").is_file()

    with patch("app.gui.photo_tab.messagebox.askyesno", return_value=False):
        tab._on_clear_output()
    assert (out_dir / "photo.jpg").is_file()  # cancel -> nothing deleted

    with patch("app.gui.photo_tab.messagebox.askyesno", return_value=True):
        tab._on_clear_output()
    assert not (out_dir / "photo.jpg").is_file()  # confirmed -> deleted

    tab.destroy()


def test_single_photo_warns_when_target_genuinely_unreachable(tk_root, sample_image_path):
    tab = PhotoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([sample_image_path])

    with patch("app.gui.photo_tab.messagebox.showwarning") as mock_warn:
        tab._reduce_single(0.0001)  # ~100 bytes -- unreachable even at the size floor
    mock_warn.assert_called_once()
    assert "Target size not reached" in mock_warn.call_args[0][0]

    tab.destroy()


def test_single_photo_no_warning_when_target_reachable(tk_root, sample_image_path):
    tab = PhotoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([sample_image_path])

    with patch("app.gui.photo_tab.messagebox.showwarning") as mock_warn:
        tab._reduce_single(1.0)
    mock_warn.assert_not_called()

    tab.destroy()


def test_bulk_photo_warns_once_for_all_unreachable_files(tk_root, tmp_path, sample_image_path):
    from PIL import Image

    path_a = tmp_path / "a.jpg"
    path_b = tmp_path / "b.jpg"
    Image.open(sample_image_path).save(path_a)
    Image.open(sample_image_path).save(path_b)

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)

    with patch("app.gui.photo_tab.messagebox.showwarning") as mock_warn:
        tab._bulk_worker([str(path_a), str(path_b)], target_mb=0.0001)
    mock_warn.assert_called_once()  # one combined dialog, not one per file
    msg = mock_warn.call_args[0][1]
    assert "a.jpg" in msg and "b.jpg" in msg

    tab.destroy()


def test_photo_clear_output_resets_loaded_selection(tk_root, tmp_path, sample_image_path):
    from PIL import Image

    img = Image.open(sample_image_path)
    path = tmp_path / "photo.jpg"
    img.save(path)

    tab = PhotoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([str(path)])
    tab._reduce_single(1.0)
    assert tab.selected_paths == [str(path)]

    with patch("app.gui.photo_tab.messagebox.askyesno", return_value=True):
        tab._on_clear_output()

    assert tab.selected_paths == []
    assert tab.pil_image is None
    assert tab.filename_var.get() == "No file chosen"

    tab.destroy()


def test_reduce_video_clear_output_resets_loaded_selection(tk_root, tmp_path, ffmpeg_bin, ffprobe_bin):
    import subprocess

    from app import video as video_mod
    from app.output_paths import get_output_dir

    path = tmp_path / "clip.mp4"
    make_cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=15",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path),
    ]
    subprocess.run(make_cmd, capture_output=True, text=True, timeout=30, check=True)

    tab = ReduceVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([str(path)])
    assert tab.selected_paths == [str(path)]

    # Drive _single_worker directly (not _encode_single, which spawns a real
    # background thread that would race with the synchronous .after() patch
    # -- same reasoning as test_split_tab.py's _ImmediateThread comment).
    out_dir = get_output_dir(str(path), "resized video")
    out_path = out_dir / "clip.mp4"
    info = tab.info
    encode_cmd = video_mod.build_reduce_command(
        tab.ffmpeg, str(path), str(out_path), video_kbps=600, audio_kbps=96,
        has_audio=info.has_audio, source_width=info.display_width, source_height=info.display_height,
    )
    tab._single_worker(encode_cmd, info.duration, out_dir, out_path, "Original", None)
    assert out_path.is_file()

    with patch("app.gui.reduce_tab.messagebox.askyesno", return_value=True):
        tab._on_clear_output()

    assert tab.selected_paths == []
    assert tab.info is None
    assert tab.filename_var.get() == "No file chosen"
    assert not out_path.is_file()

    tab.destroy()


def test_bulk_video_places_each_output_in_its_own_source_folder(tk_root, tmp_path, ffmpeg_bin, ffprobe_bin):
    import subprocess

    folder_a = tmp_path / "vidsA"
    folder_b = tmp_path / "vidsB"
    folder_a.mkdir()
    folder_b.mkdir()
    path_a = folder_a / "clipA.mp4"
    path_b = folder_b / "clipB.mp4"

    for out in (path_a, path_b):
        cmd = [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=15",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr

    tab = ReduceVideoTab(tk_root)
    _make_synchronous(tab)
    tab._load_selection([str(path_a), str(path_b)])
    assert tab.info is None  # bulk mode: no single-video info tracked

    tab._bulk_worker([str(path_a), str(path_b)], target_mb=0.5)

    out_a = folder_a / "resized video" / "clipA.mp4"
    out_b = folder_b / "resized video" / "clipB.mp4"
    assert out_a.is_file()
    assert out_b.is_file()
    assert "2/2 succeeded" in tab.status_var.get()

    tab.destroy()


def test_bulk_video_warns_when_target_unrealistically_small(tk_root, tmp_path, ffmpeg_bin, ffprobe_bin):
    import subprocess

    path = tmp_path / "clip.mp4"
    cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=20:size=1920x1080:rate=15",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)

    tab = ReduceVideoTab(tk_root)
    _make_synchronous(tab)

    # A 20s 1080p clip target of 0.05MB is unrealistically small even at 360p.
    with patch("app.gui.reduce_tab.messagebox.showwarning") as mock_warn:
        tab._bulk_worker([str(path)], target_mb=0.05)
    mock_warn.assert_called_once()
    assert "clip.mp4" in mock_warn.call_args[0][1]

    tab.destroy()
