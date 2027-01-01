"""Free, trial and Pro: what each may do, and the Settings dialogs."""
import json

import pytest

from app import license as license_mod

DAY = 86400


def _start_trial(days_ago: float, now: float = 1_000_000_000.0) -> float:
    (license_mod.app_data_dir() / license_mod.TRIAL_FILENAME).write_text(
        json.dumps({"started": now - days_ago * DAY}))
    return now


def test_first_start_begins_a_30_day_trial():
    assert license_mod.TRIAL_DAYS == 30
    assert license_mod.status(now=1000.0) == {"plan": "trial", "trial_days_left": 30}
    assert license_mod.plan_line(license_mod.status(now=1000.0)) == "Free trial of Pro: 30 days left"


def test_trial_counts_down_and_ends():
    now = _start_trial(29.5)
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 1}
    assert license_mod.plan_line(license_mod.status(now)) == "Free trial of Pro: 1 day left"
    now = _start_trial(30)
    assert license_mod.status(now) == {"plan": "free", "trial_days_left": 0}
    assert not license_mod.pro_allowed(now)


def test_clock_set_back_does_not_extend_the_trial():
    assert license_mod.status(_start_trial(-5))["plan"] == "free"


def test_damaged_trial_file_means_free_not_a_crash():
    (license_mod.app_data_dir() / license_mod.TRIAL_FILENAME).write_text("not json")
    assert license_mod.status() == {"plan": "free", "trial_days_left": 0}


def test_activated_key_is_pro_even_after_the_trial():
    now = _start_trial(400)
    license_mod._save_activation("KEY", license_mod.get_machine_fingerprint())
    assert license_mod.status(now) == {"plan": "pro", "trial_days_left": 0}
    assert license_mod.plan_line(license_mod.status(now)) == "Pro is active on this computer"


def test_key_from_another_computer_is_not_pro():
    now = _start_trial(400)
    license_mod._save_activation("KEY", "another-machine")
    assert license_mod.status(now)["plan"] == "free"


# --- the second copy of the trial start date ---------------------------------

def _trial_files():
    return license_mod._trial_file(), license_mod._trial_copy_file()


def test_first_start_writes_the_start_date_twice_and_calls_no_server(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("the trial never calls the server")
    monkeypatch.setattr(license_mod, '_shop_call', no_call)
    now = 1_700_000_000.0
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 30}
    main, copy = _trial_files()
    assert main.parent != copy.parent and license_mod.app_data_dir() not in copy.parents
    assert json.loads(main.read_text())["started"] == now
    assert json.loads(copy.read_text())["started"] == now


def test_deleting_one_copy_does_not_restart_the_trial():
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    later = now + 31 * DAY
    main.unlink()
    assert license_mod.status(later) == {"plan": "free", "trial_days_left": 0}
    assert json.loads(main.read_text())["started"] == now  # put back
    copy.unlink()
    assert license_mod.status(later) == {"plan": "free", "trial_days_left": 0}
    assert json.loads(copy.read_text())["started"] == now


def test_the_earlier_date_wins_and_both_copies_agree_again():
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    # the plain file is given a later start by hand
    main.write_text(json.dumps({"started": now + 25 * DAY}))
    assert license_mod.status(now + 29.5 * DAY) == {"plan": "trial", "trial_days_left": 1}
    assert license_mod.status(now + 30 * DAY)["plan"] == "free"
    assert json.loads(main.read_text())["started"] == now
    # the plain file is the earlier one: the copy follows it
    main.write_text(json.dumps({"started": now - 10 * DAY}))
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 20}
    assert json.loads(copy.read_text())["started"] == now - 10 * DAY
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 20}


def test_trial_of_an_earlier_version_goes_on_unchanged():
    now = _start_trial(12)  # only the plain file, as earlier versions wrote it
    main, copy = _trial_files()
    before = main.read_bytes()
    assert not copy.exists()
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 18}
    assert main.read_bytes() == before
    assert json.loads(copy.read_text())["started"] == now - 12 * DAY


