"""Settings (the gear, top right): How to use, Licence, Suggest an
improvement, About. Also the one question shown when a free user reaches
a Pro tool."""
import sys
import threading
import tkinter as tk
import urllib.parse
import webbrowser
from tkinter import ttk

from app import licence_server
from app import license as license_mod
from app import passport_photo
from app.gui import theme
from app.gui.ui_queue import UiQueue
from app.version import APP_NAME, APP_SUBTITLE, APP_VERSION

# The last line of About. The Linux program carries no FFmpeg of its own:
# it uses the ffmpeg of the system (apt package "ffmpeg").
if sys.platform.startswith("linux"):
    ABOUT_PARTS_TEXT = ("It uses Pillow and other free software. Their licences are in the file "
                        "THIRD-PARTY-NOTICES in the folder of the program. For videos it uses FFmpeg of "
                        "your Linux system, which is not part of this program and keeps its own licence.")
else:
    ABOUT_PARTS_TEXT = ("It uses FFmpeg, Pillow and other free software. Their licences are in the file "
                        "THIRD-PARTY-NOTICES in the folder of the program.")

CHECK_FAILED = "The key could not be checked. Please try again."
SUGGEST_EMAIL = "hello@captainmunar.com"
WEBSITE_URL = "https://captainmunar.com"
SOURCE_SHOWN = "github.com/Trozovka/carmen-resizer"
SOURCE_URL = "https://github.com/Trozovka/carmen-resizer"

FREE_TEXT = "Free for good: make one photo or one video smaller at a time, with crop and trim."
PRO_TEXT = ("Pro adds: many photos or videos in one go, Split Video (cut one video into parts), "
            "and Passport Photo (visa, passport and seaman's book photos at the right size).")

# (heading, text) pairs of the "How to use" page.
HOW_TO_USE = [
    ("What it does",
     "It makes photos and videos smaller, so they are easy to send. "
     "It works on your own computer. Nothing is uploaded."),
    ("Resize Photo",
     "1. Open the Resize Photo tab. Choose a photo, or drag it into the box.\n"
     "2. Type the size you want in MB.\n"
     "3. Press Resize."),
    ("Resize Video",
     "1. Open the Resize Video tab. Choose a video.\n"
     "2. To cut the length, drag the two handles of the Trim bar.\n"
     "3. Size: pick 3, 6, 10 or 25 MB, or type another number. Press Resize.\n"
     "The new video is made no bigger than that number.\n"
     "HDR video of a newer phone is turned into normal colours.\n"
     "Play shows the picture only, without sound. The new video keeps its sound."),
    ("Split Video (Pro)",
     "1. Open the Split Video tab. Choose a video.\n"
     "2. Choose the number of parts, or the size of each part.\n"
     "3. Press Split.\n"
     "Each part is stored again at about the quality of the original. A part is at least 1 second long. Stop ends the work: the part being made is removed, "
     "the finished parts stay."),
    ("All photos together (Pro)",
     "With many photos, tick \"The size is for all the photos together\" to keep them all under one size. "
     "Small photos stay as they are and leave room for the others."),
    ("Passport Photo (Pro)",
     # HQ's words (1 January 2027): change them only on HQ's word.
     "1. Choose the document.\n"
     "2. Open the photo.\n"
     "3. Move and size it until the top of the head and the chin touch the lines.\n"
     "4. Press Make Photo.\n"
     "5. Print at 100 %, never 'fit to page', and measure the print with a ruler.\n"
     "The office that takes the photo has the last word."),
    (passport_photo.WHY_TITLE, passport_photo.WHY_TEXT),
    ("Crop",
     "To keep only a part of the picture: drag on the picture to mark that part, "
     "then press Crop. Clear Crop brings the whole picture back."),
    ("Where the new files are",
     "In a folder beside the original: \"resized photo\", \"resized video\", \"split video\" "
     "or \"passport photo\". "
     "The original file is never changed. Nothing is overwritten: if a name is taken, "
     "the new file gets (2), (3) and so on."),
    ("The place where it was taken",
     "A phone puts the place (GPS position) into each photo and video. "
     "The new photos and videos never have it, also a photo copied as it is. "
     "The date it was taken stays. The original keeps everything."),
    ("Clear",
     "Clear removes only the files this program made, in the folder beside the file you have open. "
     "On Windows they go to the Recycle Bin. Your own files stay."),
]


