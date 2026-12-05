"""
TikTok-style dual-handle time trim control: a bar representing the
video's full length, with a left and right handle the user drags
inward to select the portion to keep. This is separate from
CropCanvas's crop rectangle -- that trims the picture area, this trims
the length.
"""
import tkinter as tk

from app.gui import theme

HANDLE_WIDTH = 14
MIN_GAP_FRAC = 0.01  # smallest allowed selection, as a fraction of total duration


class TrimBar(tk.Canvas):
    def __init__(self, parent, width=560, height=48, on_change=None, **kwargs):
        super().__init__(parent, width=width, height=height, bg=theme.SURFACE,
                          highlightthickness=1, highlightbackground=theme.LINE, **kwargs)
        self.total_duration = 0.0
        self.left_frac = 0.0
        self.right_frac = 1.0
        self.on_change = on_change

        self._dragging: str | None = None  # "left" | "right" | None

        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda _e: self._redraw())

        self._redraw()

    def retheme(self) -> None:
        self.configure(bg=theme.SURFACE, highlightbackground=theme.LINE)
        self._redraw()

    def set_duration(self, duration_s: float) -> None:
        self.total_duration = max(0.01, duration_s)
        self.left_frac = 0.0
        self.right_frac = 1.0
        self._redraw()

    def reset(self) -> None:
        self.left_frac = 0.0
        self.right_frac = 1.0
        self._redraw()
        self._notify(active_handle="left")

    def is_full_range(self) -> bool:
        return self.left_frac <= 0.0001 and self.right_frac >= 0.9999

    def get_trim_range(self) -> tuple[float, float]:
        """Returns (start_seconds, end_seconds)."""
        return self.left_frac * self.total_duration, self.right_frac * self.total_duration

    # --- geometry -----------------------------------------------------

    def _track_width(self) -> int:
        w = max(self.winfo_width(), int(self["width"]))
        return max(1, w - 2 * HANDLE_WIDTH)

    def _frac_to_x(self, frac: float) -> float:
        return HANDLE_WIDTH + frac * self._track_width()

    def _x_to_frac(self, x: float) -> float:
        frac = (x - HANDLE_WIDTH) / self._track_width()
        return max(0.0, min(1.0, frac))

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        mid_y = h // 2

        # The bar sits in the upper part; the times are written below it.
        mid_y = max(12, (h - theme.px(20)) // 2)
        self.create_rectangle(HANDLE_WIDTH, mid_y - 5, w - HANDLE_WIDTH, mid_y + 5,
                               fill=theme.LINE, outline="")

        lx = self._frac_to_x(self.left_frac)
        rx = self._frac_to_x(self.right_frac)
        self.create_rectangle(lx, mid_y - 5, rx, mid_y + 5, fill=theme.TEAL, outline="")

        for x in (lx, rx):
            self.create_rectangle(
                x - HANDLE_WIDTH / 2, 3, x + HANDLE_WIDTH / 2, 2 * mid_y - 3,
                fill=theme.TEAL, outline=theme.SURFACE, width=1,
            )

        start_s, end_s = self.get_trim_range()
        label = f"{_fmt_time(start_s)} to {_fmt_time(end_s)}  (whole video: {_fmt_time(self.total_duration)})"
        self.create_text(w // 2, h - 2, text=label, fill=theme.TEXT, font=theme.font(theme.SIZE_SMALL), anchor="s")

    # --- interaction -----------------------------------------------------

    def _on_press(self, event):
        lx = self._frac_to_x(self.left_frac)
        rx = self._frac_to_x(self.right_frac)
        if abs(event.x - lx) <= abs(event.x - rx):
            self._dragging = "left" if abs(event.x - lx) <= HANDLE_WIDTH * 1.5 else None
        else:
            self._dragging = "right" if abs(event.x - rx) <= HANDLE_WIDTH * 1.5 else None

    def _on_drag(self, event):
        if self._dragging is None:
            return
        frac = self._x_to_frac(event.x)
        if self._dragging == "left":
            self.left_frac = max(0.0, min(frac, self.right_frac - MIN_GAP_FRAC))
        else:
            self.right_frac = min(1.0, max(frac, self.left_frac + MIN_GAP_FRAC))
        self._redraw()
        self._notify(active_handle=self._dragging)

    def _on_release(self, _event):
        self._dragging = None

    def _notify(self, active_handle: str | None = None):
        if self.on_change:
            self.on_change(*self.get_trim_range(), active_handle)


def _fmt_time(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    m, s = divmod(seconds, 60)
    return f"{m}:{s:02d}"