def test_a_changed_or_borrowed_second_copy_ends_the_trial(monkeypatch):
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    good = copy.read_text()
    # the date in the copy changed by hand
    copy.write_text(json.dumps(dict(json.loads(good), started=now + 20 * DAY)))
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}
    # not readable at all: free, not a crash
    copy.write_text("not json")
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}
    # the genuine copy again: the trial goes on
    copy.write_text(good)
    assert license_mod.status(now + DAY) == {"plan": "trial", "trial_days_left": 29}
    # a copy brought over from another computer
    monkeypatch.setattr(license_mod, "get_machine_fingerprint", lambda: "9" * 64)
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}


def test_second_copy_that_cannot_be_written_never_costs_the_trial(tmp_path, monkeypatch):
    blocker = tmp_path / "a-file-not-a-folder"
    blocker.write_text("x")
    monkeypatch.setattr(license_mod, "_trial_copy_file", lambda: blocker / "inside" / "start.json")
    now = 1_700_000_000.0
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 30}
    assert license_mod.status(now + 3 * DAY) == {"plan": "trial", "trial_days_left": 27}


def test_buy_link_and_price():
    assert license_mod.BUY_URL == "https://captainmunar.com/carmen/#buy"
    assert license_mod.PRO_PRICE_TEXT == "USD 12, one payment"


def test_suggestion_mail_goes_to_the_public_address():
    from app.gui.dialogs import suggestion_mail_url
    url = suggestion_mail_url("  Please add WebP & HEIC  ")
    assert url.startswith("mailto:hello@captainmunar.com?subject=Carmen%20Resizer%20suggestion")
    assert url.endswith("body=Please%20add%20WebP%20%26%20HEIC")


# --- the screens, with a real Tk window ---------------------------------

pytest.importorskip("tkinterdnd2")
from tkinterdnd2 import TkinterDnD  # noqa: E402


@pytest.fixture(autouse=True)
def _inline(background_inline):
    pass


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def no_dialogs(monkeypatch):
    """Records which "part of Pro" dialogs would have opened."""
    from app.gui import dialogs
    asked = []
    monkeypatch.setattr(dialogs, "ProNeededDialog", lambda parent, what, on_changed=None: asked.append(what))
    return asked


def _free(monkeypatch):
    monkeypatch.setattr(license_mod, "trial_days_left", lambda now=None: 0)


def test_free_version_opens_one_photo_and_explains(tk_root, monkeypatch, no_dialogs, sample_image_path, tmp_path):
    from app.gui.photo_tab import PhotoTab
    _free(monkeypatch)
    second = tmp_path / "second.jpg"
    second.write_bytes(open(sample_image_path, "rb").read())
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path, str(second)])
    assert tab.selected_paths == [sample_image_path]
    assert no_dialogs == ["Many photos in one go"]
    tab.destroy()


def test_trial_allows_many_photos(tk_root, no_dialogs, sample_image_path, tmp_path):
    from app.gui.photo_tab import PhotoTab
    second = tmp_path / "second.jpg"
    second.write_bytes(open(sample_image_path, "rb").read())
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path, str(second)])
    assert len(tab.selected_paths) == 2 and no_dialogs == []
    tab.destroy()


def test_free_version_single_photo_needs_no_question(tk_root, monkeypatch, no_dialogs, sample_image_path):
    from app.gui.photo_tab import PhotoTab
    _free(monkeypatch)
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    assert tab.selected_paths == [sample_image_path] and no_dialogs == []
    tab.destroy()


def test_free_version_does_not_split(tk_root, monkeypatch, no_dialogs):
    from app.gui.split_tab import SplitVideoTab
    _free(monkeypatch)
    tab = SplitVideoTab(tk_root)
    tab.video_path, tab.info = "x.mp4", object()
    started = []
    monkeypatch.setattr(tab, "_pause_player_if_playing", lambda: started.append(1))
    tab._on_split()
    assert no_dialogs == ["Split Video"] and started == []
    tab.video_path = tab.info = None
    tab.destroy()


