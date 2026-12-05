"""The look: Day and Night tokens, readable text, font sizes, the window
on a small laptop screen, and the fast preview."""
import time

import pytest

from app.gui import theme


@pytest.fixture(autouse=True)
def back_to_day():
    yield
    theme.set_mode("day")


def test_day_and_night_are_two_dictionaries_with_the_agreed_colours():
    assert theme.DAY.keys() == theme.NIGHT.keys()
    assert {k: theme.DAY[k] for k in ("bg", "surface", "text", "muted", "line", "teal", "orange")} == {
        "bg": "#F7F5F0", "surface": "#FFFFFF", "text": "#1F2A30", "muted": "#5A6B73", "line": "#D9DEE1",
        "teal": "#00695C", "orange": "#E8590C"}
    assert {k: theme.NIGHT[k] for k in ("bg", "surface", "text", "muted", "line", "teal", "orange")} == {
        "bg": "#1E272C", "surface": "#263238", "text": "#ECEFF1", "muted": "#9FB3BD", "line": "#37474F",
        "teal": "#4DB6AC", "orange": "#FF7043"}


def test_set_mode_swaps_the_current_values():
    theme.set_mode("night")
    assert (theme.MODE, theme.BG, theme.TEXT) == ("night", "#1E272C", "#ECEFF1")
    theme.set_mode("day")
    assert (theme.MODE, theme.BG, theme.TEXT) == ("day", "#F7F5F0", "#1F2A30")
    assert theme.set_mode("something else") == "day"


@pytest.mark.parametrize("mode", ["day", "night"])
def test_every_text_colour_is_readable_on_its_background(mode):
    t = theme.MODES[mode]
    pairs = [("text", "bg"), ("text", "surface"), ("muted", "bg"), ("muted", "surface"), ("muted", "hover"),
             ("text", "hover"), ("ok", "bg"), ("error", "bg"), ("error", "surface"), ("ok", "surface"),
             ("on_teal", "teal"), ("on_teal", "teal_pressed"), ("bar_fg", "bar_bg"), ("bar_fg", "bar_hover"),
             ("teal", "surface"), ("teal", "bg"), ("disabled_fg", "disabled_bg")]
    for fg, bg in pairs:
        ratio = theme.contrast(t[fg], t[bg])
        need = 3.0 if fg == "disabled_fg" else 4.5  # greyed-out fields may be fainter, yet still legible
        assert ratio >= need, f"{mode}: {fg} on {bg} is only {ratio:.2f}:1"


def test_contrast_helper_matches_known_values():
    assert round(theme.contrast("#000000", "#FFFFFF"), 1) == 21.0
    assert round(theme.contrast("#FFFFFF", "#FFFFFF"), 1) == 1.0


def test_font_sizes():
    assert theme.SIZE_BASE == 12 and theme.SIZE_HINT == 11 and theme.SIZE_SMALL == 10
    assert theme.font(8)[1] == 10  # nothing under 10 pt, whatever is asked
    assert theme.font()[1] == 12


def test_no_small_font_left_in_the_gui_source():
    import pathlib
    import re
    gui = pathlib.Path(theme.__file__).parent
    for f in gui.glob("*.py"):
        for size in re.findall(r"font\((\d+)", f.read_text(encoding="utf-8")):
            assert int(size) >= 10, f"{f.name} asks for a {size} pt font"


def test_gear_is_a_picture_not_a_text_character():
    import inspect
    from app.gui import main as main_mod
    assert "⚙" not in inspect.getsource(main_mod)
    for size in (20, 40):
        img = theme.gear_image(size, "#FFFFFF", "#00695C")
        assert img.size == (size, size)
        c = size // 2
        assert img.getpixel((c, c))[0] < 30                        # the hole in the middle
        assert img.getpixel((c, int(size * 0.24)))[0] > 225        # the ring
        assert img.getpixel((1, 1))[0] < 30                        # the corner is background
        # eight teeth: walking round the rim, white and background change 16 times
        import math
        r = size * 0.42
        ring = [img.getpixel((round(c + r * math.cos(a / 360 * 2 * math.pi)),
                              round(c + r * math.sin(a / 360 * 2 * math.pi))))[0] > 127 for a in range(360)]
        changes = sum(1 for i in range(360) if ring[i] != ring[i - 1])
        assert changes == 16


