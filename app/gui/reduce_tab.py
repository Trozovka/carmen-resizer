import os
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
from app.gui.widgets import CropRow, result_lines, short_status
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

        self.canvas = CropCanvas(self.middle, min_width=p(360), min_height=p(120))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Make a video smaller, so it can be sent by email or chat.\n"
            "1. Choose a video.  2. Set the size in MB.  3. Press Reduce.\n"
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

        self.add_target_field("3")
        self.encode_btn = self.add_action_button("Reduce", self._on_encode)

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
        crop = self.crop_box_original

        def work():
            frame = self._grab_frame(path, timestamp)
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

        try:
            target_mb = float(self.target_mb_var.get().strip().replace(",", "."))
            if target_mb <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Target size", "Target size (MB) must be a number above 0. Example: 3 or 0.5")
            return

        if len(self.selected_paths) == 1:
            if self.info is None:
                return
            self._encode_single(target_mb)
        else:
            self._encode_bulk(target_mb)

    def _encode_single(self, target_mb: float):
        self._apply_marked_crop()
        original_path = self.selected_paths[0]
        info = self.info

        trim_start, trim_end = self.trim_bar.get_trim_range()
        trim_duration = trim_end - trim_start
        encode_duration = trim_duration if not self.trim_bar.is_full_range() else info.duration

        choice = video_mod.choose_resolution_and_bitrate(
            target_mb, encode_duration, info.has_audio, info.display_width, info.display_height,
        )

        out_dir = get_output_dir(original_path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
        # Never overwrite: a taken name gets " (2)", " (3)" ... The name
        # is claimed now; ffmpeg then writes into that claimed file.
        out_path = reserve_output_path(out_dir, Path(original_path).stem, ".mp4")

        cmd = video_mod.build_reduce_command(
            self.ffmpeg, original_path, str(out_path),
            video_kbps=choice["video_kbps"], audio_kbps=choice["audio_kbps"], has_audio=info.has_audio,
            crop_box=self.crop_box_original, resolution_label=choice["resolution_label"],
            source_width=info.display_width, source_height=info.display_height,
            trim_start=trim_start, trim_duration=(None if self.trim_bar.is_full_range() else trim_duration),
        )

        warning = video_mod.unrealistic_target_warning(
            choice["video_kbps"], choice["resolution_label"], info.display_width, info.display_height,
        )

        self.set_busy(True)
        self.progress.configure(maximum=100, value=0)
        self.set_status("Reducing the video... 0%")
        run_in_background(
            lambda: self._single_worker(cmd, encode_duration, out_dir, out_path, choice["resolution_label"], warning),
            self.ui, on_error=lambda e: self._on_single_failure(str(e)))

    def _single_worker(self, cmd, duration, out_dir, out_path, resolution_label, warning):
        """Runs on a worker thread; the screen is reached through self.ui only."""
        def on_progress(pct):
            self.ui.post_latest("progress", self._update_single_progress, pct)

        try:
            video_mod.run_ffmpeg_with_progress(cmd, duration, on_progress=on_progress)
        except video_mod.VideoProcessingError as e:
            discard(out_path)
            self.ui.post(self._on_single_failure, str(e))
            return
        record_output(out_path)
        self.ui.post(self._on_single_success, out_dir, out_path, resolution_label, warning)

    def _update_single_progress(self, pct):
        self.progress.configure(value=pct)
        self.set_status(f"Reducing the video... {pct:.0f}%")

    def _on_single_failure(self, message):
        self.set_busy(False)
        self.set_status("Not saved.", "error")
        messagebox.showerror("The video could not be reduced", message)

    def _on_single_success(self, out_dir, out_path, resolution_label, warning):
        self.set_busy(False)
        self.progress.configure(value=100)
        size_mb = os.path.getsize(out_path) / 1024 / 1024
        picture = "picture size as the original" if resolution_label == "Original" else f"at {resolution_label}"
        self.set_status(f"Saved: {out_dir.name}/{out_path.name}\n{size_mb:.2f} MB, {picture}", "ok")
        if warning:
            messagebox.showwarning("Target size very small", warning)

    def _encode_bulk(self, target_mb: float):
        self.set_busy(True)
        self.progress.configure(maximum=100, value=0)
        self.set_status("Starting...")
        paths = list(self.selected_paths)
        run_in_background(lambda: self._bulk_worker(paths, target_mb), self.ui,
                          on_error=lambda e: self._on_bulk_done([("", False, str(e))], [], target_mb))

    def _bulk_worker(self, paths: list[str], target_mb: float):
        """Runs on a worker thread; the screen is reached through self.ui only."""
        results = []
        missed_target = []
        total = len(paths)

        for idx, path in enumerate(paths):
            name = os.path.basename(path)
            self.ui.post_latest("progress", self._update_bulk_progress, idx + 1, total, name, 0, idx / total * 100)
            out_path = None
            try:
                info = video_mod.probe(self.ffprobe, path)
                choice = video_mod.choose_resolution_and_bitrate(
                    target_mb, info.duration, info.has_audio, info.display_width, info.display_height,
                )
                warning = video_mod.unrealistic_target_warning(
                    choice["video_kbps"], choice["resolution_label"], info.display_width, info.display_height,
                )
                out_dir = get_output_dir(path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
                out_path = reserve_output_path(out_dir, Path(path).stem, ".mp4")
                cmd = video_mod.build_reduce_command(
                    self.ffmpeg, path, str(out_path),
                    video_kbps=choice["video_kbps"], audio_kbps=choice["audio_kbps"], has_audio=info.has_audio,
                    resolution_label=choice["resolution_label"],
                    source_width=info.display_width, source_height=info.display_height,
                )

                def on_progress(pct, idx=idx, name=name):
                    overall = (idx + pct / 100) / total * 100
                    self.ui.post_latest("progress", self._update_bulk_progress, idx + 1, total, name, pct, overall)

                video_mod.run_ffmpeg_with_progress(cmd, info.duration, on_progress=on_progress)
                record_output(out_path)
                size_mb = os.path.getsize(out_path) / 1024 / 1024
                label = choice["resolution_label"]
                results.append((name, True, f"{size_mb:.2f} MB" + ("" if label == "Original" else f" at {label}")))
                if warning:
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
                "Target size very small",
                f"{target_mb:g} MB is very small for {len(missed_target)} video(s) of this length. "
                f"The picture will likely look blocky:\n{detail_lines}",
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
