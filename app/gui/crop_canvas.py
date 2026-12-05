"""
Reusable preview/crop canvas, shared by the Photo tab and both Video
tabs. Three states:
  - empty: a drop-zone placeholder with a "Choose ..." button centered
    inside the box (click or drag a file here).
  - single file loaded: shows the image scaled to fit, and supports
    click-drag to draw a crop rectangle, converted back to real image
    pixel coordinates using the display scale factor.
  - bulk (multiple files) loaded: crop doesn't apply, so this just
    shows a simple summary of what's selected instead of a preview.

The canvas re-renders whatever it's currently showing at its OWN
current size (tracked via <Configure>) rather than a fixed size decided
at construction time -- callers that pack() it with fill="both",
expand=True get a preview that grows with the window; callers that
don't, get the original fixed-size behavior. Either way the widget
itself doesn't need to know which.

Speed: the full-size picture is never resampled on the UI thread while
the window is being dragged. The canvas keeps a small preview copy
(make_preview, at most PREVIEW_MAX_PX on the long side; workers can
build it off the UI thread) and draws from that: a quick draft at once,
and one smooth version when the size has stopped changing.
"""
import os
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from app.gui import theme


PREVIEW_MAX_PX = 1400       # long side of the kept preview copy
RESIZE_SETTLE_MS = 90       # wait this long after the last size change before the smooth redraw


def make_preview(img: Image.Image, max_px: int = PREVIEW_MAX_PX) -> Image.Image:
    """A copy small enough to redraw quickly. Safe on a worker thread."""
    w, h = img.size
    longest = max(w, h)
    if longest <= max_px:
        return img
    f = max_px / longest
    return img.resize((max(1, round(w * f)), max(1, round(h * f))), Image.BILINEAR, reducing_gap=2.0)


