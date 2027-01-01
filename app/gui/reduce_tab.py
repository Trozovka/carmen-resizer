import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from app import video as video_mod
from app.gui import theme
from app.gui.crop_canvas import CropCanvas, make_preview
from app.gui.dialogs import require_pro
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.trim_bar import TrimBar
from app.gui.ui_queue import run_in_background
from app.gui.video_tab_base import VIDEO_EXTENSIONS, VIDEO_FILETYPES, VideoTab, describe_video, discard
from app.gui.widgets import CropRow, result_lines, short_status, size_text
from app.output_paths import VIDEO_REDUCE_OUTPUT_SUBFOLDER, get_output_dir, record_output, reserve_output_path

TRIM_SCRUB_DEBOUNCE_MS = 120  # avoid re-extracting a frame on every single drag-motion event


class ReduceVideoTab(VideoTab):
    OUTPUT_SUBFOLDER = VIDEO_REDUCE_OUTPUT_SUBFOLDER

    def __init__(self, parent):
        super().__init__(parent)
        p = theme.px
        self.selected_paths: list[str] = []
        self._trim_scrub_after_id = None
        self._scrub_running = False
        self._scrub_waiting: float | None = None
        self._stop_event = threading.Event()
        self._worker = None

        self.canvas = CropCanvas(self.middle, min_width=p(360), min_height=p(120))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Make a video smaller, so it is easy to send.\n"
            "1. Choose a video.  2. Pick the size in MB.  3. Press Resize.\n"
            "The new video is saved in a folder \"resized video\" beside the original."
        )
        self._show_placeholder()

        self.tools_row = self._make_tools_row("Choose Different Video(s)...", self._open_file_dialog)
        # not packed yet: only shown once a selection exists

        # Crop (picture area) and Trim (length) are two different things
        # and are kept apart on screen.
        self.crop_frame = CropRow(self.middle, self._on_crop, self._on_clear_crop)
        # not packed yet: only shown in single-video mode

        self.trim_frame = ttk.LabelFrame(self.middle, text="Trim (length): drag the two handles", padding=p(8))
        self.trim_bar = TrimBar(self.trim_frame, width=p(360), height=p(54), on_change=self._on_trim_change)
        self.trim_bar.pack(side="left", fill="x", expand=True)
        ttk.Button(self.trim_frame, text="Clear Trim", command=self._on_clear_trim).pack(
            side="left", padx=(p(10), 0))
        # not packed yet: only shown in single-video mode

        self._add_size_field("3")
        self.encode_btn = self.add_action_button("Resize", self._on_encode)

    def _add_size_field(self, default: str) -> None:
        """"Size (MB)": common sizes to pick from; any other number can be
        typed. The number is the size of the new file."""
        self.target_mb_var = tk.StringVar(value=default)
        ttk.Label(self.btn_row, text="Size (MB):").pack(side="left")
        self.target_entry = ttk.Combobox(self.btn_row, textvariable=self.target_mb_var, width=5,
                                         values=[str(mb) for mb in video_mod.SIZE_CHOICES_MB],
                                         font=theme.font(theme.SIZE_BASE))
        self.target_entry.pack(side="left", padx=(theme.px(8), theme.px(18)))
        self.target_entry.bind("<<ComboboxSelected>>", lambda e: self._show_plan())
        self.target_entry.bind("<Return>", lambda e: self._show_plan())
        self.target_entry.bind("<FocusOut>", lambda e: self._show_plan(quiet=True))

    def _read_target_mb(self) -> float | None:
        try:
            target_mb = float(self.target_mb_var.get().strip().replace(",", "."))
        except ValueError:
            return None
        return target_mb if target_mb > 0 else None

    def _encode_length(self) -> float:
        """The length that will be encoded: the trimmed part, or all of it."""
        if self.trim_bar.is_full_range():
            return self.info.duration
        start, end = self.trim_bar.get_trim_range()
        return end - start

    def _picture_size(self) -> tuple[int, int]:
        crop = self.crop_box_original
        if crop is not None and not crop.is_degenerate():
            crop = crop.normalized(self.info.display_width, self.info.display_height)
            return crop.width, crop.height
        return self.info.display_width, self.info.display_height

    def _plan(self, limit_mb: float) -> dict:
        """The plan for a file of limit_mb."""
        info = self.info
        return video_mod.plan_fit(limit_mb, self._encode_length(), info.has_audio,
                                  *self._picture_size(), info.fps)

    def _show_plan(self, quiet: bool = False) -> None:
        """Answer to a size being picked or typed: what the video will be."""
        if self._busy:
            return
        target_mb = self._read_target_mb()
        if target_mb is None:
            if not quiet:
                self.set_status("The size must be a number above 0. Example: 3 or 0.5", "error")
            return
        if len(self.selected_paths) == 1 and self.info is not None:
            plan = self._plan(target_mb)
            if plan["too_long"]:
                self.set_status(f"{target_mb:g} MB: too small for this length. Press Reduce to see what works.",
                                "error")
            else:
                self.set_status(f"{target_mb:g} MB: {video_mod.describe_plan(plan)}.")
        elif not quiet:
            self.set_status(f"Size set: {target_mb:g} MB.")

    def _after_crop_change(self) -> None:
        """After a crop the top line and the line of what the video will be
        show the new picture size."""
        super()._after_crop_change()
        if len(self.selected_paths) == 1 and self.info is not None:
            self._show_plan(quiet=True)

    # --- selection entry points ---------------------------------------

    def _current_video_path(self):
        return self.selected_paths[0] if len(self.selected_paths) == 1 else None

    def _show_placeholder(self):
        self.canvas.show_placeholder("Choose Video(s)...", self._open_file_dialog)

    def _open_file_dialog(self):
        paths = filedialog.askopenfilenames(title="Choose video(s)", filetypes=VIDEO_FILETYPES)
        if not paths:
            return
        self._load_selection(list(paths))

    def _on_drop(self, event):
        paths = parse_dnd_paths(event.data)
        video_paths = [p for p in paths if p.lower().endswith(VIDEO_EXTENSIONS)]
        if not video_paths:
            messagebox.showerror("File type not supported", "Drop video files here (mp4, mov, avi, mkv, m4v).")
            return
        self._load_selection(video_paths)

    def _load_selection(self, paths: list[str]):
        if len(paths) > 1 and not require_pro(self, "Many videos in one go"):
            paths = paths[:1]  # free version: one video at a time
        self._load_token += 1
        token = self._load_token

        if len(paths) == 1:
            # Reading the video and grabbing a frame runs ffprobe and
            # ffmpeg: done off the UI thread.
            self.set_status("Opening the video...")
            run_in_background(lambda: self._probe_and_preview(paths[0]), self.ui,
                              on_done=lambda r: self._on_video_loaded(token, paths, *r),
                              on_error=lambda e: self._load_failed(token, e))
        else:
            self._release_player()
            self.selected_paths = paths
            self.info = None
            self.original_preview_image = None
            self.preview_image = None
            self.crop_box_original = None
            self.canvas.show_file_list(paths)
            self.filename_var.set(f"{len(paths)} videos chosen")
            self._after_selection(single=False)

    def _on_video_loaded(self, token, paths, info, img, preview, error):
        if token != self._load_token:
            return  # another choice was made meanwhile
        self._release_player()  # switching videos: don't leave the old file open
        self.selected_paths = paths
        self.info = info
        self.trim_bar.set_duration(info.duration)
        self.filename_var.set(describe_video(os.path.basename(paths[0]), info))
        self._after_selection(single=True)
        self._show_loaded_preview(img, preview, error)
        self._show_plan(quiet=True)

    def _after_selection(self, single: bool):
        self._show_play_button(single)
        rows = [(self.tools_row, {"pady": (theme.px(8), 0)})]
        if single:
            rows.append((self.crop_frame, CropRow.pack_options()))
            rows.append((self.trim_frame, {"fill": "x", "pady": (0, theme.px(4))}))
        self.arrange_rows(rows)
        self.set_status("")
        self.progress["value"] = 0

    # --- trim: length (single-video mode only) ----------------------------

    def _on_clear_trim(self):
        self.trim_bar.reset()

    def _on_trim_change(self, start_s, end_s, active_handle):
        if len(self.selected_paths) != 1 or self.info is None:
            return
        self._pause_player_if_playing()
        timestamp = start_s if active_handle == "left" else end_s

        # Debounced: <B1-Motion> fires far more often than a frame grab
        # can keep up with. Grab only shortly after the dragging settles.
        if self._trim_scrub_after_id is not None:
            self.after_cancel(self._trim_scrub_after_id)
        self._trim_scrub_after_id = self.after(TRIM_SCRUB_DEBOUNCE_MS, lambda: self._scrub_preview_to(timestamp))

    def _scrub_preview_to(self, timestamp: float):
        """Shows the frame at this time. The grab runs on a worker
        thread, one at a time: while one runs, only the newest wanted
        time is remembered and done next."""
        self._trim_scrub_after_id = None
        if len(self.selected_paths) != 1:
            return
        if self._scrub_running:
            self._scrub_waiting = timestamp
            return
        self._scrub_running = True
        path = self.selected_paths[0]
        token = self._load_token
        crop, info = self.crop_box_original, self.info

        def work():
            frame = self._grab_frame(path, timestamp, info)
            shown = frame
            if crop is not None:
                from app.imaging import CropBox as ImgCropBox, crop_image
                shown = crop_image(frame, ImgCropBox(crop.left, crop.top, crop.right, crop.bottom))
            return frame, shown, make_preview(shown)

        run_in_background(work, self.ui,
                          on_done=lambda r: self._on_scrub_done(token, crop, r),
                          on_error=lambda e: self._on_scrub_done(token, crop, None))

    def _on_scrub_done(self, token, crop, result):
        self._scrub_running = False
        waiting, self._scrub_waiting = self._scrub_waiting, None
        # A failed grab is not reported: the preview while dragging is a help, not the work itself.
        if result is not None and token == self._load_token and crop == self.crop_box_original:
            frame, shown, small = result
            self.original_preview_image = frame
            self.preview_image = shown
            self.canvas.update_frame(shown, preview=small)
        if waiting is not None and token == self._load_token:
            self._scrub_preview_to(waiting)

    # --- reduce (single or bulk) -----------------------------------------

    def _on_encode(self):
        if self._busy:
            return
        if not self.selected_paths:
            messagebox.showwarning("No video", "Choose one or more videos first.")
            return

        self._pause_player_if_playing()

        target_mb = self._read_target_mb()
        if target_mb is None:
            messagebox.showerror("Size", "The size (MB) must be a number above 0. Example: 3 or 0.5")
            return

        if len(self.selected_paths) == 1:
            if self.info is None:
                return
            self._apply_marked_crop()
            if self._plan(target_mb)["too_long"]:
                # Said before the work, with what would work.
                question = video_mod.too_long_message(target_mb, self._encode_length(), self.info.has_audio,
                                                      *self._picture_size(), file_bytes=self.info.file_bytes)
                if not messagebox.askyesno(f"Too long for {target_mb:g} MB", question, icon="warning",
                                           default="no"):
                    self.set_status("Not started.")
                    return
            self._encode_single(target_mb)
        else:
            self._encode_bulk(target_mb)

    def _encode_single(self, target_mb: float):
        self._apply_marked_crop()
        original_path = self.selected_paths[0]
        info = self.info

        trim_start, trim_end = self.trim_bar.get_trim_range()
        full = self.trim_bar.is_full_range()
        encode_duration = self._encode_length()
        plan = self._plan(target_mb)

        out_dir = get_output_dir(original_path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
        # Never overwrite: a taken name gets " (2)", " (3)" ... The name
        # is claimed now; ffmpeg then writes into that claimed file.
        out_path = reserve_output_path(out_dir, Path(original_path).stem, ".mp4")
        job = dict(input_path=original_path, output_path=str(out_path), plan=plan,
                   target_mb=target_mb, duration_s=encode_duration,
                   crop_box=self.crop_box_original, creation_time=info.creation_time,
                   hdr=video_mod.hdr_to_convert(self.ffmpeg, info),
                   trim_start=0.0 if full else trim_start, trim_duration=None if full else encode_duration)

        self.set_busy(True)
        self.progress.configure(maximum=100, value=0)
        self.set_status("Reducing the video... 0%")
        self._stop_event = threading.Event()
        self._worker = run_in_background(lambda: self._single_worker(job, out_dir, out_path, target_mb), self.ui,
                                         on_error=lambda e: self._on_single_failure(str(e)))

    def stop_work(self, wait_s: float = 10.0) -> None:
        """The program is closing: ffmpeg is ended and the half-written
        file removed before the window goes."""
        self._stop_event.set()
        if self._worker is not None:
            self._worker.join(wait_s)

    def _single_worker(self, job, out_dir, out_path, limit_mb):
        """Runs on a worker thread; the screen is reached through self.ui only."""
        def on_progress(pct, again):
            self.ui.post_latest("progress", self._update_single_progress, pct, again)

        try:
            result = video_mod.fit_video(self.ffmpeg, on_progress=on_progress, stop_event=self._stop_event, **job)
        except video_mod.VideoProcessingError as e:
            discard(out_path)
            self.ui.post(self._on_single_failure, str(e))
            return
        record_output(out_path)
        self.ui.post(self._on_single_success, out_dir, out_path, job["plan"], limit_mb, result)

    def _update_single_progress(self, pct, again=False):
        self.progress.configure(value=pct)
        if again:
            self.set_status(f"A little over the size. Once more, lower... {pct:.0f}%")
        else:
            self.set_status(f"Reducing the video... {pct:.0f}%")

    def _on_single_failure(self, message):
        self.set_busy(False)
        self.set_status("Not saved.", "error")
        messagebox.showerror("The video could not be reduced", message)

    def _on_single_success(self, out_dir, out_path, plan, target_mb, result):
        self.set_busy(False)
        self.progress.configure(value=100)
        size_mb = result["size_bytes"] / 1024 / 1024
        self.set_status(f"Saved: {out_dir.name}/{out_path.name}\n"
                        f"{size_text(size_mb)}, {video_mod.describe_plan(plan)}.",
                        "ok" if result["under"] else "error")
        if not result["under"]:
            messagebox.showwarning(
                "Size not reached",
                f"This video could not be made as small as {target_mb:g} MB. The saved file "
                f"is {size_text(size_mb)}. "
                f"Use a larger size, trim the video, or split it into parts.")

    def _encode_bulk(self, target_mb: float):
        self.set_busy(True)
        self.progress.configure(maximum=100, value=0)
        self.set_status("Starting...")
        paths = list(self.selected_paths)
        self._stop_event = threading.Event()
        self._worker = run_in_background(lambda: self._bulk_worker(paths, target_mb), self.ui,
                                         on_error=lambda e: self._on_bulk_done([("", False, str(e))], [], target_mb))

    def _bulk_worker(self, paths: list[str], target_mb: float):
        """Runs on a worker thread; the screen is reached through self.ui only."""
        results = []
        missed_target = []
        total = len(paths)

        file_mb = target_mb

        for idx, path in enumerate(paths):
            if self._stop_event.is_set():
                return
            name = os.path.basename(path)
            self.ui.post_latest("progress", self._update_bulk_progress, idx + 1, total, name, 0, idx / total * 100)
            out_path = None
            try:
                info = video_mod.probe(self.ffprobe, path)
                plan = video_mod.plan_fit(file_mb, info.duration, info.has_audio, info.display_width,
                                          info.display_height, info.fps)
                out_dir = get_output_dir(path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
                out_path = reserve_output_path(out_dir, Path(path).stem, ".mp4")

                def on_progress(pct, again, idx=idx, name=name):
                    overall = (idx + pct / 100) / total * 100
                    self.ui.post_latest("progress", self._update_bulk_progress, idx + 1, total, name, pct, overall)

                result = video_mod.fit_video(self.ffmpeg, path, str(out_path), plan, file_mb, info.duration,
                                             on_progress=on_progress, creation_time=info.creation_time,
                                             stop_event=self._stop_event,
                                             hdr=video_mod.hdr_to_convert(self.ffmpeg, info))
                record_output(out_path)
                size_mb = result["size_bytes"] / 1024 / 1024
                results.append((name, True, f"{size_text(size_mb)}, "
                                            f"{plan['width']} x {plan['height']}"))
                if plan["too_long"] or not result["under"]:
                    missed_target.append(name)
            except Exception as e:
                if out_path is not None:
                    discard(out_path)
                results.append((name, False, str(e)))

        self.ui.post(self._on_bulk_done, results, missed_target, target_mb)

    def _update_bulk_progress(self, file_num, total, name, file_pct, overall_pct):
        self.progress.configure(value=overall_pct)
        self.set_status(f"Video {file_num} of {total}: {name}  {file_pct:.0f}%  (all: {overall_pct:.0f}%)")

    def _on_bulk_done(self, results: list[tuple[str, bool, str]], missed_target: list[str], target_mb: float):
        self.set_busy(False)
        self.progress.configure(value=100)
        all_ok = all(ok for _, ok, _ in results)
        self.set_status(short_status(result_lines(results)), "ok" if all_ok else "error")

        if missed_target:
            shown = missed_target[:10]
            detail_lines = "\n".join(f"  {name}" for name in shown)
            if len(missed_target) > len(shown):
                detail_lines += f"\n  ... and {len(missed_target) - len(shown)} more"
            messagebox.showwarning(
                "Too long for this size",
                f"{target_mb:g} MB is too small for {len(missed_target)} video(s) of this length. "
                f"The picture is poor, or the file is over the size:\n{detail_lines}",
            )

    # --- clear ---------------------------------------------------------------

    def _clear_source_paths(self) -> list[str]:
        return list(self.selected_paths)

    def _reset_to_empty(self):
        """Drops the loaded selection, crop, trim and player: Clear leaves a clean tab."""
        self._load_token += 1
        self._release_player()
        self.selected_paths = []
        self.info = None
        self.original_preview_image = None
        self.preview_image = None
        self.crop_box_original = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self._show_play_button(False)
        self.arrange_rows([])
        self.trim_bar.reset()
        self.progress["value"] = 0
