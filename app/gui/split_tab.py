import math
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from app import video as video_mod
from app.debug_log import get_logger
from app.gui import theme
from app.gui.crop_canvas import CropCanvas
from app.gui.dialogs import require_pro
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.ui_queue import run_in_background
from app.gui.video_tab_base import VIDEO_EXTENSIONS, VIDEO_FILETYPES, VideoTab, describe_video, discard
from app.gui.widgets import CropRow, short_status, size_text
from app.output_paths import VIDEO_SPLIT_OUTPUT_SUBFOLDER, get_output_dir, record_output, unique_group_stem


SPLIT_QUALITY_NOTE = ("Each part is stored again at about the quality of the original, "
                      "so every cut is exact.")


def part_name(stem: str, number: int) -> str:
    return f"{stem}_part{number}.mp4"


class SplitVideoTab(VideoTab):
    OUTPUT_SUBFOLDER = VIDEO_SPLIT_OUTPUT_SUBFOLDER

    def __init__(self, parent):
        super().__init__(parent)
        p = theme.px
        self.video_path = None

        self.canvas = CropCanvas(self.middle, min_width=p(360), min_height=p(120))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Cut one long video into parts, by number of parts or by size.\n"
            "1. Choose a video.  2. Choose how to split.  3. Press Split.\n"
            "The parts are saved in a folder \"split video\" beside the original."
        )
        self._show_placeholder()

        self.tools_row = self._make_tools_row("Choose Different Video...", self._open_file_dialog)
        # not packed yet: only shown once a video is loaded

        self.crop_frame = CropRow(self.middle, self._on_crop, self._on_clear_crop)
        # not packed yet: only shown once a video is loaded

        self.options = ttk.LabelFrame(self.middle, text="How to split", padding=p(10))
        self.options.pack(fill="x", pady=(p(8), p(4)))
        mode_frame = self.options

        # Only the chosen way is read in _on_split. The field of the
        # other way is greyed out, so nobody types into both and thinks
        # both apply.
        self.mode_var = tk.StringVar(value="parts")
        ttk.Radiobutton(mode_frame, text="Split into", variable=self.mode_var, value="parts",
                        command=self._on_mode_change).grid(row=0, column=0, sticky="w")
        self.num_parts_var = tk.StringVar(value="2")
        self.num_parts_entry = ttk.Entry(mode_frame, textvariable=self.num_parts_var, width=6,
                                         font=theme.font(theme.SIZE_BASE))
        self.num_parts_entry.grid(row=0, column=1, padx=p(6))
        ttk.Label(mode_frame, text="equal parts").grid(row=0, column=2, sticky="w")

        ttk.Radiobutton(mode_frame, text="Split so each part is about", variable=self.mode_var, value="size",
                        command=self._on_mode_change).grid(row=1, column=0, sticky="w", pady=(p(6), 0))
        self.target_mb_var = tk.StringVar(value="3")
        self.target_mb_entry = ttk.Entry(mode_frame, textvariable=self.target_mb_var, width=6,
                                         font=theme.font(theme.SIZE_BASE))
        self.target_mb_entry.grid(row=1, column=1, padx=p(6), pady=(p(6), 0))
        ttk.Label(mode_frame, text="MB").grid(row=1, column=2, sticky="w", pady=(p(6), 0))
        self.quality_note = ttk.Label(mode_frame, text=SPLIT_QUALITY_NOTE, style="Hint.TLabel",
                                      justify="left", anchor="w")
        self.quality_note.grid(row=2, column=0, columnspan=3, sticky="w", pady=(p(8), 0))
        self._on_mode_change()

        self.split_btn = self.add_action_button("Split", self._on_split)
        # Shown only while the parts are being made.
        self.stop_btn = ttk.Button(self.btn_row, text="Stop", command=self._on_stop)
        self._stop_event = threading.Event()
        self._worker = None

    # --- selection entry points ---------------------------------------

    def _current_video_path(self):
        return self.video_path

    def _show_placeholder(self):
        self.canvas.show_placeholder("Choose Video...", self._open_file_dialog)

    def _open_file_dialog(self):
        path = filedialog.askopenfilename(title="Choose a video", filetypes=VIDEO_FILETYPES)
        if not path:
            return
        self._load_video(path)

    def _on_drop(self, event):
        paths = parse_dnd_paths(event.data)
        video_paths = [p for p in paths if p.lower().endswith(VIDEO_EXTENSIONS)]
        if not video_paths:
            messagebox.showerror("File type not supported", "Drop a video file here (mp4, mov, avi, mkv, m4v).")
            return
        if len(video_paths) > 1:
            messagebox.showinfo("One video at a time", "Split works with one video at a time. The first file is used.")
        self._load_video(video_paths[0])

    def _load_video(self, path: str):
        self._load_token += 1
        token = self._load_token
        self.set_status("Opening the video...")
        # ffprobe and the frame grab run off the UI thread.
        run_in_background(lambda: self._probe_and_preview(path), self.ui,
                          on_done=lambda r: self._on_video_loaded(token, path, *r),
                          on_error=lambda e: self._load_failed(token, e))

    def _on_video_loaded(self, token, path, info, img, preview, error):
        if token != self._load_token:
            return  # another choice was made meanwhile
        self._release_player()  # switching videos: don't leave the old file open
        self.video_path = path
        self.info = info
        self.filename_var.set(describe_video(os.path.basename(path), info))
        self._show_play_button(True)
        self.arrange_rows([(self.tools_row, {"before": self.options, "pady": (theme.px(8), 0)}),
                           (self.crop_frame, {"before": self.options, **CropRow.pack_options()})])
        self.set_status("")
        self.progress["value"] = 0
        self._show_loaded_preview(img, preview, error)

    # --- split -------------------------------------------------------------

    def _on_mode_change(self):
        mode = self.mode_var.get()
        self.num_parts_entry.config(state="normal" if mode == "parts" else "disabled")
        self.target_mb_entry.config(state="disabled" if mode == "parts" else "normal")

    def _on_split(self):
        if self._busy:
            return
        if self.video_path is None or self.info is None:
            messagebox.showwarning("No video", "Choose a video first.")
            return
        if not require_pro(self, "Split Video"):
            return

        self._pause_player_if_playing()

        mode = self.mode_var.get()
        if mode == "parts":
            try:
                num_parts = int(self.num_parts_var.get().strip())
                if num_parts < 1:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Number of parts", "The number of parts must be a whole number, 2 or more.")
                return
            if num_parts == 1:
                messagebox.showerror("Number of parts",
                                     "1 part is the whole video. Type 2 parts or more.\n"
                                     "To make the video smaller, use Resize Video.")
                return
            points = video_mod.compute_equal_split_points(self.info.duration, num_parts)
            kbps = video_mod.split_video_kbps(self.info)
            get_logger().info(
                "Split mode=parts (size target field ignored): num_parts=%d -> %d point(s)",
                num_parts, len(points),
            )
            if self.info.duration / num_parts < video_mod.MIN_PART_SECONDS:
                most = math.floor(self.info.duration / video_mod.MIN_PART_SECONDS)
                messagebox.showerror(
                    "Parts too short",
                    f"Each part would be {self.info.duration / num_parts:.2f} s long. "
                    f"A part must be at least 1 second. "
                    + (f"This video can be split into {most} parts at most." if most >= 2
                       else "This video is too short to split."))
                return
        else:
            try:
                target_mb = float(self.target_mb_var.get().strip().replace(",", "."))
                if target_mb <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Size of a part", "The size (MB) must be a number above 0. Example: 3 or 0.5")
                return
            points, kbps = video_mod.plan_split_by_size(self.info, target_mb)
            get_logger().info(
                "Split mode=size (num_parts field ignored): target_mb=%.2f file=%d bytes kbps=%d -> %d part(s)",
                target_mb, self.info.file_bytes, kbps, len(points),
            )
            if len(points) == 1:
                messagebox.showinfo(
                    "One part is enough",
                    f"This video is {size_text(self.info.file_bytes / 1024 / 1024)}, already under {target_mb:g} MB. "
                    f"One part would be the whole video, so nothing is split.\n"
                    f"To make it smaller, use Resize Video.")
                self.set_status("Not split: one part is enough.")
                return
            if len(points) > 1 and points[0][1] < video_mod.MIN_PART_SECONDS:
                messagebox.showerror(
                    "Parts too short",
                    f"Parts of about {target_mb:g} MB would be shorter than 1 second. Use a larger size.")
                return

        if len(points) > video_mod.MANY_PARTS and not messagebox.askyesno(
                "Many parts",
                f"This makes {len(points)} parts of about {points[0][1]:.1f} s each. Make them all?",
                icon="warning", default="no"):
            self.set_status("Not started.")
            return

        self._apply_marked_crop()
        crop_box = self.crop_box_original

        out_dir = get_output_dir(self.video_path, VIDEO_SPLIT_OUTPUT_SUBFOLDER)
        # Never overwrite and never remove an earlier run. If parts of
        # this name are there already, this run is named "name (2)_part1"
        # and so on, so the parts of one run always stay together.
        count = len(points)
        base_name = unique_group_stem(out_dir, Path(self.video_path).stem,
                                      lambda stem: [part_name(stem, i + 1) for i in range(count)])

        jobs = []
        for i, (start, duration) in enumerate(points):
            out_path = out_dir / part_name(base_name, i + 1)
            cmd = video_mod.build_split_segment_command(
                self.ffmpeg, self.video_path, str(out_path), start_s=start, duration_s=duration,
                video_kbps=kbps, audio_kbps=video_mod.DEFAULT_AUDIO_KBPS, has_audio=self.info.has_audio,
                crop_box=crop_box, creation_time=self.info.creation_time,
                hdr=video_mod.hdr_to_convert(self.ffmpeg, self.info),
            )
            jobs.append((cmd, duration, out_path))

        self.set_busy(True)
        self.progress.configure(maximum=100, value=0)
        self.set_status(f"Part 1 of {len(jobs)}: 0%")
        self._stop_event = threading.Event()
        self._worker = run_in_background(lambda: self._split_worker(jobs, out_dir), self.ui,
                                         on_error=lambda e: self._on_failure(str(e)))

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        if busy:
            self.stop_btn.config(state="normal")
            self.stop_btn.pack(side="left", padx=theme.px(6))
        else:
            self.stop_btn.pack_forget()

    def _on_stop(self):
        self._stop_event.set()
        self.stop_btn.config(state="disabled")
        self.set_status("Stopping...")

    def stop_work(self, wait_s: float = 10.0) -> None:
        """The program is closing: ffmpeg is ended and the half-written
        part removed before the window goes."""
        self._stop_event.set()
        if self._worker is not None:
            self._worker.join(wait_s)

    def _split_worker(self, jobs, out_dir):
        """Runs on a worker thread; the screen is reached through self.ui only."""
        results = []
        total = len(jobs)
        for idx, (cmd, duration, out_path) in enumerate(jobs):
            if self._stop_event.is_set():
                self.ui.post(self._on_stopped, results, out_dir)
                return

            def on_progress(pct, idx=idx):
                overall = (idx + pct / 100) / total * 100
                self.ui.post_latest("progress", self._update_progress, idx + 1, total, pct, overall)

            try:
                video_mod.run_ffmpeg_with_progress(cmd, duration, on_progress=on_progress,
                                                   stop_event=self._stop_event)
            except video_mod.VideoStopped:
                discard(out_path)
                self.ui.post(self._on_stopped, results, out_dir)
                return
            except video_mod.VideoProcessingError as e:
                discard(out_path)
                self.ui.post(self._on_failure, str(e), len(results))
                return
            record_output(out_path)
            results.append(out_path)
        self.ui.post(self._on_success, results, out_dir)

    def _update_progress(self, part_num, total, part_pct, overall_pct):
        self.progress.configure(value=overall_pct)
        self.set_status(f"Part {part_num} of {total}: {part_pct:.0f}%  (all: {overall_pct:.0f}%)")

    def _on_failure(self, message, parts_done: int = 0):
        self.set_busy(False)
        if parts_done:
            self.set_status(f"Stopped after {parts_done} part(s). They are kept.", "error")
        else:
            self.set_status("Not saved.", "error")
        messagebox.showerror("The video could not be split", message)

    def _on_stopped(self, results, out_dir):
        """Stop was pressed: the part being made is removed, the finished
        parts are kept and named."""
        self.set_busy(False)
        self.progress.configure(value=0)
        if not results:
            self.set_status("Stopped. No part was kept.", "error")
            return
        lines = [f"Stopped. The part being made was removed. "
                 f"{len(results)} finished part(s) kept in {out_dir.name}/:"]
        lines += [f"  {os.path.basename(path)}" for path in results]
        self.set_status(short_status(lines), "error")

    def _on_success(self, results, out_dir):
        self.set_busy(False)
        self.progress.configure(value=100)
        lines = [f"Done. Created {len(results)} file(s) in {out_dir.name}/:"]
        for path in results:
            size_mb = os.path.getsize(path) / 1024 / 1024
            lines.append(f"  {os.path.basename(path)}: {size_text(size_mb)}")
        self.set_status(short_status(lines), "ok")

    # --- clear ---------------------------------------------------------------

    def _clear_source_paths(self) -> list[str]:
        return [self.video_path] if self.video_path else []

    def _reset_to_empty(self):
        """Drops the loaded video, crop and player: Clear leaves a clean tab."""
        self._load_token += 1
        self._release_player()
        self.video_path = None
        self.info = None
        self.original_preview_image = None
        self.preview_image = None
        self.crop_box_original = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self.canvas.clear_crop()
        self._show_play_button(False)
        self.arrange_rows([])
        self.progress["value"] = 0
