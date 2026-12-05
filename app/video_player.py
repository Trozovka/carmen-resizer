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
    roughly the source framerate.

    Threads: playback runs on a background thread, and on_frame and
    on_finished are called FROM THAT THREAD. They must not touch any
    Tk widget; the caller hands the frame to the UI thread through a
    queue (app.gui.ui_queue). pause() and release() never wait for the
    thread, so the window cannot hang on them. After pause() returns no
    further frame is delivered."""

    def __init__(self, path: str, rotation: int = 0):
        self.path = path
        self.rotation = rotation
        self._cap: cv2.VideoCapture | None = None
        self._fps = 24.0
        self._playing = False
        self._ended = False  # the last run reached the end of the video
        self._stop_flag: threading.Event | None = None  # one per play() run
        self._cap_lock = threading.Lock()      # one reader of the capture at a time
        self._deliver_lock = threading.Lock()  # "stop" and "hand out a frame" never overlap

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
        cap = self._cap
        if cap is None:
            return None
        with self._cap_lock:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, timestamp_s) * 1000)
            ok, frame = cap.read()
        if not ok:
            return None
        return _cv_frame_to_pil(frame, self.rotation)

    def play(self, on_frame, on_finished=None) -> None:
        cap = self._cap
        if cap is None or self._playing:
            return
        self._playing = True
        if self._ended:
            # Play after the end starts again from the beginning.
            self._ended = False
            with self._cap_lock:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        stop = threading.Event()
        self._stop_flag = stop
        threading.Thread(target=self._play_loop, args=(cap, stop, on_frame, on_finished), daemon=True).start()

    def _play_loop(self, cap, stop: threading.Event, on_frame, on_finished) -> None:
        frame_interval = 1.0 / self._fps
        while True:
            start = time.monotonic()
            with self._cap_lock:
                if stop.is_set():
                    break
                ok, frame = cap.read()
            if not ok:
                break
            img = _cv_frame_to_pil(frame, self.rotation)
            with self._deliver_lock:
                if stop.is_set():
                    break
                on_frame(img)
            remaining = frame_interval - (time.monotonic() - start)
            if remaining > 0 and stop.wait(remaining):
                break
        ended_by_itself = not stop.is_set()
        if self._stop_flag is stop:
            self._ended = ended_by_itself
            self._playing = False
        if ended_by_itself and on_finished:
            on_finished()

    def pause(self) -> None:
        """Stops playback. Does not wait for the playback thread: it
        sees the flag before its next frame and ends by itself."""
        stop = self._stop_flag
        with self._deliver_lock:  # held only while one frame is being handed out
            if stop is not None:
                stop.set()
            self._playing = False

    def release(self) -> None:
        self.pause()
        cap, self._cap = self._cap, None
        if cap is None:
            return
        if self._cap_lock.acquire(blocking=False):
            try:
                cap.release()
            finally:
                self._cap_lock.release()
        else:
            # The playback thread is inside one last read. Close the
            # file as soon as it is out, without holding up the caller.
            def _close():
                with self._cap_lock:
                    cap.release()
            threading.Thread(target=_close, daemon=True).start()
