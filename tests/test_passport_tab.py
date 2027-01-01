"""The Passport Photo tab: the frame is always filled, Free meets the
"part of Pro" note, and Make Photo writes the files."""
import time
import tkinter.font as tkfont

import pytest
from PIL import Image
from tkinterdnd2 import TkinterDnD

from app import license as license_mod
from app import passport_photo as pp


@pytest.fixture
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def tab(tk_root, background_inline):
    from app.gui.passport_tab import PassportTab
    t = PassportTab(tk_root)
    t.pack()
    yield t
    t.destroy()


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "crew.jpg"
    Image.linear_gradient("L").resize((2400, 3200)).convert("RGB").save(path, quality=90)
    return str(path)


def _messages(monkeypatch):
    from app.gui import passport_tab
    seen = []
    for kind in ("showerror", "showwarning", "showinfo"):
        monkeypatch.setattr(passport_tab.messagebox, kind, lambda title, text="", **k: seen.append((title, text)))
    return seen


def test_the_list_has_every_document_and_own_size_and_shows_the_source(tab):
    names = list(tab.document_box.cget("values"))
    assert names[-1] == "Own size" and len(names) == len(pp.load_documents()) + 2   # the heading "ID photo sizes:" and Own size
    tab.document_var.set("United Kingdom MCA seafarer documents")
    tab._on_document()
    text = tab.info_lbl.cget("text")
    assert "35 x 45 mm" in text and "Maritime and Coastguard Agency" in text and "Checked January 2027" in text
    assert tab.accept_lbl.cget("text") == "The office that receives the photo decides whether it accepts it."


def test_moving_and_zooming_never_leaves_an_empty_corner(tab, photo):
    tab._load_photo(photo)
    assert tab.image.size == (2400, 3200) and "in the frame" in tab.filename_var.get()
    c = tab.canvas
    start = c.box()
    for _ in range(200):
        c.nudge(1, 1)
    for _ in range(30):
        c.zoom_by(1 / 1.08)   # out beyond the photo: stays at the edge
    out = c.box()
    assert (out[2] - out[0], out[3] - out[1]) == pytest.approx((start[2] - start[0], start[3] - start[1]))
    assert out[0] == 0 and out[1] == 0   # moved to the corner of the photo, not beyond
    for _ in range(10):
        c.zoom_by(1.08)
    for _ in range(300):
        c.nudge(-1, 0)
    left, top, right, bottom = c.box()
    assert right == pytest.approx(2400) and 0 <= left < right and 0 <= top < bottom <= 3200
    assert (right - left) / (bottom - top) == pytest.approx(c.spec.aspect)


def test_make_photo_writes_the_files_and_says_where(tab, photo, tmp_path, monkeypatch):
    seen = _messages(monkeypatch)
    tab.document_var.set("Bahamas seafarer documents")
    tab._on_document()
    tab._load_photo(photo)
    tab._on_make()
    folder = tmp_path / "passport photo"
    names = sorted(p.name for p in folder.iterdir())
    assert names == ["crew photo 35x45 mm.jpg", "crew print sheet 10 x 15 cm.jpg"]
    assert "Saved in the folder \"passport photo\"" in tab.status_var.get() and seen == []
    assert Image.open(folder / names[0]).size == (827, 1063)


def test_free_version_meets_the_pro_note_and_writes_nothing(tab, photo, tmp_path, monkeypatch):
    from app.gui import dialogs
    asked = []
    monkeypatch.setattr(dialogs, "ProNeededDialog", lambda parent, what, on_changed=None: asked.append(what))
    monkeypatch.setattr(license_mod, "trial_days_left", lambda now=None: 0)
    tab._load_photo(photo)       # looking and placing is free
    assert tab.image is not None and asked == []
    tab._on_make()
    assert asked == ["Passport and visa photo"] and not (tmp_path / "passport photo").exists()


def test_a_wrong_own_size_is_told_and_nothing_is_made(tab, photo, tmp_path, monkeypatch):
    seen = _messages(monkeypatch)
    tab._load_photo(photo)
    tab.document_var.set("Own size")
    tab._on_document()
    assert tab.own_row.winfo_manager()
    tab.own_vars["width"].set("-5")
    tab._on_make()
    assert seen and seen[0][0] == "Own size" and not (tmp_path / "passport photo").exists()
    tab.own_vars["width"].set("40")
    tab.own_vars["height"].set("50")
    tab._on_make()
    assert (tmp_path / "passport photo" / "crew photo 40x50 mm.jpg").exists()