def suggestion_mail_url(text: str) -> str:
    subject = f"{APP_NAME} suggestion (v{APP_VERSION})"
    return (f"mailto:{SUGGEST_EMAIL}?subject={urllib.parse.quote(subject)}"
            f"&body={urllib.parse.quote(text.strip()[:4000])}")


class _Dialog(tk.Toplevel):
    def __init__(self, parent, title: str, width: int = 520):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.SURFACE)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self._width = theme.px(width)
        self.body = tk.Frame(self, bg=theme.SURFACE, padx=theme.px(24), pady=theme.px(20))
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _e: self.destroy())

    def heading(self, text: str):
        tk.Label(self.body, text=text, bg=theme.SURFACE, fg=theme.TEXT,
                 font=theme.font(theme.SIZE_HEADING, bold=True),
                 anchor="w", justify="left").pack(fill="x", pady=(0, theme.px(10)))

    def para(self, text: str, small: bool = False, bold: bool = False, color: str | None = None) -> tk.Label:
        lbl = tk.Label(self.body, text=text, bg=theme.SURFACE,
                       fg=color or (theme.MUTED if small else theme.TEXT),
                       font=theme.font(theme.SIZE_HINT if small else theme.SIZE_BASE, bold=bold),
                       wraplength=self._width - theme.px(48), anchor="w", justify="left")
        lbl.pack(fill="x", pady=(0, theme.px(10)))
        return lbl

    def link(self, prefix: str, shown: str, url: str, suffix: str = "", small: bool = False) -> tk.Label:
        """A line "prefix shown suffix" where `shown` is underlined and opens url."""
        size = theme.SIZE_HINT if small else theme.SIZE_BASE
        color = theme.MUTED if small else theme.TEXT
        row = tk.Frame(self.body, bg=theme.SURFACE)
        row.pack(fill="x", pady=(0, theme.px(4)))
        tk.Label(row, text=prefix, bg=theme.SURFACE, fg=color, font=theme.font(size)).pack(side="left")
        font = theme.font(size, underline=True)
        lbl = tk.Label(row, text=shown, bg=theme.SURFACE, fg=theme.TEAL, cursor="hand2", font=font)
        lbl.pack(side="left")
        lbl.bind("<Button-1>", lambda _e: webbrowser.open(url))
        if suffix:
            tk.Label(row, text=suffix, bg=theme.SURFACE, fg=color, font=theme.font(size)).pack(side="left")
        return lbl

    def buttons(self) -> tk.Frame:
        row = tk.Frame(self.body, bg=theme.SURFACE)
        row.pack(fill="x", pady=(theme.px(12), 0))
        return row

    def show(self):
        self.update_idletasks()
        top = self.master.winfo_toplevel()
        x = top.winfo_rootx() + max(0, (top.winfo_width() - self.winfo_width()) // 2)
        y = top.winfo_rooty() + theme.px(40)
        # Keep the whole dialog on the screen, also on a low laptop screen.
        room = theme.screen_size(self)[1] - self.winfo_reqheight() - theme.px(90)
        y = max(0, min(y, room))
        self.geometry(f"+{max(0, x)}+{y}")
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()


class HowToDialog(_Dialog):
    def __init__(self, parent):
        super().__init__(parent, "How to use", width=660)
        self.heading("How to use")
        frame = tk.Frame(self.body, bg=theme.SURFACE)
        frame.pack(fill="both", expand=True)
        base = theme.font(theme.SIZE_BASE)
        lines_room = max(8, (theme.screen_size(self)[1] - theme.px(330)) // theme.px(26))
        self.text = tk.Text(frame, wrap="word", font=base, bg=theme.SURFACE, fg=theme.TEXT, relief="flat", bd=0,
                            highlightthickness=0, width=64, height=min(27, lines_room), padx=0, pady=0,
                            spacing1=theme.px(2), spacing3=theme.px(2), cursor="arrow")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.tag_configure("h", font=theme.font(theme.SIZE_BASE, bold=True), foreground=theme.TEAL,
                                spacing1=theme.px(10))
        self.text.tag_configure("first", spacing1=0)
        for i, (head, body) in enumerate(HOW_TO_USE):
            self.text.insert("end", head + "\n", ("h", "first") if i == 0 else ("h",))
            self.text.insert("end", body + "\n")
        self.text.configure(state="disabled")
        self.text.pack(side="left", fill="both", expand=True)
        bar.pack(side="left", fill="y", padx=(theme.px(8), 0))
        row = self.buttons()
        ttk.Button(row, text="Close", style="Accent.TButton", command=self.destroy).pack(side="right")
        self.show()


class LicenceDialog(_Dialog):
    def __init__(self, parent, on_changed=None, key: str = "", error: str = ""):
        super().__init__(parent, "Licence")
        self._on_changed = on_changed
        self.ui = UiQueue(self)
        st = license_mod.status()
        lines = license_mod.licence_lines()
        self.heading("Licence")
        self.para(license_mod.plan_line(st) + ".", bold=True, color=theme.TEXT)
        for text in (lines.get("clock_line", ""), lines.get("owner_line", ""), lines["offline_line"],
                     lines["renew_line"], lines["notice"]):
            if text:
                self.para(text)
        row = None
        if st["plan"] == "pro":
            self.para("Thank you for buying Pro. Nothing more to do.")
            self.status_lbl = self.para(error, color=theme.ERROR) if error else None
            self.para(licence_server.PRIVACY_LINE, small=True)
            row = self.buttons()
            if lines["can_move_away"]:
                self.move_btn = ttk.Button(row, text="Move to another computer", command=self._move_away)
                self.move_btn.pack(side="right")
        else:
            self.para(FREE_TEXT)
            self.para(f"{PRO_TEXT} {license_mod.PRO_PRICE_TEXT}. No subscription.")
            self.para("Already bought? Paste the licence key from your purchase email.")
            self.key_var = tk.StringVar(value=key)
            entry = ttk.Entry(self.body, textvariable=self.key_var, font=("Consolas", theme.SIZE_BASE))
            entry.pack(fill="x", pady=(0, theme.px(8)))
            entry.bind("<Return>", lambda _e: self._activate())
            entry.focus_set()
            self.link("Lost your key? On ", "captainmunar.com", licence_server.LOST_KEY_URL,
                      suffix=f' press "{licence_server.LOST_KEY_BUTTON}".', small=True)
            self.status_lbl = self.para(error, color=theme.ERROR)
            self.para("The key is checked once over the internet. After that Pro works offline. "
                      + licence_server.PRIVACY_LINE, small=True)
            row = self.buttons()
            self.activate_btn = ttk.Button(row, text="Unlock Pro", style="Accent.TButton", command=self._activate)
            self.activate_btn.pack(side="right")
            ttk.Button(row, text="Buy Pro", command=lambda: webbrowser.open(license_mod.BUY_URL)).pack(
                side="right", padx=theme.px(8))
        row = row or self.buttons()
        ttk.Button(row, text="Close", command=self.destroy).pack(side="left")
        self.show()

    def _activate(self, move: bool = False):
        key = self.key_var.get().strip()
        if not key:
            self.status_lbl.config(text="Please enter your licence key.", fg=theme.ERROR)
            return
        self.activate_btn.config(state="disabled")
        self.status_lbl.config(text="Checking the key...", fg=theme.TEXT)
        threading.Thread(target=self._worker, args=(key, move), daemon=True).start()

    def _worker(self, key: str, move: bool = False):
        # Worker thread: the result goes to the window through the queue.
        try:
            if move:
                license_mod.activate(key, move=True)
            else:
                license_mod.activate(key)
        except license_mod.MoveQuestion as e:
            self.ui.post(self._ask_move, str(e))
            return
        except license_mod.CodeNeeded:
            # The server emails a 6-digit code to the buyer: ask for it.
            self._code_worker(key)
            return
        except license_mod.LicenseError as e:
            self.ui.post(self._failed, str(e))
            return
        except Exception:
            self.ui.post(self._failed, CHECK_FAILED)
            return
        self.ui.post(self._done)

    def _code_worker(self, key: str):
        try:
            to = license_mod.request_move_code(key)
            if to is None:  # no code needed after all: a place is free
                license_mod.activate(key)
        except license_mod.LicenseError as e:
            self.ui.post(self._failed, str(e))
            return
        except Exception:
            self.ui.post(self._failed, CHECK_FAILED)
            return
        if to is None:
            self.ui.post(self._done)
        else:
            self.ui.post(self._ask_code, key, to)

    def _ask_code(self, key: str, to: str):
        self.status_lbl.config(text="", fg=theme.TEXT)
        CodeDialog(self, key, to, done=self._done,
                   closed=lambda: self.activate_btn.config(state="normal"))

    def _ask_move(self, question: str):
        # Active on another computer: ask before moving it here.
        self.status_lbl.config(text="", fg=theme.TEXT)

        def answered(yes: bool):
            if yes:
                self._activate(move=True)
            else:
                self.activate_btn.config(state="normal")
        QuestionDialog(self, "Licence", question, licence_server.MOVE_YES, licence_server.MOVE_NO, answered)

    def _move_away(self):
        def answered(yes: bool):
            if not yes:
                return
            self.move_btn.config(state="disabled")
            threading.Thread(target=self._move_worker, daemon=True).start()
        QuestionDialog(self, licence_server.RELEASE_TITLE, licence_server.RELEASE_TEXT, "Move", "Cancel", answered)

    def _move_worker(self):
        try:
            message = license_mod.move_away()
        except license_mod.LicenseError as e:
            self.ui.post(self._move_failed, str(e))
            return
        except Exception:
            self.ui.post(self._move_failed, license_mod.UNREACHABLE_MESSAGE)
            return
        self.ui.post(self._moved, message)

    def _move_failed(self, message: str):
        parent, on_changed = self.master, self._on_changed
        self.destroy()
        LicenceDialog(parent, on_changed, error=message)

    def _moved(self, message: str):
        parent = self.master
        self.destroy()
        if self._on_changed:
            self._on_changed()
        from tkinter import messagebox
        messagebox.showinfo("Licence", message, parent=parent)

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


class CodeDialog(_Dialog):
    """The box for the 6-digit code emailed to the buyer when the licence
    moves to this computer. done() once the licence is here; closed()
    when the box was closed without a move (nothing changes on the other
    computer before the right code is sent)."""

    def __init__(self, parent, key: str, to: str, done, closed):
        super().__init__(parent, "Licence")
        self._key, self._done_cb, self._closed_cb = key, done, closed
        self._busy = self._stopped = False
        self.ui = UiQueue(self)
        self.heading(licence_server.CODE_TITLE)
        self.text_lbl = self.para(licence_server.code_text(to, license_mod.PRO_NAME))
        self.code_var = tk.StringVar()
        self.entry = ttk.Entry(self.body, textvariable=self.code_var, width=14,
                               font=("Consolas", theme.SIZE_HEADING))
        self.entry.pack(anchor="w", pady=(0, theme.px(8)))
        self.entry.bind("<Return>", lambda _e: self._move())
        self.status_lbl = self.para("", color=theme.ERROR)
        row = self.buttons()
        self.move_btn = ttk.Button(row, text=licence_server.CODE_MOVE, style="Accent.TButton", command=self._move)
        self.move_btn.pack(side="right")
        self.again_btn = ttk.Button(row, text=licence_server.CODE_AGAIN, command=self._again)
        self.again_btn.pack(side="right", padx=theme.px(8))
        self.cancel_btn = ttk.Button(row, text="Cancel", command=self._close)
        self.cancel_btn.pack(side="left")
        self.bind("<Escape>", lambda _e: self._close())
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.show()
        self.entry.focus_set()

    def _set_busy(self, on: bool):
        self._busy = on
        off = "disabled" if on or self._stopped else "normal"
        for w in (self.move_btn, self.again_btn, self.entry):
            w.config(state=off)
        self.cancel_btn.config(state="disabled" if on else "normal")

    def _say(self, text: str, error: bool = False):
        self.status_lbl.config(text=text, fg=theme.ERROR if error else theme.TEXT)

    def _move(self):
        if self._busy or self._stopped:
            return
        self._set_busy(True)
        self._say("Moving the licence...")
        threading.Thread(target=self._worker, args=(self.code_var.get(),), daemon=True).start()

    def _again(self):
        if self._busy or self._stopped:
            return
        self._set_busy(True)
        self._say("Sending the code...")
        threading.Thread(target=self._worker, args=(None,), daemon=True).start()

    def _worker(self, code):
        """code: what was typed, or None for "Send the code again"."""
        try:
            if code is None:
                to = license_mod.request_move_code(self._key)
                if to is not None:
                    self.ui.post(self._sent_again, to)
                    return
                license_mod.activate(self._key)  # no code needed after all
            else:
                license_mod.activate(self._key, move=True, code=code)
        except license_mod.MoveCodeError as e:
            self.ui.post(self._failed, str(e), e.stops, e.clear)
            return
        except license_mod.LicenseError as e:
            self.ui.post(self._failed, str(e), False, False)
            return
        except Exception:
            self.ui.post(self._failed, CHECK_FAILED, False, False)
            return
        self.ui.post(self._moved)

    def _sent_again(self, to: str):
        self.text_lbl.config(text=licence_server.code_text(to, license_mod.PRO_NAME))
        self.code_var.set("")
        self._set_busy(False)
        self._say(licence_server.CODE_SENT_AGAIN)
        self.entry.focus_set()

    def _failed(self, message: str, stops: bool, clear: bool):
        self._stopped = self._stopped or stops
        if clear:
            self.code_var.set("")
        self._set_busy(False)
        self._say(message, error=True)

    def _moved(self):
        self.destroy()
        self._done_cb()

    def _close(self):
        if self._busy:
            return
        parent = self.master
        self.destroy()
        try:
            parent.grab_set()  # the licence window takes the keyboard back
        except tk.TclError:
            pass
        self._closed_cb()


class UpdateDialog(_Dialog):
    """The "new version is ready" notice, with the program's icon.
    answered(True) for "Open the download page"."""

    def __init__(self, parent, version: str, answered):
        super().__init__(parent, "New version", width=460)
        self._answered = answered
        self._done = False
        head = tk.Frame(self.body, bg=theme.SURFACE)
        head.pack(fill="x", pady=(0, theme.px(10)))
        self._icon_img = theme.app_icon_photo(self, theme.px(48))
        if self._icon_img is not None:
            self.icon_lbl = tk.Label(head, image=self._icon_img, bg=theme.SURFACE, bd=0)
            self.icon_lbl.pack(side="left", padx=(0, theme.px(14)))
        tk.Label(head, text="A new version is ready", bg=theme.SURFACE, fg=theme.TEXT,
                 font=theme.font(theme.SIZE_HEADING, bold=True)).pack(side="left")
        self.para(f"{APP_NAME} {version} is ready. Open the download page?")
        row = self.buttons()
        ttk.Button(row, text="Open the download page", style="Accent.TButton",
                   command=lambda: self._answer(True)).pack(side="right")
        ttk.Button(row, text="Later", command=lambda: self._answer(False)).pack(side="right", padx=theme.px(8))
        self.bind("<Escape>", lambda _e: self._answer(False))
        self.protocol("WM_DELETE_WINDOW", lambda: self._answer(False))
        self.show()

    def _answer(self, yes: bool):
        if self._done:
            return
        self._done = True
        self.destroy()
        self._answered(yes)


class QuestionDialog(_Dialog):
    """A question with two named buttons (tk's own boxes only say Yes / No).
    answered(True) for the first button, answered(False) for the other,
    Escape or closing the window."""

    def __init__(self, parent, title: str, text: str, yes: str, no: str, answered):
        super().__init__(parent, title)
        self._answered = answered
        self._done = False
        self.para(text)
        row = self.buttons()
        ttk.Button(row, text=yes, style="Accent.TButton", command=lambda: self._answer(True)).pack(side="right")
        ttk.Button(row, text=no, command=lambda: self._answer(False)).pack(side="right", padx=theme.px(8))
        self.bind("<Escape>", lambda _e: self._answer(False))
        self.protocol("WM_DELETE_WINDOW", lambda: self._answer(False))
        self.show()

    def _answer(self, yes: bool):
        if self._done:
            return
        self._done = True
        parent = self.master
        self.destroy()
        try:
            parent.grab_set()  # the licence window takes the keyboard back
        except tk.TclError:
            pass
        self._answered(yes)


class SuggestDialog(_Dialog):
    def __init__(self, parent):
        super().__init__(parent, "Suggest an improvement", width=560)
        self.heading("Suggest an improvement")
        self.para(f"What should {APP_NAME} do better? Something missing, something wrong, "
                  "something hard to find.")
        self.text = tk.Text(self.body, height=6, width=48, wrap="word", font=theme.font(theme.SIZE_BASE),
                            bg=theme.SURFACE, fg=theme.TEXT, insertbackground=theme.TEXT, relief="flat", bd=0,
                            highlightthickness=1, highlightbackground=theme.LINE, highlightcolor=theme.TEAL,
                            padx=theme.px(6), pady=theme.px(6))
        self.text.pack(fill="x", pady=(0, theme.px(8)))
        self.text.focus_set()
        self.status_lbl = self.para("", color=theme.ERROR)
        self.para(f'"Send by email" opens your own mail program with this text. It goes to the author, '
                  f"{SUGGEST_EMAIL}. The app itself sends nothing.", small=True)
        row = self.buttons()
        ttk.Button(row, text="Send by email", style="Accent.TButton", command=self._send).pack(side="right")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right", padx=theme.px(8))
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
        self.status_lbl.config(text="Your mail program was opened. Press Send there.", fg=theme.OK)


class AboutDialog(_Dialog):
    def __init__(self, parent):
        super().__init__(parent, f"About {APP_NAME}")
        logo = theme.logo_image("light", theme.px(theme.LOGO_HEIGHT), theme.SURFACE)
        head = tk.Frame(self.body, bg=theme.SURFACE)
        head.pack(fill="x", pady=(0, theme.px(10)))
        # The program's own icon, beside the name.
        self._icon_img = theme.app_icon_photo(self, theme.px(48))
        if self._icon_img is not None:
            self.icon_lbl = tk.Label(head, image=self._icon_img, bg=theme.SURFACE, bd=0)
            self.icon_lbl.pack(side="left", padx=(0, theme.px(14)))
        if logo is None:
            tk.Label(head, text=APP_NAME, bg=theme.SURFACE, fg=theme.TEXT,
                     font=theme.font(theme.SIZE_HEADING, bold=True)).pack(side="left")
        else:
            from PIL import ImageTk
            # The picture has an empty edge on its left; cut here so the C
            # stands in line with the text below it.
            logo = logo.crop((int(logo.height * 0.145), 0, logo.width, logo.height))
            self._logo_img = ImageTk.PhotoImage(logo)
            self.logo_lbl = tk.Label(head, image=self._logo_img, bg=theme.SURFACE, bd=0)
            self.logo_lbl.pack(side="left")
        self.para(APP_SUBTITLE, bold=True)
        self.para(f"Version {APP_VERSION}")
        self.para("Make photos and videos smaller, so they are easy to send. "
                  "Make the photo for a visa, a passport or an ID at the right size. "
                  "It works on your own computer. No account. Nothing is uploaded.")
        self.para("Made by John Winsome Munar, Master Mariner.")
        self.website_link = self.link("Website:  ", WEBSITE_URL, WEBSITE_URL)
        self.email_link = self.link("Email:  ", SUGGEST_EMAIL, f"mailto:{SUGGEST_EMAIL}")
        tk.Frame(self.body, bg=theme.SURFACE, height=theme.px(8)).pack()
        self.para("Open source, GPLv3.").pack_configure(pady=(0, theme.px(4)))
        self.source_link = self.link("Source code:  ", SOURCE_SHOWN, SOURCE_URL)
        tk.Frame(self.body, bg=theme.SURFACE, height=theme.px(12)).pack()
        self.para("Keep your original file until you have checked the result. "
                  "The program is provided as it is, without warranty.", small=True)
        self.para(ABOUT_PARTS_TEXT, small=True)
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
                   command=lambda: self._key(parent, on_changed)).pack(side="right", padx=theme.px(8))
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
