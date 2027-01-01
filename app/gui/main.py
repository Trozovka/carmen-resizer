import os
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import messagebox, ttk

from PIL import ImageTk
from tkinterdnd2 import TkinterDnD

from app import license as license_mod
from app.gui import theme
from app.gui.dialogs import AboutDialog, HowToDialog, LicenceDialog, QuestionDialog, SuggestDialog, UpdateDialog
from app.gui.passport_tab import PassportTab
from app.gui.photo_tab import PhotoTab
from app.gui.reduce_tab import ReduceVideoTab
from app.gui.split_tab import SplitVideoTab
from app.gui.temp_files import cleanup_all as cleanup_all_temp_files
from app.gui.ui_queue import UiQueue
from app.update_check import check_for_update
from app.version import APP_NAME, APP_SUBTITLE, APP_VERSION

# Size wanted on a 100 % screen. The real size is cut down to what the
# screen has, so the bottom buttons are never off a small laptop screen.
WANTED_W, WANTED_H = 760, 800
MIN_W, MIN_H = 600, 500
# Room kept free for the taskbar and the window's own title bar.
SCREEN_MARGIN_H = 96
# Room kept free inside the work area (the screen without the taskbar)
# for the window's own title bar and frame.
WORK_MARGIN_W, WORK_MARGIN_H = 24, 48


def fit_window_size(screen_w: int, screen_h: int, scale: float = 1.0,
                    work: tuple[int, int] | None = None) -> tuple[int, int]:
    """Width and height of the window's inside for this screen. `scale`
    is the display scaling times the Windows text size: the window grows
    with it, but never beyond the screen. When the work area (the screen
    without the taskbar) is known, the window with its title bar stays
    inside it."""
    w = min(round(WANTED_W * scale), screen_w - round(24 * scale))
    h = min(round(WANTED_H * scale), screen_h - round(SCREEN_MARGIN_H * scale))
    if work is not None and work[0] > 0 and work[1] > 0:
        # The title bar does not grow as fast as the layout, so the real
        # work area leaves more room than the rule above.
        w = min(round(WANTED_W * scale), work[0] - WORK_MARGIN_W)
        h = min(round(WANTED_H * scale), work[1] - WORK_MARGIN_H)
    return max(w, 320), max(h, 320)


class SettingsMenu(tk.Toplevel):
    """The list that opens under the gear. Drawn by the app itself, so
    it has the app's font size and colours."""

    def __init__(self, parent, items: list[tuple[str, object]], x_right: int, y: int):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(bg=theme.LINE)
        box = tk.Frame(self, bg=theme.SURFACE)
        box.pack(padx=1, pady=1)
        self._rows: list[tk.Label] = []
        self._commands = []
        self._current = -1
        for text, command in items:
            row = tk.Label(box, text=text, anchor="w", bg=theme.SURFACE, fg=theme.TEXT,
                           font=theme.font(theme.SIZE_BASE), padx=theme.px(16), pady=theme.px(7), cursor="hand2")
            row.pack(fill="x")
            i = len(self._rows)
            row.bind("<Enter>", lambda _e, i=i: self._select(i))
            row.bind("<Button-1>", lambda _e, i=i: self._choose(i))
            self._rows.append(row)
            self._commands.append(command)
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, min(x_right - w, self.winfo_screenwidth() - w))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.bind("<Escape>", lambda _e: self.destroy())
        # A click anywhere else in the app closes the list: with the
        # grab, that click arrives here with a position outside the list.
        self.bind("<Button-1>", self._on_any_click)
        # Going to another program closes it too. Bound a moment later,
        # because Windows reports a focus change while the list opens.
        self._focus_id = self.after(250, lambda: self.bind("<FocusOut>", lambda _e: self.destroy()))
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.bind("<Down>", lambda _e: self._select((self._current + 1) % len(self._rows)))
        self.bind("<Up>", lambda _e: self._select((max(self._current, 0) - 1) % len(self._rows)))
        self.bind("<Return>", lambda _e: self._choose(self._current))
        self.lift()
        self.focus_force()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _on_destroy(self, event):
        if event.widget is self and self._focus_id is not None:
            try:
                self.after_cancel(self._focus_id)
            except tk.TclError:
                pass
            self._focus_id = None

    def _on_any_click(self, event):
        if not self.winfo_exists():
            return  # a row was chosen and the list is already closed
        if event.widget is self or not str(event.widget).startswith(str(self)):
            inside = 0 <= event.x_root - self.winfo_rootx() < self.winfo_width() and \
                0 <= event.y_root - self.winfo_rooty() < self.winfo_height()
            if not inside:
                self.destroy()

    def _select(self, i: int):
        for n, row in enumerate(self._rows):
            row.configure(bg=theme.HOVER if n == i else theme.SURFACE)
        self._current = i

    def _choose(self, i: int):
        if not 0 <= i < len(self._commands):
            return
        command = self._commands[i]
        self.destroy()
        command()