def test_a_file_that_is_not_a_picture_and_a_tiny_picture_are_told(tab, tmp_path, monkeypatch, invalid_image_path):
    seen = _messages(monkeypatch)
    tab._load_photo(invalid_image_path)
    assert seen[-1][0] == "This file cannot be opened" and tab.image is None
    tiny = tmp_path / "tiny.jpg"
    Image.new("RGB", (120, 160), "white").save(tiny)
    tab._load_photo(str(tiny))
    tab._on_make()
    assert seen[-1][0] == "Not saved" and "too small" in seen[-1][1]
    assert tab.status_var.get() == "Not saved."


def test_every_row_fits_the_narrowest_window(monkeypatch, photo, background_inline):
    """Measured in the real window, with the program's own look."""
    from app.gui import main as main_mod, theme
    monkeypatch.setattr(main_mod, "check_for_update", lambda: {"status": "error", "latest_version": None, "url": None})
    theme.load_fonts()
    try:
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    try:
        tab = win.passport_tab
        tab._load_photo(photo)
        tab.document_var.set("Own size")
        tab._on_document()
        win.update()
        room = theme.px(main_mod.MIN_W) - 2 * theme.px(12) - theme.px(20)   # tab padding, scroll bar
        rows = {"own size": tab.own_row, "move": tab.move_row, "document": tab.document_box.master,
                "sheet": tab.sheet_box.master, "buttons": tab.btn_row, "why": tab.why_lbl}
        too_wide = {name: row.winfo_reqwidth() for name, row in rows.items() if row.winfo_reqwidth() > room}
        assert too_wide == {}, f"wider than {room} px: {too_wide}"
        # the hint beside the Choose button wraps, so that row follows the window
        assert int(str(tab.move_hint.cget("wraplength"))) > 0
    finally:
        win.destroy()


def test_the_reason_for_no_uniform_and_no_background_change_is_told_in_three_places(tab, monkeypatch):
    from pathlib import Path
    from app.gui import dialogs
    text = pp.WHY_TEXT
    for part in ("ready-made uniform", "can be refused", "only places, crops and sizes", "missed joining date",
                 "Wear your own uniform, suit or shirt for real", "plain light wall", "delayed visa or passport"):
        assert part in text
    assert "illegal" not in text
    # 1. in the tab: a line that opens the text
    seen = _messages(monkeypatch)
    assert tab.why_lbl.cget("text") == pp.WHY_TITLE == "Why no ready-made uniform or background change?"
    tab.show_why()
    assert seen == [(pp.WHY_TITLE, text)]
    # 2. How to use   3. README, word for word
    assert (pp.WHY_TITLE, text) in dialogs.HOW_TO_USE
    readme = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8").split())
    assert pp.WHY_TITLE in readme and text in readme


def test_id_photo_sizes_stand_apart_in_the_list_and_show_one_line(tab, photo, tmp_path, monkeypatch):
    seen = _messages(monkeypatch)
    names = list(tab.document_box.cget("values"))
    head = names.index("ID photo sizes:")
    assert names[head + 1:] == ["1 x 1 inch ID photo", "2 x 2 inch ID photo",
                                "Passport size 35 x 45 mm (general)", "Own size"]
    assert "Passport size 35 x 45 mm (general)" not in names[:head]
    tab.document_var.set("ID photo sizes:")      # the heading itself: the first size under it
    tab._on_document()
    assert tab.document_var.get() == "1 x 1 inch ID photo"
    text = tab.info_lbl.cget("text")
    assert "25.4 x 25.4 mm" in text and pp.ID_SIZE_LINE in text and "Source" not in text
    tab._load_photo(photo)
    tab._on_make()
    assert (tmp_path / "passport photo" / "crew photo 25.4x25.4 mm.jpg").exists() and seen == []


