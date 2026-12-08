"""Two rules: the app never overwrites a file, and Clear removes only
files the app wrote itself."""
import os
from unittest.mock import patch

import pytest

from app import output_paths
from app.output_paths import (
    clear_question,
    count_other_files,
    get_output_dir,
    is_own_file,
    own_files_in_dirs,
    record_output,
    remove_own_files,
    reserve_output_path,
    unique_group_stem,
    unique_path,
)


# --- names ------------------------------------------------------------------

def test_unique_path_adds_2_then_3(tmp_path):
    p = tmp_path / "photo.jpg"
    assert unique_path(p) == p
    p.write_bytes(b"1")
    assert unique_path(p).name == "photo (2).jpg"
    (tmp_path / "photo (2).jpg").write_bytes(b"2")
    assert unique_path(p).name == "photo (3).jpg"
    assert unique_path(p, also_taken=[tmp_path / "photo (3).jpg"]).name == "photo (4).jpg"


def test_reserve_output_path_claims_the_name_at_once(tmp_path):
    a = reserve_output_path(tmp_path, "photo", ".jpg")
    b = reserve_output_path(tmp_path, "photo", ".jpg")
    c = reserve_output_path(tmp_path, "photo", ".jpg")
    assert [a.name, b.name, c.name] == ["photo.jpg", "photo (2).jpg", "photo (3).jpg"]
    assert a.is_file() and b.is_file() and c.is_file()


def test_unique_group_stem_keeps_the_parts_of_one_run_together(tmp_path):
    names = lambda stem: [f"{stem}_part{i}.mp4" for i in (1, 2, 3)]  # noqa: E731
    assert unique_group_stem(tmp_path, "clip", names) == "clip"
    (tmp_path / "clip_part3.mp4").write_bytes(b"x")  # one name of the set is taken
    assert unique_group_stem(tmp_path, "clip", names) == "clip (2)"


# --- the list of own files ------------------------------------------------------

def test_only_recorded_files_count_as_own(tmp_path):
    out_dir = tmp_path / "resized photo"
    out_dir.mkdir()
    mine = out_dir / "a.jpg"
    theirs = out_dir / "holiday.jpg"
    mine.write_bytes(b"made by the app")
    theirs.write_bytes(b"the user's own file")
    record_output(mine)

    assert own_files_in_dirs([out_dir]) == [mine]
    assert count_other_files([out_dir], [mine]) == 1
    assert is_own_file(mine) and not is_own_file(theirs)


def test_remove_own_files_refuses_files_it_did_not_write(tmp_path):
    out_dir = tmp_path / "resized photo"
    out_dir.mkdir()
    mine = out_dir / "a.jpg"
    theirs = out_dir / "holiday.jpg"
    mine.write_bytes(b"1")
    theirs.write_bytes(b"2")
    record_output(mine)

    removed, _recycled = remove_own_files([mine, theirs])  # a caller that asks for too much

    assert removed == 1
    assert not mine.exists()
    assert theirs.read_bytes() == b"2"
    assert own_files_in_dirs([out_dir]) == []  # and the list forgot the removed file


def test_a_file_the_user_changed_later_is_no_longer_ours(tmp_path):
    out_dir = tmp_path / "resized photo"
    out_dir.mkdir()
    f = out_dir / "a.jpg"
    f.write_bytes(b"made by the app")
    record_output(f)
    f.write_bytes(b"the user saved another picture under this name, longer")

    assert own_files_in_dirs([out_dir]) == []
    assert remove_own_files([f]) == (0, False)
    assert f.exists()


def test_list_survives_a_restart_and_a_damaged_file(tmp_path):
    f = tmp_path / "a.jpg"
    f.write_bytes(b"1")
    record_output(f)
    assert output_paths._ledger_file().is_file()  # kept in the settings folder
    assert is_own_file(f)
    output_paths._ledger_file().write_text("not json")
    assert own_files_in_dirs([tmp_path]) == []  # damaged list: nothing is ours, nothing is removed


def test_recycle_bin_is_used_when_there_is_one(tmp_path, monkeypatch):
    f = tmp_path / "a.jpg"
    f.write_bytes(b"1")
    record_output(f)
    binned = []

    def fake_bin(files):
        for x in files:
            binned.append(x.name)
            os.remove(x)
        return True

    monkeypatch.setattr(output_paths, "_send_to_recycle_bin", fake_bin)
    assert remove_own_files([f]) == (1, True)
    assert binned == ["a.jpg"]


def test_without_recycle_bin_the_own_files_are_deleted(tmp_path):
    if os.name == "nt":
        pytest.skip("this is the path for systems without the Windows Recycle Bin")
    f = tmp_path / "a.jpg"
    f.write_bytes(b"1")
    record_output(f)
    assert output_paths._send_to_recycle_bin([f]) is False  # guarded: no Windows call here
    assert remove_own_files([f]) == (1, False)
    assert not f.exists()


def test_question_says_what_and_how_many(monkeypatch):
    monkeypatch.setattr(output_paths, "recycle_bin_available", lambda: True)
    text = clear_question(3, 'the folder "resized photo"', 2)
    assert 'Move 3 files that this app made in the folder "resized photo" to the Recycle Bin?' in text
    assert "2 other files in the folder will stay" in text
    assert "undone" not in text
    assert clear_question(1, 'the folder "x"', 0).startswith("Move 1 file that this app made")

    monkeypatch.setattr(output_paths, "recycle_bin_available", lambda: False)
    text = clear_question(1, 'the folder "resized photo"', 0)
    assert "Remove 1 file that this app made" in text and "deleted for good" in text
    assert "Recycle Bin" not in text


