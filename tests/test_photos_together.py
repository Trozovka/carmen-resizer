"""All photos together under one size (Pro): "these 12 photos, 5 MB in
all". The size is shared by need: small photos stay as they are and
leave room for the others. Made-up photos, made in the test."""
import random
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from app import license as license_mod
from app.imaging import reduce_together

MB = 1024 * 1024

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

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


def _photo(path: Path, size, seed: int) -> Path:
    """A photo that does not compress away: noise over a gradient."""
    rnd = random.Random(seed)
    w, h = size
    img = Image.new("RGB", size)
    img.putdata([((x * 255 // w + rnd.randrange(60)) % 256, (y * 255 // h + rnd.randrange(60)) % 256,
                  rnd.randrange(256)) for y in range(h) for x in range(w)])
    img.save(path, quality=95)
    return path


# --- the sharing itself ---------------------------------------------------------

def test_the_size_is_shared_by_need_not_equally(tmp_path):
    files = {"small.jpg": 100_000, "big1.jpg": 3 * MB, "big2.jpg": 3 * MB}
    paths = []
    for name, size in files.items():
        (tmp_path / name).write_bytes(b"x" * size)
        paths.append(str(tmp_path / name))
    shares = {}

    def reduce_one(path, share_mb):
        shares[Path(path).name] = share_mb
        return {"size_mb": min(Path(path).stat().st_size / MB, share_mb)}

    done = reduce_together(paths, 2.0, reduce_one)
    assert [Path(p).name for p, _ in done] == list(files)     # the order of the choice is kept
    assert shares["small.jpg"] == pytest.approx(2 / 3)         # the smallest goes first
    # what the small photo did not use goes to the big ones
    room = (2 * MB - 100_000) / MB
    assert shares["big1.jpg"] == pytest.approx(room / 2)
    assert sum(r["size_mb"] for _, r in done) <= 2.0


def test_a_photo_that_fails_leaves_its_share_to_the_others(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"x" * 5 * MB)
    shares = []

    def reduce_one(path, share_mb):
        shares.append(share_mb)
        if path == str(a):
            raise ValueError("cannot be read")
        return {"size_mb": share_mb}

    done = reduce_together([str(a), str(b)], 4.0, reduce_one)
    assert isinstance(done[0][1], ValueError)
    assert shares == [2.0, 4.0]


# --- through the Resize Photo tab -------------------------------------------------

def _set_of_photos(tmp_path):
    small = _photo(tmp_path / "small.jpg", (120, 90), 1)
    bigs = [_photo(tmp_path / f"hold{i}.jpg", (1000, 750), 10 + i) for i in range(4)]
    return small, bigs


def test_all_photos_together_stay_under_the_size_and_a_small_one_is_left_as_it_is(tk_root, tmp_path):
    from app.gui.photo_tab import PhotoTab
    small, bigs = _set_of_photos(tmp_path)
    paths = [str(p) for p in bigs[:2] + [small] + bigs[2:]]
    before = sum(Path(p).stat().st_size for p in paths)
    limit_mb = 0.8
    assert before > 2 * limit_mb * MB  # the set really needs making smaller

    tab = PhotoTab(tk_root)
    tab._load_selection(paths)
    assert tab.together_check.winfo_manager() == "pack"   # shown with many photos
    tab.together_var.set(True)
    tab.target_mb_var.set(str(limit_mb))
    tab._on_reduce()

    out_dir = tmp_path / "resized photo"
    outs = sorted(out_dir.iterdir())
    assert len(outs) == 5
    total = sum(f.stat().st_size for f in outs)
    assert total <= limit_mb * MB
    assert total > 0.6 * limit_mb * MB                     # the room is used, not wasted
    assert (out_dir / "small.jpg").read_bytes() == small.read_bytes()  # left as it is
    status = tab.status_var.get()
    assert "All together:" in status and f"of {limit_mb:g} MB" in status
    tab.destroy()


def test_a_size_that_cannot_be_reached_is_said(tk_root, tmp_path):
    from app.gui.photo_tab import PhotoTab
    _, bigs = _set_of_photos(tmp_path)
    tab = PhotoTab(tk_root)
    tab._load_selection([str(p) for p in bigs[:3]])
    tab.together_var.set(True)
    tab.target_mb_var.set("0.001")
    with patch("app.gui.photo_tab.messagebox.showwarning") as warn:
        tab._on_reduce()
    title, text = warn.call_args[0]
    assert title == "Size not reached"
    assert "Together the 3 photos are" in text and "over 0.001 MB" in text and "fewer photos" in text
    tab.destroy()


def test_without_the_tick_each_photo_gets_the_size_on_its_own(tk_root, tmp_path):
    from app.gui.photo_tab import PhotoTab
    _, bigs = _set_of_photos(tmp_path)
    tab = PhotoTab(tk_root)
    tab._load_selection([str(p) for p in bigs[:2]])
    tab.target_mb_var.set("0.3")
    tab._on_reduce()
    outs = list((tmp_path / "resized photo").iterdir())
    assert sum(f.stat().st_size for f in outs) > 0.3 * MB   # 0.3 MB for each, not for both
    assert "All together" not in tab.status_var.get()
    tab.destroy()


def test_one_photo_has_no_tick(tk_root, tmp_path):
    from app.gui.photo_tab import PhotoTab
    small, _ = _set_of_photos(tmp_path)
    tab = PhotoTab(tk_root)
    tab._load_selection([str(small)])
    assert tab.together_check.winfo_manager() == ""
    tab.destroy()


def test_together_is_pro(tk_root, tmp_path, monkeypatch):
    """The free version cannot choose many photos; should the tick be set
    all the same, the Pro gate stops it before anything is written."""
    from app.gui import dialogs
    from app.gui.photo_tab import PhotoTab
    asked = []
    monkeypatch.setattr(dialogs, "ProNeededDialog", lambda parent, what, on_changed=None: asked.append(what))
    _, bigs = _set_of_photos(tmp_path)
    tab = PhotoTab(tk_root)
    tab._load_selection([str(p) for p in bigs[:2]])
    monkeypatch.setattr(license_mod, "trial_days_left", lambda now=None: 0)
    tab.together_var.set(True)
    tab._on_reduce()
    assert asked == ["All photos together under one size"]
    assert not (tmp_path / "resized photo").exists() or not list((tmp_path / "resized photo").iterdir())
    tab.destroy()
