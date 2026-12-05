"""Settings (the gear, top right): Licence, Suggest an improvement, About.
Also the one question shown when a free user reaches a Pro tool."""
import threading
import tkinter as tk
import urllib.parse
import webbrowser
from tkinter import ttk

from app import license as license_mod
from app.gui import theme
from app.version import APP_NAME, APP_VERSION

SUGGEST_EMAIL = "hello@captainmunar.com"
WEBSITE_URL = "https://captainmunar.com"
GITHUB_URL = "https://github.com/Trozovka"

FREE_TEXT = "Free for good: make one photo or one video smaller at a time, with crop and trim."
PRO_TEXT = "Pro adds: many photos or videos in one go, and Split Video (cut one video into parts)."


def suggestion_mail_url(text: str) -> str:
    subject = f"{APP_NAME} suggestion (v{APP_VERSION})"
    return (f"mailto:{SUGGEST_EMAIL}?subject={urllib.parse.quote(subject)}"
            f"&body={urllib.parse.quote(text.strip()[:4000])}")


class _Dialog(tk.Toplevel):
    def __init__(self, parent, title: str, width: int = 460):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.SURFACE)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self._width = width
        self.body = tk.Frame(self, bg=theme.SURFACE, padx=24, pady=20)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _e: self.destroy())

    def heading(self, text: str):
        tk.Label(self.body, text=text, bg=theme.SURFACE, fg=theme.TEXT, font=theme.font(14, bold=True),
                 anchor="w", justify="left").pack(fill="x", pady=(0, 10))

    def para(self, text: str, small: bool = False, bold: bool = False, color: str | None = None) -> tk.Label:
        lbl = tk.Label(self.body, text=text, bg=theme.SURFACE,
                       fg=color or (theme.TEXT_FAINT if small else theme.TEXT_DIM),
                       font=theme.font(9 if small else 10, bold=bold), wraplength=self._width - 48,
                       anchor="w", justify="left")
        lbl.pack(fill="x", pady=(0, 10))
        return lbl

    def link(self, label: str, url: str):
        lbl = tk.Label(self.body, text=label, bg=theme.SURFACE, fg=theme.ACCENT, cursor="hand2",
                       font=theme.font(10), anchor="w")
        lbl.pack(fill="x")
        lbl.bind("<Button-1>", lambda _e: webbrowser.open(url))

    def buttons(self) -> tk.Frame:
        row = tk.Frame(self.body, bg=theme.SURFACE)
        row.pack(fill="x", pady=(12, 0))
        return row

    def show(self):
        self.update_idletasks()
        top = self.master.winfo_toplevel()
        x = top.winfo_rootx() + max(0, (top.winfo_width() - self.winfo_width()) // 2)
        y = top.winfo_rooty() + 60
        self.geometry(f"+{x}+{y}")
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()


class LicenceDialog(_Dialog):
    def __init__(self, parent, on_changed=None):
        super().__init__(parent, "Licence")
        self._on_changed = on_changed
        st = license_mod.status()
        self.heading("Licence")
        self.para(license_mod.plan_line(st) + ".", bold=True, color=theme.TEXT)
        row = None
        if st["plan"] == "pro":
            self.para("Thank you for buying Pro. Nothing more to do.")
        else:
            self.para(FREE_TEXT)
            self.para(f"{PRO_TEXT} {license_mod.PRO_PRICE_TEXT}. No subscription.")
            self.para("Already bought? Paste the licence key from your Gumroad email.")
            self.key_var = tk.StringVar()
            entry = ttk.Entry(self.body, textvariable=self.key_var, font=("Consolas", 11))
            entry.pack(fill="x", pady=(0, 8))
            entry.bind("<Return>", lambda _e: self._activate())
            entry.focus_set()
            self.status_lbl = self.para("", color=theme.ERROR)
            self.para("The key is checked once over the internet. After that Pro works offline.", small=True)
            row = self.buttons()
            self.activate_btn = ttk.Button(row, text="Unlock Pro", style="Accent.TButton", command=self._activate)
            self.activate_btn.pack(side="right")
            ttk.Button(row, text="Buy Pro", command=lambda: webbrowser.open(license_mod.BUY_URL)).pack(
                side="right", padx=8)
        row = row or self.buttons()
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right" if st["plan"] == "pro" else "left")
        self.show()

    def _activate(self):
        key = self.key_var.get().strip()
        if not key:
            self.status_lbl.config(text="Please enter your licence key.", fg=theme.ERROR)
            return
        self.activate_btn.config(state="disabled")
        self.status_lbl.config(text="Checking the key...", fg=theme.TEXT_DIM)
        threading.Thread(target=self._worker, args=(key,), daemon=True).start()

    def _worker(self, key: str):
        try:
            license_mod.activate(key)
        except license_mod.LicenseError as e:
            self.after(0, self._failed, str(e))
            return
        except Exception:
            self.after(0, self._failed, "The key could not be checked. Please try again.")
            return
        self.after(0, self._done)

    def _failed(self, message: str):
        self.status_lbl.config(text=message, fg=theme.ERROR)
        self.activate_btn.config(state="normal")

    def _done(self):
        parent = self.master
        self.destroy()
        if self._on_changed:
            self._on_changed()
        from tkinter import messagebox
        messagebox.showinfo("Pro", "Pro is unlocked on this computer.", parent=parent)


class SuggestDialog(_Dialog):
    def __init__(self, parent):
        super().__init__(parent, "Suggest an improvement", width=500)
        self.heading("Suggest an improvement")
        self.para(f"What should {APP_NAME} do better? Something missing, something wrong, "
                  "something hard to find.")
        self.text = tk.Text(self.body, height=7, width=50, wrap="word", font=theme.font(10), bg=theme.SURFACE,
                            fg=theme.TEXT, relief="solid", bd=1, highlightthickness=0, padx=6, pady=6)
        self.text.pack(fill="x", pady=(0, 8))
        self.text.focus_set()
        self.status_lbl = self.para("", color=theme.ERROR)
        self.para(f'"Send by email" opens your own mail program with this text. It goes to the author, '
                  f"{SUGGEST_EMAIL}. The app itself sends nothing.", small=True)
        row = self.buttons()
        ttk.Button(row, text="Send by email", style="Accent.TButton", command=self._send).pack(side="right")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.show()

    def _send(self):
        text = self.text.get("1.0", "end").strip()
        if len(text) < 5:
            self.status_lbl.config(text="Please write a few words first.", fg=theme.ERROR)
            return
        try:
            webbrowser.open(suggestion_mail_url(text))
        except Exception:
            self.status_lbl.config(text=f"No mail program opened. Please write to {SUGGEST_EMAIL}.", fg=theme.ERROR)
            return
        self.status_lbl.config(text="Your mail program was opened. Press Send there.", fg=theme.SUCCESS)


class AboutDialog(_Dialog):
    def __init__(self, parent):
        super().__init__(parent, f"About {APP_NAME}")
        self.heading(APP_NAME)
        self.para(f"Version {APP_VERSION}")
        self.para("Make photos and videos smaller, so they can be sent by email or chat. "
                  "It works on your own computer. No account. Nothing is uploaded.")
        self.para("Made by John Winsome Munar, Master Mariner.")
        self.link("Website: captainmunar.com", WEBSITE_URL)
        self.link("GitHub: github.com/Trozovka", GITHUB_URL)
        tk.Frame(self.body, bg=theme.SURFACE, height=12).pack()
        self.para("Keep your original file until you have checked the result. "
                  "The program is provided as it is, without warranty.", small=True)
        row = self.buttons()
        ttk.Button(row, text="Close", style="Accent.TButton", command=self.destroy).pack(side="right")
        self.show()


class ProNeededDialog(_Dialog):
    """Shown when the free version reaches a Pro tool. `what` finishes the
    sentence "... is part of Pro."."""

    def __init__(self, parent, what: str, on_changed=None):
        super().__init__(parent, "Pro")
        self.heading(f"{what} is part of Pro")
        self.para(f"The {license_mod.TRIAL_DAYS}-day free trial on this computer has ended.")
        self.para(FREE_TEXT)
        self.para(f"{PRO_TEXT} {license_mod.PRO_PRICE_TEXT}. No subscription.")
        row = self.buttons()
        ttk.Button(row, text="Buy Pro", style="Accent.TButton",
                   command=lambda: webbrowser.open(license_mod.BUY_URL)).pack(side="right")
        ttk.Button(row, text="I have a licence key",
                   command=lambda: self._key(parent, on_changed)).pack(side="right", padx=8)
        ttk.Button(row, text="Not now", command=self.destroy).pack(side="left")
        self.show()

    def _key(self, parent, on_changed):
        self.destroy()
        LicenceDialog(parent, on_changed)


def require_pro(parent, what: str) -> bool:
    """True when the Pro tools may be used (Pro or trial). Otherwise
    explains and returns False."""
    if license_mod.pro_allowed():
        return True
    on_changed = getattr(parent.winfo_toplevel(), "refresh_plan", None)
    ProNeededDialog(parent, what, on_changed)
    return False
