"""The Passport Photo tab (Pro): one photo, the frame of a document,
guide lines for the head. The user moves and zooms the photo; nothing
in the picture is changed. The arithmetic and the files are in
app/passport_photo.py."""
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk
from tkinterdnd2 import DND_FILES

from app import license as license_mod
from app import passport_photo as pp
from app.gui import theme
from app.gui.crop_canvas import CropCanvas, make_preview
from app.gui.dialogs import require_pro
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.ui_queue import run_in_background
from app.gui.widgets import BaseTab, ScrollArea, follow_width
from app.imaging import UnsupportedImageError, load_image

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")
OWN_SIZE = "Own size"
GENERAL_SIZE_ID = "id-35x45-mm"
ID_HEADING = "ID photo sizes:"   # a heading in the list, not a choice
PRO_NAME = "Passport and visa photo"
# Shown in the Free version, above Make Photo. HQ's words: change them only on HQ's word.
PRO_LINE = ("Passport Photo is part of Pro. Choose the document, place the photo and see the result first. "
            "Make Photo needs a Pro key.")
MOVE_HINT = "Drag the photo to move it. Turn the mouse wheel to zoom."
ZOOM_STEP = 1.08
MOVE_STEP = 0.02   # of the frame, for one press of an arrow
# Height of the photo area. It grows with the window: first up to
# PICTURE_HEIGHT_GOOD with the rows for the photo, the document and the
# sheet in view under it, then, in a larger window, beside the texts too.
PICTURE_HEIGHT = 230
PICTURE_HEIGHT_MIN = 110
PICTURE_HEIGHT_GOOD = 460
LINE_NAME_WIDTH = 118      # room right of the photo for the names of the lines
STATUS_LINES_LOW = 2       # lines of the status text in view in a low window; the rest scrolls


def start_document(documents: list[dict]) -> str:
    """The name the tab starts with: the Philippine passport when it is
    in the list, else the general 35 x 45 mm size."""
    for doc in documents:
        if doc["id"].startswith("philippine") and "passport" in doc["id"]:
            return doc["name"]
    return next((d["name"] for d in documents if d["id"] == GENERAL_SIZE_ID), OWN_SIZE)