def test_window_fits_a_1366x768_laptop_with_taskbar():
    from app.gui.main import fit_window_size
    w, h = fit_window_size(1366, 768)
    title_bar_and_frame = 40
    taskbar = 48
    assert h + title_bar_and_frame <= 768 - taskbar
    assert w <= 1366
    assert fit_window_size(1920, 1080) == (760, 800)  # a large screen gets the wanted size
    w125, h125 = fit_window_size(1366, 768, scale=1.25)  # the same laptop set to 125 %
    assert h125 + round(40 * 1.25) <= 768 - round(48 * 1.25)


def test_settings_menu_order():
    import inspect
    from app.gui.main import MainWindow
    src = inspect.getsource(MainWindow.menu_items)
    order = [src.index(s) for s in ('"How to use"', "Day / Night", '"Licence"', "Check for updates",
                                    '"Suggest an improvement"', '"About"')]
    assert order == sorted(order)


def test_about_and_how_to_use_texts():
    from app.gui import dialogs
    assert dialogs.WEBSITE_URL == "https://captainmunar.com"
    assert dialogs.SUGGEST_EMAIL == "hello@captainmunar.com"
    text = " ".join(h + " " + b for h, b in dialogs.HOW_TO_USE)
    for bad in ("—", "–", "gmail", "practical"):
        assert bad not in text.lower()


# --- with a real window ----------------------------------------------------------

pytest.importorskip("tkinterdnd2")
from tkinterdnd2 import TkinterDnD  # noqa: E402


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    theme.apply(root)
    yield root
    root.destroy()


