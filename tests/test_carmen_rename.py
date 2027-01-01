"""The new name (Carmen Resizer, 1.3.0), the settings carried over from
the folder of the old name, the update key, and the logo pictures."""
import json
import os
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app import license as license_mod
from app import update_check
from app.gui import theme
from app.version import APP_NAME, APP_VERSION

REPO = Path(__file__).resolve().parent.parent


# --- name and version --------------------------------------------------------

def test_name_and_version():
    assert APP_NAME == "Carmen Resizer"
    assert APP_VERSION == "1.7.0"


def test_version_is_the_same_everywhere_it_is_written():
    info = (REPO / "version_info.txt").read_text(encoding="utf-8")
    assert "filevers=(1, 7, 0, 0)" in info and "prodvers=(1, 7, 0, 0)" in info
    assert info.count("u'1.7.0.0'") == 2
    iss = (REPO / "installer.iss").read_text(encoding="utf-8")
    assert "AppVersion=1.7.0" in iss and "VersionInfoVersion=1.7.0" in iss
    settings_lines = "\n".join(ln for ln in iss.splitlines() if not ln.startswith(";"))
    assert "1.2.0" not in info and "1.2.0" not in settings_lines


def test_installer_keeps_its_id_and_takes_the_new_names():
    iss = (REPO / "installer.iss").read_text(encoding="utf-8")
    assert "AppId={{7B6C2B0E-51D4-4D0B-8E57-3A0C5D2E91A4}}" in iss  # never change: it makes an update an update
    assert "AppName=Carmen Resizer" in iss
    assert r"DefaultDirName={autopf}\Carmen Resizer" in iss
    assert "OutputBaseFilename=CarmenResizerSetup" in iss
    assert r"SetupIconFile=assets\carmen.ico" in iss
    # the old program file and the old shortcuts are taken away by an update
    delete = iss.split("[InstallDelete]")[1].split("\n[")[0]
    assert r"{app}\SimplePhotoVideoResizer.exe" in delete
    assert r"{autoprograms}\Simple Photo & Video Resizer" in delete
    assert r"{autodesktop}\Simple Photo & Video Resizer.lnk" in delete
    # outside [InstallDelete] and the comments the old name is gone
    rest = iss.replace(delete, "")
    lines = [ln for ln in rest.splitlines() if not ln.strip().startswith(";")]
    assert not [ln for ln in lines if "Simple" in ln or "Kantan" in ln]


def test_no_old_name_in_text_a_user_can_see():
    """Every text in the app's code, the file details and the notices.
    The old name may stand only where the old folder and the old update
    key are named. About shows the source under its present address."""
    from app.gui import dialogs
    assert dialogs.SOURCE_SHOWN == "github.com/Trozovka/carmen-resizer"
    assert dialogs.SOURCE_URL == "https://" + dialogs.SOURCE_SHOWN
    allowed = ('OLD_APP_DATA_FOLDER_NAME = "SimplePhotoVideoResizer"',
               'OLD_MANIFEST_KEY = "simple-photo-video-resizer"')
    files = list((REPO / "app").rglob("*.py")) + [REPO / "main.py", REPO / "version_info.txt",
                                                  REPO / "THIRD-PARTY-NOTICES.md"]
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if any(a in line for a in allowed):
                continue
            if f.suffix == ".py" and not re.search(r"[\"']", line):
                continue  # a comment or code without any text
            low = line.lower()
            for bad in ("simple photo", "simplephoto", "simple-photo", "kantan", "simple resizer"):
                if bad in low:
                    assert "was called" in low or "(simple photo & video resizer)" in low, f"{f.name}: {line}"


def test_how_to_and_licence_texts_have_no_old_name_and_no_gmail():
    from app.gui import dialogs
    text = " ".join(h + " " + b for h, b in dialogs.HOW_TO_USE) + dialogs.FREE_TEXT + dialogs.PRO_TEXT
    for bad in ("Simple", "Kantan", "gmail", "Trozovka", "—", "–"):
        assert bad not in text


# --- the fence ---------------------------------------------------------------

