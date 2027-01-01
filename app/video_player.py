"""
Lightweight video playback for the preview boxes: the app's own ffmpeg
decodes the frames and sends them through a pipe, and they are drawn on
the existing CropCanvas. Not a real media player and no audio (this is a
visual preview aid).

Until 1.6.0 OpenCV did this. It was the only use of OpenCV and NumPy
in the program and cost about 130 MB of install size. ffmpeg is in the
program anyway and reads every video the rest of the app can read.

ffmpeg turns the frames of a phone video the right way up by itself,
the same way it does for the still preview and for the saved video, so
a played frame always has the shape and direction of the still preview
(the crop box is measured on that picture).
"""
import os
import subprocess
import threading
import time

from PIL import Image

from app import video as video_mod
from app.ffmpeg_locate import get_ffmpeg_path, get_ffprobe_path

# No frame of a real video is wider or higher than this. A frame header
# that claims more is damaged data, not a picture to make room for.
_MAX_EDGE = 16384


def reduced_size(width: int, height: int, max_px: int | None) -> tuple[int, int]:
    """The size of a frame made no longer than max_px on its long side
    (the same rule as the canvas's own small copies)."""
    longest = max(width, height)
    if not max_px or longest <= max_px:
        return width, height
    f = max_px / longest
    return max(1, round(width * f)), max(1, round(height * f))


def _frame_filter(crop, max_px, hdr=None) -> str | None:
    """The ffmpeg filter that cuts the frame to the crop box (left, top,
    right, bottom in pixels of the upright frame) and makes it no longer
    than max_px. None when the frames are wanted as they are. An HDR
    frame (app.video.Hdr) is turned into normal colours after that."""
    if crop is None and not max_px and hdr is None:
        return None
    # Full colour for every pixel first, so the cut is exact to the pixel.
    steps = "format=rgb24" if hdr is None else "format=yuv444p10le"
    if crop is not None:
        left, top, right, bottom = (int(v) for v in crop)
        steps += f",crop={right - left}:{bottom - top}:{left}:{top}"
    if max_px:
        if crop is not None:
            width, height = reduced_size(right - left, bottom - top, max_px)
            if (width, height) != (right - left, bottom - top):
                steps += f",scale={width}:{height}:flags=bicubic"
        else:
            # Size not known here: the long side becomes max_px, never larger than it was.
            steps += (f",scale='min(iw,round(iw*{max_px}/max(iw,ih)))':'min(ih,round(ih*{max_px}/max(iw,ih)))'"
                      ":flags=bicubic")
    if hdr is not None:
        for step in video_mod.hdr_filters(hdr):
            steps += "," + step
    return steps


def _frame_command(ffmpeg_path: str, path: str, start_s: float, one_frame: bool,
                   crop=None, max_px: int | None = None, hdr=None) -> list[str]:
    """ffmpeg writes the frames from start_s on as PPM pictures (a short
    text header with the size, then plain 8-bit RGB) to its output."""
    cmd = [
        ffmpeg_path, "-nostdin", "-v", "error",
        "-ss", f"{max(0.0, start_s):.6f}",
        "-i", path,
        "-map", "0:v:0", "-an", "-sn", "-dn",
    ]
    if one_frame:
        cmd += ["-frames:v", "1"]
    frame_filter = _frame_filter(crop, max_px, hdr)
    if frame_filter:
        cmd += ["-vf", frame_filter]
    # Every frame of the file, one after the other: none doubled, none dropped.
    cmd += ["-fps_mode", "passthrough", "-f", "image2pipe", "-c:v", "ppm", "-pix_fmt", "rgb24", "-"]
    return cmd


def _read_frame(stream):
    """The next PPM picture from the stream as a PIL Image, or None at
    the end of the stream or when the data is not a whole picture."""
    try:
        if stream.readline(16).strip() != b"P6":
            return None
        width, height = (int(n) for n in stream.readline(32).split())
        if int(stream.readline(16)) != 255:
            return None
    except ValueError:
        return None
    if not (0 < width <= _MAX_EDGE and 0 < height <= _MAX_EDGE):
        return None
    size = width * height * 3
    data = stream.read(size)
    if len(data) != size:
        return None
    return Image.frombytes("RGB", (width, height), data)


def _end(proc) -> None:
    """Ends an ffmpeg that may still be running. Never waits for it."""
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass


class VideoPlayer:
    """Decodes frames from a video file and feeds them to on_frame at
    roughly the source framerate.

    Threads: playback runs on a background thread, and on_frame and
    on_finished are called FROM THAT THREAD. They must not touch any
    Tk widget; the caller hands the frame to the UI thread through a
    queue (app.gui.ui_queue). pause() and release() never wait for the
    thread, so the window cannot hang on them. After pause() returns no
    further frame is delivered.

    Each run of play() has its own ffmpeg, started at the place where
    the last run stopped. pause() and release() end that ffmpeg at
    once; its thread then tidies up by itself."""

    def __init__(self, path: str, fps: float | None = None, hdr: video_mod.Hdr | None = None):
        self.path = path
        self._hdr = hdr
        self._ffmpeg: str | None = None
        self._given_fps = fps
        self._fps = 24.0
        self._opened = False
        self._pos = 0.0          # seconds: where the next play() starts
        self._playing = False
        self._ended = False  # the last run reached the end of the video
        self._stop_flag: threading.Event | None = None  # one per play() run
        self._proc: subprocess.Popen | None = None      # the ffmpeg of the run that is playing
        self._deliver_lock = threading.Lock()  # "stop" and "hand out a frame" never overlap

    def open(self) -> bool:
        """True when the video can be played. With the frame rate given
        (the tab has read the video already) no program is started
        here; without it the video is read with ffprobe first."""
        try:
            self._ffmpeg = get_ffmpeg_path()
            if self._given_fps and self._given_fps > 1:
                if not os.path.isfile(self.path):
                    return False
                self._fps = float(self._given_fps)
            else:
                fps = video_mod.probe(get_ffprobe_path(), self.path).fps
                self._fps = fps if fps and fps > 1 else 24.0
        except (video_mod.UnsupportedVideoError, FileNotFoundError, OSError):
            return False
        self._opened = True
        return True

    @property
    def is_playing(self) -> bool:
        return self._playing

    def seek_and_grab(self, timestamp_s: float):
        """Synchronous single-frame grab at a timestamp -- returns a PIL
        Image, or None if the seek/read failed. The next play() goes on
        from there."""
        if not self._opened:
            return None
        timestamp_s = max(0.0, timestamp_s)
        cmd = _frame_command(self._ffmpeg, self.path, timestamp_s, one_frame=True, hdr=self._hdr)
        try:
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  stdin=subprocess.DEVNULL, **video_mod._no_window_kwargs()) as proc:
                try:
                    img = _read_frame(proc.stdout)
                finally:
                    _end(proc)
        except OSError:
            return None
        if img is None:
            return None
        self._pos = timestamp_s + 1.0 / self._fps
        self._ended = False
        return img

    def play(self, on_frame, on_finished=None, crop=None, max_px: int | None = None) -> None:
        """crop (left, top, right, bottom, in pixels of the upright
        frame) and max_px (longest side) are done by ffmpeg itself, so
        only the small picture that goes to the screen is sent over. A
        4K frame is 24 MB; sending each one whole would slow Play down."""
        if not self._opened or self._playing:
            return
        self._playing = True
        if self._ended:
            # Play after the end starts again from the beginning.
            self._ended = False
            self._pos = 0.0
        stop = threading.Event()
        self._stop_flag = stop
        threading.Thread(target=self._play_loop, args=(stop, self._pos, on_frame, on_finished, crop, max_px),
                         daemon=True).start()

    def _play_loop(self, stop: threading.Event, start_s: float, on_frame, on_finished, crop=None,
                   max_px=None) -> None:
        frame_interval = 1.0 / self._fps
        # Half a frame early, so the frame AT start_s is the first one
        # whatever the rounding of its time in the file.
        cmd = _frame_command(self._ffmpeg, self.path, start_s - frame_interval / 2, one_frame=False,
                             crop=crop, max_px=max_px, hdr=self._hdr)
        proc = None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, **video_mod._no_window_kwargs())
        except OSError:
            pass
        try:
            if proc is not None:
                with self._deliver_lock:
                    if not stop.is_set():
                        self._proc = proc  # pause() can now end it at once
                shown = 0
                # The frames are shown against the clock of the whole run,
                # not each one after its own wait: a wait that comes back
                # late (Windows wakes a waiting program only every 16 ms)
                # is made up at the next frame, so the speed stays right.
                due = time.monotonic()
                while not stop.is_set():
                    img = _read_frame(proc.stdout)
                    if img is None:
                        break
                    with self._deliver_lock:
                        if stop.is_set():
                            break
                        on_frame(img)
                        shown += 1
                        self._pos = start_s + shown * frame_interval
                    now = time.monotonic()
                    due = max(due + frame_interval, now - frame_interval)  # far behind: no rush to catch up
                    if due > now and stop.wait(due - now):
                        break
        finally:
            if proc is not None:
                _end(proc)
                try:
                    proc.stdout.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=10)
                except (subprocess.TimeoutExpired, OSError):
                    pass
            with self._deliver_lock:
                if proc is not None and self._proc is proc:
                    self._proc = None
                ended_by_itself = not stop.is_set()
                if self._stop_flag is stop:
                    self._ended = ended_by_itself
                    self._playing = False
        if ended_by_itself and on_finished:
            on_finished()

    def pause(self) -> None:
        """Stops playback. Does not wait for the playback thread: its
        ffmpeg is ended here, so it sees the end at once and stops by
        itself."""
        stop = self._stop_flag
        with self._deliver_lock:  # held only while one frame is being handed out
            if stop is not None:
                stop.set()
            proc, self._proc = self._proc, None
            self._playing = False
        if proc is not None:
            _end(proc)

    def release(self) -> None:
        self.pause()
        self._opened = False
