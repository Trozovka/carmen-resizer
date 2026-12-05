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
"""
import os
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from app.gui import theme


class CropCanvas(tk.Canvas):
    def __init__(self, parent, min_width=400, min_height=280, **kwargs):
        super().__init__(parent, width=min_width, height=min_height, bg=theme.PREVIEW_BG,
                          highlightthickness=1, highlightbackground=theme.BORDER, **kwargs)
        self.min_width = min_width
        self.min_height = min_height

        self.image: Image.Image | None = None  # real, full-resolution image (None in empty/bulk state)
        self._tk_image = None
        self._image_item = None  # canvas item id of the displayed image
        self.scale = 1.0
        self.offset_x = 0  # top-left of the displayed image within the canvas (centered letterboxing)
        self.offset_y = 0

        self._rect_id = None
        self._start_xy = None
        self._display_coords = None  # (x0, y0, x1, y1) in canvas pixels

        self._placeholder_button: ttk.Button | None = None
        self._mode = "placeholder"  # "placeholder" | "file_list" | "image"
        self._placeholder_args = ("Choose File...", None)
        self.placeholder_hint = ""  # set by the tab: what it is for + the steps
        self._file_list_paths: list[str] = []

        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._on_configure)

        self.show_placeholder("Choose File...", None)

    def _current_size(self) -> tuple[int, int]:
        w = max(self.winfo_width(), self.min_width)
        h = max(self.winfo_height(), self.min_height)
        return w, h

    def _on_configure(self, _event):
        if self._mode == "image":
            self._render_image()
        elif self._mode == "file_list":
            self._render_file_list()
        else:
            self._render_placeholder()

    # --- state: empty / placeholder ----------------------------------------

    def show_placeholder(self, button_text: str, command) -> ttk.Button:
        self._destroy_placeholder_button()
        self.image = None
        self._tk_image = None
        self._image_item = None
        self._mode = "placeholder"
        self._placeholder_args = (button_text, command)
        self._rect_id = None
        self._display_coords = None
        self._render_placeholder()
        return self._placeholder_button

    def _render_placeholder(self):
        self.delete("all")
        w, h = self._current_size()
        button_text, command = self._placeholder_args
        self.create_text(
            w // 2, h // 2 - 36,
            text="Drag a file here, or", fill=theme.TEXT_DIM, justify="center", font=theme.font(10),
        )
        btn = ttk.Button(self, text=button_text, command=command)
        self.create_window(w // 2, h // 2 + 4, window=btn)
        if self.placeholder_hint:
            # What this tab is for and the steps, shown while nothing is open.
            self.create_text(
                w // 2, h // 2 + 34, anchor="n", text=self.placeholder_hint, fill=theme.TEXT_FAINT,
                justify="center", font=theme.font(9), width=max(100, w - 60),
            )
        self._placeholder_button = btn

    def _destroy_placeholder_button(self):
        if self._placeholder_button is not None:
            self._placeholder_button.destroy()
            self._placeholder_button = None

    # --- state: bulk file list -----------------------------------------

    def show_file_list(self, paths: list[str]) -> None:
        self._destroy_placeholder_button()
        self.image = None
        self._tk_image = None
        self._image_item = None
        self._mode = "file_list"
        self._file_list_paths = paths
        self._rect_id = None
        self._display_coords = None
        self._render_file_list()

    def _render_file_list(self):
        self.delete("all")
        w, h = self._current_size()
        paths = self._file_list_paths
        names = [os.path.basename(p) for p in paths]
        preview_names = names[:8]
        text = f"{len(paths)} files selected\n(crop isn't available for multiple files)\n\n"
        text += "\n".join(preview_names)
        if len(names) > len(preview_names):
            text += f"\n... and {len(names) - len(preview_names)} more"

        self.create_text(
            w // 2, h // 2,
            text=text, fill=theme.TEXT_DIM, justify="center", font=theme.font(10),
            width=max(100, w - 40),
        )

    # --- state: single image loaded -----------------------------------

    def set_image(self, pil_image: Image.Image) -> None:
        self._destroy_placeholder_button()
        self.image = pil_image
        self._mode = "image"
        self._image_item = None
        self._rect_id = None
        self._display_coords = None
        self._render_image()

    def _render_image(self):
        self.delete("all")
        self._image_item = None
        img = self.image
        if img is None:
            return

        w, h = self._current_size()
        iw, ih = img.size
        scale = min(w / iw, h / ih)
        scale = min(scale, 4.0)  # don't grotesquely upscale tiny images
        self.scale = scale

        disp_w = max(1, round(iw * scale))
        disp_h = max(1, round(ih * scale))
        self.offset_x = (w - disp_w) // 2
        self.offset_y = (h - disp_h) // 2

        display_img = img.resize((disp_w, disp_h), Image.LANCZOS)
        self._tk_image = ImageTk.PhotoImage(display_img)
        self._image_item = self.create_image(self.offset_x, self.offset_y, anchor="nw", image=self._tk_image)

    def update_frame(self, pil_image: Image.Image) -> None:
        """Like set_image, but leaves any crop rectangle the user has
        already drawn (and its stored coordinates) untouched -- used for
        live frame updates (trim-handle scrubbing, video playback) where
        repeatedly wiping an in-progress crop selection every frame would
        be a real regression, not just a cosmetic issue."""
        if self._mode != "image" or self._image_item is None:
            # No existing image item to update in place (e.g. first frame
            # of playback right after a placeholder) -- fall back to a
            # full render, which establishes one.
            self.set_image(pil_image)
            return

        self.image = pil_image
        w, h = self._current_size()
        iw, ih = pil_image.size
        scale = min(w / iw, h / ih)
        scale = min(scale, 4.0)
        self.scale = scale

        disp_w = max(1, round(iw * scale))
        disp_h = max(1, round(ih * scale))
        self.offset_x = (w - disp_w) // 2
        self.offset_y = (h - disp_h) // 2

        display_img = pil_image.resize((disp_w, disp_h), Image.LANCZOS)
        self._tk_image = ImageTk.PhotoImage(display_img)
        self.coords(self._image_item, self.offset_x, self.offset_y)
        self.itemconfigure(self._image_item, image=self._tk_image)
        self.tag_lower(self._image_item)  # keep the image below any crop rectangle overlay

    def clear_crop(self) -> None:
        if self._rect_id is not None:
            self.delete(self._rect_id)
            self._rect_id = None
        self._display_coords = None

    def get_crop_box_real_pixels(self) -> tuple[int, int, int, int] | None:
        """Returns (left, top, right, bottom) in real image pixel
        coordinates, or None if no (meaningful) crop rectangle was drawn."""
        if self._display_coords is None or self.image is None:
            return None

        x0, y0, x1, y1 = self._display_coords
        disp_w = self.image.width * self.scale
        disp_h = self.image.height * self.scale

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
            self._rect_id = self.create_rectangle(x0, y0, event.x, event.y, outline="#38bdf8", width=2)
        else:
            self.coords(self._rect_id, x0, y0, event.x, event.y)
        self._display_coords = (x0, y0, event.x, event.y)

    def _on_release(self, event):
        if self._start_xy is None:
            return
        x0, y0 = self._start_xy
        self._display_coords = (x0, y0, event.x, event.y)
        self._start_xy = None
