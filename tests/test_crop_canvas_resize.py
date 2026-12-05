"""
Drives a real CropCanvas to verify it actually re-renders at whatever
size it's given (item 3: preview grows with the window) rather than
staying pinned to its construction-time size, and that crop coordinate
mapping stays correct after a resize (accounting for the centering
offset introduced by scale-to-fit + letterbox).

Uses a real, VISIBLE (not withdrawn) Tk window -- synthetic mouse events
with warp=True need a mapped window to actually get delivered.
"""
import pytest

pytest.importorskip("tkinterdnd2")

import tkinter as tk  # noqa: E402

from app.gui.crop_canvas import CropCanvas  # noqa: E402


@pytest.fixture
def tk_root():
    try:
        root = tk.Tk()
    except Exception as e:
        pytest.skip(f"No usable display in this environment: {e}")
    yield root
    root.destroy()


def test_canvas_rerenders_at_new_size_on_configure(tk_root, sample_image_path):
    from app.imaging import load_image

    canvas = CropCanvas(tk_root, min_width=200, min_height=150)
    canvas.pack(fill="both", expand=True)
    tk_root.geometry("300x220")
    tk_root.update()

    img = load_image(sample_image_path)  # 1600x1200
    canvas.set_image(img)
    tk_root.update()
    scale_before = canvas.scale

    # Simulate the window (and therefore the canvas, packed fill+expand)
    # growing, as it would on maximize.
    tk_root.geometry("900x700")
    canvas.config(width=880, height=650)
    tk_root.update()

    scale_after = canvas.scale
    assert scale_after > scale_before, (
        f"canvas did not re-render larger after growing: {scale_before} -> {scale_after}"
    )


def test_crop_coordinates_correct_after_resize_with_centering_offset(tk_root, sample_image_path):
    from app.imaging import load_image

    canvas = CropCanvas(tk_root, min_width=200, min_height=150)
    canvas.pack(fill="both", expand=True)
    tk_root.geometry("900x700")
    canvas.config(width=880, height=650)
    tk_root.update()

    img = load_image(sample_image_path)  # 1600x1200, 4:3 -- will letterbox in a wider box
    canvas.set_image(img)
    tk_root.update()

    assert canvas.offset_x >= 0 and canvas.offset_y >= 0

    # Drag a rectangle that starts exactly at the image's own top-left
    # corner (i.e. at the canvas's centering offset) and confirm it maps
    # back to real pixel (0, 0)-ish, not offset by the letterbox margin.
    x0, y0 = canvas.offset_x, canvas.offset_y
    x1, y1 = canvas.offset_x + 100, canvas.offset_y + 80

    canvas.event_generate("<ButtonPress-1>", x=x0, y=y0, warp=True); tk_root.update()
    canvas.event_generate("<B1-Motion>", x=x1, y=y1, warp=True); tk_root.update()
    canvas.event_generate("<ButtonRelease-1>", x=x1, y=y1, warp=True); tk_root.update()

    box = canvas.get_crop_box_real_pixels()
    assert box is not None
    left, top, right, bottom = box
    assert left <= 3 and top <= 3, f"expected crop to start near real (0,0), got {box}"
    assert right > left and bottom > top


def test_canvas_still_works_fixed_size_when_not_packed_with_expand(tk_root, sample_image_path):
    # Split tab's usage: no fill/expand, so it should just stay at its
    # constructed size and behave exactly as before this change.
    from app.imaging import load_image

    canvas = CropCanvas(tk_root, min_width=300, min_height=200)
    canvas.pack()  # no fill/expand
    tk_root.update()

    img = load_image(sample_image_path)
    canvas.set_image(img)
    tk_root.update()
    scale1 = canvas.scale

    tk_root.geometry("900x700")
    tk_root.update()
    scale2 = canvas.scale

    assert scale1 == scale2, "canvas without fill/expand should not grow when the window grows"