class MainWindow(TkinterDnD.Tk):
    """Subclasses TkinterDnD.Tk (not plain tk.Tk) -- required for OS-level
    drag-and-drop (dropping files from Windows File Explorer) to work on
    any widget in this window."""

    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        forced_scale = os.environ.get("CARMEN_RESIZER_SCALE", "")
        if forced_scale:  # author only: try the layout of a 125 % or 150 % screen
            try:
                self.tk.call("tk", "scaling", float(forced_scale) * 96 / 72)
            except (ValueError, tk.TclError):
                pass
        # Windows "Text size" (Accessibility): everything grows with it.
        theme.follow_text_size(self)
        theme.apply(self)
        self.ui = UiQueue(self)
        p = theme.px
        screen_w, screen_h = theme.screen_size(self)
        work = theme.work_area(self)
        w, h = fit_window_size(screen_w, screen_h, theme.SCALE, work)
        x = max(0, (screen_w - w) // 2)
        if work is None:
            y = max(0, min(p(40), (screen_h - h - p(SCREEN_MARGIN_H)) // 2 + p(8)))
        else:  # the window with its title bar in the middle of the free area, a little high
            y = max(0, min(p(40), (work[1] - h - WORK_MARGIN_H) // 2))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(p(MIN_W), w), min(p(MIN_H), h))
        try:
            self.iconbitmap(default=str(theme.icon_path()))  # also used by the dialogs
        except Exception:
            pass  # no icon file, or not Windows: the default icon stays
        if os.name != "nt":
            self._icon_photo = theme.linux_icon_photo(self)  # kept: Tk drops a picture nobody holds
            if self._icon_photo is not None:
                self.iconphoto(True, self._icon_photo)

        # Top bar, the same as in Carmen PDF: logo left, Settings top right.
        self.bar = tk.Frame(self, height=p(theme.BAR_HEIGHT))
        self.bar.pack(fill="x")
        self.bar.pack_propagate(False)
        self.bar_line = tk.Frame(self, height=1)
        self.bar_line.pack(fill="x")
        # The C mark, "carmen" and "Resizer" as one picture, drawn for this
        # screen's scaling. Without the picture files the name is written.
        self.title_lbl = tk.Label(self.bar, text=APP_NAME, bd=0, font=theme.font(theme.SIZE_TITLE, bold=True))
        self.title_lbl.pack(side="left", padx=p(16))
        # takefocus + Enter/Space: Settings and Licence can be reached with the keyboard too.
        self.settings_btn = tk.Label(self.bar, cursor="hand2", bd=0, takefocus=1, highlightthickness=2)
        self.settings_btn.pack(side="right", padx=(p(4), p(10)))
        self.settings_btn.bind("<Button-1>", lambda _e: self._open_settings_menu())
        for key in ("<Return>", "<space>"):
            self.settings_btn.bind(key, lambda _e: self._open_settings_menu())
        self.settings_btn.bind("<Enter>", lambda _e: self._draw_gear(hover=True))
        self.settings_btn.bind("<Leave>", lambda _e: self._draw_gear(hover=False))
        self.plan_btn = tk.Label(self.bar, cursor="hand2", bd=0, compound="center", takefocus=1,
                                 highlightthickness=2, font=theme.font(theme.SIZE_BASE, bold=True))
        self.plan_btn.pack(side="right", padx=p(4))
        self.plan_btn.bind("<Button-1>", lambda _e: self.show_licence())
        for key in ("<Return>", "<space>"):
            self.plan_btn.bind(key, lambda _e: self.show_licence())
        self._plan_text = ""
        self._menu: SettingsMenu | None = None

        # What the program is, in one line under the bar.
        self.subtitle_lbl = tk.Label(self, text=APP_SUBTITLE, anchor="w", bg=theme.BG, fg=theme.MUTED,
                                     font=theme.font(theme.SIZE_HINT), padx=p(16), pady=p(4))
        self.subtitle_lbl.pack(fill="x")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.photo_tab = PhotoTab(self.notebook)
        self.reduce_tab = ReduceVideoTab(self.notebook)
        self.split_tab = SplitVideoTab(self.notebook)
        self.notebook.add(self.photo_tab, text="Resize Photo")
        self.notebook.add(self.reduce_tab, text="Resize Video")
        self.notebook.add(self.split_tab, text="Split Video")
        self.passport_tab = PassportTab(self.notebook)
        self.notebook.add(self.passport_tab, text="Passport Photo")

        self._paint_bar()
        self.refresh_plan()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Give the window a moment to actually render before the network
        # call, then check silently -- no popup unless a newer version
        # is actually found.
        self.after(1000, lambda: self._check_for_updates(silent_if_no_update=True))

    # --- top bar ---------------------------------------------------------------

    def _paint_bar(self):
        self.bar.configure(bg=theme.BAR_BG)
        self.bar_line.configure(bg=theme.BAR_BG)
        self.title_lbl.configure(bg=theme.BAR_BG, fg=theme.BAR_FG)
        logo = theme.logo_image("teal", theme.px(theme.LOGO_HEIGHT), theme.BAR_BG)
        if logo is not None:
            self._logo_img = ImageTk.PhotoImage(logo)
            self.title_lbl.configure(image=self._logo_img)
        for w in (self.settings_btn, self.plan_btn):  # the focus ring shows only with keyboard focus
            w.configure(highlightbackground=theme.BAR_BG, highlightcolor=theme.BAR_FG)
        self._draw_gear(hover=False)
        self._draw_plan()

    def _draw_gear(self, hover: bool):
        size = theme.px(40)
        bg = theme.BAR_HOVER if hover else theme.BAR_BG
        from PIL import Image
        tile = Image.new("RGB", (size, size), theme._rgb(theme.BAR_BG))
        if hover:
            from PIL import ImageDraw
            ImageDraw.Draw(tile).rounded_rectangle((0, 0, size - 1, size - 1), radius=theme.px(8),
                                                   fill=theme._rgb(bg))
        gear = theme.gear_image(theme.px(26), theme.BAR_FG, bg)
        off = (size - gear.width) // 2
        tile.paste(gear, (off, off))
        self._gear_img = ImageTk.PhotoImage(tile)
        self.settings_btn.configure(image=self._gear_img, bg=theme.BAR_BG)

    def _draw_plan(self):
        """The plan ("Pro", "Free version" ...) as an outlined pill."""
        font = tkfont.Font(font=theme.font(theme.SIZE_BASE, bold=True))
        w = font.measure(self._plan_text) + theme.px(28)
        h = font.metrics("linespace") + theme.px(10)
        color = theme.BAR_FG
        self._pill_img = ImageTk.PhotoImage(
            theme.pill_image(w, h, color, theme.BAR_BG, line_width=max(2, theme.px(2))))
        self.plan_btn.configure(image=self._pill_img, text=self._plan_text, bg=theme.BAR_BG, fg=color,
                                font=theme.font(theme.SIZE_BASE, bold=True))

    # --- settings menu ---------------------------------------------------------

    def menu_items(self) -> list[tuple[str, object]]:
        return [
            ("How to use", lambda: HowToDialog(self)),
            ("Licence", self.show_licence),
            (f"Check for updates   (this is version {APP_VERSION})",
             lambda: self._check_for_updates(silent_if_no_update=False)),
            ("Suggest an improvement", lambda: SuggestDialog(self)),
            ("About", lambda: AboutDialog(self)),
        ]

    def _open_settings_menu(self):
        if self._menu is not None and self._menu.winfo_exists():
            self._menu.destroy()
            self._menu = None
            return
        b = self.settings_btn
        self._menu = SettingsMenu(self, self.menu_items(), b.winfo_rootx() + b.winfo_width(),
                                  b.winfo_rooty() + b.winfo_height() + theme.px(4))

    def show_licence(self):
        LicenceDialog(self, on_changed=self.refresh_plan)

    def refresh_plan(self):
        """Top-bar plan text and the PRO mark on the two Pro tabs."""
        st = license_mod.status()
        if st["plan"] == "pro":
            text = "Pro"
        elif st["plan"] == "trial":
            d = st["trial_days_left"]
            text = f"Pro trial: {d} day{'' if d == 1 else 's'} left"
        else:
            text = "Free version"
        self._plan_text = text
        self._draw_plan()
        mark = "" if st["plan"] == "pro" else " (Pro)"
        self.notebook.tab(self.split_tab, text="Split Video" + mark)
        self.notebook.tab(self.passport_tab, text="Passport Photo" + mark)
        self.passport_tab.refresh_plan()

    # --- updates -----------------------------------------------------------------

    def _check_for_updates(self, silent_if_no_update: bool):
        threading.Thread(target=self._run_update_check, args=(silent_if_no_update,), daemon=True).start()

    def _run_update_check(self, silent_if_no_update: bool):
        # Worker thread: the answer goes to the window through the queue.
        result = check_for_update()
        self.ui.post(self._handle_update_result, result, silent_if_no_update)

    def _handle_update_result(self, result: dict, silent_if_no_update: bool):
        if result["status"] == "update_available":
            url = result.get("url")
            UpdateDialog(self, str(result.get("latest_version") or ""),
                         lambda yes: webbrowser.open(url) if yes and url else None)
        elif result["status"] == "up_to_date" and not silent_if_no_update:
            messagebox.showinfo("Up to date", f"{APP_NAME} {APP_VERSION} is the newest version.")
        elif result["status"] == "error" and not silent_if_no_update:
            messagebox.showwarning(
                "Check for updates",
                "Could not check for updates. Check your internet connection and try again.",
            )

    def _on_close(self):
        busy = [tab for tab in (self.photo_tab, self.reduce_tab, self.split_tab, self.passport_tab) if tab._busy]
        if busy:
            QuestionDialog(self, "Still working",
                           "A file is still being made. Stop it and close the program?\n"
                           "The file being made is removed. Finished files are kept.",
                           yes="Stop and close", no="Go on working",
                           answered=lambda yes: self._close_now(busy) if yes else None)
            return
        self._close_now([])

    def _close_now(self, busy):
        for tab in busy:
            tab.stop_work()
        # Any preview temp file that was not removed right after use
        # (the app was closed in the middle of something) is swept here.
        cleanup_all_temp_files()
        self.destroy()


def launch_main_window():
    theme.enable_dpi_awareness()  # before the first window
    theme.load_fonts()
    # A licence the server ended in an earlier session switches off now,
    # at the start, never in the middle of a session.
    ended_line = license_mod.begin_session()
    app = MainWindow()
    if ended_line:
        app.after(800, lambda: messagebox.showinfo("Licence", ended_line, parent=app))
    # Renewal (30 days old or more) and the silent daily check run in the
    # background. They never hold the window, saving, or raise.
    license_mod.start_quiet_renewal()
    # The author's screen-picture switches: a run from the source only.
    from app.gui import dev_show
    if dev_show.wanted():
        dev_show.start(app)
    app.mainloop()
