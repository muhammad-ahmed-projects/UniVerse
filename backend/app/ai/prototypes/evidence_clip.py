"""Evidence clips: one activity, from a few seconds before it starts until a
few seconds after it ends, as one video file.

`FrameBuffer` always holds the last few seconds of annotated frames (as
JPEGs, so 10 s costs a few MB instead of hundreds), so an activity's "before"
is already there when it starts. `ClipWriter` then encodes frame by frame
while the activity lasts, so the video is ready moments after it ends.
"""

import os
import tempfile
from collections import deque

import cv2
import numpy as np

CLIP_MAX_WIDTH = 640
CLIP_JPEG_QUALITY = 80
# Detection runs at 1-30 FPS; the clip repeats or skips frames to this rate,
# so it plays back in real time however slow or uneven the detection was.
CLIP_FPS = 10.0
# Tried in order. Windows' own H.264 encoder takes about 1 s for 10 s of video;
# OpenCV's VP8 encoder takes longer than the video itself on a 4-core laptop, so
# it is only the fallback where the first isn't available. Browsers play both.
ENCODERS = ((cv2.CAP_MSMF, "H264", ".mp4"), (cv2.CAP_FFMPEG, "VP80", ".webm"))


class FrameBuffer:
    """The last `seconds` of frames, oldest first. Not locked: one thread owns it."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._frames: deque[tuple[float, bytes]] = deque()

    def add(self, at: float, jpeg: bytes) -> None:
        self._frames.append((at, jpeg))
        while self._frames[0][0] < at - self.seconds:
            self._frames.popleft()

    def between(self, start: float, end: float) -> list[tuple[float, bytes]]:
        return [f for f in self._frames if start <= f[0] <= end]


class ClipWriter:
    """Encodes (time, JPEG) frames into a real-time video: each 1/fps slot shows
    the newest frame at or before that moment. Not locked: one thread owns it."""

    def __init__(self, fps: float = CLIP_FPS) -> None:
        self.fps = fps
        self.first_at: float | None = None
        self._slot = 0
        self._pending: np.ndarray | None = None  # the newest frame, not yet written up to now
        self._writer: cv2.VideoWriter | None = None
        self._path: str | None = None
        self._size = (0, 0)

    def add(self, at: float, jpeg: bytes) -> None:
        frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return
        if self.first_at is None:
            self.first_at = at
            # Both codecs need even dimensions.
            self._size = (frame.shape[1] // 2 * 2, frame.shape[0] // 2 * 2)
            self._open()
        else:
            self._write_slots_before(at)
        if (frame.shape[1], frame.shape[0]) != self._size:
            frame = cv2.resize(frame, self._size)
        self._pending = frame

    def finish(self, end: float) -> tuple[bytes, str] | None:
        """The finished video and its file extension, or None if there is none."""
        if self._writer is None or self._path is None:
            return None
        self._write_slots_before(end)
        if self._slot == 0:
            self._write()
        return self._close()

    def _open(self) -> None:
        for api, codec, ext in ENCODERS:
            fd, path = tempfile.mkstemp(suffix=ext)
            os.close(fd)
            writer = cv2.VideoWriter(path, api, cv2.VideoWriter_fourcc(*codec), self.fps, self._size)
            if writer.isOpened():
                self._writer, self._path = writer, path
                return
            writer.release()
            os.unlink(path)

    def _write(self) -> None:
        if self._writer is not None and self._pending is not None:
            self._writer.write(self._pending)
        self._slot += 1

    def _write_slots_before(self, at: float) -> None:
        assert self.first_at is not None
        while self.first_at + self._slot / self.fps < at - 1e-6:
            self._write()

    def _close(self) -> tuple[bytes, str] | None:
        assert self._writer is not None and self._path is not None
        self._writer.release()
        try:
            with open(self._path, "rb") as f:
                data = f.read()
        finally:
            os.unlink(self._path)
        ext = os.path.splitext(self._path)[1]
        self._writer = self._path = None
        return (data, ext) if data else None