def test_about_links_are_clickable(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    opened = []
    monkeypatch.setattr(dialogs.webbrowser, "open", opened.append)
    d = dialogs.AboutDialog(tk_root)
    assert d.website_link.cget("text") == "https://captainmunar.com"
    assert d.email_link.cget("text") == "hello@captainmunar.com"
    d.update()
    d.website_link.event_generate("<Button-1>")
    d.email_link.event_generate("<Button-1>")
    d.update()
    assert opened == ["https://captainmunar.com", "mailto:hello@captainmunar.com"]
    d.destroy()


def test_action_buttons_stay_on_screen_in_a_low_window(tk_root, sample_video_short_path, background_inline):
    """The inside of the window on a 1366x768 laptop is about 672 high;
    the top bar and the tab strip take about 100 of it. The tab must
    still show its buttons, and the middle scrolls instead."""
    from app.gui.reduce_tab import ReduceVideoTab

    tab = ReduceVideoTab(tk_root)
    tab.pack(fill="both", expand=True)
    try:
        tk_root.geometry("760x420")
        tk_root.update()
        tab._load_selection([sample_video_short_path])
        tab.set_status("Saved: resized video/sample.mp4\n1.00 MB at 720p", "ok")
        for _ in range(5):
            tk_root.update()
            time.sleep(0.02)
        window_bottom = tk_root.winfo_rooty() + tk_root.winfo_height()
        for w in (tab.encode_btn, tab.clear_btn, tab.status_lbl):
            assert w.winfo_ismapped()
            assert w.winfo_rooty() + w.winfo_height() <= window_bottom, f"{w} is cut off"
        assert tab.scroll.needs_scroll()  # the middle took the squeeze

        tk_root.geometry("760x1000")
        for _ in range(5):
            tk_root.update()
            time.sleep(0.02)
        assert not tab.scroll.needs_scroll()  # room enough: no scroll bar
    finally:
        tab.destroy()


def test_crop_row_is_the_same_in_all_three_tabs(tk_root):
    from app.gui.photo_tab import PhotoTab
    from app.gui.reduce_tab import ReduceVideoTab
    from app.gui.split_tab import SplitVideoTab
    from app.gui.widgets import CROP_HINT, CropRow

    rows = []
    for cls in (PhotoTab, ReduceVideoTab, SplitVideoTab):
        tab = cls(tk_root)
        assert isinstance(tab.crop_frame, CropRow)
        rows.append((tab.crop_frame.hint.cget("text"), tab.crop_frame.crop_btn.cget("text"),
                     tab.crop_frame.clear_btn.cget("text")))
        tab.destroy()
    assert rows == [(CROP_HINT, "Crop", "Clear Crop")] * 3
    assert CropRow.pack_options()["pady"] == (theme.px(8), theme.px(8))


def test_crop_row_buttons_do_not_touch_the_hint(tk_root, sample_image_path, background_inline):
    from app.gui.photo_tab import PhotoTab

    tab = PhotoTab(tk_root)
    tab.pack(fill="both", expand=True)
    try:
        tk_root.geometry("760x700")
        tab._load_selection([sample_image_path])
        for _ in range(5):
            tk_root.update()
        row = tab.crop_frame
        hint_right = row.hint.winfo_rootx() + row.hint.winfo_reqwidth()
        assert row.crop_btn.winfo_rootx() - hint_right >= 8
        assert row.clear_btn.winfo_rootx() - (row.crop_btn.winfo_rootx() + row.crop_btn.winfo_width()) >= 8
        assert row.winfo_rooty() - (tab.canvas.winfo_rooty() + tab.canvas.winfo_height()) >= 8
    finally:
        tab.destroy()


def test_canvas_draws_from_a_small_copy_and_never_resamples_the_full_picture(tk_root):
    from PIL import Image
    from app.gui import crop_canvas
    from app.gui.crop_canvas import CropCanvas

    big = Image.new("RGB", (6000, 4000), (10, 120, 200))
    canvas = CropCanvas(tk_root, min_width=300, min_height=200)
    canvas.pack(fill="both", expand=True)
    try:
        canvas.set_image(big)
        assert max(canvas._preview.size) == crop_canvas.PREVIEW_MAX_PX
        assert canvas.image is big and canvas.image_size == (6000, 4000)

        calls = []
        real_resize = Image.Image.resize

        def spy(self, size, *a, **k):
            calls.append(self.size)
            return real_resize(self, size, *a, **k)

        Image.Image.resize = spy
        try:
            for geometry in ("500x400", "640x480", "800x600", "900x700"):
                tk_root.geometry(geometry)
                tk_root.update()
            time.sleep(crop_canvas.RESIZE_SETTLE_MS / 1000 + 0.1)
            tk_root.update()
        finally:
            Image.Image.resize = real_resize
        assert calls, "the canvas did not redraw on resize"
        assert (6000, 4000) not in calls  # only the small copy was resampled
    finally:
        canvas.destroy()


def test_marked_crop_survives_a_window_resize(tk_root, sample_image_path):
    from app.gui.crop_canvas import CropCanvas
    from app.imaging import load_image

    canvas = CropCanvas(tk_root, min_width=300, min_height=200)
    canvas.pack(fill="both", expand=True)
    try:
        tk_root.geometry("640x480")
        tk_root.update()
        canvas.set_image(load_image(sample_image_path))
        tk_root.update()
        x0, y0 = canvas.offset_x + 40, canvas.offset_y + 30
        canvas.event_generate("<ButtonPress-1>", x=x0, y=y0, warp=True); tk_root.update()
        canvas.event_generate("<B1-Motion>", x=x0 + 200, y=y0 + 150, warp=True); tk_root.update()
        canvas.event_generate("<ButtonRelease-1>", x=x0 + 200, y=y0 + 150, warp=True); tk_root.update()
        before = canvas.get_crop_box_real_pixels()
        assert before is not None

        tk_root.geometry("1000x800")
        tk_root.update()
        after = canvas.get_crop_box_real_pixels()
        assert after is not None
        assert all(abs(a - b) <= 4 for a, b in zip(before, after)), f"{before} became {after}"
    finally:
        canvas.destroy()


def test_look_can_change_while_the_tabs_are_open(tk_root):
    from app.gui.reduce_tab import ReduceVideoTab

    tab = ReduceVideoTab(tk_root)
    try:
        theme.set_mode("night")
        theme.apply(tk_root)
        tab.retheme()
        assert tab.canvas.cget("bg") == theme.NIGHT["surface"]
        assert tab.trim_bar.cget("bg") == theme.NIGHT["surface"]
        assert tab.scroll.canvas.cget("bg") == theme.NIGHT["bg"]
        theme.set_mode("day")
        theme.apply(tk_root)
        tab.retheme()
        assert tab.canvas.cget("bg") == theme.DAY["surface"]
    finally:
        tab.destroy()


def test_look_choice_is_saved():
    from app import settings
    assert settings.get("look", "day") == "day"
    settings.put("look", "night")
    assert settings.get("look") == "night"
    settings._file().write_text("broken")
    assert settings.get("look", "day") == "day"
