"""The Windows "Text size" setting (Settings > Accessibility, 100 to
225 %): the layout and the first window grow with it, on top of the
display scaling, and the window never gets bigger than the screen."""
import pytest

from app.gui import theme
from app.gui.main import WANTED_H, WANTED_W, WORK_MARGIN_H, WORK_MARGIN_W, fit_window_size


def test_text_factor_follows_the_setting_inside_its_range():
    assert theme.text_factor(100) == 1.0
    assert theme.text_factor(134) == 1.34
    assert theme.text_factor(225) == 2.25
    assert theme.text_factor(0x86) == 1.34  # as Windows stores it on a laptop set to 134 %
    assert theme.text_factor("150") == 1.5


def test_text_factor_brings_wrong_values_back_into_range():
    assert theme.text_factor(50) == 1.0
    assert theme.text_factor(0) == 1.0
    assert theme.text_factor(-20) == 1.0
    assert theme.text_factor(400) == 2.25
    assert theme.text_factor(None) == 1.0
    assert theme.text_factor("big") == 1.0


def test_author_switch_stands_in_for_the_windows_setting(monkeypatch):
    monkeypatch.setenv("CARMEN_RESIZER_TEXT", "134")
    assert theme.windows_text_scale() == 134
    monkeypatch.setenv("CARMEN_RESIZER_TEXT", "999")
    assert theme.windows_text_scale() == 225
    monkeypatch.setenv("CARMEN_RESIZER_TEXT", "100")
    assert theme.windows_text_scale() == 100


def test_windows_setting_is_read_and_kept_in_range(monkeypatch):
    monkeypatch.delenv("CARMEN_RESIZER_TEXT", raising=False)
    assert 100 <= theme.windows_text_scale() <= 225  # the real value here; 100 where there is none


def test_window_at_100_percent_still_fits_a_1366x768_laptop():
    # taskbar 48 px: the work area is 1366 x 720
    assert fit_window_size(1366, 768, 1.0, (1366, 720)) == fit_window_size(1366, 768, 1.0) == (760, 672)
    assert fit_window_size(1920, 1080, 1.0, (1920, 1032)) == (WANTED_W, WANTED_H)


def test_window_grows_with_the_text_size_on_a_large_screen():
    # 2560 x 1440: room for the whole bigger window
    assert fit_window_size(2560, 1440, 1.34, (2560, 1392)) == (round(WANTED_W * 1.34), round(WANTED_H * 1.34))
    # 1920 x 1080 at 134 %: wider by the factor, as high as the free area allows
    w, h = fit_window_size(1920, 1080, 1.34, (1920, 1032))
    assert w == round(WANTED_W * 1.34)
    assert h == 1032 - WORK_MARGIN_H and h > WANTED_H


@pytest.mark.parametrize("screen,work", [((1366, 768), (1366, 720)), ((1920, 1080), (1920, 1032)),
                                         ((1280, 720), (1280, 672)), ((2560, 1440), (2560, 1392))])
@pytest.mark.parametrize("percent", [100, 115, 134, 150, 175, 200, 225])
@pytest.mark.parametrize("display", [1.0, 1.25, 1.5])
def test_window_is_never_bigger_than_the_free_area(screen, work, percent, display):
    scale = display * theme.text_factor(percent)
    w, h = fit_window_size(*screen, scale, work)
    assert w <= work[0] - WORK_MARGIN_W and h <= work[1] - WORK_MARGIN_H
    assert w <= round(WANTED_W * scale) and h <= round(WANTED_H * scale)
    # without a known work area the older rule holds, and is not larger than the screen either
    w2, h2 = fit_window_size(*screen, scale)
    assert w2 < screen[0] and h2 < screen[1]


def test_logo_height_for_text_size_134_has_its_own_sharp_picture():
    from pathlib import Path
    h = int(round(theme.LOGO_HEIGHT * theme.text_factor(134)))
    assert h == 40
    logo = Path(theme.__file__).resolve().parent.parent.parent / "assets" / "logo"
    assert (logo / f"carmen-resizer-header-on-teal-h{h}.png").is_file()


# --- with a real window ----------------------------------------------------------

pytest.importorskip("tkinterdnd2")


def _root():
    from tkinterdnd2 import TkinterDnD
    try:
        return TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")


def test_follow_text_size_multiplies_the_layout_scale():
    root = _root()
    try:
        before = float(root.tk.call("tk", "scaling"))
        assert theme.follow_text_size(root, 100) == 1.0
        assert float(root.tk.call("tk", "scaling")) == pytest.approx(before)
        assert theme.follow_text_size(root, 134) == 1.34
        assert float(root.tk.call("tk", "scaling")) == pytest.approx(before * 1.34, rel=1e-3)
        base = max(1.0, before / (96 / 72))
        assert theme.read_scale(root) == pytest.approx(base * 1.34, rel=1e-3)
        assert theme.px(100) == int(round(100 * theme.SCALE))
    finally:
        root.tk.call("tk", "scaling", before)  # Tk keeps the scaling for the whole screen, also for later windows
        root.destroy()
        theme.SCALE = 1.0


def test_main_window_is_laid_out_bigger_at_134(monkeypatch):
    from app.gui import main as main_mod
    monkeypatch.setattr(main_mod, "check_for_update",
                        lambda: {"status": "error", "latest_version": None, "url": None})
    probe = _root()
    base = float(probe.tk.call("tk", "scaling"))
    probe.destroy()
    sizes = {}
    for percent in ("100", "134"):
        monkeypatch.setenv("CARMEN_RESIZER_TEXT", percent)
        win = main_mod.MainWindow()
        try:
            win.update()
            sizes[percent] = (theme.SCALE, win.bar.winfo_height(), win._logo_img.height(), win.winfo_width(),
                              win.winfo_height(), win.winfo_screenwidth(), win.winfo_screenheight())
            # the gear is inside the window and nothing lies over the logo
            assert win.settings_btn.winfo_rootx() + win.settings_btn.winfo_width() <= win.winfo_rootx() + win.winfo_width()
            assert win.title_lbl.winfo_rootx() + win.title_lbl.winfo_width() <= win.plan_btn.winfo_rootx()
        finally:
            win.tk.call("tk", "scaling", base)  # Tk keeps the scaling for the whole screen
            win.destroy()
    theme.SCALE = 1.0
    s100, s134 = sizes["100"], sizes["134"]
    assert s134[0] == pytest.approx(s100[0] * 1.34, rel=1e-3)
    assert s134[1] == int(round(52 * s134[0])) and s134[2] == int(round(30 * s134[0]))
    assert s134[3] >= s100[3] and s134[4] >= s100[4]
    assert s134[3] <= s134[5] and s134[4] <= s134[6]  # never bigger than the screen


def test_sizes_under_1_mb_are_shown_in_kb():
    from app.gui.widgets import size_text
    assert size_text(0) == "0 KB"
    assert size_text(0.0001) == "1 KB"
    assert size_text(0.5) == "512 KB"
    assert size_text(0.999) == "1023 KB"
    assert size_text(1) == "1.00 MB"
    assert size_text(2.345) == "2.35 MB" or size_text(2.345) == "2.34 MB"
