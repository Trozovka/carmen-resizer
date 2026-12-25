"""Parts shared by the three tabs, so they look and behave the same:

  ScrollArea  the middle of a tab. It scrolls when the window is too
              low for it (small laptop screens), so the action buttons
              below it are never pushed off the screen.
  CropRow     the one crop row: hint, Crop, Clear Crop.
  BaseTab     the frame of a tab: file name on top, ScrollArea in the
              middle, action buttons + progress + status fixed at the
              bottom. Also the shared "Clear" (removes only files this
              app made) and the hand-over queue from worker threads.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from app import output_paths
from app.gui import theme
from app.gui.ui_queue import UiQueue

CROP_HINT = "Crop (optional): drag on the picture, then press Crop."
STATUS_MAX_LINES = 5


class ScrollArea(ttk.Frame):
    """A frame whose content (`.inner`) scrolls up and down when it does
    not fit. When there is room, the content is stretched to fill it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=theme.BG, highlightthickness=0, bd=0,
                                width=theme.px(300), height=theme.px(120))
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self._bar_shown = False
        self._syncing = False
        self.inner.bind("<Configure>", self._sync)
        self.canvas.bind("<Configure>", self._sync)
        self.bind("<Destroy>", self._on_destroy, add="+")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, self._on_wheel, add="+")

    def refresh(self) -> None:
        """Call after rows were added to or taken out of `.inner`. While
        the content is stretched to the height of the area, Tk does not
        report that it now needs more room, so the tab says so."""
        self._cancel_pending()
        self._pending = [tk.Misc.after_idle(self, self._sync), tk.Misc.after(self, 60, self._sync)]

    def _cancel_pending(self) -> None:
        for after_id in getattr(self, "_pending", []):
            try:
                self.after_cancel(after_id)
            except tk.TclError:
                pass
        self._pending = []

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            self._cancel_pending()

    def needs_scroll(self) -> bool:
        return self._bar_shown

    def _sync(self, _event=None):
        if self._syncing:
            return
        self._syncing = True
        try:
            if not self.winfo_exists():
                return
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
            need = self.inner.winfo_reqheight()
            height = max(need, ch)
            self.canvas.itemconfigure(self._win, width=cw, height=height)
            self.canvas.configure(scrollregion=(0, 0, cw, height))
            want_bar = need > ch + 1 and ch > 1
            if want_bar and not self._bar_shown:
                self.vbar.grid(row=0, column=1, sticky="ns")
                self._bar_shown = True
            elif not want_bar and self._bar_shown:
                self.vbar.grid_remove()
                self._bar_shown = False
                self.canvas.yview_moveto(0)
        finally:
            self._syncing = False

    def _on_wheel(self, event):
        if not self._bar_shown:
            return
        try:
            if not self.winfo_exists() or not str(event.widget).startswith(str(self)):
                return
        except Exception:
            return
        if getattr(event, "num", None) == 4:
            step = -1
        elif getattr(event, "num", None) == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step * 2, "units")


class CropRow(ttk.Frame):
    """Hint on the left, Crop and Clear Crop on the right. The same row
    in all three tabs. Pack it with CropRow.PACK."""

    def __init__(self, parent, on_crop, on_clear):
        super().__init__(parent)
        self.clear_btn = ttk.Button(self, text="Clear Crop", command=on_clear)
        self.clear_btn.pack(side="right")
        self.crop_btn = ttk.Button(self, text="Crop", command=on_crop)
        self.crop_btn.pack(side="right", padx=theme.px(8))
        self.hint = ttk.Label(self, text=CROP_HINT, style="Hint.TLabel", justify="left", anchor="w")
        self.hint.pack(side="left", fill="x", expand=True, padx=(0, theme.px(16)))
        self.hint.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(120, e.width)))

    @staticmethod
    def pack_options() -> dict:
        return {"fill": "x", "pady": (theme.px(8), theme.px(8))}


def size_text(mb: float) -> str:
    """A file size for the screen: "640 KB" under 1 MB, else "2.35 MB".
    1 MB = 1024 KB = 1024 x 1024 bytes, as Windows Explorer shows it."""
    if mb < 1:
        return f"{max(1, round(mb * 1024))} KB" if mb > 0 else "0 KB"
    return f"{mb:.2f} MB"


def follow_width(label: ttk.Label, margin: int = 0) -> None:
    """Makes a label wrap its text at its own current width."""
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(120, e.width - margin)), add="+")


def short_status(lines: list[str], max_lines: int = STATUS_MAX_LINES) -> str:
    """A status text that can never grow so long that it pushes the
    buttons away: the first lines, then how many more there are."""
    if len(lines) <= max_lines:
        return "\n".join(lines)
    shown = lines[:max_lines - 1]
    return "\n".join(shown + [f"  ... and {len(lines) - len(shown)} more"])


def result_lines(results: list[tuple[str, bool, str]]) -> list[str]:
    """Summary of a run over many files. Files that failed come first,
    so they are seen even when the list is cut short."""
    succeeded = sum(1 for _, ok, _ in results if ok)
    lines = [f"Done: {succeeded}/{len(results)} succeeded."]
    ordered = [r for r in results if not r[1]] + [r for r in results if r[1]]
    for name, ok, detail in ordered:
        lines.append(f"  {'OK' if ok else 'FAILED'}: {name}: {detail}")
    return lines


