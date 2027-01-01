"""What the two video tabs (Reduce Video, Split Video) share: reading
the video and its preview picture on a worker thread, the crop of the
picture area, and the silent Play preview.

Crop: `crop_box_original` is always in pixels of the ORIGINAL video
(as shown upright). Each new Crop is drawn on the already cropped
preview and is added to the one before.
"""
import os
import tempfile
from tkinter import messagebox, ttk

from app import video as video_mod
from app.ffmpeg_locate import get_ffmpeg_path, get_ffprobe_path
from app.gui import theme
from app.gui.crop_canvas import make_preview
from app.gui.temp_files import register as register_temp_file, unregister as unregister_temp_file
from app.gui.widgets import BaseTab
from app.imaging import CropBox as ImgCropBox, crop_image, load_image
from app.video_player import VideoPlayer

VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi", ".mkv", ".m4v")
VIDEO_FILETYPES = [("Videos", "*.mp4 *.mov *.avi *.mkv *.m4v"), ("All files", "*.*")]
PLAY_FRAME_MAX_PX = 960  # playback frames are reduced to this before they go to the screen


def discard(path) -> None:
    """Removes a reserved or half-written output after a failure."""
    try:
        os.remove(path)
    except OSError:
        pass


def describe_video(name: str, info: video_mod.VideoInfo, size: tuple[int, int] | None = None) -> str:
    """The top line: name, length, picture size (after a crop: the cropped size), sound."""
    sound = "with sound" if info.has_audio else "no sound"
    w, h = size or (info.display_width, info.display_height)
    cropped = ", cropped" if size else ""
    return f"{name}   {info.duration:.1f} s, {w} x {h}{cropped}, {sound}"


