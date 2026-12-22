"""The December icon (picture with a resize arrow, white on orange) is the
one the program shows: window and taskbar, the dialogs, About and the
"new version is ready" notice."""
from pathlib import Path

from PIL import Image

from app.gui import theme
from test_freemium import tk_root  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _labels(widget):
    out = []
    for w in widget.winfo_children():
        if w.winfo_class() == "Label":
            out.append(w)
        out.extend(_labels(w))
    return out


def test_the_icon_file_is_the_orange_one():
    ico = Image.open(theme.icon_path())
    assert max(ico.ico.sizes()) >= (256, 256), "a large picture for the taskbar"
    ico.size = max(ico.ico.sizes())
    r, g, b = ico.convert("RGB").getpixel((ico.size[0] // 2, ico.size[1] // 12))
    assert r > g + 60 and g > b + 60 and r > 200, "orange tile"


def test_window_and_installer_use_the_icon():
    main = (ROOT / "app" / "gui" / "main.py").read_text(encoding="utf-8")
    assert "self.iconbitmap(default=str(theme.icon_path()))" in main      # Windows: window, taskbar, dialogs
    assert "self.iconphoto(True, self._icon_photo)" in main               # Linux: the same
    assert "askyesno" not in main[main.index("def _handle_update_result"):main.index("def launch_main_window")]
    build = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "carmen.ico" in build
    assert "carmen.ico" in (ROOT / "installer.iss").read_text(encoding="utf-8")


def test_about_shows_the_icon(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    d = dialogs.AboutDialog(tk_root)
    assert d._icon_img is not None and d._icon_img.width() == theme.px(48)
    assert str(d.icon_lbl.cget("image")) == str(d._icon_img)
    d.destroy()


def test_new_version_notice_shows_the_icon_and_opens_the_page_only_on_yes(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    answers = []
    d = dialogs.UpdateDialog(tk_root, "9.9.9", answers.append)
    assert str(d.icon_lbl.cget("image")) == str(d._icon_img)
    texts = [w.cget("text") for w in _labels(d.body)]
    assert "A new version is ready" in texts
    assert "Carmen Resizer 9.9.9 is ready. Open the download page?" in texts
    d._answer(True)
    d._answer(False)  # a second press does nothing
    assert answers == [True]
    d = dialogs.UpdateDialog(tk_root, "9.9.9", answers.append)
    d._answer(False)
    assert answers == [True, False]


def test_main_window_opens_the_notice_not_a_system_box(monkeypatch):
    from app.gui import main as main_mod
    seen, opened = [], []
    monkeypatch.setattr(main_mod, "UpdateDialog", lambda parent, version, answered: seen.append((version, answered)))
    monkeypatch.setattr(main_mod.webbrowser, "open", opened.append)
    main_mod.MainWindow._handle_update_result(
        object(), {"status": "update_available", "latest_version": "9.9.9", "url": "https://example.org/d"}, True)
    assert seen[0][0] == "9.9.9"
    seen[0][1](False)
    assert opened == []
    seen[0][1](True)
    assert opened == ["https://example.org/d"]