class FrameCanvas(CropCanvas):
    """Shows the photo under a fixed frame of the document's shape. The
    photo is moved and zoomed under it; the frame is always filled."""

    def __init__(self, parent, **kwargs):
        self.spec: pp.Spec | None = None
        self.cx = self.cy = 0.0
        self.zoom = 1.0
        self._frame = (0, 0, 1, 1)   # left, top, width, height on the canvas
        self._drag_from = None
        self.on_change = None
        super().__init__(parent, **kwargs)
        self.configure(takefocus=1)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(seq, self._on_wheel)
        for key, (dx, dy) in {"<Left>": (-1, 0), "<Right>": (1, 0), "<Up>": (0, -1), "<Down>": (0, 1)}.items():
            self.bind(key, lambda _e, dx=dx, dy=dy: self.nudge(dx, dy))
        for key in ("<plus>", "<equal>", "<KP_Add>"):
            self.bind(key, lambda _e: self.zoom_by(ZOOM_STEP))
        for key in ("<minus>", "<KP_Subtract>"):
            self.bind(key, lambda _e: self.zoom_by(1 / ZOOM_STEP))

    # --- what is in the frame -------------------------------------------------

    def set_spec(self, spec: pp.Spec) -> None:
        self.spec = spec
        if self._mode == "image":
            self._render_image()

    def set_image(self, pil_image, preview=None) -> None:
        self.cx, self.cy = pil_image.width / 2, pil_image.height / 2
        self.zoom = 1.0
        super().set_image(pil_image, preview)

    def box(self) -> tuple | None:
        """The part of the photo in the frame, in the photo's own pixels."""
        if self.image is None or self.spec is None:
            return None
        box = pp.crop_box(self.image_size, self.spec.aspect, self.cx, self.cy, self.zoom)
        # The centre and zoom are kept as they really are, after the limits.
        self.cx, self.cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        self.zoom = min(max(self.zoom, 1.0), pp.MAX_ZOOM)
        return box

    def zoom_by(self, factor: float, at: tuple | None = None) -> str:
        """Zooms about the middle of the frame, or about the point `at`
        on the canvas: what is under the pointer stays under it."""
        box = self.box()
        if box:
            fx, fy, fw, fh = self._frame
            # The point as a part of the frame, from its middle: -0.5 to 0.5.
            dx, dy = ((min(max((at[0] - fx) / fw, 0.0), 1.0) - 0.5, min(max((at[1] - fy) / fh, 0.0), 1.0) - 0.5)
                      if at else (0.0, 0.0))
            before = self.zoom
            self.zoom = min(max(before * factor, 1.0), pp.MAX_ZOOM)
            less = 1 - before / self.zoom   # the part of the frame's width that went out of view
            self.cx += dx * (box[2] - box[0]) * less
            self.cy += dy * (box[3] - box[1]) * less
            self._changed()
        return "break"

    def nudge(self, dx: int, dy: int) -> str:
        """Moves the photo one small step: dx, dy = -1, 0 or 1."""
        box = self.box()
        if box:
            self.cx -= dx * (box[2] - box[0]) * MOVE_STEP
            self.cy -= dy * (box[3] - box[1]) * MOVE_STEP
            self._changed()
        return "break"

    def _changed(self):
        self._render_image(smooth=False)
        self._schedule_smooth()
        if self.on_change:
            self.on_change()

    # --- drawing ----------------------------------------------------------------

    def _render_image(self, smooth: bool = True):
        self.delete("all")
        box = self.box()
        if box is None or self._preview is None:
            return
        w, h = self._current_size()
        lines = pp.guide_lines(self.spec)
        pad = theme.px(10)
        names = theme.px(LINE_NAME_WIDTH) if lines else 0
        room_w = max(20, w - 2 * pad - names)
        fh = max(20, h - 2 * pad)
        fw = fh * self.spec.aspect
        if fw > room_w:
            fw = room_w
            fh = fw / self.spec.aspect
        fw, fh = round(fw), round(fh)
        # In the middle; moved to the left only as far as the names of the lines need it.
        fx, fy = min((w - fw) // 2, w - pad - names - fw), (h - fh) // 2
        self._frame = (fx, fy, fw, fh)
        source = self._preview
        f = source.width / self.image_size[0]
        if smooth and f < 1 and (box[3] - box[1]) * f < fh:
            source, f = self.image, 1.0   # zoomed in: the small copy has too few pixels here
        part = source.resize((fw, fh), Image.LANCZOS if smooth else Image.BILINEAR,
                             box=tuple(v * f for v in box), reducing_gap=2.0)
        self._tk_image = ImageTk.PhotoImage(part, master=self)  # this window, whatever else is open
        self._image_item = self.create_image(fx, fy, anchor="nw", image=self._tk_image)
        self.create_rectangle(fx, fy, fx + fw, fy + fh, outline=theme.TEXT, width=1)
        if lines:
            font = theme.font(theme.SIZE_SMALL)
            marks = [(part, name, 2, (6, 4)) for part, name in
                     zip(lines, (pp.top_line_name(self.spec), "Chin, smallest", "Chin, largest"))]
            eyes = pp.eye_lines(self.spec)
            if eyes:   # the band for the eyes: thinner, dotted
                marks += [(part, name, 1, (2, 4)) for part, name in zip(eyes, ("Eyes, highest", "Eyes, lowest"))]
            for part_of_height, name, width, dash in marks:
                y = fy + round(part_of_height * fh)
                self.create_line(fx, y, fx + fw, y, fill=theme.CROP_LINE, width=width, dash=dash,
                                 tags=("guide", name))
                self.create_text(fx + fw + theme.px(8), y, anchor="w", text=name, fill=theme.TEXT, font=font)

    # --- mouse ------------------------------------------------------------------

    def _on_press(self, event):
        if self.image is None:
            return
        self.focus_set()
        self._drag_from = (event.x, event.y)

    def _on_drag(self, event):
        if self._drag_from is None:
            return
        box = self.box()
        per_px = (box[2] - box[0]) / max(1, self._frame[2])
        self.cx -= (event.x - self._drag_from[0]) * per_px
        self.cy -= (event.y - self._drag_from[1]) * per_px
        self._drag_from = (event.x, event.y)
        self._changed()

    def _on_release(self, _event):
        self._drag_from = None

    def _on_wheel(self, event):
        if self.image is None:
            return None  # nothing open: the page scrolls as usual
        up = getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0
        return self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP, at=(event.x, event.y))


