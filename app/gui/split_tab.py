import os
import re
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from app import video as video_mod
from app.debug_log import get_logger
from app.ffmpeg_locate import get_ffmpeg_path, get_ffprobe_path
from app.gui.crop_canvas import CropCanvas
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.temp_files import register as register_temp_file, unregister as unregister_temp_file
from app.imaging import load_image
from app.output_paths import (
    VIDEO_SPLIT_OUTPUT_SUBFOLDER,
    delete_files,
    find_existing_output_dirs,
    get_output_dir,
    list_files_in_dirs,
)
from app.video_player import VideoPlayer
from app.gui import theme
from app.gui.dialogs import require_pro

VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi", ".mkv", ".m4v")


def _clear_previous_parts(out_dir: Path, base_name: str) -> None:
    """Deletes this source video's OWN previous split parts before a new
    run writes fresh ones -- otherwise a run that makes fewer parts than
    a previous run leaves the extra old ones (e.g. old part4/part5 when
    this run only makes 3) sitting there and getting mixed into the new
    result. Scoped by an exact regex match on base_name so it never
    touches another video's parts sharing the same output folder."""
    pattern = re.compile(rf"^{re.escape(base_name)}_part\d+\.mp4$")
    for f in out_dir.iterdir():
        if f.is_file() and pattern.match(f.name):
            try:
                f.unlink()
            except OSError:
                pass


class SplitVideoTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=12)
        self.video_path = None
        self.info: video_mod.VideoInfo | None = None
        self.player: VideoPlayer | None = None
        self.ffmpeg = get_ffmpeg_path()
        self.ffprobe = get_ffprobe_path()
        self.bind("<Destroy>", self._on_destroy)

        self.filename_var = tk.StringVar(value="No file chosen")
        ttk.Label(self, textvariable=self.filename_var, wraplength=560, justify="left").pack(anchor="w", fill="x")

        self.canvas = CropCanvas(self, min_width=480, min_height=300)
        self.canvas.pack(pady=8, fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Cut one long video into parts, by number of parts or by size.\n\n"
            "1. Choose a video.   2. Choose how to split.   3. Press Split.\n"
            "The parts are saved in a folder \"split video\" beside the original."
        )
        self._show_placeholder()

        self.secondary_choose_btn = ttk.Button(self, text="Choose Different Video...", command=self._open_file_dialog)
        # not packed yet -- only shown once a video is loaded

        self.play_btn = ttk.Button(self, text="▶ Play", command=self._on_toggle_play)
        # not packed yet -- only shown once a video is loaded (visual preview only, no audio)

        ttk.Label(self, text="Click and drag on the preview to crop (optional):",
                  foreground=theme.TEXT_FAINT, wraplength=560, justify="left").pack(anchor="w", fill="x")
        ttk.Button(self, text="Clear Crop", command=self._on_clear_crop).pack()

        mode_frame = ttk.LabelFrame(self, text="Split mode", padding=10)
        mode_frame.pack(fill="x", pady=12)

        # The two modes are mutually exclusive -- only the selected radio's
        # field is ever read in _on_split, but leaving the OTHER field
        # editable at the same time is genuinely misleading (a user can type
        # into both and reasonably assume both apply). Greying out the
        # inactive field removes that ambiguity entirely.
        self.mode_var = tk.StringVar(value="parts")
        ttk.Radiobutton(mode_frame, text="Split into", variable=self.mode_var, value="parts",
                        command=self._on_mode_change).grid(row=0, column=0, sticky="w")
        self.num_parts_var = tk.StringVar(value="2")
        self.num_parts_entry = ttk.Entry(mode_frame, textvariable=self.num_parts_var, width=6)
        self.num_parts_entry.grid(row=0, column=1, padx=4)
        ttk.Label(mode_frame, text="equal parts").grid(row=0, column=2, sticky="w")

        ttk.Radiobutton(mode_frame, text="Split so each part is about", variable=self.mode_var, value="size",
                        command=self._on_mode_change).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.target_mb_var = tk.StringVar(value="3")
        self.target_mb_entry = ttk.Entry(mode_frame, textvariable=self.target_mb_var, width=6)
        self.target_mb_entry.grid(row=1, column=1, padx=4, pady=(6, 0))
        ttk.Label(mode_frame, text="MB").grid(row=1, column=2, sticky="w", pady=(6, 0))
        self._on_mode_change()

        btn_row = ttk.Frame(self)
        btn_row.pack(pady=(4, 8))
        self.split_btn = ttk.Button(btn_row, text="Split", style="Accent.TButton", command=self._on_split)
        self.split_btn.pack(side="left", padx=4)
        ttk.Button(btn_row, text="Clear", command=self._on_clear_output).pack(side="left", padx=4)

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100, length=420)
        self.progress.pack(pady=4)

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var, wraplength=560, justify="left").pack()

    # --- selection entry points ---------------------------------------

    def _show_placeholder(self):
        self.canvas.show_placeholder("Choose Video...", self._open_file_dialog)

    def _open_file_dialog(self):
        path = filedialog.askopenfilename(
            title="Choose a video",
            filetypes=[("Videos", "*.mp4 *.mov *.avi *.mkv *.m4v"), ("All files", "*.*")],
        )
        if not path:
            return
        self._load_video(path)

    def _on_drop(self, event):
        paths = parse_dnd_paths(event.data)
        video_paths = [p for p in paths if p.lower().endswith(VIDEO_EXTENSIONS)]
        if not video_paths:
            messagebox.showerror("Unsupported file", "Drop a video file (mp4, mov, avi, mkv, m4v).")
            return
        if len(video_paths) > 1:
            messagebox.showinfo("One video at a time", "Split works with one video at a time — using the first file.")
        self._load_video(video_paths[0])

    def _load_video(self, path: str):
        try:
            info = video_mod.probe(self.ffprobe, path)
        except video_mod.UnsupportedVideoError as e:
            messagebox.showerror("Can't open video", str(e))
            return

        self._release_player()  # switching videos -- don't leave the old file open/playing

        self.video_path = path
        self.info = info
        self.filename_var.set(f"{os.path.basename(path)} — {info.duration:.1f}s, "
                               f"{info.display_width}×{info.display_height}")
        self._load_preview(path, info)
        self.secondary_choose_btn.pack(pady=(0, 4))
        self.play_btn.pack(pady=(0, 4))
        self.status_var.set("")
        self.progress["value"] = 0

    def _on_clear_crop(self):
        self._pause_player_if_playing()
        self.canvas.clear_crop()

    def _load_preview(self, path, info):
        fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        register_temp_file(tmp_path)
        try:
            video_mod.extract_preview_frame(self.ffmpeg, path, tmp_path, info)
            self.canvas.set_image(load_image(tmp_path))
        except Exception as e:
            messagebox.showwarning("Preview unavailable", f"Could not generate a preview frame:\n{e}")
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            unregister_temp_file(tmp_path)

    # --- split -------------------------------------------------------------

    def _on_mode_change(self):
        mode = self.mode_var.get()
        self.num_parts_entry.config(state="normal" if mode == "parts" else "disabled")
        self.target_mb_entry.config(state="disabled" if mode == "parts" else "normal")

    def _on_split(self):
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
                messagebox.showerror("Invalid parts", "Number of parts must be a whole number, 1 or more.")
                return
            points = video_mod.compute_equal_split_points(self.info.duration, num_parts)
            get_logger().info(
                "Split mode=parts (size target field ignored): num_parts=%d -> %d point(s)",
                num_parts, len(points),
            )
        else:
            try:
                target_mb = float(self.target_mb_var.get().strip())
                if target_mb <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid target size", "Target size (MB) must be a positive number.")
                return
            kbps_guess = video_mod.reasonable_default_kbps(self.info.display_width, self.info.display_height)
            points = video_mod.compute_size_based_split(
                self.info.duration, target_mb, self.info.has_audio, kbps_guess,
            )
            get_logger().info(
                "Split mode=size (num_parts field ignored): target_mb=%.2f kbps_guess=%d -> %d part(s)",
                target_mb, kbps_guess, len(points),
            )

        crop_box = None
        box = self.canvas.get_crop_box_real_pixels()
        if box:
            crop_box = video_mod.CropBox(*box)

        out_dir = get_output_dir(self.video_path, VIDEO_SPLIT_OUTPUT_SUBFOLDER)
        kbps = video_mod.reasonable_default_kbps(self.info.display_width, self.info.display_height)
        base_name = Path(self.video_path).stem

        # This run's parts fully replace this source's own previous split
        # output -- clear old parts first so a run that makes fewer parts
        # than last time doesn't leave stale higher-numbered ones behind.
        _clear_previous_parts(out_dir, base_name)

        jobs = []
        for i, (start, duration) in enumerate(points):
            out_path = out_dir / f"{base_name}_part{i + 1}.mp4"
            cmd = video_mod.build_split_segment_command(
                self.ffmpeg, self.video_path, str(out_path), start_s=start, duration_s=duration,
                video_kbps=kbps, audio_kbps=video_mod.DEFAULT_AUDIO_KBPS, has_audio=self.info.has_audio,
                crop_box=crop_box,
            )
            jobs.append((cmd, duration, out_path))

        self.split_btn.config(state="disabled")
        self.progress["value"] = 0
        total = len(jobs)
        self.status_var.set(f"Part 1 of {total} — 0%")

        threading.Thread(target=self._split_worker, args=(jobs, out_dir), daemon=True).start()

    def _split_worker(self, jobs, out_dir):
        results = []
        total = len(jobs)
        try:
            for idx, (cmd, duration, out_path) in enumerate(jobs):
                def on_progress(pct, idx=idx):
                    overall = (idx + pct / 100) / total * 100
                    self.after(0, lambda: self._update_progress(idx + 1, total, pct, overall))

                video_mod.run_ffmpeg_with_progress(cmd, duration, on_progress=on_progress)
                results.append(out_path)
        except video_mod.VideoProcessingError as e:
            self.after(0, self._on_failure, str(e))
            return
        self.after(0, self._on_success, results, out_dir)

    def _update_progress(self, part_num, total, part_pct, overall_pct):
        self.progress.configure(value=overall_pct)
        self.status_var.set(f"Part {part_num} of {total} — {part_pct:.0f}% (overall {overall_pct:.0f}%)")

    def _on_failure(self, message):
        self.split_btn.config(state="normal")
        self.status_var.set("Failed.")
        messagebox.showerror("Split failed", message)

    def _on_success(self, results, out_dir):
        self.split_btn.config(state="normal")
        lines = [f"Done! Created {len(results)} file(s) in {out_dir.name}/:"]
        for path in results:
            size_mb = os.path.getsize(path) / 1024 / 1024
            lines.append(f"  {os.path.basename(path)} — {size_mb:.2f} MB")
        self.status_var.set("\n".join(lines))

    # --- clear accumulated output ------------------------------------

    def _on_clear_output(self):
        if not self.video_path:
            messagebox.showinfo("Nothing to clear", "Choose a video first.")
            return

        dirs = find_existing_output_dirs([self.video_path], VIDEO_SPLIT_OUTPUT_SUBFOLDER)
        files = list_files_in_dirs(dirs)
        if not files:
            messagebox.showinfo("Nothing to clear", "No output files found yet.")
            return

        folder_desc = dirs[0].name
        if not messagebox.askyesno(
            "Confirm delete", f"Delete {len(files)} files in {folder_desc}? This can't be undone.",
        ):
            return

        deleted = delete_files(files)
        self._reset_to_empty()
        self.status_var.set(f"Cleared {deleted} file(s) from {folder_desc}.")

    def _reset_to_empty(self):
        """Fully drops the currently loaded video/crop/player back to a
        clean slate -- Clear should leave zero leftover state, not just
        delete the accumulated output files."""
        self._release_player()
        self.video_path = None
        self.info = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self.canvas.clear_crop()
        self.play_btn.pack_forget()
        self.secondary_choose_btn.pack_forget()
        self.progress["value"] = 0

    # --- playback (visual preview only, no audio) -------------------------

    def _on_toggle_play(self):
        if self.player is not None and self.player.is_playing:
            self._pause_player_if_playing()
            return

        if self.video_path is None:
            return

        if self.player is None:
            self.player = VideoPlayer(self.video_path, rotation=self.info.rotation if self.info else 0)
            if not self.player.open():
                messagebox.showerror("Can't play video", "Could not open this video for playback.")
                self.player = None
                return

        self.play_btn.config(text="⏸ Pause")
        self.player.play(on_frame=self._on_player_frame, on_finished=self._on_player_finished)

    def _pause_player_if_playing(self):
        if self.player is not None and self.player.is_playing:
            self.player.pause()
            self.play_btn.config(text="▶ Play")

    def _release_player(self):
        if self.player is not None:
            self.player.release()
            self.player = None
        if self.play_btn.winfo_exists():
            self.play_btn.config(text="▶ Play")

    def _on_player_frame(self, img):
        self.after(0, lambda: self.canvas.update_frame(img))

    def _on_player_finished(self):
        self.after(0, lambda: self.play_btn.config(text="▶ Play"))

    def _on_destroy(self, event):
        if event.widget is self:
            self._release_player()
