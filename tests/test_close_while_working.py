"""Closing the program while a file is being made asks first. A yes
stops the work (the file being made is removed) before the window goes.
In its own file: the main window needs its own Tk root."""
import pytest

pytest.importorskip("tkinterdnd2")


def test_closing_while_working_asks_first(monkeypatch):
    from app.gui import main as main_mod
    monkeypatch.setattr(main_mod, "check_for_update",
                        lambda: {"status": "error", "latest_version": None, "url": None})
    try:
        win = main_mod.MainWindow()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    win.split_tab._busy = True
    stopped = []
    monkeypatch.setattr(win.split_tab, "stop_work", lambda wait_s=10.0: stopped.append(True))
    asked = []
    monkeypatch.setattr(main_mod, "QuestionDialog", lambda *a, **k: asked.append(k))
    win._on_close()
    assert asked and asked[0]["no"] == "Go on working" and win.winfo_exists() and not stopped
    asked[0]["answered"](False)
    assert win.winfo_exists() and not stopped
    asked[0]["answered"](True)
    assert stopped