# --- through the real tabs ----------------------------------------------------

pytest.importorskip("tkinterdnd2")
from tkinterdnd2 import TkinterDnD  # noqa: E402


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


def test_photo_png_and_jpg_of_the_same_name_do_not_collide(tk_root, tmp_path, background_inline):
    from PIL import Image
    from app.gui.photo_tab import PhotoTab

    # Both are over the size asked for, so both are made again as JPEG
    # (a photo already under the size is copied in its own format).
    import random
    rnd = random.Random(1)
    red = Image.new("RGB", (300, 200))
    red.putdata([(200 + rnd.randrange(50), rnd.randrange(60), rnd.randrange(60)) for _ in range(300 * 200)])
    blue = Image.new("RGB", (300, 200))
    blue.putdata([(rnd.randrange(60), rnd.randrange(60), 200 + rnd.randrange(50)) for _ in range(300 * 200)])
    red.save(tmp_path / "photo.png")
    blue.save(tmp_path / "photo.jpg", quality=95)
    target_mb = 0.02
    assert min((tmp_path / n).stat().st_size for n in ("photo.png", "photo.jpg")) > target_mb * 1024 * 1024

    tab = PhotoTab(tk_root)
    tab._bulk_worker([str(tmp_path / "photo.png"), str(tmp_path / "photo.jpg")], target_mb=target_mb)

    out_dir = tmp_path / "resized photo"
    assert sorted(f.name for f in out_dir.iterdir()) == ["photo (2).jpg", "photo.jpg"]
    red = Image.open(out_dir / "photo.jpg").convert("RGB").getpixel((10, 10))
    blue = Image.open(out_dir / "photo (2).jpg").convert("RGB").getpixel((10, 10))
    assert red[0] > 150 and blue[2] > 150  # both results are there, each from its own source
    tab.destroy()


def test_single_photo_second_run_keeps_the_first(tk_root, tmp_path, sample_image_path, background_inline):
    from app.gui.photo_tab import PhotoTab

    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    tab._reduce_single(1.0)
    first = (tmp_path / "resized photo" / "sample.jpg").read_bytes()
    tab._reduce_single(0.1)
    out_dir = tmp_path / "resized photo"
    assert sorted(f.name for f in out_dir.iterdir()) == ["sample (2).jpg", "sample.jpg"]
    assert (out_dir / "sample.jpg").read_bytes() == first
    assert "sample (2).jpg" in tab.status_var.get()
    tab.destroy()


def test_video_second_run_keeps_the_first(tk_root, tmp_path, sample_video_short_path, background_inline):
    from app.gui.reduce_tab import ReduceVideoTab

    tab = ReduceVideoTab(tk_root)
    tab._load_selection([sample_video_short_path])
    with patch("app.gui.reduce_tab.messagebox.showwarning"):
        tab._encode_single(1.0)
        first = (tmp_path / "resized video" / "sample_short.mp4").read_bytes()
        tab._encode_single(0.5)
    out_dir = tmp_path / "resized video"
    assert sorted(f.name for f in out_dir.iterdir()) == ["sample_short (2).mp4", "sample_short.mp4"]
    assert (out_dir / "sample_short.mp4").read_bytes() == first
    tab.destroy()


def test_clear_leaves_the_users_own_files_and_says_how_many(tk_root, tmp_path, sample_image_path,
                                                             background_inline):
    from app.gui.photo_tab import PhotoTab

    out_dir = get_output_dir(sample_image_path, "resized photo")
    own_photo = out_dir / "my own picture.jpg"
    own_photo.write_bytes(b"the user put this here")

    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    tab._reduce_single(1.0)
    tab._reduce_single(0.5)
    assert len(list(out_dir.iterdir())) == 3

    with patch("app.gui.widgets.messagebox.askyesno", return_value=True) as ask:
        tab._on_clear_output()

    question = ask.call_args[0][1]
    assert "2 files that this app made" in question
    assert "1 other file in the folder will stay" in question
    assert "can't be undone" not in question and "cannot be undone" not in question
    assert [f.name for f in out_dir.iterdir()] == ["my own picture.jpg"]
    assert own_photo.read_bytes() == b"the user put this here"
    tab.destroy()


def test_clear_with_only_foreign_files_removes_nothing(tk_root, tmp_path, sample_image_path, background_inline):
    from app.gui.photo_tab import PhotoTab

    out_dir = get_output_dir(sample_image_path, "resized photo")
    (out_dir / "not ours.jpg").write_bytes(b"x")
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    with patch("app.gui.widgets.messagebox.askyesno") as ask, \
            patch("app.gui.widgets.messagebox.showinfo") as info:
        tab._on_clear_output()
    ask.assert_not_called()
    assert "no files" in info.call_args[0][1]
    assert (out_dir / "not ours.jpg").is_file()
    assert tab.selected_paths == [sample_image_path]  # nothing was reset either
    tab.destroy()


def test_split_clear_removes_only_its_own_parts(tk_root, tmp_path, sample_video_short_path, background_inline):
    from app.gui.split_tab import SplitVideoTab

    out_dir = get_output_dir(sample_video_short_path, "split video")
    (out_dir / "keep me.mp4").write_bytes(b"x")
    tab = SplitVideoTab(tk_root)
    tab._load_video(sample_video_short_path)
    tab.num_parts_var.set("2")
    tab._on_split()
    assert len(list(out_dir.iterdir())) == 3
    with patch("app.gui.widgets.messagebox.askyesno", return_value=True):
        tab._on_clear_output()
    assert [f.name for f in out_dir.iterdir()] == ["keep me.mp4"]
    tab.destroy()
