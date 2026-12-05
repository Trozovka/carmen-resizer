"""The look of the app: the day colours of the maritime apps (TrimStab,
PassPlan). Teal bar, light page, brass only for the Pro tag. Every
colour and font of the app is named here."""
import os
import sys
from pathlib import Path
from tkinter import ttk

BG = "#F2F4F7"
SURFACE = "#FFFFFF"
HOVER = "#E6EBF0"
BORDER = "#D5DBE3"
TEXT = "#0B1220"
TEXT_DIM = "#3D4A5C"
TEXT_FAINT = "#6B7787"
ACCENT = "#00695C"
ACCENT_DARK = "#00574C"
ON_ACCENT = "#FFFFFF"
BRASS = "#A67A22"
SUCCESS = "#1E7B4F"
ERROR = "#B3261E"
PREVIEW_BG = "#E6EBF0"

_FALLBACK = "Segoe UI"
FONT = _FALLBACK
FONT_BOLD = _FALLBACK
_FONT_FILES = ("IBMPlexSans-Regular.ttf", "IBMPlexSans-Medium.ttf", "IBMPlexSans-SemiBold.ttf")


def _fonts_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / "assets" / "fonts"


def load_fonts() -> bool:
    """Makes the packed IBM Plex Sans usable by this program only (it is
    not installed into Windows). Call before the first window is made.
    Anywhere it fails, the app simply uses Segoe UI."""
    global FONT, FONT_BOLD
    if os.name != "nt":
        return False
    try:
        import ctypes
        FR_PRIVATE = 0x10
        loaded = 0
        for name in _FONT_FILES:
            path = _fonts_dir() / name
            if path.is_file():
                loaded += ctypes.windll.gdi32.AddFontResourceExW(str(path), FR_PRIVATE, 0)
        if loaded >= len(_FONT_FILES):
            FONT = "IBM Plex Sans"
            FONT_BOLD = "IBM Plex Sans SmBld"  # the name Windows gives the SemiBold file
            return True
    except Exception:
        pass
    return False


def icon_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / "assets" / "app.ico"


def font(size: int = 10, bold: bool = False) -> tuple:
    if bold:
        return (FONT_BOLD, size) if FONT_BOLD != _FALLBACK else (_FALLBACK, size, "bold")
    return (FONT, size)


def apply(root) -> None:
    """Styles every ttk widget of the app. Call once, after the main
    window exists."""
    root.configure(bg=BG)
    root.option_add("*Font", font(10))
    root.option_add("*Menu.font", font(10))
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=TEXT, font=font(10), bordercolor=BORDER,
                lightcolor=SURFACE, darkcolor=SURFACE, troughcolor=HOVER, focuscolor=ACCENT)
    s.configure("TFrame", background=BG)
    s.configure("Card.TFrame", background=SURFACE)
    s.configure("TLabel", background=BG, foreground=TEXT)
    s.configure("Dim.TLabel", foreground=TEXT_DIM)
    s.configure("Faint.TLabel", foreground=TEXT_FAINT, font=font(9))
    s.configure("Ok.TLabel", foreground=SUCCESS)
    s.configure("Error.TLabel", foreground=ERROR)
    s.configure("Title.TLabel", font=font(14, bold=True))
    s.configure("TLabelframe", background=BG, bordercolor=BORDER, relief="solid", borderwidth=1)
    s.configure("TLabelframe.Label", background=BG, foreground=TEXT_DIM, font=font(10, bold=True))

    s.configure("TButton", background=SURFACE, foreground=TEXT, bordercolor=BORDER, relief="flat",
                borderwidth=1, padding=(14, 6), focusthickness=1)
    s.map("TButton", background=[("disabled", BG), ("pressed", BORDER), ("active", HOVER)],
          foreground=[("disabled", TEXT_FAINT)])
    s.configure("Accent.TButton", background=ACCENT, foreground=ON_ACCENT, bordercolor=ACCENT,
                font=font(10, bold=True), padding=(20, 7))
    s.map("Accent.TButton", background=[("disabled", BORDER), ("pressed", ACCENT_DARK), ("active", ACCENT_DARK)],
          foreground=[("disabled", TEXT_FAINT)], bordercolor=[("disabled", BORDER)])

    # Tabs: all the same size, no boxes. The open tab takes the page
    # colour and teal bold text.
    s.configure("TNotebook", background=SURFACE, borderwidth=0, tabmargins=(12, 6, 12, 0),
                bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.configure("TNotebook.Tab", background=SURFACE, foreground=TEXT_DIM, padding=(18, 9),
                borderwidth=0, font=font(11), bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.map("TNotebook.Tab", background=[("selected", BG), ("active", HOVER)],
          foreground=[("selected", ACCENT)], font=[("selected", font(11, bold=True))],
          padding=[("selected", (18, 9))], expand=[("selected", (0, 0, 0, 0))],
          bordercolor=[("selected", BG)], lightcolor=[("selected", BG)], darkcolor=[("selected", BG)])

    s.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, bordercolor=BORDER, padding=4)
    s.map("TEntry", bordercolor=[("focus", ACCENT)])
    s.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE, foreground=TEXT, bordercolor=BORDER)
    s.configure("TRadiobutton", background=BG, foreground=TEXT)
    s.map("TRadiobutton", background=[("active", BG)], indicatorcolor=[("selected", ACCENT)])
    s.configure("TCheckbutton", background=BG, foreground=TEXT)
    s.map("TCheckbutton", background=[("active", BG)], indicatorcolor=[("selected", ACCENT)])
    s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=HOVER, bordercolor=BORDER,
                lightcolor=ACCENT, darkcolor=ACCENT)
    s.configure("Horizontal.TScale", background=BG, troughcolor=HOVER)
