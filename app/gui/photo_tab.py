import os
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import tkinter as tk
from tkinterdnd2 import DND_FILES

from app.gui import theme
from app.gui.crop_canvas import CropCanvas, make_preview
from app.gui.dialogs import require_pro
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.ui_queue import run_in_background
from app.gui.widgets import BaseTab, CropRow, result_lines, short_status, size_text
from app.imaging import (COPIED, KEPT, CropBox, UnsupportedImageError, crop_image, load_image, reduce_photo,
                         reduce_together)
from app.output_paths import PHOTO_OUTPUT_SUBFOLDER, get_output_dir, record_output, reserve_output_path

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")
TOGETHER_TEXT = "The size is for all the photos together"
WHITE_LINE = "The clear parts of the picture are white now."
WHITE_JPG_LINE = "The clear parts of the picture are white now: a JPG cannot have clear parts."


def _discard(path) -> None:
    """Removes a reserved or half-written output after a failure."""
    try:
        os.remove(path)
    except OSError:
        pass


def _reduce_to_folder(original_path: str, img, target_mb: float, changed: bool):
    """Reduces one photo into the folder beside its original. Returns
    (folder, new file, result of reduce_photo). Never overwrites: a taken
    name gets " (2)", " (3)" ... A half-written file is removed again."""
    out_dir = get_output_dir(original_path, PHOTO_OUTPUT_SUBFOLDER)
    reserved = []

    def reserve(suffix):
        reserved.append(reserve_output_path(out_dir, Path(original_path).stem, suffix))
        return reserved[-1]

    try:
        result = reduce_photo(original_path, img, reserve, target_mb, changed=changed)
    except Exception:
        for path in reserved:
            _discard(path)
        raise
    record_output(result["path"])
    return out_dir, result["path"], result


