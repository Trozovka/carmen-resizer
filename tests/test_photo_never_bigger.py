"""A photo never comes out bigger than it went in. A photo that is
already under the size is copied as it is, in its own format."""
import gc
import random
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image, ImageDraw
from tkinterdnd2 import TkinterDnD

from app.imaging import COPIED, KEPT, UnsupportedImageError, cannot_read_message, load_image, reduce_photo

MB = 1024 * 1024


def _drawing_png(path, size=(900, 600)):
    """A small PNG as a screen picture is: flat areas and lines. As a
    JPEG of quality 90 it is several times bigger."""
    img = Image.new("RGB", size, (245, 245, 240))
    d = ImageDraw.Draw(img)
    for i in range(0, size[0], 30):
        d.line((i, 0, size[0] - i, size[1]), fill=(0, 90, 80), width=1)
    d.rectangle((50, 50, 400, 200), outline=(200, 60, 40), width=3)
    img.save(path, optimize=True)
    return path


def _noisy_jpeg(path, size=(1200, 900), quality=95):
    rnd = random.Random(7)
    img = Image.new("RGB", size)
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(size[0] * size[1])])
    img.save(path, quality=quality)
    return path


def _reserve_in(folder):
    folder.mkdir(exist_ok=True)
    return lambda suffix: folder / f"out{suffix}"


def test_the_fault_itself_a_small_png_as_jpeg_is_bigger(tmp_path):
    """Why the rule is needed: this is what the program did before."""
    from app.imaging import _encode_jpeg
    path = _drawing_png(tmp_path / "small.png")
    assert len(_encode_jpeg(load_image(str(path)), 90)) > path.stat().st_size


def test_already_under_the_size_is_a_plain_copy_in_its_own_format(tmp_path):
    path = _drawing_png(tmp_path / "small.png")
    before = path.read_bytes()
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=1)
    assert result["how"] == COPIED and result["hit_target"]
    assert result["path"].name == "out.png"
    assert result["path"].read_bytes() == before
    assert (result["width"], result["height"]) == (900, 600)
    assert path.read_bytes() == before                      # the input is not touched


def test_copy_keeps_the_spelling_of_the_ending_and_the_exif(tmp_path):
    img = Image.new("RGB", (300, 200), (10, 120, 200))
    exif = Image.Exif()
    exif[0x0112] = 6                                        # turned by the camera
    path = tmp_path / "IMG_0001.JPG"
    img.save(path, format="JPEG", exif=exif)
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=1)
    assert result["how"] == COPIED and result["path"].name == "out.JPG"
    assert result["path"].read_bytes() == path.read_bytes()
    assert Image.open(result["path"]).getexif()[0x0112] == 6
    assert (result["width"], result["height"]) == (200, 300)   # as it is shown: upright


def test_over_the_size_is_made_smaller_as_jpeg(tmp_path):
    path = _noisy_jpeg(tmp_path / "big.jpg")
    size = path.stat().st_size
    assert size > 0.3 * MB
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=0.3)
    assert result["how"] == "" and result["hit_target"]
    assert result["path"].name == "out.jpg"
    assert result["path"].stat().st_size <= 0.3 * MB < size


def test_a_turned_photo_over_the_size_comes_out_upright(tmp_path):
    rnd = random.Random(3)
    img = Image.new("RGB", (800, 500))
    img.putdata([(rnd.randrange(256),) * 3 for _ in range(800 * 500)])
    exif = Image.Exif()
    exif[0x0112] = 6
    path = tmp_path / "turned.jpg"
    img.save(path, quality=95, exif=exif)
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=0.05)
    made = Image.open(result["path"])
    assert made.width < made.height and 0x0112 not in made.getexif()
    assert result["path"].stat().st_size < path.stat().st_size


def test_when_the_jpeg_is_not_smaller_the_input_bytes_are_kept(tmp_path, monkeypatch):
    from app import imaging
    path = _drawing_png(tmp_path / "small.png")
    size = path.stat().st_size
    # asked: half of what it is. Stand-in: every JPEG comes out bigger than the file.
    monkeypatch.setattr(imaging, "_encode_jpeg", lambda img, quality, exif=None: b"x" * (size + 10))
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=size / 2 / MB)
    assert result["how"] == KEPT and not result["hit_target"]
    assert result["path"].name == "out.png" and result["path"].read_bytes() == path.read_bytes()