def test_fence_the_real_settings_folder_is_out_of_reach():
    """Even a part of the app that asks for the real folder (not the
    per-test one) lands inside the throw-away folder of this test run."""
    import tempfile
    fence = license_mod._settings_base()
    assert fence.name.startswith("carmen-resizer-tests-")
    assert fence.parent.resolve() == Path(tempfile.gettempdir()).resolve()
    assert Path(os.environ["APPDATA"]) == fence and Path(os.environ["XDG_CONFIG_HOME"]) == fence
    for real in (Path.home() / "AppData" / "Roaming", Path.home() / ".config"):
        assert fence != real and real not in fence.parents
    # and the folder each test gets is not the real one either
    assert "isolated_appdata" in str(license_mod.app_data_dir())


# --- settings carried over from the old folder ---------------------------------

@pytest.fixture
def real_app_data_dir(tmp_path, monkeypatch):
    """The real app_data_dir() (not the per-test stand-in), on a base
    folder of this test alone."""
    base = tmp_path / "base"
    base.mkdir()
    monkeypatch.setenv("APPDATA", str(base))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    monkeypatch.setattr(license_mod, "app_data_dir", license_mod.REAL_APP_DATA_DIR_FOR_TESTS)
    license_mod._carry_over_checked.clear()
    yield base, license_mod
    license_mod._carry_over_checked.clear()


def _snapshot(folder: Path) -> dict:
    return {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in sorted(folder.iterdir())}


def test_first_start_copies_licence_trial_and_settings_from_the_old_folder(real_app_data_dir):
    base, lic = real_app_data_dir
    old = base / "SimplePhotoVideoResizer"
    old.mkdir()
    (old / "activation.json").write_text(json.dumps(
        {"license_key": "0A1B2C3D-4E5F6A7B-8C9D0E1F-2A3B4C5D", "fingerprint": lic.get_machine_fingerprint()}), encoding="utf-8")
    (old / "trial.json").write_text(json.dumps({"started": 1000.0}), encoding="utf-8")
    (old / "settings.json").write_text(json.dumps({"look": "night"}), encoding="utf-8")
    (old / "written_files.json").write_text("[]", encoding="utf-8")
    (old / "debug.log").write_text("old log", encoding="utf-8")
    before = _snapshot(old)

    new = lic.app_data_dir()
    assert new == base / "CarmenResizer"
    for name in ("activation.json", "trial.json", "settings.json", "written_files.json"):
        assert (new / name).read_bytes() == (old / name).read_bytes()
    assert not (new / "debug.log").exists()
    assert json.loads((new / "carried-over.json").read_text(encoding="utf-8"))["copied"] == [
        "activation.json", "trial.json", "settings.json", "written_files.json"]
    assert _snapshot(old) == before  # the old folder is left exactly as it was
    # a sold Pro key keeps working, and the trial date is the old one
    assert lic.status()["plan"] == "pro"
    assert json.loads((new / "trial.json").read_text(encoding="utf-8"))["started"] == 1000.0


def test_copy_is_made_once_only(real_app_data_dir):
    base, lic = real_app_data_dir
    old = base / "SimplePhotoVideoResizer"
    old.mkdir()
    (old / "trial.json").write_text(json.dumps({"started": 1000.0}), encoding="utf-8")
    new = lic.app_data_dir()
    (new / "trial.json").write_text(json.dumps({"started": 2000.0}), encoding="utf-8")
    (old / "settings.json").write_text("{}", encoding="utf-8")  # turns up later: not copied any more
    lic._carry_over_checked.clear()  # as on the next start of the program
    assert lic.app_data_dir() == new
    assert json.loads((new / "trial.json").read_text(encoding="utf-8"))["started"] == 2000.0
    assert not (new / "settings.json").exists()
    assert lic.carry_over_old_settings(new, old) == []