def test_the_subtitle_is_one_constant_shown_in_the_window_about_and_the_papers(monkeypatch):
    from pathlib import Path
    from app.gui import dialogs, main as main_mod, theme
    from app.version import APP_NAME, APP_SUBTITLE
    assert APP_SUBTITLE == "Photo and video resizer. Passport, visa and ID photo maker."
    root = Path(__file__).resolve().parent.parent
    assert (root / "README.md").read_text(encoding="utf-8").startswith(f"# {APP_NAME}\n\n{APP_SUBTITLE}\n")
    assert f"AppComments={APP_SUBTITLE}" in (root / "installer.iss").read_text(encoding="utf-8")
    assert f"StringStruct(u'Comments', u'{APP_SUBTITLE}')" in (root / "version_info.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(main_mod, "check_for_update", lambda: {"status": "error", "latest_version": None, "url": None})
    theme.load_fonts()
    try:
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    try:
        win.update()
        assert win.title() == APP_NAME
        assert win.subtitle_lbl.cget("text") == APP_SUBTITLE and win.subtitle_lbl.winfo_ismapped()
        # it fits the narrowest window, under the bar and above the tabs
        assert win.subtitle_lbl.winfo_reqwidth() <= theme.px(main_mod.MIN_W)
        assert win.bar.winfo_rooty() < win.subtitle_lbl.winfo_rooty() < win.notebook.winfo_rooty()
        monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
        about = dialogs.AboutDialog(win)
        texts = [w.cget("text") for w in about.body.winfo_children() if w.winfo_class() in ("Label", "TLabel")]
        assert APP_SUBTITLE in texts
        about.destroy()
    finally:
        win.destroy()


# --- United States, Australia, HQ's words (1 January 2027) ----------------------

PRO_LINE = ("Passport Photo is part of Pro. Choose the document, place the photo and see the result first. "
            "Make Photo needs a Pro key.")
HOW_TO = ("1. Choose the document. 2. Open the photo. 3. Move and size it until the top of the head and the chin "
          "touch the lines. 4. Press Make Photo. 5. Print at 100 %, never 'fit to page', and measure the print "
          "with a ruler. The office that takes the photo has the last word.")


def test_how_to_use_has_hqs_words_exactly():
    from app.gui import dialogs
    assert " ".join(dict(dialogs.HOW_TO_USE)["Passport Photo (Pro)"].split()) == HOW_TO


def test_the_pro_line_is_shown_in_the_free_version_only(tab, monkeypatch):
    from app.gui import passport_tab
    assert passport_tab.PRO_LINE == tab.pro_lbl.cget("text") == PRO_LINE
    assert not tab.pro_lbl.winfo_manager()              # the tests run with Pro allowed (trial)
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "free", "trial_days_left": 0})
    tab.refresh_plan()
    assert tab.pro_lbl.winfo_manager() == "pack"
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "pro", "trial_days_left": 0})
    tab.refresh_plan()
    assert not tab.pro_lbl.winfo_manager()


def test_australia_shows_the_inkjet_rule_and_other_documents_do_not(tab):
    tab.document_var.set("Canada visitor visa")
    tab._on_document()
    tab.document_var.set("Australia passport")
    tab._on_document()
    assert tab.rule_lbl.winfo_manager() == "pack"
    assert "inkjet" in tab.rule_lbl.cget("text") and "200 gsm" in tab.rule_lbl.cget("text")
    assert "inkjet" in tab.status_var.get()          # also in the line that is always in view
    tab.document_var.set("United Kingdom passport (printed photo)")
    tab._on_document()
    assert not tab.rule_lbl.winfo_manager() and tab.rule_lbl.cget("text") == ""
    tab.document_var.set("Own size")
    tab._on_document()
    assert not tab.rule_lbl.winfo_manager()


def test_the_guide_says_hair_for_the_us_visa_and_head_for_the_us_passport(tab, photo, tk_root):
    tab._load_photo(photo)
    tab.canvas.configure(width=700, height=400)
    tab.document_var.set("United States visa")
    tab._on_document()
    assert "top of the hair to the chin" in tab.info_lbl.cget("text")
    assert "For the upload, go by the limits on the form itself." in tab.info_lbl.cget("text")
    assert tab.canvas.find_withtag("Top of hair") and not tab.canvas.find_withtag("Top of head")
    assert tab.canvas.find_withtag("Eyes, highest") and tab.canvas.find_withtag("Eyes, lowest")
    ys = [tab.canvas.coords(tab.canvas.find_withtag(n)[0])[1] for n in
          ("Top of hair", "Eyes, highest", "Eyes, lowest", "Chin, smallest", "Chin, largest")]
    assert ys == sorted(ys) and len(set(ys)) == 5
    tab.document_var.set("United States passport (printed photo)")
    tab._on_document()
    assert "top of the head, not the hair, to the chin" in tab.info_lbl.cget("text")
    assert tab.canvas.find_withtag("Top of head") and not tab.canvas.find_withtag("Eyes, highest")
    tab.document_var.set("United States passport (file only)")
    tab._on_document()
    assert "file only" in tab.info_lbl.cget("text") and str(tab.sheet_box.cget("state")) == "disabled"


