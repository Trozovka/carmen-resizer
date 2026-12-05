import pytest

pytest.importorskip("tkinterdnd2")

import tkinter as tk  # noqa: E402

from app.gui.trim_bar import TrimBar  # noqa: E402


@pytest.fixture
def tk_root():
    try:
        root = tk.Tk()
    except Exception as e:
        pytest.skip(f"No usable display in this environment: {e}")
    yield root
    root.destroy()


def test_initial_range_is_full_duration(tk_root):
    bar = TrimBar(tk_root, width=560, height=48)
    bar.pack()
    tk_root.update()
    bar.set_duration(42.0)
    tk_root.update()
    assert bar.get_trim_range() == (0.0, 42.0)
    assert bar.is_full_range()


def test_dragging_left_handle_trims_from_start(tk_root):
    bar = TrimBar(tk_root, width=560, height=48)
    bar.pack()
    tk_root.update()
    bar.set_duration(100.0)
    tk_root.update()

    bar.event_generate("<ButtonPress-1>", x=14, y=24, warp=True); tk_root.update()
    bar.event_generate("<B1-Motion>", x=150, y=24, warp=True); tk_root.update()
    bar.event_generate("<ButtonRelease-1>", x=150, y=24, warp=True); tk_root.update()

    start, end = bar.get_trim_range()
    assert start > 0
    assert end == 100.0
    assert not bar.is_full_range()


def test_dragging_right_handle_trims_from_end(tk_root):
    bar = TrimBar(tk_root, width=560, height=48)
    bar.pack()
    tk_root.update()
    bar.set_duration(100.0)
    tk_root.update()

    rx = bar._frac_to_x(1.0)
    bar.event_generate("<ButtonPress-1>", x=int(rx), y=24, warp=True); tk_root.update()
    bar.event_generate("<B1-Motion>", x=int(rx) - 150, y=24, warp=True); tk_root.update()
    bar.event_generate("<ButtonRelease-1>", x=int(rx) - 150, y=24, warp=True); tk_root.update()

    start, end = bar.get_trim_range()
    assert start == 0.0
    assert end < 100.0


def test_handles_cannot_cross(tk_root):
    bar = TrimBar(tk_root, width=560, height=48)
    bar.pack()
    tk_root.update()
    bar.set_duration(100.0)
    tk_root.update()

    lx = bar._frac_to_x(bar.left_frac)
    rx = bar._frac_to_x(bar.right_frac)
    bar.event_generate("<ButtonPress-1>", x=int(lx), y=24, warp=True); tk_root.update()
    bar.event_generate("<B1-Motion>", x=int(rx) + 100, y=24, warp=True); tk_root.update()
    bar.event_generate("<ButtonRelease-1>", x=int(rx) + 100, y=24, warp=True); tk_root.update()

    start, end = bar.get_trim_range()
    assert start < end


def test_reset_restores_full_range_and_fires_callback(tk_root):
    calls = []
    bar = TrimBar(tk_root, width=560, height=48, on_change=lambda s, e, h: calls.append((s, e, h)))
    bar.pack()
    tk_root.update()
    bar.set_duration(50.0)
    tk_root.update()

    bar.event_generate("<ButtonPress-1>", x=14, y=24, warp=True); tk_root.update()
    bar.event_generate("<B1-Motion>", x=100, y=24, warp=True); tk_root.update()
    bar.event_generate("<ButtonRelease-1>", x=100, y=24, warp=True); tk_root.update()
    assert not bar.is_full_range()

    bar.reset()
    assert bar.get_trim_range() == (0.0, 50.0)
    assert bar.is_full_range()
    assert calls[-1] == (0.0, 50.0, "left")


def test_on_change_callback_fires_during_drag(tk_root):
    calls = []
    bar = TrimBar(tk_root, width=560, height=48, on_change=lambda s, e, h: calls.append((s, e, h)))
    bar.pack()
    tk_root.update()
    bar.set_duration(20.0)
    tk_root.update()

    bar.event_generate("<ButtonPress-1>", x=14, y=24, warp=True); tk_root.update()
    bar.event_generate("<B1-Motion>", x=100, y=24, warp=True); tk_root.update()
    bar.event_generate("<ButtonRelease-1>", x=100, y=24, warp=True); tk_root.update()

    assert len(calls) >= 1
    assert calls[-1][0] > 0
