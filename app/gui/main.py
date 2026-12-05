import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from tkinterdnd2 import TkinterDnD

from app import license as license_mod
from app.gui import theme
from app.gui.dialogs import AboutDialog, LicenceDialog, SuggestDialog
from app.gui.photo_tab import PhotoTab
from app.gui.reduce_tab import ReduceVideoTab
from app.gui.split_tab import SplitVideoTab
from app.gui.temp_files import cleanup_all as cleanup_all_temp_files
from app.update_check import check_for_update
from app.version import APP_NAME, APP_VERSION


class MainWindow(TkinterDnD.Tk):
    """Subclasses TkinterDnD.Tk (not plain tk.Tk) -- required for OS-level
    drag-and-drop (dropping files from Windows File Explorer) to work on
    any widget in this window."""

    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("660x820")
        self.minsize(600, 720)
        theme.apply(self)
        try:
            self.iconbitmap(default=str(theme.icon_path()))  # also used by the dialogs
        except Exception:
            pass  # no icon file, or not Windows: the default icon stays

        # Top bar, as in the maritime apps: name left, Settings top right.
        bar = tk.Frame(self, bg=theme.ACCENT, height=48)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        tk.Label(bar, text=APP_NAME, bg=theme.ACCENT, fg=theme.ON_ACCENT,
                 font=theme.font(13, bold=True)).pack(side="left", padx=16)
        self.settings_btn = self._bar_button(bar, "⚙", self._open_settings_menu, size=15)
        self.settings_btn.pack(side="right", padx=(0, 8))
        self.plan_btn = self._bar_button(bar, "", self.show_licence, size=9)
        self.plan_btn.pack(side="right", padx=8)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.notebook.add(PhotoTab(self.notebook), text="Photo")
        self.notebook.add(ReduceVideoTab(self.notebook), text="Reduce Video")
        self.split_tab = SplitVideoTab(self.notebook)
        self.notebook.add(self.split_tab, text="Split Video")

        self.menu = tk.Menu(self, tearoff=0, bg=theme.SURFACE, fg=theme.TEXT, activebackground=theme.HOVER,
                            activeforeground=theme.TEXT, bd=0)
        self.menu.add_command(label="Licence", command=self.show_licence)
        self.menu.add_command(label=f"Check for updates   (this is version {APP_VERSION})",
                              command=lambda: self._check_for_updates(silent_if_no_update=False))
        self.menu.add_command(label="Suggest an improvement", command=lambda: SuggestDialog(self))
        self.menu.add_command(label="About", command=lambda: AboutDialog(self))

        self.refresh_plan()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Give the window a moment to actually render before the network
        # call, then check silently -- no popup unless a newer version
        # is actually found.
        self.after(1000, lambda: self._check_for_updates(silent_if_no_update=True))

    def _bar_button(self, bar, text: str, command, size: int) -> tk.Button:
        return tk.Button(bar, text=text, command=command, bg=theme.ACCENT, fg=theme.ON_ACCENT,
                         activebackground=theme.ACCENT_DARK, activeforeground=theme.ON_ACCENT,
                         relief="flat", bd=0, padx=10, pady=2, cursor="hand2", font=theme.font(size))

    def _open_settings_menu(self):
        b = self.settings_btn
        self.menu.tk_popup(b.winfo_rootx() + b.winfo_width() - 10, b.winfo_rooty() + b.winfo_height())

    def show_licence(self):
        LicenceDialog(self, on_changed=self.refresh_plan)

    def refresh_plan(self):
        """Top-bar plan text and the PRO mark on the Split Video tab."""
        st = license_mod.status()
        if st["plan"] == "pro":
            text = "Pro"
        elif st["plan"] == "trial":
            d = st["trial_days_left"]
            text = f"Pro trial: {d} day{'' if d == 1 else 's'} left"
        else:
            text = "Free version"
        self.plan_btn.config(text=text)
        self.notebook.tab(self.split_tab, text="Split Video" if st["plan"] == "pro" else "Split Video  · PRO")

    def _check_for_updates(self, silent_if_no_update: bool):
        threading.Thread(target=self._run_update_check, args=(silent_if_no_update,), daemon=True).start()

    def _run_update_check(self, silent_if_no_update: bool):
        result = check_for_update()
        self.after(0, lambda: self._handle_update_result(result, silent_if_no_update))

    def _handle_update_result(self, result: dict, silent_if_no_update: bool):
        if result["status"] == "update_available":
            open_page = messagebox.askyesno(
                "New version",
                f"A new version of {APP_NAME} is available: v{result['latest_version']}.\n\n"
                f"Open the download page?",
            )
            if open_page and result["url"]:
                webbrowser.open(result["url"])
        elif result["status"] == "up_to_date" and not silent_if_no_update:
            messagebox.showinfo("Up to date", f"{APP_NAME} {APP_VERSION} is the newest version.")
        elif result["status"] == "error" and not silent_if_no_update:
            messagebox.showwarning(
                "Check for updates",
                "Could not check for updates. Check your internet connection and try again.",
            )

    def _on_close(self):
        # Any preview-extraction temp file that didn't get cleaned up
        # immediately after use (e.g. the app was closed mid-operation)
        # gets swept here so nothing lingers in the OS temp folder after exit.
        cleanup_all_temp_files()
        self.destroy()


def _dev_show(app) -> None:
    """For the author's own screen pictures only: with the variable
    SIMPLE_RESIZER_SHOW set (photo / reduce / split / menu / licence /
    suggest / about) the app opens straight on that screen."""
    import os
    what = os.environ.get("SIMPLE_RESIZER_SHOW", "").strip().lower()
    actions = {
        "reduce": lambda: app.notebook.select(1),
        "split": lambda: app.notebook.select(2),
        "menu": app._open_settings_menu,
        "licence": app.show_licence,
        "suggest": lambda: SuggestDialog(app),
        "about": lambda: AboutDialog(app),
    }
    if what in actions:
        app.after(1500, actions[what])


def launch_main_window():
    theme.load_fonts()
    app = MainWindow()
    _dev_show(app)
    app.mainloop()
