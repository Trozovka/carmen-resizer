"""The look of the app. Every colour, font size and drawn picture (gear,
Pro pill) is named here and nowhere else.

Two looks, Day and Night, as two dictionaries with the same keys. The
rest of the app reads the current values as theme.BG, theme.TEXT and so
on; set_mode() swaps them and apply() restyles the ttk widgets, so the
look changes without a restart.
"""
import math
import os
import sys
from pathlib import Path
from tkinter import ttk

DAY = {
    "bg": "#F7F5F0",
    "surface": "#FFFFFF",
    "text": "#1F2A30",
    "muted": "#5A6B73",
    "line": "#D9DEE1",
    "teal": "#00695C",
    "orange": "#E8590C",
    # derived from the seven above
    "hover": "#ECE9E1",
    "teal_pressed": "#00574C",
    "on_teal": "#FFFFFF",      # text on a teal button
    "bar_bg": "#00695C",       # top bar
    "bar_fg": "#FFFFFF",
    "bar_hover": "#00574C",
    "disabled_bg": "#E6E3DC",
    "disabled_fg": "#6B7780",
    "ok": "#1E7B4F",
    "error": "#B3261E",
    "crop_line": "#E8590C",
}

NIGHT = {
    "bg": "#1E272C",
    "surface": "#263238",
    "text": "#ECEFF1",
    "muted": "#9FB3BD",
    "line": "#37474F",
    "teal": "#4DB6AC",
    "orange": "#FF7043",
    "hover": "#2F3D44",
    "teal_pressed": "#80CBC4",
    "on_teal": "#12201E",      # white on this light teal is not readable (2.4:1)
    "bar_bg": "#263238",
    "bar_fg": "#ECEFF1",
    "bar_hover": "#37474F",
    "disabled_bg": "#2A353B",
    "disabled_fg": "#8496A0",
    "ok": "#81C784",
    "error": "#FF8A80",
    "crop_line": "#FF7043",
}

MODES = {"day": DAY, "night": NIGHT}
MODE = "day"

# Font sizes in points. Nothing in the app is smaller than SIZE_SMALL.
SIZE_BASE = 12
SIZE_HINT = 11
SIZE_SMALL = 10
SIZE_TAB = 12
SIZE_TITLE = 14
SIZE_HEADING = 15

# Filled in by set_mode(); listed here so every name is visible.
BG = SURFACE = TEXT = MUTED = LINE = TEAL = ORANGE = ""
HOVER = TEAL_PRESSED = ON_TEAL = BAR_BG = BAR_FG = BAR_HOVER = ""
DISABLED_BG = DISABLED_FG = OK = ERROR = CROP_LINE = ""

SCALE = 1.0  # screen scaling: 1.0 at 100 %, 1.25 at 125 % ...

_FALLBACK = "Segoe UI"
FONT = _FALLBACK
FONT_BOLD = _FALLBACK
_FONT_FILES = ("IBMPlexSans-Regular.ttf", "IBMPlexSans-Medium.ttf", "IBMPlexSans-SemiBold.ttf")


def set_mode(mode: str) -> str:
    """Makes "day" or "night" the current look. Anything else is Day."""
    global MODE
    MODE = mode if mode in MODES else "day"
    for key, value in MODES[MODE].items():
        globals()[key.upper()] = value
    return MODE


set_mode("day")