class VideoTab(BaseTab):
    FILE_WORD = "video"

    def __init__(self, parent):
        super().__init__(parent)
        self.info: video_mod.VideoInfo | None = None
        self.original_preview_image = None   # untouched frame
        self.preview_image = None            # current (possibly cropped) frame
        self.crop_box_original: video_mod.CropBox | None = None
        self.player: VideoPlayer | None = None
        self._load_token = 0
        self.ffmpeg = get_ffmpeg_path()
        self.ffprobe = get_ffprobe_path()
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _make_tools_row(self, choose_text: str, choose_command) -> ttk.Frame:
        """"Choose another" and Play side by side, shown once a video is open."""
        row = ttk.Frame(self.middle)
        self.secondary_choose_btn = ttk.Button(row, text=choose_text, command=choose_command)
        self.secondary_choose_btn.pack(side="left", padx=theme.px(4))
        self.play_btn = ttk.Button(row, text="Play", command=self._on_toggle_play)
        return row

    def _show_play_button(self, show: bool) -> None:
        if show:
            self.play_btn.pack(side="left", padx=theme.px(4))
        else:
            self.play_btn.pack_forget()

    def _current_video_path(self) -> str | None:
        raise NotImplementedError

    # --- work for worker threads (no widget is touched in these) ----------

    def _grab_frame(self, path: str, timestamp: float, info: video_mod.VideoInfo | None):
        """One frame of the video as a picture, in the colours the new
        file will have. Runs ffmpeg: worker thread."""
        fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        register_temp_file(tmp_path)
        try:
            hdr = video_mod.hdr_to_convert(self.ffmpeg, info) if info else None
            video_mod.extract_frame_at(self.ffmpeg, path, tmp_path, timestamp, hdr)
            return load_image(tmp_path)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            unregister_temp_file(tmp_path)

    def _probe_and_preview(self, path: str):
        """Reads the video's data and one frame near its start.
        Returns (info, picture or None, small copy or None, error text
        or None). A video that cannot be read raises
        UnsupportedVideoError."""
        info = video_mod.probe(self.ffprobe, path)
        timestamp = min(1.0, info.duration * 0.1) if info.duration > 0 else 0.0
        try:
            img = self._grab_frame(path, timestamp, info)
            return info, img, make_preview(img), None
        except Exception as e:
            return info, None, None, str(e)

    def _show_loaded_preview(self, img, preview, error) -> None:
        self.crop_box_original = None
        self.original_preview_image = img
        self.preview_image = img
        if img is not None:
            self.canvas.set_image(img, preview)
        else:
            messagebox.showwarning("No preview", f"A preview picture could not be made:\n{error}")

    def _load_failed(self, token, error) -> None:
        if token != self._load_token:
            return
        self.set_status("")
        if isinstance(error, video_mod.UnsupportedVideoError):
            messagebox.showerror("Cannot open video", str(error))
        else:
            messagebox.showerror("Cannot open video", f"The video could not be opened:\n{error}")

    # --- crop: picture area -------------------------------------------------

    def _on_crop(self):
        self._pause_player_if_playing()
        if self.preview_image is None:
            return
        box = self.canvas.get_crop_box_real_pixels()
        if not box:
            messagebox.showinfo("No crop marked", "Drag on the picture first to mark the part to keep.")
            return
        nl, nt, nr, nb = box
        if self.crop_box_original is None:
            self.crop_box_original = video_mod.CropBox(nl, nt, nr, nb)
        else:
            # `box` is relative to the already cropped preview: move it
            # back into the original video's coordinates.
            prev = self.crop_box_original
            self.crop_box_original = video_mod.CropBox(prev.left + nl, prev.top + nt, prev.left + nr, prev.top + nb)
        self.preview_image = self._cropped(self.original_preview_image)
        self.canvas.set_image(self.preview_image)
        self._after_crop_change()

    def _after_crop_change(self) -> None:
        """The top line shows the picture size after the crop."""
        path = self._current_video_path()
        if path is None or self.info is None:
            return
        size = None
        cb = self.crop_box_original
        if cb is not None and not cb.is_degenerate():
            cb = cb.normalized(self.info.display_width, self.info.display_height)
            size = (cb.width, cb.height)
        self.filename_var.set(describe_video(os.path.basename(path), self.info, size))

    def _cropped(self, frame):
        """`frame` (a full upright frame) cut to the current crop."""
        cb = self.crop_box_original
        if cb is None or frame is None:
            return frame
        return crop_image(frame, ImgCropBox(cb.left, cb.top, cb.right, cb.bottom))

    def _apply_marked_crop(self) -> None:
        """A rectangle that is marked but not yet applied counts too."""
        if self.preview_image is not None and self.canvas.get_crop_box_real_pixels():
            self._on_crop()

    def _on_clear_crop(self):
        self._pause_player_if_playing()
        self.canvas.clear_crop()
        if self.original_preview_image is None:
            return
        self.crop_box_original = None
        self.preview_image = self.original_preview_image
        self.canvas.set_image(self.preview_image)
        self._after_crop_change()

    # --- playback (picture only, no sound) ----------------------------------

    def _on_toggle_play(self):
        if self.player is not None and self.player.is_playing:
            self._pause_player_if_playing()
            return
        path = self._current_video_path()
        if path is None:
            return
        if self.player is None:
            self.player = VideoPlayer(path, fps=self.info.fps if self.info else None,
                                      hdr=video_mod.hdr_to_convert(self.ffmpeg, self.info) if self.info else None)
            if not self.player.open():
                messagebox.showerror("Cannot play video", "This video could not be opened for playing.")
                self.player = None
                return
        self.play_btn.config(text="Pause")
        player = self.player
        crop = self.crop_box_original
        # ffmpeg cuts the frame to the crop box and reduces it, so only
        # the small picture for the screen comes over. The real size of
        # the (cut) frame is worked out here.
        real_size = (self.info.display_width, self.info.display_height) if self.info else None
        box = None
        if crop is not None and real_size:
            cut = ImgCropBox(crop.left, crop.top, crop.right, crop.bottom).normalized(*real_size)
            if not cut.is_degenerate():
                box = (cut.left, cut.top, cut.right, cut.bottom)
                real_size = (cut.right - cut.left, cut.bottom - cut.top)

        def on_frame(img):
            # PLAYER THREAD. Hand the frame over; only the newest
            # waiting frame is drawn.
            self.ui.post_latest("frame", self._show_player_frame, player, make_preview(img, PLAY_FRAME_MAX_PX),
                                real_size or img.size)

        player.play(on_frame=on_frame, on_finished=lambda: self.ui.post(self._on_player_finished, player),
                    crop=box, max_px=PLAY_FRAME_MAX_PX if real_size else None)

    def _show_player_frame(self, player, img, real_size):
        if player is self.player and player.is_playing:
            self.canvas.update_frame(img, real_size)

    def _on_player_finished(self, player):
        if player is self.player:
            self.play_btn.config(text="Play")

    def _pause_player_if_playing(self):
        if self.player is not None and self.player.is_playing:
            self.player.pause()
            self.ui.drop_latest("frame")
            self.play_btn.config(text="Play")

    def _release_player(self):
        if self.player is not None:
            self.player.release()
            self.player = None
        self.ui.drop_latest("frame")
        try:
            if self.play_btn.winfo_exists():
                self.play_btn.config(text="Play")
        except Exception:
            pass

    def _on_destroy(self, event):
        if event.widget is self:
            if self.player is not None:
                self.player.release()
                self.player = None
