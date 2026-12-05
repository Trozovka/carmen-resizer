"""The hand-over from worker threads to the window: nothing of Tk is
touched from a worker thread, results arrive on the UI thread through
the queue."""
import threading
import time
import tkinter as tk

import pytest

pytest.importorskip("tkinterdnd2")

from tkinterdnd2 import TkinterDnD  # noqa: E402

from app.gui import ui_queue  # noqa: E402
from app.gui.ui_queue import UiQueue, run_in_background  # noqa: E402
from tests.conftest import pump  # noqa: E402


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


def test_post_from_worker_runs_later_on_the_ui_thread(tk_root):
    q = UiQueue(tk_root)
    ran_on = []
    t = threading.Thread(target=lambda: q.post(lambda: ran_on.append(threading.get_ident())))
    t.start()
    t.join()
    assert ran_on == []  # not run by the worker itself
    assert pump(tk_root, lambda: ran_on)
    assert ran_on == [threading.get_ident()]
    q.close()


def test_post_on_the_ui_thread_runs_at_once(tk_root):
    q = UiQueue(tk_root)
    seen = []
    q.post(seen.append, 1)
    assert seen == [1]
    q.close()


def test_post_latest_keeps_only_the_newest_and_keeps_order(tk_root):
    q = UiQueue(tk_root)
    seen = []

    def worker():
        q.post(seen.append, "start")
        for i in range(50):
            q.post_latest("progress", seen.append, i)
        q.post(seen.append, "done")

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    q.drain()
    assert seen == ["start", 49, "done"]
    q.close()


def test_drop_latest_forgets_a_waiting_call(tk_root):
    q = UiQueue(tk_root)
    seen = []
    t = threading.Thread(target=lambda: q.post_latest("frame", seen.append, "old frame"))
    t.start()
    t.join()
    q.drop_latest("frame")
    q.drain()
    assert seen == []
    q.close()


def test_run_in_background_result_and_error_arrive_on_ui_thread(tk_root):
    q = UiQueue(tk_root)
    main = threading.get_ident()
    got = {}

    def work():
        got["work_thread"] = threading.get_ident()
        return 42

    run_in_background(work, q, on_done=lambda r: got.update(result=r, done_thread=threading.get_ident()))
    assert pump(tk_root, lambda: "result" in got)
    assert got["result"] == 42 and got["done_thread"] == main and got["work_thread"] != main

    def bad():
        raise ValueError("no good")

    run_in_background(bad, q, on_error=lambda e: got.update(error=e, error_thread=threading.get_ident()))
    assert pump(tk_root, lambda: "error" in got)
    assert isinstance(got["error"], ValueError) and got["error_thread"] == main
    q.close()


def test_only_the_ui_thread_ever_calls_after(tk_root, monkeypatch):
    callers = []
    real_after = tk.Misc.after

    def spy(self, *args, **kwargs):
        callers.append(threading.get_ident())
        return real_after(self, *args, **kwargs)

    monkeypatch.setattr(tk.Misc, "after", spy)
    q = UiQueue(tk_root)
    done = []
    threads = [threading.Thread(target=lambda: [q.post(done.append, 1), q.post_latest("k", done.append, 2)])
               for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert pump(tk_root, lambda: len(done) >= 6)
    assert callers and set(callers) == {threading.get_ident()}
    q.close()


def test_closed_queue_ignores_late_results(tk_root):
    frame = tk.Frame(tk_root)
    q = UiQueue(frame)
    seen = []
    frame.destroy()
    t = threading.Thread(target=lambda: q.post(seen.append, 1))
    t.start()
    t.join()
    for _ in range(10):
        tk_root.update()
        time.sleep(0.01)
    assert seen == []


# --- the tabs with REAL worker threads ---------------------------------------

def test_single_photo_is_opened_and_reduced_off_the_ui_thread(tk_root, tmp_path, sample_image_path, monkeypatch):
    from app.gui import photo_tab as photo_tab_mod
    from app.gui.photo_tab import PhotoTab

    assert ui_queue.SYNCHRONOUS is False
    main = threading.get_ident()
    threads = {}
    real_load, real_save = photo_tab_mod.load_image, photo_tab_mod.save_to_target_mb
    monkeypatch.setattr(photo_tab_mod, "load_image",
                        lambda p: (threads.__setitem__("load", threading.get_ident()), real_load(p))[1])
    monkeypatch.setattr(photo_tab_mod, "save_to_target_mb",
                        lambda *a, **k: (threads.__setitem__("save", threading.get_ident()), real_save(*a, **k))[1])

    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])
    assert tab.pil_image is None  # not yet: the photo is read by a worker
    assert pump(tk_root, lambda: tab.pil_image is not None)

    tab._reduce_single(0.2)
    assert str(tab.reduce_btn.cget("state")) == "disabled"  # busy while the worker runs
    assert pump(tk_root, lambda: tab.status_var.get().startswith("Saved"))
    assert str(tab.reduce_btn.cget("state")) == "normal"
    assert threads["load"] != main and threads["save"] != main
    out = tmp_path / "resized photo" / "sample.jpg"
    assert out.is_file() and out.stat().st_size <= 0.2 * 1024 * 1024 * 1.1
    tab.destroy()


def test_video_is_probed_and_previewed_off_the_ui_thread(tk_root, sample_video_short_path, monkeypatch):
    from app import video as video_mod
    from app.gui.split_tab import SplitVideoTab

    main = threading.get_ident()
    threads = {}
    real_probe, real_extract = video_mod.probe, video_mod.extract_frame_at
    monkeypatch.setattr(video_mod, "probe",
                        lambda *a: (threads.__setitem__("probe", threading.get_ident()), real_probe(*a))[1])
    monkeypatch.setattr(video_mod, "extract_frame_at",
                        lambda *a: (threads.__setitem__("grab", threading.get_ident()), real_extract(*a))[1])

    tab = SplitVideoTab(tk_root)
    tab._load_video(sample_video_short_path)
    assert tab.info is None  # still being read
    assert pump(tk_root, lambda: tab.preview_image is not None)
    assert tab.video_path == sample_video_short_path and tab.info is not None
    assert threads["probe"] != main and threads["grab"] != main
    tab.destroy()


def test_a_newer_choice_wins_over_a_slow_older_one(tk_root, sample_image_path, sample_png_path, monkeypatch):
    from app.gui import photo_tab as photo_tab_mod
    from app.gui.photo_tab import PhotoTab

    real_load = photo_tab_mod.load_image

    def slow_for_jpg(path):
        if path.endswith(".jpg"):
            time.sleep(0.4)
        return real_load(path)

    monkeypatch.setattr(photo_tab_mod, "load_image", slow_for_jpg)
    tab = PhotoTab(tk_root)
    tab._load_selection([sample_image_path])   # slow
    tab._load_selection([sample_png_path])     # quick, chosen later
    assert pump(tk_root, lambda: tab.pil_image is not None)
    time.sleep(0.6)
    for _ in range(10):
        tk_root.update()
    assert tab.selected_paths == [sample_png_path]
    assert tab.pil_image.size == (800, 600)
    tab.destroy()