class BaseTab(ttk.Frame):
    OUTPUT_SUBFOLDER = ""
    FILE_WORD = "file"  # "photo" / "video", for messages

    def __init__(self, parent):
        p = theme.px
        super().__init__(parent, padding=(p(12), p(8), p(12), p(8)))
        self.ui = UiQueue(self)
        self._busy = False
        self.bind("<Destroy>", self._on_base_destroy, add="+")

        self.filename_var = tk.StringVar(value="No file chosen")
        self.filename_lbl = ttk.Label(self, textvariable=self.filename_var, justify="left", anchor="w")
        self.filename_lbl.pack(side="top", fill="x")
        follow_width(self.filename_lbl)

        # Bottom first, so it keeps its place when the window is low.
        self.bottom = ttk.Frame(self)
        self.bottom.pack(side="bottom", fill="x")
        self.scroll = ScrollArea(self)
        self.scroll.pack(side="top", fill="both", expand=True, pady=(p(6), 0))
        self.middle = self.scroll.inner

        self.btn_row = ttk.Frame(self.bottom)
        self.btn_row.pack(pady=(p(8), p(6)))
        self.action_btn: ttk.Button | None = None
        self.clear_btn = ttk.Button(self.btn_row, text="Clear", style="Danger.TButton",
                                    command=self._on_clear_output)
        self.progress = ttk.Progressbar(self.bottom, mode="determinate", maximum=100)
        self.progress.pack(fill="x", padx=p(60), pady=(0, p(4)))
        self.status_var = tk.StringVar()
        self.status_lbl = ttk.Label(self.bottom, textvariable=self.status_var, justify="left", anchor="w")
        self.status_lbl.pack(fill="x")
        follow_width(self.status_lbl)

    def _on_base_destroy(self, event):
        if event.widget is self:
            self.ui.close()

    def arrange_rows(self, rows: list[tuple]) -> None:
        """Shows these rows under the preview, top to bottom, and hides
        every row not named. rows: (widget, pack options)."""
        for w in getattr(self, "_optional_rows", []):
            w.pack_forget()
        self._optional_rows = [w for w, _ in rows]
        for w, options in rows:
            w.pack(**options)
        self.scroll.refresh()

    def add_target_field(self, default: str) -> tk.StringVar:
        """"Target size (MB)" beside the action button, in the fixed
        bottom part: it is always in view, also on a low screen."""
        self.target_mb_var = tk.StringVar(value=default)
        ttk.Label(self.btn_row, text="Target size (MB):").pack(side="left")
        self.target_entry = ttk.Entry(self.btn_row, textvariable=self.target_mb_var, width=7,
                                      font=theme.font(theme.SIZE_BASE))
        self.target_entry.pack(side="left", padx=(theme.px(8), theme.px(18)))
        return self.target_mb_var

    def add_action_button(self, text: str, command) -> ttk.Button:
        self.action_btn = ttk.Button(self.btn_row, text=text, style="Accent.TButton", command=command)
        self.action_btn.pack(side="left", padx=theme.px(6))
        self.clear_btn.pack(side="left", padx=theme.px(6))
        return self.action_btn

    # --- status -------------------------------------------------------------

    def set_status(self, text: str, kind: str = "info") -> None:
        style = {"ok": "Ok.TLabel", "error": "Error.TLabel"}.get(kind, "TLabel")
        self.status_lbl.configure(style=style)
        self.status_var.set(text)

    def stop_work(self, wait_s: float = 10.0) -> None:
        """Asks running work to stop (the program is closing). A tab with
        long work overrides this."""

    def set_busy(self, busy: bool) -> None:
        """While work runs, the action and Clear buttons are off."""
        self._busy = busy
        state = "disabled" if busy else "normal"
        if self.action_btn is not None:
            self.action_btn.config(state=state)
        self.clear_btn.config(state=state)

    # --- Clear: only files this app made ---------------------------------------

    def _clear_source_paths(self) -> list[str]:
        raise NotImplementedError

    def _reset_to_empty(self) -> None:
        raise NotImplementedError

    def _on_clear_output(self):
        if self._busy:
            return
        sources = self._clear_source_paths()
        if not sources:
            messagebox.showinfo("Nothing to clear", f"Choose a {self.FILE_WORD} first.")
            return

        dirs = output_paths.find_existing_output_dirs(sources, self.OUTPUT_SUBFOLDER)
        files = output_paths.own_files_in_dirs(dirs)
        if not files:
            messagebox.showinfo(
                "Nothing to clear",
                f'This app has made no files in the folder "{self.OUTPUT_SUBFOLDER}" beside this '
                f"{self.FILE_WORD}. Nothing is removed.",
            )
            return

        folder_desc = (f'the folder "{dirs[0].name}"' if len(dirs) == 1
                       else f'{len(dirs)} folders "{self.OUTPUT_SUBFOLDER}"')
        others = output_paths.count_other_files(dirs, files)
        if not messagebox.askyesno("Clear", output_paths.clear_question(len(files), folder_desc, others)):
            return

        removed, recycled = output_paths.remove_own_files(files)
        self._reset_to_empty()
        word = "file" if removed == 1 else "files"
        if recycled:
            self.set_status(f"Moved {removed} {word} to the Recycle Bin.")
        else:
            self.set_status(f"Removed {removed} {word} from {folder_desc}.")
        if removed < len(files):
            messagebox.showwarning(
                "Clear", f"{len(files) - removed} of {len(files)} files could not be removed. "
                         "They may be open in another program.")
