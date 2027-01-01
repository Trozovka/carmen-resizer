"""The look of the app. Every colour, font size and drawn picture (gear,
Pro pill, logo) is named here and nowhere else. There is one look.
"""
import math
import os
import sys
from pathlib import Path
from tkinter import ttk

# The same colours as Carmen PDF, so the two programs look like one family.
BG = "#F7F5F0"
SURFACE = "#FFFFFF"
TEXT = "#1F2A30"
MUTED = "#5A6B73"
LINE = "#D9DEE1"
TEAL = "#00695C"
ORANGE = "#E8590C"
# derived from the seven above
HOVER = "#ECE9E1"
TEAL_PRESSED = "#00574C"
ON_TEAL = "#FFFFFF"       # text on a teal button
BAR_BG = "#00695C"        # top bar
BAR_FG = "#FFFFFF"
BAR_HOVER = "#00574C"
DISABLED_BG = "#E6E3DC"
DISABLED_FG = "#6B7780"
OK = "#1E7B4F"
ERROR = "#B3261E"
CROP_LINE = "#E8590C"

# Font sizes in points. Nothing in the app is smaller than SIZE_SMALL.
SIZE_BASE = 12
SIZE_HINT = 11
SIZE_SMALL = 10
SIZE_TAB = 12
SIZE_TITLE = 14
SIZE_HEADING = 15

# The top bar and the logo in it, in pixels of a 100 % screen (as in Carmen PDF).
BAR_HEIGHT = 52
LOGO_HEIGHT = 30

SCALE = 1.0  # screen scaling: 1.0 at 100 %, 1.25 at 125 % ...

_FALLBACK = "Segoe UI"
FONT = _FALLBACK
FONT_BOLD = _FALLBACK
_FONT_FILES = ("IBMPlexSans-Regular.ttf", "IBMPlexSans-Medium.ttf", "IBMPlexSans-SemiBold.ttf")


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
    if sys.platform.startswith("linux"):
        return _load_fonts_linux()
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


def _load_fonts_linux() -> bool:
    """Linux: the same packed IBM Plex Sans, made known to this program
    only through fontconfig (nothing is installed into the system)."""
    global FONT, FONT_BOLD
    try:
        import ctypes
        fc = ctypes.CDLL("libfontconfig.so.1")
        fc.FcConfigGetCurrent.restype = ctypes.c_void_p
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        config = fc.FcConfigGetCurrent()
        loaded = 0
        for name in _FONT_FILES:
            path = _fonts_dir() / name
            if path.is_file():
                loaded += 1 if fc.FcConfigAppFontAddFile(config, str(path).encode()) else 0
        if loaded >= len(_FONT_FILES):
            FONT = "IBM Plex Sans"
            FONT_BOLD = "IBM Plex Sans SmBld"  # fontconfig knows the SemiBold file by this name too
            return True
    except Exception:
        pass
    return False


def linux_icon_photo(master):
    """Linux: the window icon as a picture (Tk on Linux cannot use .ico).
    None when it cannot be made."""
    try:
        from PIL import Image, ImageTk
        with Image.open(icon_path()) as ico:
            ico.size = max(ico.ico.sizes())  # the largest picture in the .ico
            picture = ico.convert("RGBA")
        return ImageTk.PhotoImage(picture, master=master)
    except Exception:
        return None


def app_icon_photo(master, size: int):
    """The program's icon as a picture of this size (About, the new
    version notice). None when it cannot be made."""
    try:
        from PIL import Image, ImageTk
        with Image.open(icon_path()) as ico:
            ico.size = max(ico.ico.sizes())  # the largest picture in the .ico
            picture = ico.convert("RGBA")
        picture = picture.resize((size, size), Image.LANCZOS)
        return ImageTk.PhotoImage(picture, master=master)
    except Exception:
        return None


def icon_path() -> Path:
    return _base_dir() / "assets" / "carmen.ico"


def logo_image(ground: str, height: int, background: str):
    """The "carmen Resizer" header as a picture of this height on this
    background colour. ground is "teal" (white logo, for the top bar) or
    "light" (teal logo, for white pages). The pictures were drawn from
    the logo's outlines at each usual height; any other height is scaled
    down from the next larger one. None when the files are missing."""
    from PIL import Image
    folder = _base_dir() / "assets" / "logo"
    stem = f"carmen-resizer-header-on-{ground}"
    try:
        exact = folder / f"{stem}-h{height}.png"
        if exact.is_file():
            img = Image.open(exact).convert("RGBA")
        else:
            sizes = sorted(int(f.stem.rsplit("-h", 1)[1]) for f in folder.glob(f"{stem}-h*.png"))
            larger = [s for s in sizes if s > height]
            src = folder / (f"{stem}-h{larger[0]}.png" if larger else f"{stem}-1200w.png")
            img = Image.open(src).convert("RGBA")
            img = img.resize((max(1, round(img.width * height / img.height)), height), Image.LANCZOS)
        flat = Image.new("RGBA", img.size, _rgb(background) + (255,))
        flat.alpha_composite(img)
        return flat.convert("RGB")
    except Exception:
        return None