def test_the_tab_starts_with_the_philippine_passport_or_the_general_size():
    from app.gui.passport_tab import start_document
    docs = pp.load_documents()
    listed = [d["name"] for d in docs if d["id"].startswith("philippine") and "passport" in d["id"]]
    assert start_document(docs) == (listed[0] if listed else "Passport size 35 x 45 mm (general)")
    assert start_document(docs + [{"id": "philippines-passport", "name": "Philippine passport"}]).startswith("Philippine")
    assert start_document([]) == "Own size"   # the list could not be read


def test_the_tab_opens_on_its_start_document(tab):
    from app.gui.passport_tab import start_document
    assert tab.document_var.get() == start_document(pp.load_documents())


@pytest.fixture
def smallest_free_window(monkeypatch, background_inline):
    """The real window at its smallest size, in the Free version."""
    from app.gui import main as main_mod, theme
    monkeypatch.setattr(main_mod, "check_for_update", lambda: {"status": "error", "latest_version": None, "url": None})
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "free", "trial_days_left": 0})
    theme.load_fonts()
    try:
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    win.geometry(f"{theme.px(main_mod.MIN_W)}x{theme.px(main_mod.MIN_H)}")
    win.notebook.select(win.passport_tab)
    _settle(win)
    yield win
    win.destroy()


def _settle(win):
    for _ in range(12):
        win.update()
        time.sleep(0.02)


def test_all_tab_titles_fit_the_smallest_window(smallest_free_window):
    from app.gui import theme
    win = smallest_free_window
    assert win.notebook.winfo_reqwidth() <= win.notebook.winfo_width()
    titles = [win.notebook.tab(i, "text") for i in range(4)]
    assert [t.replace("(Pro)", "").strip() for t in titles] == ["Resize Photo", "Resize Video", "Split Video",
                                                                "Passport Photo"]
    # Each tab gets the width of its bold title and its padding. Tk shrinks the tabs when there is no room.
    bold = tkfont.Font(root=win, font=theme.font(theme.SIZE_TAB, bold=True))
    at = [str(win.notebook.tk.call(win.notebook, "identify", "tab", x, theme.px(20)))
          for x in range(win.notebook.winfo_width())]
    short = {t: (at.count(str(i)), bold.measure(t)) for i, t in enumerate(titles)
             if at.count(str(i)) < bold.measure(t) + 2 * theme.px(6)}
    assert short == {}


@pytest.mark.parametrize("document", ["United States visa", "Australia passport"])
def test_the_whole_photo_stays_in_view_in_the_smallest_free_window(smallest_free_window, photo, document):
    from app.gui import theme
    win = smallest_free_window
    tab = win.passport_tab
    tab._load_photo(photo)
    tab.document_var.set(document)
    tab._on_document()
    for status in ("Photo opened.", "\n".join(f"line {i} of a long status text " * 3 for i in range(5))):
        tab.set_status(status)
        _settle(win)
        area = tab.scroll.canvas
        top, height = tab.canvas.winfo_rooty() - area.winfo_rooty(), tab.canvas.winfo_height()
        assert top >= 0 and top + height <= area.winfo_height(), (top, height, area.winfo_height())
        _fx, fy, _fw, fh = tab.canvas._frame
        assert fy >= 0 and fy + fh <= height and fh >= theme.px(100)
        for line in tab.canvas.find_withtag("guide"):
            assert 0 < tab.canvas.coords(line)[1] < height
        assert tab.btn_row.winfo_rooty() + tab.btn_row.winfo_height() <= win.winfo_rooty() + win.winfo_height()
    assert tab.status_scroll.needs_scroll()     # the rest of the long text can be reached


# --- HQ's hand test (2 January 2027) --------------------------------------------

@pytest.fixture(params=["1", "1.25", "1.5"])
def window_at_scale(request, monkeypatch, background_inline):
    """The real window on a 100, 125 and 150 % screen, in the Free version (it has one text more)."""
    from app.gui import main as main_mod, theme
    monkeypatch.setenv("CARMEN_RESIZER_SCALE", request.param)
    monkeypatch.setattr(main_mod, "check_for_update", lambda: {"status": "error", "latest_version": None, "url": None})
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "free", "trial_days_left": 0})
    theme.load_fonts()
    before = theme.SCALE
    try:
        probe = TkinterDnD.Tk()
        scaling = float(probe.tk.call("tk", "scaling"))
        probe.destroy()
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    win.minsize(1, 1)
    win.notebook.select(win.passport_tab)
    yield win
    win.tk.call("tk", "scaling", scaling)   # Tk keeps the scaling for the whole screen
    win.destroy()
    theme.SCALE = before


