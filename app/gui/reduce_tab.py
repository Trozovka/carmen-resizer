import os
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from app import video as video_mod
from app.ffmpeg_locate import get_ffmpeg_path, get_ffprobe_path
from app.gui.crop_canvas import CropCanvas
from app.gui.dnd_utils import parse_dnd_paths
from app.gui.temp_files import register as register_temp_file, unregister as unregister_temp_file
from app.gui.trim_bar import TrimBar
from app.imaging import crop_image, load_image
from app.output_paths import (
    VIDEO_REDUCE_OUTPUT_SUBFOLDER,
    delete_files,
    find_existing_output_dirs,
    get_output_dir,
    list_files_in_dirs,
)
from app.video_player import VideoPlayer
from app.gui.dialogs import require_pro

VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi", ".mkv", ".m4v")


TRIM_SCRUB_DEBOUNCE_MS = 120  # avoid re-extracting a frame on every single drag-motion event


class ReduceVideoTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=12)
        self.selected_paths: list[str] = []
        self.info: video_mod.VideoInfo | None = None  # single-mode only
        self.original_preview_image = None             # single-mode only: untouched extracted frame
        self.preview_image = None                       # single-mode only: current (possibly cropped) preview
        self.crop_box_original: video_mod.CropBox | None = None  # in ORIGINAL video pixel coords
        self._trim_scrub_after_id = None
        self.player: VideoPlayer | None = None
        self.ffmpeg = get_ffmpeg_path()
        self.ffprobe = get_ffprobe_path()
        self.bind("<Destroy>", self._on_destroy)

        self.filename_var = tk.StringVar(value="No file chosen")
        ttk.Label(self, textvariable=self.filename_var, wraplength=560, justify="left").pack(anchor="w", fill="x")

        # Preview grows to fill the available window space (item 3) --
        # fill="both", expand=True is what makes that happen; the canvas
        # itself re-renders at whatever size it's actually given.
        self.canvas = CropCanvas(self, min_width=480, min_height=280)
        self.canvas.pack(pady=8, fill="both", expand=True)
        self.canvas.drop_target_register(DND_FILES)
        self.canvas.dnd_bind("<<Drop>>", self._on_drop)
        self.canvas.placeholder_hint = (
            "Make a video smaller, so it can be sent by email or chat.\n\n"
            "1. Choose a video.   2. Set the size in MB.   3. Press Reduce.\n"
            "The new video is saved in a folder \"resized video\" beside the original."
        )
        self._show_placeholder()

        self.secondary_choose_btn = ttk.Button(self, text="Choose Different Video(s)...",
                                                command=self._open_file_dialog)
        # not packed yet -- only shown once a selection exists

        self.play_btn = ttk.Button(self, text="▶ Play", command=self._on_toggle_play)
        # not packed yet -- only shown in single-video mode (visual preview only, no audio)

        # Crop (picture area) and Trim (length) are deliberately labeled
        # and grouped separately -- they're two different operations.
        self.crop_frame = ttk.LabelFrame(self, text="Crop (picture area)", padding=8)
        ttk.Button(self.crop_frame, text="Crop", command=self._on_crop).pack(side="left", padx=4)
        ttk.Button(self.crop_frame, text="Clear Crop", command=self._on_clear_crop).pack(side="left", padx=4)
        # not packed yet -- only shown in single-video mode

        self.trim_frame = ttk.LabelFrame(self, text="Trim (length) — drag the handles", padding=8)
        self.trim_bar = TrimBar(self.trim_frame, width=520, height=48, on_change=self._on_trim_change)
        self.trim_bar.pack(fill="x", expand=True)
        ttk.Button(self.trim_frame, text="Clear Trim", command=self._on_clear_trim).pack(pady=(6, 0))
        # not packed yet -- only shown in single-video mode

        options = ttk.LabelFrame(self, text="Output settings", padding=10)
        options.pack(fill="x", pady=12)
        ttk.Label(options, text="Target size (MB):").grid(row=0, column=0, sticky="w")
        self.target_mb_var = tk.StringVar(value="3")
        ttk.Entry(options, textvariable=self.target_mb_var, width=8).grid(row=0, column=1, padx=6)

        btn_row = ttk.Frame(self)
        btn_row.pack(pady=(4, 8))
        self.encode_btn = ttk.Button(btn_row, text="Reduce", style="Accent.TButton", command=self._on_encode)
        self.encode_btn.pack(side="left", padx=4)
        ttk.Button(btn_row, text="Clear", command=self._on_clear_output).pack(side="left", padx=4)

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100, length=420)
        self.progress.pack(pady=4)

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var, wraplength=560, justify="left").pack(fill="x")

    # --- selection entry points ---------------------------------------

    def _show_placeholder(self):
        self.canvas.show_placeholder("Choose Video(s)...", self._open_file_dialog)

    def _open_file_dialog(self):
        paths = filedialog.askopenfilenames(
            title="Choose video(s)",
            filetypes=[("Videos", "*.mp4 *.mov *.avi *.mkv *.m4v"), ("All files", "*.*")],
        )
        if not paths:
            return
        self._load_selection(list(paths))

    def _on_drop(self, event):
        paths = parse_dnd_paths(event.data)
        video_paths = [p for p in paths if p.lower().endswith(VIDEO_EXTENSIONS)]
        if not video_paths:
            messagebox.showerror("Unsupported file(s)", "Drop video files (mp4, mov, avi, mkv, m4v).")
            return
        self._load_selection(video_paths)

    def _load_selection(self, paths: list[str]):
        if len(paths) > 1 and not require_pro(self, "Many videos in one go"):
            paths = paths[:1]  # free version: one video at a time
        self._release_player()  # switching videos -- don't leave the old file open/playing

        if len(paths) == 1:
            try:
                info = video_mod.probe(self.ffprobe, paths[0])
            except video_mod.UnsupportedVideoError as e:
                messagebox.showerror("Can't open video", str(e))
                return

            self.selected_paths = paths
            self.info = info
            self.crop_box_original = None
            self.trim_bar.set_duration(info.duration)
            self.filename_var.set(
                f"{os.path.basename(paths[0])} — {info.duration:.1f}s, "
                f"{info.display_width}×{info.display_height}, {'has audio' if info.has_audio else 'no audio'}"
            )
            self._load_preview(paths[0], info)
            self.play_btn.pack(pady=(0, 4))
            self.crop_frame.pack(pady=(0, 8), fill="x")
            self.trim_frame.pack(pady=(0, 8), fill="x")
        else:
            self.selected_paths = paths
            self.info = None
            self.original_preview_image = None
            self.preview_image = None
            self.crop_box_original = None
            self.canvas.show_file_list(paths)
            self.filename_var.set(f"{len(paths)} videos selected")
            self.play_btn.pack_forget()
            self.crop_frame.pack_forget()
            self.trim_frame.pack_forget()

        self.secondary_choose_btn.pack(pady=(0, 8))
        self.status_var.set("")
        self.progress["value"] = 0

    def _load_preview(self, path, info):
        fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        register_temp_file(tmp_path)
        try:
            video_mod.extract_preview_frame(self.ffmpeg, path, tmp_path, info)
            img = load_image(tmp_path)
            self.original_preview_image = img
            self.preview_image = img
            self.canvas.set_image(img)
        except Exception as e:
            self.original_preview_image = None
            self.preview_image = None
            messagebox.showwarning("Preview unavailable", f"Could not generate a preview frame:\n{e}")
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            unregister_temp_file(tmp_path)

    # --- crop: picture area (single-video mode only) ---------------------

    def _on_crop(self):
        self._pause_player_if_playing()
        box = self.canvas.get_crop_box_real_pixels()
        if not box:
            messagebox.showinfo("No crop drawn", "Click and drag on the preview first to draw a crop rectangle.")
            return
        nl, nt, nr, nb = box

        if self.crop_box_original is None:
            self.crop_box_original = video_mod.CropBox(nl, nt, nr, nb)
        else:
            # Compose with the existing crop: `box` is relative to the
            # currently-displayed (already-cropped) preview, so offset it
            # back into the original video's coordinate space.
            prev = self.crop_box_original
            self.crop_box_original = video_mod.CropBox(prev.left + nl, prev.top + nt, prev.left + nr, prev.top + nb)

        from app.imaging import CropBox as ImgCropBox
        self.preview_image = crop_image(self.preview_image, ImgCropBox(nl, nt, nr, nb))
        self.canvas.set_image(self.preview_image)

    def _on_clear_crop(self):
        self._pause_player_if_playing()
        if self.original_preview_image is None:
            return
        self.crop_box_original = None
        self.preview_image = self.original_preview_image
        self.canvas.set_image(self.preview_image)
        self.canvas.clear_crop()

    # --- trim: length (single-video mode only) ----------------------------

    def _on_clear_trim(self):
        self.trim_bar.reset()

    def _on_trim_change(self, start_s, end_s, active_handle):
        if len(self.selected_paths) != 1 or self.info is None:
            return
        self._pause_player_if_playing()
        timestamp = start_s if active_handle == "left" else end_s

        # Debounced: <B1-Motion> fires far more often than a frame grab
        # can keep up with -- only actually re-extract shortly after
        # dragging pauses/settles, not on every pixel of motion.
        if self._trim_scrub_after_id is not None:
            self.after_cancel(self._trim_scrub_after_id)
        self._trim_scrub_after_id = self.after(TRIM_SCRUB_DEBOUNCE_MS, lambda: self._scrub_preview_to(timestamp))

    def _scrub_preview_to(self, timestamp: float):
        self._trim_scrub_after_id = None
        if len(self.selected_paths) != 1:
            return

        fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        register_temp_file(tmp_path)
        try:
            video_mod.extract_frame_at(self.ffmpeg, self.selected_paths[0], tmp_path, timestamp)
            frame = load_image(tmp_path)
            self.original_preview_image = frame
            if self.crop_box_original is not None:
                from app.imaging import CropBox as ImgCropBox
                cb = self.crop_box_original
                frame = crop_image(frame, ImgCropBox(cb.left, cb.top, cb.right, cb.bottom))
            self.preview_image = frame
            self.canvas.update_frame(frame)
        except Exception:
            pass  # scrubbing preview is best-effort -- don't interrupt dragging with an error dialog
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            unregister_temp_file(tmp_path)

    # --- reduce (single or bulk) -----------------------------------------

    def _on_encode(self):
        if not self.selected_paths:
            messagebox.showwarning("No video", "Choose one or more videos first.")
            return

        self._pause_player_if_playing()

        try:
            target_mb = float(self.target_mb_var.get().strip())
            if target_mb <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid target size", "Target size (MB) must be a positive number.")
            return

        if len(self.selected_paths) == 1:
            self._encode_single(target_mb)
        else:
            self._encode_bulk(target_mb)

    def _encode_single(self, target_mb: float):
        original_path = self.selected_paths[0]
        info = self.info

        trim_start, trim_end = self.trim_bar.get_trim_range()
        trim_duration = trim_end - trim_start
        encode_duration = trim_duration if not self.trim_bar.is_full_range() else info.duration

        choice = video_mod.choose_resolution_and_bitrate(
            target_mb, encode_duration, info.has_audio, info.display_width, info.display_height,
        )

        out_dir = get_output_dir(original_path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
        # Fixed name -- this run overwrites this source's own previous
        # output (ffmpeg's -y flag in build_reduce_command already
        # allows overwrite) rather than piling up numbered copies.
        out_path = out_dir / (Path(original_path).stem + ".mp4")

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

        self.encode_btn.config(state="disabled")
        self.progress["value"] = 0
        self.status_var.set("Encoding... 0%")
        threading.Thread(target=self._single_worker, args=(cmd, encode_duration, out_dir, out_path,
                                                             choice["resolution_label"], warning), daemon=True).start()

    def _single_worker(self, cmd, duration, out_dir, out_path, resolution_label, warning):
        def on_progress(pct):
            self.after(0, lambda: self._update_single_progress(pct))

        try:
            video_mod.run_ffmpeg_with_progress(cmd, duration, on_progress=on_progress)
        except video_mod.VideoProcessingError as e:
            self.after(0, self._on_single_failure, str(e))
            return
        self.after(0, self._on_single_success, out_dir, out_path, resolution_label, warning)

    def _update_single_progress(self, pct):
        self.progress.configure(value=pct)
        self.status_var.set(f"Encoding... {pct:.0f}%")

    def _on_single_failure(self, message):
        self.encode_btn.config(state="normal")
        self.status_var.set("Failed.")
        messagebox.showerror("Encoding failed", message)

    def _on_single_success(self, out_dir, out_path, resolution_label, warning):
        self.encode_btn.config(state="normal")
        size_mb = os.path.getsize(out_path) / 1024 / 1024
        self.status_var.set(
            f"Reduced to {size_mb:.2f} MB at {resolution_label} → {out_dir.name}/{out_path.name}"
        )
        if warning:
            messagebox.showwarning("Target size not reached", warning)

    def _encode_bulk(self, target_mb: float):
        self.encode_btn.config(state="disabled")
        self.progress["value"] = 0
        self.status_var.set("Starting...")
        threading.Thread(target=self._bulk_worker, args=(list(self.selected_paths), target_mb), daemon=True).start()

    def _bulk_worker(self, paths: list[str], target_mb: float):
        results = []
        missed_target = []
        total = len(paths)

        for idx, path in enumerate(paths):
            name = os.path.basename(path)
            self.after(0, lambda idx=idx, name=name: self.status_var.set(
                f"File {idx + 1} of {total} — {name}: 0%"
            ))
            try:
                info = video_mod.probe(self.ffprobe, path)
                choice = video_mod.choose_resolution_and_bitrate(
                    target_mb, info.duration, info.has_audio, info.display_width, info.display_height,
                )
                warning = video_mod.unrealistic_target_warning(
                    choice["video_kbps"], choice["resolution_label"], info.display_width, info.display_height,
                )
                out_dir = get_output_dir(path, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
                out_path = out_dir / (Path(path).stem + ".mp4")
                cmd = video_mod.build_reduce_command(
                    self.ffmpeg, path, str(out_path),
                    video_kbps=choice["video_kbps"], audio_kbps=choice["audio_kbps"], has_audio=info.has_audio,
                    resolution_label=choice["resolution_label"],
                    source_width=info.display_width, source_height=info.display_height,
                )

                def on_progress(pct, idx=idx, name=name):
                    overall = (idx + pct / 100) / total * 100
                    self.after(0, lambda: self._update_bulk_progress(idx + 1, total, name, pct, overall))

                video_mod.run_ffmpeg_with_progress(cmd, info.duration, on_progress=on_progress)
                size_mb = os.path.getsize(out_path) / 1024 / 1024
                results.append((name, True, f"{size_mb:.2f} MB at {choice['resolution_label']}"))
                if warning:
                    missed_target.append(name)
            except Exception as e:
                results.append((name, False, str(e)))

            self.after(0, lambda idx=idx: self.progress.configure(value=(idx + 1) / total * 100))

        self.after(0, self._on_bulk_done, results, missed_target, target_mb)

    def _update_bulk_progress(self, file_num, total, name, file_pct, overall_pct):
        self.progress.configure(value=overall_pct)
        self.status_var.set(f"File {file_num} of {total} — {name}: {file_pct:.0f}% (overall {overall_pct:.0f}%)")

    def _on_bulk_done(self, results: list[tuple[str, bool, str]], missed_target: list[str], target_mb: float):
        self.encode_btn.config(state="normal")
        succeeded = sum(1 for _, ok, _ in results if ok)
        lines = [f"Done: {succeeded}/{len(results)} succeeded."]
        for name, ok, detail in results:
            lines.append(f"  {'OK' if ok else 'FAILED'}: {name} — {detail}")
        self.status_var.set("\n".join(lines))

        if missed_target:
            detail_lines = "\n".join(f"  {name}" for name in missed_target)
            messagebox.showwarning(
                "Target size not reached for some videos",
                f"{target_mb:g} MB is unrealistically small for {len(missed_target)} video(s) given their "
                f"length/resolution, even at 360p -- the result will likely look blocky:\n{detail_lines}",
            )

    # --- clear accumulated output ------------------------------------

    def _on_clear_output(self):
        if not self.selected_paths:
            messagebox.showinfo("Nothing to clear", "Choose a video first.")
            return

        dirs = find_existing_output_dirs(self.selected_paths, VIDEO_REDUCE_OUTPUT_SUBFOLDER)
        files = list_files_in_dirs(dirs)
        if not files:
            messagebox.showinfo("Nothing to clear", "No output files found yet.")
            return

        folder_desc = dirs[0].name if len(dirs) == 1 else f"{len(dirs)} '{VIDEO_REDUCE_OUTPUT_SUBFOLDER}' folders"
        if not messagebox.askyesno(
            "Confirm delete", f"Delete {len(files)} files in {folder_desc}? This can't be undone.",
        ):
            return

        deleted = delete_files(files)
        self._reset_to_empty()
        self.status_var.set(f"Cleared {deleted} file(s) from {folder_desc}.")

    def _reset_to_empty(self):
        """Fully drops the currently loaded selection/crop/trim/player back
        to a clean slate -- Clear should leave zero leftover state, not
        just delete the accumulated output files."""
        self._release_player()
        self.selected_paths = []
        self.info = None
        self.original_preview_image = None
        self.preview_image = None
        self.crop_box_original = None
        self.filename_var.set("No file chosen")
        self._show_placeholder()
        self.play_btn.pack_forget()
        self.crop_frame.pack_forget()
        self.trim_frame.pack_forget()
        self.trim_bar.reset()
        self.secondary_choose_btn.pack_forget()
        self.progress["value"] = 0

    # --- playback (visual preview only, no audio) -------------------------

    def _on_toggle_play(self):
        if self.player is not None and self.player.is_playing:
            self._pause_player_if_playing()
            return

        if len(self.selected_paths) != 1:
            return

        if self.player is None:
            self.player = VideoPlayer(self.selected_paths[0], rotation=self.info.rotation if self.info else 0)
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
        # Called from the player's background thread -- marshal to the UI thread.
        self.after(0, lambda: self.canvas.update_frame(img))

    def _on_player_finished(self):
        self.after(0, lambda: self.play_btn.config(text="▶ Play"))

    def _on_destroy(self, event):
        if event.widget is self:
            self._release_player()