@pytest.mark.parametrize("target_mb", [5, 1, 0.2, 0.05, 0.01, 0.002, 0.0003])
@pytest.mark.parametrize("kind", ["png", "jpg", "png-photo"])
def test_no_result_is_ever_bigger_than_its_input(tmp_path, kind, target_mb):
    if kind == "png":
        path = _drawing_png(tmp_path / "in.png")
    elif kind == "jpg":
        path = _noisy_jpeg(tmp_path / "in.jpg", size=(400, 300), quality=60)
    else:
        path = tmp_path / "in.png"
        Image.open(_noisy_jpeg(tmp_path / "n.jpg", size=(400, 300))).save(path)
    before = path.read_bytes()
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=target_mb)
    out = result["path"]
    assert out != path and path.read_bytes() == before
    assert out.stat().st_size <= len(before)
    assert result["size_mb"] == out.stat().st_size / MB
    assert result["hit_target"] == (out.stat().st_size <= target_mb * MB)
    Image.open(out).load()                                  # a real picture in every case


def test_a_cropped_photo_is_not_copied_and_still_not_bigger(tmp_path):
    path = _drawing_png(tmp_path / "small.png")
    img = load_image(str(path)).crop((0, 0, 880, 590))
    result = reduce_photo(str(path), img, _reserve_in(tmp_path / "o"), target_mb=1, changed=True)
    assert result["how"] == ""
    assert (result["width"], result["height"]) == (880, 590)   # the crop is in the result
    assert result["path"].stat().st_size <= path.stat().st_size
    assert result["path"].suffix == ".png"                      # a PNG stays a PNG when that is small enough

    low = tmp_path / "low.jpg"
    Image.open(_noisy_jpeg(tmp_path / "n.jpg", size=(600, 400))).save(low, quality=30)
    img = load_image(str(low)).crop((0, 0, 590, 395))
    result = reduce_photo(str(low), img, _reserve_in(tmp_path / "o2"), target_mb=1, changed=True)
    assert (result["width"], result["height"]) == (590, 395)
    assert result["path"].stat().st_size <= low.stat().st_size  # quality 90 would have been bigger


def test_longest_side_in_pixels_is_a_change_too(tmp_path):
    path = _drawing_png(tmp_path / "small.png")
    result = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o"), target_mb=1,
                          max_dimension=300)
    assert result["how"] == "" and max(result["width"], result["height"]) == 300
    same = reduce_photo(str(path), load_image(str(path)), _reserve_in(tmp_path / "o3"), target_mb=1,
                        max_dimension=5000)
    assert same["how"] == COPIED                             # nothing to change: a copy


def test_message_for_a_file_that_cannot_be_read(tmp_path, invalid_image_path):
    with pytest.raises(UnsupportedImageError) as e:
        load_image(invalid_image_path)
    assert str(e.value) == "'not_an_image.jpg' cannot be read as a photo. This program reads JPG and PNG photos."
    heic = tmp_path / "IMG_2040.HEIC"
    heic.write_bytes(b"\x00\x00\x00\x18ftypheic not really")
    with pytest.raises(UnsupportedImageError) as e:
        load_image(str(heic))
    assert "HEIC" in str(e.value) and "Save it as JPG first" in str(e.value)
    assert "HEIC" in cannot_read_message("C:/x/photo.heif")


# --- through the Photo tab ------------------------------------------------------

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
    from app.gui.photo_tab import PhotoTab
    t = PhotoTab(tk_root)
    yield t
    t.destroy()
    del t
    gc.collect()   # here, on the window's own thread; not later on some worker thread


def test_tab_one_small_photo_is_copied_and_said_so(tab, tmp_path):
    path = _drawing_png(tmp_path / "plan.png")
    tab._load_selection([str(path)])
    tab.target_mb_var.set("1")
    with patch("app.gui.photo_tab.messagebox.showwarning") as warn:
        tab._on_reduce()
    warn.assert_not_called()
    out = tmp_path / "resized photo" / "plan.png"
    assert out.read_bytes() == path.read_bytes()
    assert sorted(f.name for f in out.parent.iterdir()) == ["plan.png"]
    lines = tab.status_var.get().split("\n")
    assert lines[0] == "Already small enough: copied as it is, without the GPS position."
    assert lines[1] == "resized photo/plan.png"
    from app.gui.widgets import size_text
    assert lines[2] == f"{size_text(path.stat().st_size / MB)}, 900 x 600 px"
    assert lines[2].endswith("KB, 900 x 600 px")  # under 1 MB: in KB, never "0.01 MB"


