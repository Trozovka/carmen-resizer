"""
Lightweight video playback for the preview boxes -- OpenCV decoding
frames onto the existing CropCanvas, not a real media player. No audio
(this is a visual scrub/preview aid, not full playback), and chosen
over something like VLC bindings specifically to avoid bundling a large
external runtime into the packaged .exe.

OpenCV's VideoCapture does NOT reliably auto-apply rotation metadata
the way ffmpeg does (behavior varies by OpenCV build/backend) -- frames
are rotated manually here using the same rotation value probe() already
computes, so a phone video that plays right-side-up in the still
preview also plays right-side-up here.
"""
import threading
import time

import cv2
from PIL import Image


def _apply_rotation(img: Image.Image, rotation: int) -> Image.Image:
    """rotation is degrees CLOCKWISE needed to display correctly (the
    standard MOV/MP4 'rotate' tag convention), matching app.video's
    VideoInfo.rotation."""
    if rotation == 90:
        return img.transpose(Image.Transpose.ROTATE_270)
    if rotation == 180:
        return img.transpose(Image.Transpose.ROTATE_180)
    if rotation == 270:
        return img.transpose(Image.Transpose.ROTATE_90)
    return img


def _cv_frame_to_pil(frame, rotation: int) -> Image.Image:
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb)
    return _apply_rotation(img, rotation)


class VideoPlayer:
    """Decodes frames from a video file and feeds them to on_frame at
    roughly the source framerate. Playback runs on a background thread;
    on_frame is called from that thread, so callers must marshal back to
    the main/UI thread themselves (e.g. via Tk's .after())."""

    def __init__(self, path: str, rotation: int = 0):
        self.path = path
        self.rotation = rotation
        self._cap: cv2.VideoCapture | None = None
        self._fps = 24.0
        self._playing = False
        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()

    def open(self) -> bool:
        self._cap = cv2.VideoCapture(self.path)
        if not self._cap.isOpened():
            self._cap = None
            return False
        fps = self._cap.get(cv2.CAP_PROP_FPS)
        self._fps = fps if fps and fps > 1 else 24.0
        return True

    @property
    def is_playing(self) -> bool:
        return self._playing

    def seek_and_grab(self, timestamp_s: float):
        """Synchronous single-frame grab at a timestamp -- returns a PIL
        Image, or None if the seek/read failed."""
        if self._cap is None:
            return None
        self._cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, timestamp_s) * 1000)
        ok, frame = self._cap.read()
        if not ok:
            return None
        return _cv_frame_to_pil(frame, self.rotation)

    def play(self, on_frame, on_finished=None) -> None:
        if self._cap is None or self._playing:
            return
        self._playing = True
        self._stop_flag.clear()
        self._thread = threading.Thread(
            target=self._play_loop, args=(on_frame, on_finished), daemon=True,
        )
        self._thread.start()

    def _play_loop(self, on_frame, on_finished) -> None:
        frame_interval = 1.0 / self._fps
        while not self._stop_flag.is_set():
            start = time.monotonic()
            ok, frame = self._cap.read()
            if not ok:
                break
            on_frame(_cv_frame_to_pil(frame, self.rotation))
            elapsed = time.monotonic() - start
            remaining = frame_interval - elapsed
            if remaining > 0:
                time.sleep(remaining)
        self._playing = False
        if on_finished:
            on_finished()

    def pause(self) -> None:
        self._playing = False
        self._stop_flag.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None

    def release(self) -> None:
        self.pause()
        if self._cap is not None:
            self._cap.release()
            self._cap = None