class PhotoTab(BaseTab):
    OUTPUT_SUBFOLDER = PHOTO_OUTPUT_SUBFOLDER
    FILE_WORD = "photo"

    def __init__(self, parent):
        super().__init__(parent)
        p = theme.px
        self.selected_paths: list[str] = []
        self.original_pil_image = None  # single-mode only: untouched load
        self.pil_image = None           # single-mode only: current working (possibly cropped) copy
        self._load_token = 0

        self.canvas = CropCanvas(self.middle, min_width=p(360), min_height=p(120))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Make a photo smaller, so it is easy to send.\n"
            "1. Choose a photo (JPG or PNG).  2. Set the size in MB.  3. Press Resize.\n"
            "The new photo is saved in a folder \"resized photo\" beside the original."
        )
        self._show_placeholder()

        self.secondary_choose_btn = ttk.Button(self.middle, text="Choose Different Photo(s)...",
                                                command=self._open_file_dialog)
        # not packed yet: only shown once a selection exists

        self.crop_frame = CropRow(self.middle, self._on_crop, self._on_clear_crop)
        # not packed yet: only shown in single-photo mode

        self.add_target_field("1")
        self.reduce_btn = self.add_action_button("Resize", self._on_reduce)
        # Many photos only (Pro): the size is for all the photos together.
        self.together_var = tk.BooleanVar(value=False)
        self.together_check = ttk.Checkbutton(self.middle, text=TOGETHER_TEXT, variable=self.together_var)

    # --- selection entry points ---------------------------------------

    def _show_placeholder(self):
        self.canvas.show_placeholder("Choose Photo(s)...", self._open_file_dialog)

    def _open_file_dialog(self):
        paths = filedialog.askopenfilenames(
            title="Choose photo(s)",
            filetypes=[("Images", "*.jpg *.jpeg *.png"), ("All files", "*.*")],
        )
        if not paths:
            return
        self._load_selection(list(paths))

    def _on_drop(self, event):
        paths = parse_dnd_paths(event.data)
        image_paths = [p for p in paths if p.lower().endswith(IMAGE_EXTENSIONS)]
        if not image_paths:
            messagebox.showerror("File type not supported",
                                 "This program reads JPG and PNG photos. Drop JPG or PNG photos here.")
            return
        self._load_selection(image_paths)

    def _load_selection(self, paths: list[str]):
        if len(paths) > 1 and not require_pro(self, "Many photos in one go"):
            paths = paths[:1]  # free version: one photo at a time
        self._load_token += 1
        token = self._load_token
        if len(paths) == 1:
            # Opening a large photo takes a moment: done off the UI thread.
            self.set_status("Opening the photo...")

            def work():
                img = load_image(paths[0])
                return img, make_preview(img)

            run_in_background(work, self.ui,
                              on_done=lambda r: self._on_photo_loaded(token, paths, r[0], r[1]),
                              on_error=lambda e: self._on_photo_load_failed(token, e))
        else:
            self.selected_paths = paths
            self.original_pil_image = None
            self.pil_image = None
            self.canvas.show_file_list(paths)
            self.filename_var.set(f"{len(paths)} photos chosen")
            self._after_selection(single=False)

    def _on_photo_loaded(self, token, paths, img, preview):
        if token != self._load_token:
            return  # another choice was made meanwhile
        self.selected_paths = paths
        self.original_pil_image = img
        self.pil_image = img
        self.canvas.set_image(img, preview)
        self.filename_var.set(f"{os.path.basename(paths[0])}   {img.width} x {img.height} px")
        self._after_selection(single=True)

    def _on_photo_load_failed(self, token, error):
        if token != self._load_token:
            return
        self.set_status("")
        if isinstance(error, UnsupportedImageError):
            messagebox.showerror("This file cannot be opened", str(error))
        else:
            messagebox.showerror("Cannot open photo", f"The photo could not be opened:\n{error}")

    def _after_selection(self, single: bool):
        rows = [(self.secondary_choose_btn, {"pady": (theme.px(8), 0)})]
        if single:
            rows.append((self.crop_frame, CropRow.pack_options()))
        else:
            rows.append((self.together_check, {"anchor": "w", "pady": (theme.px(8), 0)}))
        self.arrange_rows(rows)
        self.set_status("")
        self.progress["value"] = 0

    # --- crop (single-photo mode only) ----------------------------------

    def _on_crop(self):
        if self.pil_image is None:
            return
        box = self.canvas.get_crop_box_real_pixels()
        if not box:
            messagebox.showinfo("No crop marked", "Drag on the picture first to mark the part to keep.")
            return
        self.pil_image = crop_image(self.pil_image, CropBox(*box))
        self.canvas.set_image(self.pil_image)
        self._show_name_line()

    def _show_name_line(self):
        """The top line: name and picture size, after a crop the cropped size."""
        if not self.selected_paths or self.pil_image is None:
            return
        img = self.pil_image
        cropped = ", cropped" if img is not self.original_pil_image else ""
        self.filename_var.set(f"{os.path.basename(self.selected_paths[0])}   {img.width} x {img.height} px{cropped}")

    def _on_clear_crop(self):
        if self.original_pil_image is None:
            return
        self.pil_image = self.original_pil_image
        self.canvas.set_image(self.pil_image)
        self.canvas.clear_crop()
        self._show_name_line()

    # --- reduce (single or bulk) -----------------------------------------

    def _on_reduce(self):
        if self._busy:
            return
        if not self.selected_paths:
            messagebox.showwarning("No photo", "Choose one or more photos first.")
            return

        raw = self.target_mb_var.get().strip().replace(",", ".")
        try:
            target_mb = float(raw)
            if target_mb <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Target size", "Target size (MB) must be a number above 0. Example: 1 or 0.5")
            return

        if len(self.selected_paths) == 1:
            self._reduce_single(target_mb)
        else:
            self._reduce_bulk(target_mb)

    def _reduce_single(self, target_mb: float):
        if self.pil_image is None:
            return
        if self.canvas.get_crop_box_real_pixels():
            self._on_crop()  # a marked rectangle is used, also without pressing Crop
        original_path = self.selected_paths[0]
        img = self.pil_image
        # Cropped: a plain copy of the file would lose the crop.
        changed = img is not self.original_pil_image and img.size != self.original_pil_image.size
        self.set_busy(True)
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.set_status("Reducing the photo...")

        def work():
            out_dir, out_path, result = _reduce_to_folder(original_path, img, target_mb, changed)
            return out_dir, out_path, result

        run_in_background(work, self.ui,
                          on_done=lambda r: self._on_single_done(target_mb, *r),
                          on_error=self._on_single_failed)

    def _stop_working(self):
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.set_busy(False)

    def _on_single_failed(self, error):
        self._stop_working()
        self.set_status("Not saved.", "error")
        messagebox.showerror("Not saved", f"The photo could not be saved:\n{error}")

    def _on_single_done(self, target_mb, out_dir, out_path, result):
        self._stop_working()
        self.progress["value"] = 100
        where = f"{out_dir.name}/{out_path.name}"
        first = {COPIED: f"Already small enough: copied as it is, without the GPS position.\n{where}",
                 KEPT: f"It could not be made smaller: copied as it is, without the GPS position.\n{where}"}.get(result["how"],
                                                                                    f"Saved: {where}")
        lines = [first, f"{size_text(result['size_mb'])}, {result['width']} x {result['height']} px"]
        if result.get("white_background"):
            lines.append(WHITE_JPG_LINE if Path(out_path).suffix.lower() == ".jpg" else WHITE_LINE)
        self.set_status("\n".join(lines), "ok")
        if not result["hit_target"]:
            messagebox.showwarning(
                "Target size not reached",
                f"{target_mb:g} MB is too small for this photo. The smallest result is "
                f"{size_text(result['size_mb'])}. It was saved.",
            )

    def _reduce_bulk(self, target_mb: float):
        if self.together_var.get():
            if not require_pro(self, "All photos together under one size"):
                return
            self._reduce_together(target_mb)
            return
        self.set_busy(True)
        self.progress.configure(mode="determinate", maximum=len(self.selected_paths), value=0)
        self.set_status("Starting...")
        paths = list(self.selected_paths)
        run_in_background(lambda: self._bulk_worker(paths, target_mb), self.ui,
                          on_error=lambda e: self._on_bulk_done([("", False, str(e))], [], target_mb))

    def _bulk_worker(self, paths: list[str], target_mb: float):
        """Runs on a worker thread. Every change on screen goes through
        self.ui (the hand-over queue)."""
        results = []
        missed_target = []
        total = len(paths)
        for i, path in enumerate(paths, start=1):
            name = os.path.basename(path)
            self.ui.post_latest("status", self.set_status, f"Photo {i} of {total}: {name}")
            try:
                img = load_image(path)
                _, _, result = _reduce_to_folder(path, img, target_mb, changed=False)
                note = ", copied as it is" if result["how"] in (COPIED, KEPT) else ""
                if result.get("white_background"):
                    note += ", clear parts now white"
                results.append((name, True, f"{size_text(result['size_mb'])}{note}"))
                if not result["hit_target"]:
                    missed_target.append((name, result["size_mb"]))
            except Exception as e:
                results.append((name, False, str(e)))
            self.ui.post_latest("progress", self.progress.configure, {"value": i})

        self.ui.post(self._on_bulk_done, results, missed_target, target_mb)

    def _on_bulk_done(self, results: list[tuple[str, bool, str]], missed_target: list[tuple[str, float]],
                       target_mb: float):
        self.set_busy(False)
        self.progress.configure(value=self.progress["maximum"])
        all_ok = all(ok for _, ok, _ in results)
        self.set_status(short_status(result_lines(results)), "ok" if all_ok else "error")

        if missed_target:
            shown = missed_target[:10]
            detail_lines = "\n".join(f"  {name}: {size_text(size)}" for name, size in shown)
            if len(missed_target) > len(shown):
                detail_lines += f"\n  ... and {len(missed_target) - len(shown)} more"
            messagebox.showwarning(
                "Target size not reached for some photos",
                f"{target_mb:g} MB is too small for {len(missed_target)} photo(s). "
                f"They were saved at the smallest size possible:\n{detail_lines}",
            )

    # --- many photos, one size for all together (Pro) --------------------------

    def _reduce_together(self, total_mb: float):
        self.set_busy(True)
        self.progress.configure(mode="determinate", maximum=len(self.selected_paths), value=0)
        self.set_status("Starting...")
        paths = list(self.selected_paths)
        run_in_background(lambda: self._together_worker(paths, total_mb), self.ui,
                          on_error=lambda e: self._on_together_done([], total_mb, str(e)))

    def _together_worker(self, paths: list[str], total_mb: float):
        """Runs on a worker thread. Every change on screen goes through self.ui."""
        count = [0]

        def reduce_one(path, share_mb):
            count[0] += 1
            self.ui.post_latest("status", self.set_status,
                                f"Photo {count[0]} of {len(paths)}: {os.path.basename(path)}")
            try:
                return _reduce_to_folder(path, load_image(path), share_mb, changed=False)[2]
            finally:
                self.ui.post_latest("progress", self.progress.configure, {"value": count[0]})

        self.ui.post(self._on_together_done, reduce_together(paths, total_mb, reduce_one), total_mb)

    def _on_together_done(self, done, total_mb: float, error: str | None = None):
        self.set_busy(False)
        self.progress.configure(value=self.progress["maximum"])
        if error is not None:
            self.set_status("Not saved.", "error")
            messagebox.showerror("Not saved", f"The photos could not be saved:\n{error}")
            return
        results = []
        total = 0.0
        for path, result in done:
            name = os.path.basename(path)
            if isinstance(result, Exception):
                results.append((name, False, str(result)))
                continue
            total += result["size_mb"]
            note = ", copied as it is" if result["how"] in (COPIED, KEPT) else ""
            if result.get("white_background"):
                note += ", clear parts now white"
            results.append((name, True, f"{size_text(result['size_mb'])}{note}"))
        lines = result_lines(results)
        lines.insert(1, f"All together: {size_text(total)} of {total_mb:g} MB.")
        reached = total <= total_mb
        all_ok = all(ok for _, ok, _ in results)
        self.set_status(short_status(lines), "ok" if all_ok and reached else "error")
        if not reached:
            messagebox.showwarning(
                "Size not reached",
                f"Together the {len(results)} photos are {size_text(total)}, over {total_mb:g} MB. "
                f"They were saved as small as they could be made.\n"
                f"Use a larger size, or fewer photos.")

    # --- clear ---------------------------------------------------------------

    def _clear_source_paths(self) -> list[str]:
        return list(self.selected_paths)

    def _reset_to_empty(self):
        """Drops the loaded selection and crop: Clear leaves a clean tab."""
        self._load_token += 1
        self.selected_paths = []
        self.original_pil_image = None
        self.pil_image = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self.arrange_rows([])
        self.progress["value"] = 0
