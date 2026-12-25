"""After a crop the line at the top and the line of what the video will
be show the new picture size, not the old one."""
from unittest.mock import patch

import pytest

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


def test_photo_top_line_shows_the_cropped_size(tk_root, sample_image_path):
    from app.gui.photo_tab import PhotoTab
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    assert "1600 x 1200 px" in tab.filename_var.get()
    with patch.object(tab.canvas, "get_crop_box_real_pixels", return_value=(100, 100, 900, 700)):
        tab._on_crop()
    assert "800 x 600 px, cropped" in tab.filename_var.get()
    tab._on_clear_crop()
    assert tab.filename_var.get().endswith("1600 x 1200 px")
    tab.destroy()


def test_video_top_line_and_forecast_show_the_cropped_size(tk_root, sample_video_path):
    from app.gui.reduce_tab import ReduceVideoTab
    tab = ReduceVideoTab(tk_root)
    tab._load_selection([sample_video_path])
    assert "1280 x 720," in tab.filename_var.get()
    assert "1280 x 720" in tab.status_var.get()
    with patch.object(tab.canvas, "get_crop_box_real_pixels", return_value=(0, 0, 640, 360)):
        tab._on_crop()
    assert "640 x 360, cropped" in tab.filename_var.get()
    assert "640 x 360" in tab.status_var.get() and "1280" not in tab.status_var.get()
    tab._on_clear_crop()
    assert "1280 x 720," in tab.filename_var.get() and "1280 x 720" in tab.status_var.get()
    tab.destroy()


def test_split_top_line_shows_the_cropped_size(tk_root, sample_video_path):
    from app.gui.split_tab import SplitVideoTab
    tab = SplitVideoTab(tk_root)
    tab._load_video(sample_video_path)
    with patch.object(tab.canvas, "get_crop_box_real_pixels", return_value=(0, 0, 640, 360)):
        tab._on_crop()
    assert "640 x 360, cropped" in tab.filename_var.get()
    tab.destroy()
