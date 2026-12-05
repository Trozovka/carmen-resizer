"""
Regression: dragging the trim handles must update the preview. Checks that
different trim positions show different frame content.

`.after()` is monkeypatched to call immediately so the debounced
scrub-preview update runs synchronously and deterministically.
"""
import subprocess

import pytest

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

from app.gui.reduce_tab import ReduceVideoTab  # noqa: E402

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


@pytest.fixture
def visually_varying_video(ffmpeg_bin, tmp_path):
    """testsrc's own pattern (scrolling gradient bars, moving elements)
    already genuinely differs frame to frame, so two frames grabbed at
    different timestamps can be verified as actually different images --
    not just theoretically different -- without needing a text overlay
    filter (drawtext isn't compiled into this static ffmpeg build)."""
    out = tmp_path / "clock.mp4"
    cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi",
        "-i", "testsrc=size=640x360:rate=10",
        "-t", "20",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return str(out)


def test_dragging_trim_handle_updates_preview_to_a_different_frame(tk_root, visually_varying_video):
    tab = ReduceVideoTab(tk_root)
    _make_synchronous(tab)

    tab.selected_paths = [visually_varying_video]
    from app import video as video_mod
    tab.info = video_mod.probe(tab.ffprobe, visually_varying_video)
    tab.trim_bar.set_duration(tab.info.duration)

    tab._scrub_preview_to(0.5)
    frame_near_start = tab.canvas.image.copy()

    tab._scrub_preview_to(15.0)
    frame_near_end = tab.canvas.image.copy()

    assert frame_near_start.tobytes() != frame_near_end.tobytes(), (
        "preview did not actually change between two very different trim positions"
    )

    tab.destroy()


def test_dragging_left_handle_fires_debounced_scrub_to_start_position(tk_root, visually_varying_video):
    # event_generate(warp=True) needs a mapped/visible window to actually
    # deliver synthetic mouse events -- tk_root is withdrawn for the
    # other (headless, no-mouse-events) tests in this module, so briefly
    # deiconify just for this one.
    tk_root.deiconify()
    try:
        tab = ReduceVideoTab(tk_root)
        tab.pack()
        _make_synchronous(tab)

        from app import video as video_mod
        tab.selected_paths = [visually_varying_video]
        tab.info = video_mod.probe(tab.ffprobe, visually_varying_video)
        tab.trim_bar.set_duration(tab.info.duration)
        tab.trim_frame.pack()  # normally done by _load_selection(), bypassed here
        tk_root.update()

        bar = tab.trim_bar
        lx = bar._frac_to_x(0.0)
        bar.event_generate("<ButtonPress-1>", x=int(lx), y=24, warp=True); tk_root.update()
        bar.event_generate("<B1-Motion>", x=int(lx) + 100, y=24, warp=True); tk_root.update()
        bar.event_generate("<ButtonRelease-1>", x=int(lx) + 100, y=24, warp=True); tk_root.update()

        assert tab.canvas.image is not None, "trim drag should have populated the preview with a real frame"
        start_s, _ = bar.get_trim_range()
        assert start_s > 0

        tab.destroy()
    finally:
        tk_root.withdraw()


def test_clear_trim_scrubs_preview_back_to_start(tk_root, visually_varying_video):
    tab = ReduceVideoTab(tk_root)
    _make_synchronous(tab)

    from app import video as video_mod
    tab.selected_paths = [visually_varying_video]
    tab.info = video_mod.probe(tab.ffprobe, visually_varying_video)
    tab.trim_bar.set_duration(tab.info.duration)

    tab._scrub_preview_to(10.0)
    mid_frame = tab.canvas.image.copy()

    tab._on_clear_trim()
    reset_frame = tab.canvas.image.copy()

    assert mid_frame.tobytes() != reset_frame.tobytes()
    assert tab.trim_bar.is_full_range()

    tab.destroy()