class PassportTab(BaseTab):
    OUTPUT_SUBFOLDER = pp.OUTPUT_SUBFOLDER
    FILE_WORD = "photo"

    def __init__(self, parent):
        super().__init__(parent)
        p = theme.px
        self.photo_path: str | None = None
        self.image = None
        self._spec: pp.Spec | None = None
        self._load_token = 0
        try:
            self.documents = pp.load_documents()
            self._list_fault = ""
        except pp.PassportPhotoError as e:
            self.documents = []
            self._list_fault = str(e)
        self._by_name = {d["name"]: d for d in self.documents}

        # The photo and, beside it, the buttons that move and zoom it: always in sight together.
        self.photo_area = ttk.Frame(self.middle)
        self.photo_area.pack(fill="both", expand=True)
        self.move_row = ttk.Frame(self.photo_area)
        for text, row_no, col, command in (
                ("Zoom +", 0, 0, lambda: self.canvas.zoom_by(ZOOM_STEP)),
                ("Zoom -", 1, 0, lambda: self.canvas.zoom_by(1 / ZOOM_STEP)),
                ("\u2191", 0, 2, lambda: self.canvas.nudge(0, -1)), ("\u2190", 1, 1, lambda: self.canvas.nudge(-1, 0)),
                ("\u2193", 1, 2, lambda: self.canvas.nudge(0, 1)), ("\u2192", 1, 3, lambda: self.canvas.nudge(1, 0))):
            ttk.Button(self.move_row, text=text, width=6 if len(text) > 1 else 2, style="Small.TButton",
                       command=command).grid(
                row=row_no, column=col, padx=(p(8 if col == 1 else 4) if col else 0, 0), pady=p(2))
        self.canvas = FrameCanvas(self.photo_area, min_width=p(240), min_height=p(PICTURE_HEIGHT))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.on_change = self._show_name_line
        self._show_placeholder()

        # After a photo is open: another photo, and how to move this one.
        self.choose_row = ttk.Frame(self.middle)
        ttk.Button(self.choose_row, text="Choose Different Photo...",
                   command=self._open_file_dialog).pack(side="left")
        self.move_hint = ttk.Label(self.choose_row, text=MOVE_HINT, style="Hint.TLabel", justify="left",
                                   anchor="w", wraplength=p(280))
        self.move_hint.pack(side="left", fill="x", expand=True, padx=(p(12), 0))
        self.move_hint.bind("<Configure>", lambda e: self.move_hint.configure(wraplength=max(p(120), e.width)))

        row = self.document_row = ttk.Frame(self.middle)
        row.pack(fill="x", pady=(p(8), 0))
        ttk.Label(row, text="Document:").pack(side="left")
        names = [d["name"] for d in self.documents if not pp.is_id_size(d)]
        self._id_names = [d["name"] for d in self.documents if pp.is_id_size(d)]
        if self._id_names:
            names += [ID_HEADING] + self._id_names
        names.append(OWN_SIZE)
        self.document_var = tk.StringVar(value=start_document(self.documents))
        self.document_box = ttk.Combobox(row, textvariable=self.document_var, values=names, state="readonly",
                                         width=42, height=min(len(names), 16), font=theme.font(theme.SIZE_BASE))
        self.document_box.pack(side="left", padx=(p(8), 0))
        self.document_box.bind("<<ComboboxSelected>>", lambda _e: self._on_document())
        sheet_row = self.sheet_row = ttk.Frame(self.middle)
        sheet_row.pack(fill="x", pady=(p(6), 0))
        ttk.Label(sheet_row, text="Print sheet:").pack(side="left")
        self.sheet_var = tk.StringVar(value=next(iter(pp.SHEETS)))
        self.sheet_box = ttk.Combobox(sheet_row, textvariable=self.sheet_var, values=list(pp.SHEETS),
                                      state="readonly", width=19, font=theme.font(theme.SIZE_BASE))
        self.sheet_box.pack(side="left", padx=(p(8), 0))

        # Own size: shown only when "Own size" is chosen.
        # Two lines (size, head height), so it also fits the narrowest window.
        self.own_row = ttk.Frame(self.middle)
        size_line, head_line = ttk.Frame(self.own_row), ttk.Frame(self.own_row)
        size_line.pack(fill="x")
        head_line.pack(fill="x", pady=(p(6), 0))
        self.own_vars = {}
        for line, key, label, default in ((size_line, "width", "Width", "35"), (size_line, "height", "Height", "45"),
                                          (head_line, "head_min", "Head height", ""), (head_line, "head_max", "to", "")):
            ttk.Label(line, text=label).pack(side="left")
            var = tk.StringVar(value=default)
            entry = ttk.Entry(line, textvariable=var, width=5, font=theme.font(theme.SIZE_BASE))
            entry.pack(side="left", padx=p(6))
            entry.bind("<Return>", lambda _e: self._on_document())
            entry.bind("<FocusOut>", lambda _e: self._on_document(), add="+")
            self.own_vars[key] = var
        ttk.Label(size_line, text="mm").pack(side="left")
        ttk.Label(head_line, text="mm (optional)").pack(side="left")
        ttk.Button(head_line, text="Set", command=self._on_document).pack(side="left", padx=(p(10), 0))

        self.info_lbl = ttk.Label(self.middle, style="Hint.TLabel", justify="left", anchor="w")
        self.info_lbl.pack(fill="x", pady=(p(8), 0))
        self.info_lbl.bind("<Configure>", lambda e: self.info_lbl.configure(wraplength=max(200, e.width)))
        # A rule about the print itself (Australia: no inkjet print). Shown only when the document has one.
        self.rule_lbl = ttk.Label(self.middle, justify="left", anchor="w", font=theme.font(theme.SIZE_BASE, bold=True))
        self.rule_lbl.bind("<Configure>", lambda e: self.rule_lbl.configure(wraplength=max(200, e.width)))
        self.accept_lbl = ttk.Label(self.middle, text=pp.ACCEPT_LINE, justify="left", anchor="w")
        self.accept_lbl.pack(fill="x", pady=(p(6), p(4)))
        self.accept_lbl.bind("<Configure>", lambda e: self.accept_lbl.configure(wraplength=max(200, e.width)))

        self.philippine_lbl = ttk.Label(self.middle, text=pp.PHILIPPINE_LINE, justify="left", anchor="w")
        self.philippine_lbl.pack(fill="x", pady=(0, p(4)))
        follow_width(self.philippine_lbl)

        # A small line that opens the reason: users will ask for uniforms.
        self.why_lbl = ttk.Label(self.middle, text=pp.WHY_TITLE, cursor="hand2", takefocus=1,
                                 foreground=theme.TEAL, font=theme.font(theme.SIZE_BASE, underline=True))
        self.why_lbl.pack(anchor="w", pady=(0, p(4)))
        for seq in ("<Button-1>", "<Return>", "<space>"):
            self.why_lbl.bind(seq, lambda _e: self.show_why())

        self.make_btn = self.add_action_button("Make Photo", self._on_make)
        # Free version: what is free here and what needs a key, in the fixed bottom part.
        self.pro_lbl = ttk.Label(self.bottom, text=PRO_LINE, justify="left", anchor="w")
        self.pro_lbl.bind("<Configure>", lambda e: self.pro_lbl.configure(wraplength=max(200, e.width)))
        # The status text in a part of its own. In a low window it shows two lines and
        # scrolls, so a long text does not take the room of the photo.
        self.status_lbl.destroy()
        self.status_scroll = ScrollArea(self.bottom)
        self.status_scroll.pack(fill="x")
        self.status_lbl = ttk.Label(self.status_scroll.inner, textvariable=self.status_var, justify="left", anchor="w")
        self.status_lbl.pack(fill="x")
        follow_width(self.status_lbl)
        self._fit_id = None
        for widget in (self, self.status_lbl, self.pro_lbl, self.scroll.canvas,
                       self.info_lbl, self.rule_lbl, self.accept_lbl, self.philippine_lbl):
            widget.bind("<Configure>", lambda _e: self._fit_later(), add="+")
        self._on_document()
        self.refresh_plan()

    # --- the room for the photo -------------------------------------------------

    def set_status(self, text: str, kind: str = "info") -> None:
        super().set_status(text, kind)
        self.status_scroll.canvas.yview_moveto(0)
        self._fit_later()

    def _fit_later(self):
        if self._fit_id is None:
            self._fit_id = tk.Misc.after_idle(self, self._fit)

    def _on_base_destroy(self, event):
        if event.widget is self and self._fit_id is not None:
            self.after_cancel(self._fit_id)
            self._fit_id = None
        super()._on_base_destroy(event)

    def _fit(self):
        """Shares the height between the status text, the photo and the
        rows under it. The whole photo with its guide lines is in view,
        and it is as large as the window allows."""
        self._fit_id = None
        if self.winfo_height() <= 1:
            return   # not on the screen yet
        p = theme.px
        status = self.status_scroll.canvas
        others = (self.bottom.winfo_reqheight() - status.winfo_reqheight()
                  + self.filename_lbl.winfo_reqheight() + 2 * p(8) + p(6))
        line = tkfont.Font(root=self, font=theme.font(theme.SIZE_BASE)).metrics("linespace")
        room = max(STATUS_LINES_LOW * line + p(4), self.winfo_height() - others - p(PICTURE_HEIGHT) - 2)
        self._set_height(status, min(self.status_lbl.winfo_reqheight(), room))
        self.status_scroll.refresh()
        picture = p(PICTURE_HEIGHT)
        if self.image is not None:   # without a photo the text and the button need the full height
            view = self.scroll.canvas.winfo_height() - 2
            rows = {w: self._height_of(w) for w in self.middle.pack_slaves() if w is not self.photo_area}
            choices = sum(h for w, h in rows.items() if w in (self.choose_row, self.document_row, self.sheet_row, self.own_row))
            picture = max(picture, min(view - choices, p(PICTURE_HEIGHT_GOOD)), view - sum(rows.values()))
            picture = max(p(PICTURE_HEIGHT_MIN), min(picture, view))
        self.canvas.min_height = picture
        self._set_height(self.canvas, picture)
        self.scroll.refresh()

    @staticmethod
    def _height_of(row) -> int:
        """Height a packed row asks for, with the space above and below it."""
        pad = row.pack_info()["pady"]
        return row.winfo_reqheight() + (sum(pad) if isinstance(pad, tuple) else 2 * pad)

    @staticmethod
    def _set_height(widget, height: int):
        if int(str(widget.cget("height"))) != height:
            widget.configure(height=height)

    def refresh_plan(self):
        """Shows the Pro line in the Free version only (not with Pro, not in the trial)."""
        free = license_mod.status()["plan"] == "free"
        if free and not self.pro_lbl.winfo_manager():
            self.pro_lbl.pack(fill="x", pady=(theme.px(6), 0), before=self.btn_row)
        elif not free and self.pro_lbl.winfo_manager():
            self.pro_lbl.pack_forget()

    def show_why(self):
        messagebox.showinfo(pp.WHY_TITLE, pp.WHY_TEXT)

    # --- the document -----------------------------------------------------------

    def current_spec(self) -> pp.Spec:
        """The chosen document, or the own size as typed. Raises
        PassportPhotoError when the own size is wrong."""
        name = self.document_var.get()
        if name == OWN_SIZE:
            v = self.own_vars
            return pp.own_size(v["width"].get(), v["height"].get(), v["head_min"].get(), v["head_max"].get())
        return pp.spec_of(self._by_name[name])

    def _on_document(self):
        if self.document_var.get() == ID_HEADING:   # the heading was picked: the first size under it
            self.document_var.set(self._id_names[0])
        name = self.document_var.get()
        own = name == OWN_SIZE
        if own and not self.own_row.winfo_manager():
            self.own_row.pack(fill="x", pady=(theme.px(8), 0), before=self.info_lbl)
        elif not own and self.own_row.winfo_manager():
            self.own_row.pack_forget()
        try:
            spec = self.current_spec()
        except pp.PassportPhotoError as e:
            self.info_lbl.configure(text=str(e))
            self.set_status(str(e), "error")
            return
        if own:
            head = (f"Head, {pp.head_words(None)}: {spec.head_mm[0]:g} to {spec.head_mm[1]:g} mm."
                    if spec.head_mm else "No head height: no lines are shown.")
            text = f"Size: {spec.width_mm:g} x {spec.height_mm:g} mm. {head}\nType the size your document asks for."
            if self._list_fault:
                text += "\n" + self._list_fault
        else:
            text = pp.describe(self._by_name[name])
            if not spec.has_print:
                text += "\nThis document takes a file only: no print photo and no sheet are made."
        self.info_lbl.configure(text=text)
        rule = "" if own else pp.print_rule(self._by_name[name])
        self.rule_lbl.configure(text=rule)
        if rule and not self.rule_lbl.winfo_manager():
            self.rule_lbl.pack(fill="x", pady=(theme.px(6), 0), before=self.accept_lbl)
        elif not rule and self.rule_lbl.winfo_manager():
            self.rule_lbl.pack_forget()
        state = "readonly" if spec.has_print else "disabled"
        self.sheet_box.configure(state=state)
        if self._spec is not None and spec != self._spec:
            self.set_status(f"Document: {spec.name}." + (f"\n{rule}" if rule else ""))
        other_words = pp.place_words(spec) != pp.place_words(self._spec)
        self._spec = spec
        self.canvas.set_spec(spec)
        if self.image is None and other_words:
            self._show_placeholder()
        self._show_name_line()
        self.scroll.refresh()
        self._fit_later()

    # --- the photo ----------------------------------------------------------------

    def _show_placeholder(self):
        self.canvas.placeholder_hint = (
            "Photos for a visa, a passport or a seaman's book, at the size the document asks for.\n"
            f"1. Choose a photo.  2. Choose the document.  3. {pp.place_words(self._spec)}  4. Press Make Photo.\n"
            "The files are saved in a folder \"passport photo\" beside the original."
        )
        self.canvas.show_placeholder("Choose Photo...", self._open_file_dialog)

    def _open_file_dialog(self):
        path = filedialog.askopenfilename(
            title="Choose a photo",
            filetypes=[("Images", "*.jpg *.jpeg *.png"), ("All files", "*.*")],
        )
        if path:
            self._load_photo(path)

    def _on_drop(self, event):
        paths = [p for p in parse_dnd_paths(event.data) if p.lower().endswith(IMAGE_EXTENSIONS)]
        if not paths:
            messagebox.showerror("File type not supported",
                                 "This program reads JPG and PNG photos. Drop a JPG or PNG photo here.")
            return
        self._load_photo(paths[0])

    def _load_photo(self, path: str):
        self._load_token += 1
        token = self._load_token
        self.set_status("Opening the photo...")

        def work():
            img = load_image(path)
            return img, make_preview(img)

        run_in_background(work, self.ui,
                          on_done=lambda r: self._on_loaded(token, path, r[0], r[1]),
                          on_error=lambda e: self._on_load_failed(token, e))

    def _on_loaded(self, token, path, img, preview):
        if token != self._load_token:
            return  # another photo was chosen meanwhile
        self.photo_path, self.image = path, img
        if self._spec is not None:
            self.canvas.spec = self._spec
        self.canvas.set_image(img, preview)
        self.arrange_rows([(self.choose_row, {"fill": "x", "pady": (theme.px(8), 0), "before": self.document_row}),
                           (self.move_row, {"side": "right", "padx": (theme.px(10), 0), "before": self.canvas})])
        self._show_name_line()
        self.scroll.canvas.yview_moveto(0)   # the photo in view
        self.set_status(f"Photo opened. {pp.place_words(self._spec)}")
        self.progress["value"] = 0

    def _on_load_failed(self, token, error):
        if token != self._load_token:
            return
        self.set_status("")
        if isinstance(error, UnsupportedImageError):
            messagebox.showerror("This file cannot be opened", str(error))
        else:
            messagebox.showerror("Cannot open photo", f"The photo could not be opened:\n{error}")

    def _show_name_line(self):
        """The top line: the name, and how many pixels are in the frame."""
        if not self.photo_path or self.image is None:
            return
        box = self.canvas.box()
        inside = f"   in the frame: {round(box[2] - box[0])} x {round(box[3] - box[1])} px" if box else ""
        self.filename_var.set(f"{os.path.basename(self.photo_path)}   "
                              f"{self.image.width} x {self.image.height} px{inside}")

    # --- make ---------------------------------------------------------------------

    def _on_make(self):
        if self._busy:
            return
        if not require_pro(self, PRO_NAME):
            return
        if not self.photo_path or self.image is None:
            messagebox.showwarning("No photo", "Choose a photo first.")
            return
        try:
            spec = self.current_spec()
        except pp.PassportPhotoError as e:
            self.set_status(str(e), "error")
            messagebox.showerror("Own size", str(e))
            return
        self._spec = spec
        self.canvas.set_spec(spec)
        box = self.canvas.box()
        path, img, sheet = self.photo_path, self.image, self.sheet_var.get()
        self.set_busy(True)
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.set_status("Making the photo...")
        run_in_background(lambda: pp.save_results(path, img, box, spec, sheet), self.ui,
                          on_done=self._on_made, on_error=self._on_failed)

    def _stop_working(self):
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.set_busy(False)

    def _on_failed(self, error):
        self._stop_working()
        self.set_status("Not saved.", "error")
        text = str(error) if isinstance(error, pp.PassportPhotoError) else f"The photo could not be saved:\n{error}"
        messagebox.showerror("Not saved", text)

    def _on_made(self, done):
        self._stop_working()
        self.progress["value"] = 100
        if not done["files"]:
            self.set_status("Not saved.", "error")
            messagebox.showerror("Not saved", "\n\n".join(done["notes"]))
            return
        lines = [f"Saved in the folder \"{done['folder'].name}\":"]
        lines += [f"{f['path'].name}   ({f['text']})" for f in done["files"]]
        if self.rule_lbl.cget("text") and any(f["kind"] == "sheet" for f in done["files"]):
            lines.append(self.rule_lbl.cget("text"))
        self.set_status("\n".join(lines), "ok")
        if done["notes"]:
            messagebox.showwarning("Please note", "\n\n".join(done["notes"]))

    # --- clear --------------------------------------------------------------------

    def _clear_source_paths(self) -> list[str]:
        return [self.photo_path] if self.photo_path else []

    def _reset_to_empty(self):
        self._load_token += 1
        self.photo_path = None
        self.image = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self._fit_later()
        self.arrange_rows([])
        self.progress["value"] = 0