def _in_sight(tab, widget):
    area = tab.scroll.canvas
    x, y = widget.winfo_rootx() - area.winfo_rootx(), widget.winfo_rooty() - area.winfo_rooty()
    return (widget.winfo_ismapped() and x >= 0 and y >= 0 and x + widget.winfo_width() <= area.winfo_width()
            and y + widget.winfo_height() <= area.winfo_height())


def test_the_photo_grows_with_the_window_and_the_buttons_stand_beside_it(window_at_scale, photo):
    from app.gui import main as main_mod, theme
    win = window_at_scale
    tab, p = win.passport_tab, theme.px
    tab._load_photo(photo)
    tab.document_var.set("United States visa")
    tab._on_document()
    heights = []
    # smallest, the usual, a large one; then the smallest again
    for w, h in ((main_mod.MIN_W, main_mod.MIN_H), (760, 700), (1200, 1000), (main_mod.MIN_W, main_mod.MIN_H)):
        win.geometry(f"{p(w)}x{p(h)}")
        _settle(win)
        if win.winfo_height() < p(h) - 2:
            pytest.skip("the screen is smaller than this window")
        assert _in_sight(tab, tab.canvas)
        for button in tab.move_row.winfo_children():
            assert _in_sight(tab, button), (w, h, button.cget("text"))
            assert button.winfo_width() >= button.winfo_reqwidth()
        fx, fy, fw, fh = tab.canvas._frame
        assert fy >= 0 and fy + fh <= tab.canvas.winfo_height()
        for name in ("Top of hair", "Chin, smallest", "Chin, largest"):
            text = [i for i in tab.canvas.find_all() if tab.canvas.type(i) == "text" and tab.canvas.itemcget(i, "text") == name]
            assert text and tab.canvas.bbox(text[0])[2] <= tab.canvas.winfo_width()
        assert fh >= 0.95 * (tab.canvas.winfo_height() - 2 * p(10)) or (w, h) == (1200, 1000)  # not cut by the width
        heights.append(fh)
    assert heights[0] >= p(90) and heights[1] > heights[0] and heights[2] >= p(400) and heights[3] == heights[0]


def test_the_wheel_zooms_about_the_pointer(tab, photo):
    from types import SimpleNamespace
    tab._load_photo(photo)
    c = tab.canvas
    c.zoom_by(2.0)
    fx, fy, fw, fh = c._frame

    def under(x, y):
        left, top, right, bottom = c.box()
        return (left + (x - fx) / fw * (right - left), top + (y - fy) / fh * (bottom - top))
    at = (fx + fw // 4, fy + fh // 3)
    before = under(*at)
    for delta in (120, 120, 120, -120, 120):
        c._on_wheel(SimpleNamespace(delta=delta, x=at[0], y=at[1]))
        assert under(*at) == pytest.approx(before, abs=0.01)
    middle = under(fx + fw / 2, fy + fh / 2)
    c.zoom_by(1.5)                       # the buttons: about the middle
    assert under(fx + fw / 2, fy + fh / 2) == pytest.approx(middle, abs=0.01)


def test_without_lines_the_words_do_not_speak_of_lines(tab, photo):
    tab.document_var.set("Passport size 35 x 45 mm (general)")
    tab._on_document()
    assert "3. Put the face in the middle." in tab.canvas.placeholder_hint
    tab.document_var.set("United States visa")
    tab._on_document()
    assert "3. Put the head between the lines." in tab.canvas.placeholder_hint
    tab._load_photo(photo)
    assert tab.status_var.get() == "Photo opened. Put the head between the lines."
    for name in ("Passport size 35 x 45 mm (general)", "United States passport (file only)"):
        tab.document_var.set(name)
        tab._on_document()
        tab._load_photo(photo)
        assert tab.status_var.get() == "Photo opened. Put the face in the middle."


def test_the_philippine_passport_has_a_line_and_no_entry(tab):
    assert tab.philippine_lbl.cget("text") == "Philippine passport: the photo is taken at the office."
    assert not any("philippine" in name.lower() for name in tab.document_box.cget("values"))