def font(size: int = SIZE_BASE, bold: bool = False, underline: bool = False) -> tuple:
    size = max(SIZE_SMALL, size)
    extra = ("underline",) if underline else ()
    if bold:
        return ((FONT_BOLD, size) if FONT_BOLD != _FALLBACK else (_FALLBACK, size, "bold")) + extra
    return (FONT, size) + extra


def px(n: float) -> int:
    """A length given for a 100 % screen, in real pixels of this screen."""
    return int(round(n * SCALE))


TEXT_SCALE_MIN, TEXT_SCALE_MAX = 100, 225  # the range of the Windows slider


def text_factor(percent) -> float:
    """The Windows "Text size" setting in percent as a factor: 134 gives
    1.34. Anything outside 100 to 225, or not a number, is brought back
    into that range (100 when unreadable)."""
    try:
        percent = int(percent)
    except (TypeError, ValueError):
        return 1.0
    return min(max(percent, TEXT_SCALE_MIN), TEXT_SCALE_MAX) / 100


def windows_text_scale() -> int:
    """The "Text size" setting of Windows (Settings > Accessibility) in
    percent. 100 anywhere else or when it cannot be read.
    CARMEN_RESIZER_TEXT=150 lets the author try another value."""
    forced = os.environ.get("CARMEN_RESIZER_TEXT", "").strip()
    if forced:
        return int(text_factor(forced) * 100 + 0.5)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as key:
            value, _ = winreg.QueryValueEx(key, "TextScaleFactor")
        return int(text_factor(value) * 100 + 0.5)
    except (ImportError, OSError, ValueError, TypeError):
        return 100


def follow_text_size(root, percent: int | None = None) -> float:
    """Makes the whole layout (text, spacing, pictures, first window
    size) bigger by the Windows text size, on top of the display
    scaling. Call once, before apply(). Returns the factor used."""
    factor = text_factor(windows_text_scale() if percent is None else percent)
    if factor != 1.0:
        try:
            root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * factor)
        except Exception:
            return 1.0
    return factor


def work_area(widget=None) -> tuple[int, int] | None:
    """The free part of the screen in pixels, without the taskbar.
    None when it is not known (not Windows, or a made-up screen size)."""
    if os.name != "nt" or os.environ.get("CARMEN_RESIZER_SCREEN", ""):
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt
        rect = wt.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return rect.right - rect.left, rect.bottom - rect.top
    except Exception:
        pass
    return None


def read_scale(root) -> float:
    """Takes the scaling from Tk: the display scaling of Windows (Tk
    follows it once the program is DPI aware) times the text size put
    in by follow_text_size()."""
    global SCALE
    try:
        SCALE = max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72))
    except Exception:
        SCALE = 1.0
    return SCALE


def screen_size(widget) -> tuple[int, int]:
    """The screen in pixels. CARMEN_RESIZER_SCREEN=1366x768 lets the
    author try a small laptop screen on a large one."""
    forced = os.environ.get("CARMEN_RESIZER_SCREEN", "")
    try:
        w, h = (int(v) for v in forced.lower().split("x"))
        return w, h
    except ValueError:
        return widget.winfo_screenwidth(), widget.winfo_screenheight()


def apply(root) -> None:
    """Styles every ttk widget. Call after the main window exists."""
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
    # Small steps (move, zoom) in a narrow block beside the photo.
    s.configure("Small.TButton", padding=(px(4), px(4)))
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

    # Tabs: no boxes, and narrow enough that the four titles fit the
    # smallest window. The open tab takes the page colour and teal bold text.
    s.configure("TNotebook", background=SURFACE, borderwidth=0, tabmargins=(px(12), px(6), px(12), 0),
                bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.configure("TNotebook.Tab", background=SURFACE, foreground=TEXT, padding=(px(8), px(8)),
                borderwidth=0, font=font(SIZE_TAB), bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.map("TNotebook.Tab", background=[("selected", BG), ("active", HOVER)],
          foreground=[("selected", TEAL)], font=[("selected", font(SIZE_TAB, bold=True))],
          padding=[("selected", (px(8), px(8)))], expand=[("selected", (0, 0, 0, 0))],
          bordercolor=[("selected", BG)], lightcolor=[("selected", BG)], darkcolor=[("selected", BG)])

    s.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, bordercolor=LINE, lightcolor=SURFACE,
                darkcolor=SURFACE, insertcolor=TEXT, padding=px(4))
    s.map("TEntry", bordercolor=[("focus", TEAL)], fieldbackground=[("disabled", DISABLED_BG)],
          foreground=[("disabled", DISABLED_FG)], lightcolor=[("disabled", DISABLED_BG)],
          darkcolor=[("disabled", DISABLED_BG)])
    s.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE, foreground=TEXT, bordercolor=LINE,
                lightcolor=SURFACE, darkcolor=SURFACE, arrowcolor=TEXT, insertcolor=TEXT, padding=px(4),
                arrowsize=px(14))
    s.map("TCombobox", bordercolor=[("focus", TEAL)], fieldbackground=[("disabled", DISABLED_BG)],
          foreground=[("disabled", DISABLED_FG)])
    root.option_add("*TCombobox*Listbox.font", font(SIZE_BASE))
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", TEAL)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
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