def contrast(c1: str, c2: str) -> float:
    """Contrast ratio of two #RRGGBB colours (WCAG): 1 to 21."""
    def lum(c: str) -> float:
        parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    a, b = sorted((lum(c1), lum(c2)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def enable_dpi_awareness() -> bool:
    """Windows: tell the system this program draws for the real screen
    resolution, so text is sharp and not stretched. Must run before the
    first window is made. Does nothing anywhere else."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per monitor
            return True
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()  # older Windows
            return True
    except Exception:
        return False


def _base_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))


def _fonts_dir() -> Path:
    return _base_dir() / "assets" / "fonts"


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
    return _base_dir() / "assets" / "app.ico"


def font(size: int = SIZE_BASE, bold: bool = False, underline: bool = False) -> tuple:
    size = max(SIZE_SMALL, size)
    extra = ("underline",) if underline else ()
    if bold:
        return ((FONT_BOLD, size) if FONT_BOLD != _FALLBACK else (_FALLBACK, size, "bold")) + extra
    return (FONT, size) + extra


def px(n: float) -> int:
    """A length given for a 100 % screen, in real pixels of this screen."""
    return int(round(n * SCALE))


def read_scale(root) -> float:
    """Takes the screen scaling from Tk (it follows the Windows setting
    once the program is DPI aware)."""
    global SCALE
    try:
        SCALE = max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72))
    except Exception:
        SCALE = 1.0
    return SCALE


def screen_size(widget) -> tuple[int, int]:
    """The screen in pixels. SIMPLE_RESIZER_SCREEN=1366x768 lets the
    author try a small laptop screen on a large one."""
    forced = os.environ.get("SIMPLE_RESIZER_SCREEN", "")
    try:
        w, h = (int(v) for v in forced.lower().split("x"))
        return w, h
    except ValueError:
        return widget.winfo_screenwidth(), widget.winfo_screenheight()


def apply(root) -> None:
    """Styles every ttk widget with the current look. Call after the
    main window exists, and again after set_mode()."""
    read_scale(root)
    root.configure(bg=BG)
    root.option_add("*Font", font(SIZE_BASE))
    root.option_add("*Menu.font", font(SIZE_BASE))
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=TEXT, font=font(SIZE_BASE), bordercolor=LINE,
                lightcolor=SURFACE, darkcolor=SURFACE, troughcolor=HOVER, focuscolor=TEAL,
                insertcolor=TEXT, selectbackground=TEAL, selectforeground=ON_TEAL)
    s.configure("TFrame", background=BG)
    s.configure("Card.TFrame", background=SURFACE)
    s.configure("TLabel", background=BG, foreground=TEXT)
    s.configure("Hint.TLabel", foreground=MUTED, font=font(SIZE_HINT))
    s.configure("Ok.TLabel", foreground=OK)
    s.configure("Error.TLabel", foreground=ERROR)
    s.configure("Title.TLabel", font=font(SIZE_TITLE, bold=True))
    s.configure("TLabelframe", background=BG, bordercolor=LINE, lightcolor=BG, darkcolor=BG,
                relief="solid", borderwidth=1)
    s.configure("TLabelframe.Label", background=BG, foreground=TEXT, font=font(SIZE_BASE, bold=True))

    pad = (px(14), px(6))
    s.configure("TButton", background=SURFACE, foreground=TEXT, bordercolor=LINE, lightcolor=SURFACE,
                darkcolor=SURFACE, relief="raised", borderwidth=1, padding=pad, focusthickness=1)
    s.map("TButton", relief=[("pressed", "raised")], background=[("disabled", DISABLED_BG), ("pressed", LINE), ("active", HOVER)],
          lightcolor=[("disabled", DISABLED_BG), ("pressed", LINE), ("active", HOVER)],
          darkcolor=[("disabled", DISABLED_BG), ("pressed", LINE), ("active", HOVER)],
          foreground=[("disabled", DISABLED_FG)])
    # The one main action of a screen: teal.
    s.configure("Accent.TButton", background=TEAL, foreground=ON_TEAL, bordercolor=TEAL, lightcolor=TEAL,
                darkcolor=TEAL, font=font(SIZE_BASE, bold=True), padding=(px(22), px(6)))
    s.map("Accent.TButton",
          background=[("disabled", DISABLED_BG), ("pressed", TEAL_PRESSED), ("active", TEAL_PRESSED)],
          lightcolor=[("disabled", DISABLED_BG), ("pressed", TEAL_PRESSED), ("active", TEAL_PRESSED)],
          darkcolor=[("disabled", DISABLED_BG), ("pressed", TEAL_PRESSED), ("active", TEAL_PRESSED)],
          foreground=[("disabled", DISABLED_FG)], bordercolor=[("disabled", LINE)])
    # Actions that remove or stop something: orange frame, normal text
    # (white text on this orange would be hard to read).
    s.configure("Danger.TButton", background=SURFACE, foreground=TEXT, bordercolor=ORANGE, lightcolor=ORANGE,
                darkcolor=ORANGE, borderwidth=2, padding=pad)
    s.map("Danger.TButton", background=[("disabled", DISABLED_BG), ("pressed", LINE), ("active", HOVER)],
          lightcolor=[("disabled", DISABLED_BG)], darkcolor=[("disabled", DISABLED_BG)],
          bordercolor=[("disabled", LINE)], foreground=[("disabled", DISABLED_FG)])

    # Tabs: all the same size, no boxes. The open tab takes the page
    # colour and teal bold text.
    s.configure("TNotebook", background=SURFACE, borderwidth=0, tabmargins=(px(12), px(6), px(12), 0),
                bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.configure("TNotebook.Tab", background=SURFACE, foreground=TEXT, padding=(px(18), px(8)),
                borderwidth=0, font=font(SIZE_TAB), bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.map("TNotebook.Tab", background=[("selected", BG), ("active", HOVER)],
          foreground=[("selected", TEAL)], font=[("selected", font(SIZE_TAB, bold=True))],
          padding=[("selected", (px(18), px(8)))], expand=[("selected", (0, 0, 0, 0))],
          bordercolor=[("selected", BG)], lightcolor=[("selected", BG)], darkcolor=[("selected", BG)])

    s.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, bordercolor=LINE, lightcolor=SURFACE,
                darkcolor=SURFACE, insertcolor=TEXT, padding=px(4))
    s.map("TEntry", bordercolor=[("focus", TEAL)], fieldbackground=[("disabled", DISABLED_BG)],
          foreground=[("disabled", DISABLED_FG)], lightcolor=[("disabled", DISABLED_BG)],
          darkcolor=[("disabled", DISABLED_BG)])
    for name in ("TRadiobutton", "TCheckbutton"):
        s.configure(name, background=BG, foreground=TEXT, indicatorbackground=SURFACE,
                    indicatorforeground=TEAL, upperbordercolor=MUTED, lowerbordercolor=MUTED,
                    indicatorsize=px(14), padding=px(2))
        s.map(name, background=[("active", BG)], indicatorbackground=[("selected", SURFACE)],
              indicatorforeground=[("selected", TEAL)])
    s.configure("Horizontal.TProgressbar", background=TEAL, troughcolor=HOVER, bordercolor=LINE,
                lightcolor=TEAL, darkcolor=TEAL, thickness=px(10))
    s.configure("Vertical.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG, lightcolor=LINE,
                darkcolor=LINE, arrowcolor=TEXT, gripcount=0, width=px(14))
    s.map("Vertical.TScrollbar", background=[("active", MUTED), ("pressed", MUTED)])


# --- drawn pictures ---------------------------------------------------------

def _rgb(color: str) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def gear_image(size: int, color: str, background: str):
    """A gear wheel as a picture: eight square teeth, a ring, a round
    hole. Drawn large and scaled down, so the edges are smooth."""
    from PIL import Image, ImageDraw
    ss = 8
    big = size * ss
    c = big / 2
    r_tip, r_root, r_hole = big * 0.47, big * 0.345, big * 0.17
    teeth = 8
    step = 2 * math.pi / teeth
    half_tip, half_root = step * 0.19, step * 0.29  # teeth a little narrower at the tip
    points = []
    for i in range(teeth):
        a = i * step - math.pi / 2
        for ang, r in ((a - half_root, r_root), (a - half_tip, r_tip), (a + half_tip, r_tip),
                       (a + half_root, r_root)):
            points.append((c + r * math.cos(ang), c + r * math.sin(ang)))
    img = Image.new("RGB", (big, big), _rgb(background))
    d = ImageDraw.Draw(img)
    d.polygon(points, fill=_rgb(color))
    d.ellipse((c - r_root, c - r_root, c + r_root, c + r_root), fill=_rgb(color))
    d.ellipse((c - r_hole, c - r_hole, c + r_hole, c + r_hole), fill=_rgb(background))
    return img.resize((size, size), Image.LANCZOS)


def pill_image(width: int, height: int, outline: str, background: str, line_width: int = 2):
    """An outlined pill (rounded on both ends), to sit behind a short
    word such as "Pro"."""
    from PIL import Image, ImageDraw
    ss = 4
    img = Image.new("RGB", (width * ss, height * ss), _rgb(background))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((ss, ss, width * ss - ss - 1, height * ss - ss - 1), radius=height * ss // 2,
                        outline=_rgb(outline), width=line_width * ss)
    return img.resize((width, height), Image.LANCZOS)
