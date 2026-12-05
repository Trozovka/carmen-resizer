"""
Hand-over from worker threads to the window.

Tkinter may only be touched from the thread that made the window. A
worker thread therefore never calls a widget and never calls after().
It puts the call into a queue (post / post_latest). The window's own
thread empties that queue on a timer that it started itself.

    self.ui = UiQueue(self)                      # in the widget, UI thread
    run_in_background(work, self.ui, on_done)    # work() runs on a thread
    self.ui.post(self.status_var.set, "Done")    # from any thread
"""
import queue
import threading
import tkinter as tk

POLL_MS = 30

# Tests set this to True: run_in_background then does the work at once on
# the calling thread, so a test can look at the result on the next line.
SYNCHRONOUS = False


class UiQueue:
    def __init__(self, widget, poll_ms: int = POLL_MS):
        self._widget = widget
        self._poll_ms = poll_ms
        self._owner = threading.get_ident()
        self._q: queue.Queue = queue.Queue()
        self._latest: dict = {}  # key -> number of its newest waiting call
        self._seq = 0
        self._latest_lock = threading.Lock()
        self._closed = False
        self._after_id = None
        try:
            widget.bind("<Destroy>", self._on_destroy, add="+")
        except tk.TclError:
            pass
        self._schedule()

    def on_ui_thread(self) -> bool:
        return threading.get_ident() == self._owner

    def post(self, fn, *args) -> None:
        """Run fn(*args) on the window's thread. Called from that thread
        already, it runs at once."""
        if self._closed:
            return
        if self.on_ui_thread():
            fn(*args)
        else:
            self._q.put((fn, args))

    def post_latest(self, key, fn, *args) -> None:
        """Like post, but of several calls with the same key that are
        still waiting, only the newest runs. For things that arrive
        faster than the screen needs them (video frames, progress
        numbers). The order against other posted calls is kept."""
        if self._closed:
            return
        if self.on_ui_thread():
            fn(*args)
            return
        with self._latest_lock:
            self._seq += 1
            self._latest[key] = self._seq
            seq = self._seq
        self._q.put((fn, args, key, seq))

    def drop_latest(self, key) -> None:
        """Forget a waiting post_latest call for this key."""
        with self._latest_lock:
            self._latest.pop(key, None)

    def drain(self) -> int:
        """Runs everything waiting. UI thread only. Returns how many
        calls were run."""
        done = 0
        while True:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            if len(item) == 4:
                fn, args, key, seq = item
                with self._latest_lock:
                    newest = self._latest.get(key) == seq
                    if newest:
                        del self._latest[key]
                if not newest:
                    continue  # a newer call for this key is waiting, or it was dropped
            else:
                fn, args = item
            done += self._run(fn, args)
        return done

    def _run(self, fn, args) -> int:
        if self._closed:
            return 0
        try:
            fn(*args)
        except tk.TclError:
            pass  # the widget was closed while the work was running
        return 1

    def _on_destroy(self, event) -> None:
        if event.widget is self._widget:
            self.close()

    def close(self) -> None:
        """Stops the timer. Later results are dropped. UI thread only."""
        self._closed = True
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except (tk.TclError, RuntimeError):
                pass
            self._after_id = None

    def _schedule(self) -> None:
        # tk.Misc.after, not widget.after: this timer is always started
        # by the UI thread itself.
        try:
            self._after_id = tk.Misc.after(self._widget, self._poll_ms, self._poll)
        except (tk.TclError, RuntimeError):
            self._closed = True

    def _poll(self) -> None:
        self._after_id = None
        if self._closed:
            return
        try:
            if not self._widget.winfo_exists():
                self._closed = True
                return
        except tk.TclError:
            self._closed = True
            return
        self.drain()
        self._schedule()


def run_in_background(work, ui: UiQueue, on_done=None, on_error=None) -> threading.Thread | None:
    """Runs work() on a worker thread. Its result goes to on_done(result)
    on the UI thread; an exception goes to on_error(exc) on the UI
    thread. The worker itself touches no widget."""

    def _target():
        try:
            result = work()
        except Exception as e:  # handed to the UI thread, never lost
            if on_error is not None:
                ui.post(on_error, e)
            return
        if on_done is not None:
            ui.post(on_done, result)

    if SYNCHRONOUS:
        _target()
        return None
    t = threading.Thread(target=_target, daemon=True)
    t.start()
    return t