def test_dialogs_open_and_close(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    for make in (lambda: dialogs.LicenceDialog(tk_root), lambda: dialogs.SuggestDialog(tk_root),
                 lambda: dialogs.AboutDialog(tk_root), lambda: dialogs.HowToDialog(tk_root),
                 lambda: dialogs.ProNeededDialog(tk_root, "Split Video"),
                 lambda: dialogs.QuestionDialog(tk_root, "Licence", "Question?", "Move it here", "Cancel",
                                                lambda yes: None)):
        d = make()
        d.update_idletasks()
        d.destroy()


def test_about_has_no_university_line_and_names_the_author():
    import inspect
    from app.gui import dialogs
    src = inspect.getsource(dialogs)
    assert "Mapua" not in src and "University" not in src
    assert "Made by John Winsome Munar, Master Mariner." in src
    assert "captainmunar.com" in src


def test_suggest_needs_a_few_words(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    opened = []
    monkeypatch.setattr(dialogs.webbrowser, "open", opened.append)
    d = dialogs.SuggestDialog(tk_root)
    d._send()
    assert opened == [] and "few words" in d.status_lbl.cget("text")
    d.text.insert("1.0", "Add a bigger preview please")
    d._send()
    assert len(opened) == 1 and opened[0].startswith("mailto:hello@captainmunar.com")
    d.destroy()


def _labels(widget):
    out = []
    for w in widget.winfo_children():
        if w.winfo_class() in ("Label", "TButton"):
            out.append(w.cget("text"))
        out.extend(_labels(w))
    return out


def test_licence_dialog_free_shows_lost_key_line_and_privacy(tk_root, monkeypatch):
    from app.gui import dialogs
    from app import licence_server
    _free(monkeypatch)
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    d = dialogs.LicenceDialog(tk_root)
    texts = _labels(d.body)
    assert "Lost your key? On " in texts and "captainmunar.com" in texts
    assert ' press "Send email in case you lost your keys".' in texts
    assert any(licence_server.PRIVACY_LINE in t for t in texts)
    d.destroy()


def test_licence_dialog_asks_before_moving_and_moves_on_yes(tk_root, monkeypatch):
    from app.gui import dialogs
    _free(monkeypatch)
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    d = dialogs.LicenceDialog(tk_root, key="CR-ABCDE-FGH12-34567-89XYZ")
    asked = []
    monkeypatch.setattr(dialogs, "QuestionDialog",
                        lambda parent, title, text, yes, no, answered: asked.append((text, yes, no, answered)))
    moved = []
    monkeypatch.setattr(d, "_activate", lambda move=False: moved.append(move))
    d._ask_move("This licence is active on another computer. Move it to this computer?")
    text, yes, no, answered = asked[0]
    assert (yes, no) == ("Move it here", "Cancel")
    answered(False)
    assert moved == []
    answered(True)
    assert moved == [True]
    d.destroy()


def test_licence_dialog_pro_has_move_to_another_computer(tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "pro", "trial_days_left": 0})
    monkeypatch.setattr(license_mod, "licence_lines", lambda now=None: {
        "offline_line": "Pro needs to go online once in the next 12 days.", "renew_line": "",
        "notice": "", "can_move_away": True})
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    d = dialogs.LicenceDialog(tk_root)
    texts = _labels(d.body)
    assert "Move to another computer" in texts
    assert "Pro needs to go online once in the next 12 days." in texts
    d.destroy()


def test_a_start_date_given_as_a_whole_number_keeps_the_second_copy_good():
    """Review of 24 Dec 2026: the second copy's check was made of the date
    as it was given (1000) but checked against the date as read back
    (1000.0), so a whole-number date ended the trial at the next start."""
    assert license_mod.status(now=1_700_000_000) == {"plan": "trial", "trial_days_left": 30}
    assert license_mod.status(now=1_700_000_000 + DAY) == {"plan": "trial", "trial_days_left": 29}