class CropCanvas(tk.Canvas):
    def __init__(self, parent, min_width=400, min_height=280, **kwargs):
        super().__init__(parent, width=min_width, height=min_height, bg=theme.SURFACE,
                          highlightthickness=1, highlightbackground=theme.LINE, **kwargs)
        self.min_width = min_width
        self.min_height = min_height

        self.image: Image.Image | None = None  # the picture as given (None in empty/bulk state)
        self.image_size: tuple[int, int] = (0, 0)  # REAL pixel size the crop box is reported in
        self._preview: Image.Image | None = None   # small copy used for drawing
        self._tk_image = None
        self._image_item = None  # canvas item id of the displayed image
        self.scale = 1.0
        self.offset_x = 0  # top-left of the displayed image within the canvas (centered letterboxing)
        self.offset_y = 0

        self._rect_id = None
        self._start_xy = None
        self._display_coords = None  # (x0, y0, x1, y1) in canvas pixels
        self._crop_frac = None       # the same rectangle as fractions of the picture, kept over a resize

        self._placeholder_button: ttk.Button | None = None
        self._mode = "placeholder"  # "placeholder" | "file_list" | "image"
        self._placeholder_args = ("Choose File...", None)
        self.placeholder_hint = ""  # set by the tab: what it is for + the steps
        self._file_list_paths: list[str] = []
        self._settle_id = None
        self._last_size = None

        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", lambda e: self._cancel_smooth() if e.widget is self else None, add="+")

        self.show_placeholder("Choose File...", None)

    def _current_size(self) -> tuple[int, int]:
        w = max(self.winfo_width(), self.min_width)
        h = max(self.winfo_height(), self.min_height)
        return w, h

    def _on_configure(self, _event):
        size = self._current_size()
        if size == self._last_size:
            return
        self._last_size = size
        if self._mode == "image":
            # Quick draft now, smooth picture once the dragging stops.
            self._render_image(smooth=False)
            self._schedule_smooth()
        elif self._mode == "file_list":
            self._render_file_list()
        else:
            self._render_placeholder()

    def _schedule_smooth(self):
        self._cancel_smooth()
        self._settle_id = tk.Misc.after(self, RESIZE_SETTLE_MS, self._smooth_now)

    def _cancel_smooth(self):
        if self._settle_id is not None:
            try:
                self.after_cancel(self._settle_id)
            except tk.TclError:
                pass
            self._settle_id = None

    def _smooth_now(self):
        self._settle_id = None
        if self._mode == "image":
            self._render_image(smooth=True)

    def retheme(self) -> None:
        """Takes over the current Day or Night colours."""
        self.configure(bg=theme.SURFACE, highlightbackground=theme.LINE)
        self._last_size = None
        if self._mode == "image":
            self._render_image(smooth=True)
        elif self._mode == "file_list":
            self._render_file_list()
        else:
            self._render_placeholder()

    # --- state: empty / placeholder ----------------------------------------

    def _reset_image_state(self):
        self._cancel_smooth()
        self.image = None
        self.image_size = (0, 0)
        self._preview = None
        self._tk_image = None
        self._image_item = None
        self._rect_id = None
        self._display_coords = None
        self._crop_frac = None

    def show_placeholder(self, button_text: str, command) -> ttk.Button:
        self._destroy_placeholder_button()
        self._reset_image_state()
        self._mode = "placeholder"
        self._placeholder_args = (button_text, command)
        self._render_placeholder()
        return self._placeholder_button

    def _render_placeholder(self):
        self._destroy_placeholder_button()
        self.delete("all")
        w, h = self._current_size()
        button_text, command = self._placeholder_args
        hint_w = max(100, w - theme.px(48))
        # Lay the three pieces out as one block, centred in the box.
        top_id = self.create_text(w // 2, 0, anchor="n", text="Drag a file here, or", fill=theme.TEXT,
                                  justify="center", font=theme.font(theme.SIZE_BASE))
        btn = ttk.Button(self, text=button_text, command=command, style="Accent.TButton")
        btn_h = btn.winfo_reqheight()
        hint_id = None
        hint_h = 0
        if self.placeholder_hint:
            # What this tab is for and the steps, shown while nothing is open.
            hint_id = self.create_text(w // 2, 0, anchor="n", text=self.placeholder_hint, fill=theme.MUTED,
                                       justify="center", font=theme.font(theme.SIZE_HINT), width=hint_w)
            box = self.bbox(hint_id)
            hint_h = (box[3] - box[1]) if box else 0
        box = self.bbox(top_id)
        top_h = (box[3] - box[1]) if box else theme.px(20)
        gap = theme.px(10)
        total = top_h + gap + btn_h + (gap * 2 + hint_h if hint_id else 0)
        y = max(theme.px(8), (h - total) // 2)
        self.coords(top_id, w // 2, y)
        y += top_h + gap
        self.create_window(w // 2, y, anchor="n", window=btn)
        y += btn_h + gap * 2
        if hint_id:
            self.coords(hint_id, w // 2, y)
        self._placeholder_button = btn

    def _destroy_placeholder_button(self):
        if self._placeholder_button is not None:
            self._placeholder_button.destroy()
            self._placeholder_button = None

    # --- state: bulk file list -----------------------------------------

    def show_file_list(self, paths: list[str]) -> None:
        self._destroy_placeholder_button()
        self._reset_image_state()
        self._mode = "file_list"
        self._file_list_paths = paths
        self._render_file_list()

    def _render_file_list(self):
        self.delete("all")
        w, h = self._current_size()
        paths = self._file_list_paths
        names = [os.path.basename(p) for p in paths]
        line_h = theme.px(22)
        room = max(3, min(8, (h - line_h * 4) // line_h))
        preview_names = names[:room]
        text = f"{len(paths)} files chosen\nCrop works with one file at a time.\n\n"
        text += "\n".join(preview_names)
        if len(names) > len(preview_names):
            text += f"\n... and {len(names) - len(preview_names)} more"

        self.create_text(
            w // 2, h // 2,
            text=text, fill=theme.TEXT, justify="center", font=theme.font(theme.SIZE_HINT),
            width=max(100, w - theme.px(40)),
        )

    # --- state: single image loaded -----------------------------------

    def set_image(self, pil_image: Image.Image, preview: Image.Image | None = None) -> None:
        """Shows a picture. `preview` is an optional ready-made small
        copy (make_preview) so that no resampling of the full picture
        happens here."""
        self._destroy_placeholder_button()
        self._cancel_smooth()
        self.image = pil_image
        self.image_size = pil_image.size
        self._preview = preview if preview is not None else make_preview(pil_image)
        self._mode = "image"
        self._image_item = None
        self._rect_id = None
        self._display_coords = None
        self._crop_frac = None
        self._render_image(smooth=True)

    def _fit(self) -> tuple[int, int]:
        """Works out scale and position for the current box size.
        Returns the size the picture is drawn at."""
        w, h = self._current_size()
        iw, ih = self.image_size
        scale = min(w / iw, h / ih)
        scale = min(scale, 4.0)  # don't grotesquely upscale tiny images
        self.scale = scale
        disp_w = max(1, round(iw * scale))
        disp_h = max(1, round(ih * scale))
        self.offset_x = (w - disp_w) // 2
        self.offset_y = (h - disp_h) // 2
        return disp_w, disp_h

    def _render_image(self, smooth: bool = True):
        self.delete("all")
        self._image_item = None
        self._rect_id = None
        if self._preview is None:
            return
        disp_w, disp_h = self._fit()
        if (disp_w, disp_h) == self._preview.size:
            display_img = self._preview
        else:
            display_img = self._preview.resize((disp_w, disp_h), Image.LANCZOS if smooth else Image.NEAREST)
        self._tk_image = ImageTk.PhotoImage(display_img)
        self._image_item = self.create_image(self.offset_x, self.offset_y, anchor="nw", image=self._tk_image)
        self._redraw_crop_rect()

    def update_frame(self, pil_image: Image.Image, real_size: tuple[int, int] | None = None,
                     preview: Image.Image | None = None) -> None:
        """Like set_image, but leaves any crop rectangle the user has
        already drawn untouched. For live frames (trim scrubbing, video
        playback). `real_size` is the true pixel size when pil_image is
        a reduced copy of the frame."""
        if self._mode != "image" or self._image_item is None:
            # No picture on show yet: do a full render, which makes one.
            self.set_image(pil_image, preview)
            if real_size:
                self.image_size = real_size
                self._render_image(smooth=False)
            return

        self.image = pil_image
        new_size = real_size or pil_image.size
        same_shape = new_size == self.image_size
        self.image_size = new_size
        self._cancel_smooth()
        self._preview = preview if preview is not None else make_preview(pil_image)
        disp_w, disp_h = self._fit()
        if (disp_w, disp_h) == self._preview.size:
            display_img = self._preview
        else:
            display_img = self._preview.resize((disp_w, disp_h), Image.BILINEAR)
        self._tk_image = ImageTk.PhotoImage(display_img)
        self.coords(self._image_item, self.offset_x, self.offset_y)
        self.itemconfigure(self._image_item, image=self._tk_image)
        self.tag_lower(self._image_item)  # keep the image below any crop rectangle overlay
        if not same_shape:
            self._redraw_crop_rect()

    # --- crop rectangle -------------------------------------------------

    def _redraw_crop_rect(self):
        """Puts the marked rectangle back after the picture was redrawn
        at another size: it is kept as fractions of the picture."""
        if self._rect_id is not None:
            self.delete(self._rect_id)
            self._rect_id = None
        if self._crop_frac is None:
            return
        iw, ih = self.image_size
        fx0, fy0, fx1, fy1 = self._crop_frac
        x0 = self.offset_x + fx0 * iw * self.scale
        x1 = self.offset_x + fx1 * iw * self.scale
        y0 = self.offset_y + fy0 * ih * self.scale
        y1 = self.offset_y + fy1 * ih * self.scale
        self._display_coords = (x0, y0, x1, y1)
        self._rect_id = self.create_rectangle(x0, y0, x1, y1, outline=theme.CROP_LINE, width=2)

    def _remember_crop_frac(self):
        if self._display_coords is None or not self.image_size[0]:
            self._crop_frac = None
            return
        iw, ih = self.image_size
        x0, y0, x1, y1 = self._display_coords
        dw, dh = iw * self.scale, ih * self.scale
        self._crop_frac = ((x0 - self.offset_x) / dw, (y0 - self.offset_y) / dh,
                           (x1 - self.offset_x) / dw, (y1 - self.offset_y) / dh)

    def clear_crop(self) -> None:
        if self._rect_id is not None:
            self.delete(self._rect_id)
            self._rect_id = None
        self._display_coords = None
        self._crop_frac = None

    def get_crop_box_real_pixels(self) -> tuple[int, int, int, int] | None:
        """Returns (left, top, right, bottom) in real image pixel
        coordinates, or None if no (meaningful) crop rectangle was drawn."""
        if self._display_coords is None or self.image is None:
            return None

        x0, y0, x1, y1 = self._display_coords
        iw, ih = self.image_size
        disp_w = iw * self.scale
        disp_h = ih * self.scale

        # canvas coords -> image-local display coords (undo the centering offset)
        x0 = max(0.0, min(x0 - self.offset_x, disp_w))
        x1 = max(0.0, min(x1 - self.offset_x, disp_w))
        y0 = max(0.0, min(y0 - self.offset_y, disp_h))
        y1 = max(0.0, min(y1 - self.offset_y, disp_h))

        left = round(min(x0, x1) / self.scale)
        right = round(max(x0, x1) / self.scale)
        top = round(min(y0, y1) / self.scale)
        bottom = round(max(y0, y1) / self.scale)

        if right - left < 4 or bottom - top < 4:
            return None
        return (left, top, right, bottom)

    def _on_press(self, event):
        if self.image is None:
            return
        self._start_xy = (event.x, event.y)
        if self._rect_id is not None:
            self.delete(self._rect_id)
            self._rect_id = None

    def _on_drag(self, event):
        if self._start_xy is None:
            return
        x0, y0 = self._start_xy
        if self._rect_id is None:
            self._rect_id = self.create_rectangle(x0, y0, event.x, event.y, outline=theme.CROP_LINE, width=2)
        else:
            self.coords(self._rect_id, x0, y0, event.x, event.y)
        self._display_coords = (x0, y0, event.x, event.y)

    def _on_release(self, event):
        if self._start_xy is None:
            return
        x0, y0 = self._start_xy
        self._display_coords = (x0, y0, event.x, event.y)
        self._start_xy = None
        self._remember_crop_frac()