def test_tab_second_copy_never_overwrites(tab, tmp_path):
    path = _drawing_png(tmp_path / "plan.png")
    tab._load_selection([str(path)])
    tab._on_reduce()
    tab._on_reduce()
    assert sorted(f.name for f in (tmp_path / "resized photo").iterdir()) == ["plan (2).png", "plan.png"]
    assert path.read_bytes() == (tmp_path / "resized photo" / "plan (2).png").read_bytes()


def test_tab_a_copy_is_in_the_list_of_own_files_so_clear_can_remove_it(tab, tmp_path):
    from app import output_paths
    path = _drawing_png(tmp_path / "plan.png")
    tab._load_selection([str(path)])
    tab._on_reduce()
    assert output_paths.is_own_file(tmp_path / "resized photo" / "plan.png")
    assert not output_paths.is_own_file(path)               # the original is never in that list


def test_tab_a_cropped_small_photo_is_saved_cropped(tab, tmp_path):
    path = _drawing_png(tmp_path / "plan.png")
    tab._load_selection([str(path)])
    tab.pil_image = tab.original_pil_image.crop((0, 0, 500, 400))
    tab._on_reduce()
    assert tab.status_var.get().startswith("Saved: resized photo/plan.")
    assert len(tab.status_var.get().split("\n")) == 2
    made = [f for f in (tmp_path / "resized photo").iterdir()]
    assert len(made) == 1 and Image.open(made[0]).size == (500, 400)
    assert made[0].stat().st_size <= path.stat().st_size


def test_tab_many_photos_small_ones_copied_big_ones_reduced_none_bigger(tab, tmp_path):
    small = [_drawing_png(tmp_path / f"small {n}.png", size=(600 + 20 * n, 400)) for n in range(4)]
    big = _noisy_jpeg(tmp_path / "big.jpg")
    done = {}
    with patch.object(tab, "_on_bulk_done", lambda results, missed, mb: done.update(r=results, m=missed)):
        tab._bulk_worker([str(p) for p in small] + [str(big)], target_mb=0.3)
        tab.update()
    out = tmp_path / "resized photo"
    assert sorted(f.name for f in out.iterdir()) == ["big.jpg"] + [f"small {n}.png" for n in range(4)]
    for p in small:
        assert (out / p.name).read_bytes() == p.read_bytes()
    assert (out / "big.jpg").stat().st_size <= 0.3 * MB < big.stat().st_size
    details = {name: detail for name, ok, detail in done["r"] if ok}
    assert len(details) == 5 and done["m"] == []
    assert details["small 0.png"].endswith("KB, copied as it is")
    assert "copied" not in details["big.jpg"]


def test_tab_message_for_a_file_that_cannot_be_read(tab, invalid_image_path):
    with patch("app.gui.photo_tab.messagebox.showerror") as box:
        tab._load_selection([invalid_image_path])
    box.assert_called_once()
    assert box.call_args[0][0] == "This file cannot be opened"
    assert "This program reads JPG and PNG photos." in box.call_args[0][1]


# --- the fence: no box of any kind can wait on the screen ------------------------

def test_no_dialog_can_open_during_tests(tk_root):
    from tkinter import filedialog, messagebox
    import tkinter.messagebox as real
    for call in (lambda: real.Message(tk_root, message="x").show(),
                 lambda: filedialog.Open(tk_root).show(),
                 lambda: filedialog.askopenfilenames(parent=tk_root),
                 lambda: messagebox.showerror("t", "m")):
        with pytest.raises(AssertionError):
            call()


def _clear_png(path, size=(600, 400)):
    """A PNG with a clear (see-through) half and noise, so it needs a JPG to get small."""
    import random
    rnd = random.Random(4)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    px = img.load()
    for y in range(size[1]):
        for x in range(size[0] // 2):
            px[x, y] = (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256), 255)
    img.save(path)
    return path


def test_clear_png_that_becomes_jpg_on_white_is_said(tk_root, tmp_path, background_inline):
    from app.gui.photo_tab import PhotoTab
    path = _clear_png(tmp_path / "logo.png")
    tab = PhotoTab(tk_root)
    tab._load_selection([str(path)])
    tab._reduce_single(0.05)
    assert "clear parts of the picture are white now: a JPG" in tab.status_var.get()
    tab._bulk_worker([str(path)], 0.05)
    assert "clear parts now white" in tab.status_var.get()
    # A PNG without clear parts gets no such line.
    plain = tmp_path / "plain.png"
    Image.open(path).convert("RGB").save(plain)
    tab._load_selection([str(plain)])
    tab._reduce_single(0.05)
    assert "white" not in tab.status_var.get()
    tab.destroy()