def test_a_file_already_in_the_new_folder_is_not_replaced(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir(); new.mkdir()
    (old / "activation.json").write_text("old", encoding="utf-8")
    (old / "trial.json").write_text("old", encoding="utf-8")
    (new / "activation.json").write_text("new", encoding="utf-8")
    assert license_mod.carry_over_old_settings(new, old) == ["trial.json"]
    assert (new / "activation.json").read_text(encoding="utf-8") == "new"
    assert (old / "activation.json").read_text(encoding="utf-8") == "old"


def test_new_install_without_an_old_folder_starts_a_trial(real_app_data_dir):
    base, lic = real_app_data_dir
    new = lic.app_data_dir()
    assert json.loads((new / "carried-over.json").read_text(encoding="utf-8"))["copied"] == []
    assert not (base / "SimplePhotoVideoResizer").exists()  # the old folder is never made
    st = lic.status()
    assert st == {"plan": "trial", "trial_days_left": lic.TRIAL_DAYS}


def test_activation_of_another_computer_is_not_pro_after_the_copy(real_app_data_dir):
    base, lic = real_app_data_dir
    old = base / "SimplePhotoVideoResizer"
    old.mkdir()
    (old / "activation.json").write_text(json.dumps({"license_key": "K", "fingerprint": "0" * 64}),
                                         encoding="utf-8")
    lic.app_data_dir()
    assert lic.status()["plan"] == "trial"


def test_licence_code_is_unchanged():
    root = Path(__file__).resolve().parent.parent
    files = [root / "main.py", root / "README.md", root / "installer.iss", root / "requirements.txt"]
    files += sorted((root / "app").rglob("*.py"))
    for f in files:
        assert "gumroad" not in f.read_text(encoding="utf-8").lower(), f.name
    assert not hasattr(license_mod, "GUMROAD_PRODUCT_ID") and not hasattr(license_mod, "verify_license_online")
    assert license_mod.ACTIVATION_FILENAME == "activation.json" and license_mod.TRIAL_FILENAME == "trial.json"


# --- update check ----------------------------------------------------------------

def _manifest(payload):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def test_update_check_reads_the_new_key_first():
    assert update_check.MANIFEST_KEY == "carmen-resizer"
    manifest = {"carmen-resizer": {"version": "99.0.0", "url": "https://example.com/new"},
                "simple-photo-video-resizer": {"version": "1.2.0", "url": "https://example.com/old"}}
    with patch.object(update_check.requests, "get", return_value=_manifest(manifest)) as get:
        result = update_check.check_for_update()
    assert result == {"status": "update_available", "latest_version": "99.0.0", "url": "https://example.com/new"}
    assert get.call_args.kwargs["headers"]["User-Agent"] == "CarmenResizer-App"


def test_update_check_falls_back_to_the_old_key():
    manifest = {"simple-photo-video-resizer": {"version": "99.0.0", "url": "https://example.com/old"}}
    with patch.object(update_check.requests, "get", return_value=_manifest(manifest)):
        result = update_check.check_for_update()
    assert result == {"status": "update_available", "latest_version": "99.0.0", "url": "https://example.com/old"}
    manifest["simple-photo-video-resizer"]["version"] = "1.2.0"  # what the manifest says today
    with patch.object(update_check.requests, "get", return_value=_manifest(manifest)):
        assert update_check.check_for_update()["status"] == "up_to_date"


# --- logo ------------------------------------------------------------------------

LOGO = REPO / "assets" / "logo"


def _drawing_parts(svg: str) -> list[str]:
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    return re.findall(r"<(?:path|circle|g)\b[^>]*>", svg)


@pytest.mark.parametrize("ground,colour", [("teal", "#FFFFFF"), ("light", "#00695C")])
def test_header_holds_the_given_logo_unchanged_plus_one_word(ground, colour):
    logo = _drawing_parts((LOGO / f"carmen-logo-on-{ground}.svg").read_text(encoding="utf-8"))
    header = _drawing_parts((LOGO / f"carmen-resizer-header-on-{ground}.svg").read_text(encoding="utf-8"))
    assert len(logo) == 5  # group, C, fold, dot, the word "carmen"
    assert header[:5] == logo  # every part of the given logo, letter for letter
    assert len(header) == 6 and header[5].endswith(f'fill="{colour}"/>')  # only "Resizer" is added
    assert '#FF8A65' in header[3]  # the coral dot


def test_header_pictures_for_the_usual_screen_scalings():
    from PIL import Image
    for scaling in (1.0, 1.25, 1.34, 1.5, 1.75, 2.0, 2.5, 3.0):
        h = int(round(theme.LOGO_HEIGHT * scaling))
        for ground in ("teal", "light"):
            f = LOGO / f"carmen-resizer-header-on-{ground}-h{h}.png"
            assert f.is_file(), f"no picture drawn for {scaling:.0%} ({h} px)"
            with Image.open(f) as img:
                assert img.height == h and img.mode == "RGBA"


def test_logo_image_is_flat_on_the_bar_colour_at_any_height():
    for h in (30, 40, 41, 60, 120):  # 41 and 120 have no file of their own
        img = theme.logo_image("teal", h, theme.BAR_BG)
        assert img is not None and img.height == h and img.mode == "RGB"
        assert img.getpixel((img.width - 1, 0)) == (0x00, 0x69, 0x5C)  # corner: the bar's teal
        colours = img.getcolors(maxcolors=100000)
        assert max(c for c, _ in colours) and (255, 255, 255) in [rgb for _, rgb in colours]
    light = theme.logo_image("light", 30, theme.SURFACE)
    assert light.getpixel((light.width - 1, 0)) == (255, 255, 255)
    assert (0x00, 0x69, 0x5C) in [rgb for _, rgb in light.getcolors(maxcolors=100000)]


def test_icon_is_the_given_carmen_icon():
    assert theme.icon_path().name == "carmen.ico" and theme.icon_path().is_file()
    assert not (REPO / "assets" / "app.ico").exists()
    from PIL import Image
    with Image.open(theme.icon_path()) as ico:
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(ico.info["sizes"])


# --- with a real window ----------------------------------------------------------

pytest.importorskip("tkinterdnd2")


@pytest.fixture
def main_window(monkeypatch):
    from app.gui import main as main_mod
    monkeypatch.setattr(main_mod, "check_for_update",
                        lambda: {"status": "error", "latest_version": None, "url": None})
    try:
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    win.update()
    yield win
    win.destroy()


def test_top_bar_shows_the_logo_and_the_gear_stays_top_right(main_window):
    win = main_window
    assert win.title() == "Carmen Resizer"
    assert win.bar.cget("bg").upper() == "#00695C"
    assert win.title_lbl.cget("image")  # the logo picture, not written text
    assert win._logo_img.height() == theme.px(theme.LOGO_HEIGHT)
    win.update()
    bar_top, bar_h = win.bar.winfo_rooty(), win.bar.winfo_height()
    assert bar_h == theme.px(theme.BAR_HEIGHT)
    logo_mid = win.title_lbl.winfo_rooty() + win.title_lbl.winfo_height() / 2
    assert abs(logo_mid - (bar_top + bar_h / 2)) <= 1  # in the middle of the bar
    assert win.title_lbl.winfo_rootx() < win.plan_btn.winfo_rootx() < win.settings_btn.winfo_rootx()
    gear_right = win.settings_btn.winfo_rootx() + win.settings_btn.winfo_width()
    assert win.winfo_rootx() + win.winfo_width() - gear_right <= theme.px(12)
    # nothing in the bar lies over the logo
    assert win.title_lbl.winfo_rootx() + win.title_lbl.winfo_width() <= win.plan_btn.winfo_rootx()
    assert [win.notebook.tab(i, "text").split(" (")[0] for i in range(3)] == ["Resize Photo", "Resize Video", "Split Video"]
    labels = [text for text, _ in win.menu_items()]
    assert len(labels) == 5 and not [t for t in labels if "Day" in t or "Night" in t]


def test_about_shows_the_light_logo_and_the_new_name(main_window, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    d = dialogs.AboutDialog(main_window)
    assert d.title() == "About Carmen Resizer"
    assert d.logo_lbl.cget("image")
    texts = [w.cget("text") for w in d.body.winfo_children() if w.winfo_class() == "Label"]
    assert "Version 1.7.0" in texts
    assert not [t for t in texts if "Simple" in t or "Kantan" in t]
    assert "Open source, GPLv3." in texts
    opened = []
    monkeypatch.setattr(dialogs.webbrowser, "open", opened.append)
    assert d.source_link.cget("text") == "github.com/Trozovka/carmen-resizer"
    d.update()
    d.source_link.event_generate("<Button-1>")
    d.update()
    assert opened == ["https://github.com/Trozovka/carmen-resizer"]
    d.destroy()


def test_licence_file_is_gplv3_and_goes_into_the_installer():
    text = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in text[:200] and "Version 3, 29 June 2007" in text[:200]
    assert 'Source: "LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"' in (REPO / "installer.iss").read_text(
        encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "GPLv3" in readme and "closed-source" not in readme and "closed source" not in readme


def test_passport_photo_is_the_fourth_tab_with_the_pro_mark_in_free(main_window, monkeypatch):
    win = main_window
    assert win.notebook.tab(3, "text").split(" (")[0] == "Passport Photo"
    from app import license as license_mod
    monkeypatch.setattr(license_mod, "status", lambda: {"plan": "free", "trial_days_left": 0})
    win.refresh_plan()
    assert win.notebook.tab(3, "text") == "Passport Photo (Pro)" and win.notebook.tab(2, "text") == "Split Video (Pro)"
