import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from app.gui.crop_canvas import CropCanvas
from app.gui import theme
from app.gui.dialogs import require_pro
from app.gui.dnd_utils import parse_dnd_paths
from app.imaging import CropBox, UnsupportedImageError, crop_image, load_image, save_to_target_mb
from app.output_paths import (
    PHOTO_OUTPUT_SUBFOLDER,
    delete_files,
    find_existing_output_dirs,
    get_output_dir,
    list_files_in_dirs,
)

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")


class PhotoTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=12)
        self.selected_paths: list[str] = []
        self.original_pil_image = None  # single-mode only: untouched load
        self.pil_image = None           # single-mode only: current working (possibly cropped) copy

        self.filename_var = tk.StringVar(value="No file chosen")
        ttk.Label(self, textvariable=self.filename_var, wraplength=560, justify="left").pack(anchor="w", fill="x")

        self.canvas = CropCanvas(self, min_width=480, min_height=320)
        self.canvas.pack(pady=8, fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Make a photo smaller, so it can be sent by email or chat.\n\n"
            "1. Choose a photo (JPG or PNG).   2. Set the size in MB.   3. Press Reduce.\n"
            "The new photo is saved in a folder \"resized photo\" beside the original."
        )
        self._show_placeholder()

        self.secondary_choose_btn = ttk.Button(self, text="Choose Different Photo(s)...",
                                                command=self._open_file_dialog)
        # not packed yet -- only shown once a selection exists (item 12)

        self.crop_frame = ttk.Frame(self)
        ttk.Button(self.crop_frame, text="Crop", command=self._on_crop).pack(side="left", padx=4)
        ttk.Button(self.crop_frame, text="Clear Crop", command=self._on_clear_crop).pack(side="left", padx=4)
        # not packed yet -- only shown in single-photo mode

        options = ttk.LabelFrame(self, text="Output size", padding=10)
        options.pack(fill="x", pady=12)
        ttk.Label(options, text="Target size (MB):").grid(row=0, column=0, sticky="w")
        self.target_mb_var = tk.StringVar(value="1")
        ttk.Entry(options, textvariable=self.target_mb_var, width=10).grid(row=0, column=1, padx=6)

        btn_row = ttk.Frame(self)
        btn_row.pack(pady=(4, 8))
        self.reduce_btn = ttk.Button(btn_row, text="Reduce", style="Accent.TButton", command=self._on_reduce)
        self.reduce_btn.pack(side="left", padx=4)
        ttk.Button(btn_row, text="Clear", command=self._on_clear_output).pack(side="left", padx=4)

        self.progress = ttk.Progressbar(self, mode="determinate", length=420)
        self.progress.pack(pady=4)

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var, foreground=theme.SUCCESS, wraplength=560,
                  justify="left").pack(fill="x")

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
            messagebox.showerror("Unsupported file(s)", "Drop JPG or PNG image files.")
            return
        self._load_selection(image_paths)

    def _load_selection(self, paths: list[str]):
        if len(paths) > 1 and not require_pro(self, "Many photos in one go"):
            paths = paths[:1]  # free version: one photo at a time
        if len(paths) == 1:
            try:
                img = load_image(paths[0])
            except UnsupportedImageError as e:
                messagebox.showerror("Can't open photo", str(e))
                return
            self.selected_paths = paths
            self.original_pil_image = img
            self.pil_image = img
            self.canvas.set_image(img)
            self.filename_var.set(os.path.basename(paths[0]))
            self.crop_frame.pack(pady=(0, 8))
        else:
            self.selected_paths = paths
            self.original_pil_image = None
            self.pil_image = None
            self.canvas.show_file_list(paths)
            self.filename_var.set(f"{len(paths)} photos selected")
            self.crop_frame.pack_forget()

        self.secondary_choose_btn.pack(pady=(0, 8))
        self.status_var.set("")
        self.progress["value"] = 0

    # --- crop (single-photo mode only) ----------------------------------

    def _on_crop(self):
        box = self.canvas.get_crop_box_real_pixels()
        if not box:
            messagebox.showinfo("No crop drawn", "Click and drag on the preview first to draw a crop rectangle.")
            return
        self.pil_image = crop_image(self.pil_image, CropBox(*box))
        self.canvas.set_image(self.pil_image)

    def _on_clear_crop(self):
        if self.original_pil_image is None:
            return
        self.pil_image = self.original_pil_image
        self.canvas.set_image(self.pil_image)
        self.canvas.clear_crop()

    # --- reduce (single or bulk) -----------------------------------------

    def _on_reduce(self):
        if not self.selected_paths:
            messagebox.showwarning("No photo", "Choose one or more photos first.")
            return

        raw = self.target_mb_var.get().strip()
        try:
            target_mb = float(raw)
            if target_mb <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid target size", "Target size (MB) must be a positive number.")
            return

        if len(self.selected_paths) == 1:
            self._reduce_single(target_mb)
        else:
            self._reduce_bulk(target_mb)

    def _reduce_single(self, target_mb: float):
        original_path = self.selected_paths[0]
        out_dir = get_output_dir(original_path, PHOTO_OUTPUT_SUBFOLDER)
        # Fixed name -- this run overwrites this source's own previous
        # output rather than piling up numbered copies.
        out_path = out_dir / (Path(original_path).stem + ".jpg")

        try:
            result = save_to_target_mb(self.pil_image, str(out_path), target_mb=target_mb)
        except Exception as e:
            messagebox.showerror("Save failed", f"Could not save the photo:\n{e}")
            return

        self.status_var.set(
            f"Saved: {result['width']}×{result['height']}px, {result['size_mb']:.2f} MB "
            f"(JPEG quality {result['quality']}) → {out_dir.name}/{out_path.name}"
        )
        if not result["hit_target"]:
            messagebox.showwarning(
                "Target size not reached",
                f"Couldn't reach {target_mb:g} MB even at the lowest quality and smallest "
                f"reasonable dimensions -- closest achievable was {result['size_mb']:.2f} MB.",
            )

    def _reduce_bulk(self, target_mb: float):
        self.reduce_btn.config(state="disabled")
        self.progress["maximum"] = len(self.selected_paths)
        self.progress["value"] = 0
        self.status_var.set("Starting...")
        threading.Thread(target=self._bulk_worker, args=(list(self.selected_paths), target_mb), daemon=True).start()

    def _bulk_worker(self, paths: list[str], target_mb: float):
        results = []
        missed_target = []
        total = len(paths)
        for i, path in enumerate(paths, start=1):
            name = os.path.basename(path)
            self.after(0, lambda i=i, name=name: self.status_var.set(f"Resizing photo {i} of {total}: {name}..."))
            try:
                img = load_image(path)
                out_dir = get_output_dir(path, PHOTO_OUTPUT_SUBFOLDER)
                out_path = out_dir / (Path(path).stem + ".jpg")
                result = save_to_target_mb(img, str(out_path), target_mb=target_mb)
                results.append((name, True, f"{result['size_mb']:.2f} MB"))
                if not result["hit_target"]:
                    missed_target.append((name, result["size_mb"]))
            except Exception as e:
                results.append((name, False, str(e)))
            self.after(0, lambda i=i: self.progress.configure(value=i))

        self.after(0, self._on_bulk_done, results, missed_target, target_mb)

    def _on_bulk_done(self, results: list[tuple[str, bool, str]], missed_target: list[tuple[str, float]],
                       target_mb: float):
        self.reduce_btn.config(state="normal")
        succeeded = sum(1 for _, ok, _ in results if ok)
        lines = [f"Done: {succeeded}/{len(results)} succeeded."]
        for name, ok, detail in results:
            lines.append(f"  {'OK' if ok else 'FAILED'}: {name} — {detail}")
        self.status_var.set("\n".join(lines))

        if missed_target:
            detail_lines = "\n".join(f"  {name} — {size:.2f} MB" for name, size in missed_target)
            messagebox.showwarning(
                "Target size not reached for some photos",
                f"Couldn't reach {target_mb:g} MB for {len(missed_target)} photo(s) even at the lowest "
                f"quality and smallest reasonable dimensions:\n{detail_lines}",
            )

    # --- clear accumulated output ------------------------------------

    def _on_clear_output(self):
        if not self.selected_paths:
            messagebox.showinfo("Nothing to clear", "Choose a photo first.")
            return

        dirs = find_existing_output_dirs(self.selected_paths, PHOTO_OUTPUT_SUBFOLDER)
        files = list_files_in_dirs(dirs)
        if not files:
            messagebox.showinfo("Nothing to clear", "No output files found yet.")
            return

        folder_desc = dirs[0].name if len(dirs) == 1 else f"{len(dirs)} '{PHOTO_OUTPUT_SUBFOLDER}' folders"
        if not messagebox.askyesno(
            "Confirm delete", f"Delete {len(files)} files in {folder_desc}? This can't be undone.",
        ):
            return

        deleted = delete_files(files)
        self._reset_to_empty()
        self.status_var.set(f"Cleared {deleted} file(s) from {folder_desc}.")

    def _reset_to_empty(self):
        """Fully drops the currently loaded selection/crop back to a clean
        slate -- Clear should leave zero leftover state, not just delete
        the accumulated output files."""
        self.selected_paths = []
        self.original_pil_image = None
        self.pil_image = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self.crop_frame.pack_forget()
        self.secondary_choose_btn.pack_forget()
        self.progress["value"] = 0
