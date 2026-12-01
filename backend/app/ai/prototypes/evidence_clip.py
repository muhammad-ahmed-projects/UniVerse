"""Evidence clips: the seconds before and after an alert, as a short video.

`FrameBuffer` always holds the last few seconds of annotated frames (as
JPEGs, so 10 s costs a few MB instead of hundreds). When an alert fires, its
"before" is already in the buffer; the "after" is collected, then both are
written as one WebM file.
"""

import os
import tempfile
from collections import deque

import cv2
import numpy as np

CLIP_MAX_WIDTH = 640
CLIP_JPEG_QUALITY = 80
# Detection runs at 1-6 FPS; the clip repeats frames up to this rate so it
# plays back in real time however slow or uneven the detection was.
CLIP_FPS = 10.0


def select_frames(
    frames: list[tuple[float, bytes]], start: float, end: float, fps: float = CLIP_FPS
) -> list[tuple[float, bytes]]:
    """One (slot time, frame) per 1/fps step: the newest frame at or before
    that time. Starts at the first frame inside the window (a script that has
    just started has no full "before" yet)."""
    inside = [f for f in frames if start <= f[0] <= end]
    if not inside:
        return []
    out: list[tuple[float, bytes]] = []
    first = inside[0][0]
    i = 0
    for slot in range(int((end - first) * fps + 1e-6) + 1):
        t = first + slot / fps
        while i + 1 < len(inside) and inside[i + 1][0] <= t:
            i += 1
        out.append((t, inside[i][1]))
    return out


def encode_webm(jpegs: list[bytes], fps: float = CLIP_FPS) -> bytes | None:
    """VP8/WebM: plays in every current browser, and OpenCV's bundled FFmpeg
    can encode it (its H.264 encoder needs a separate DLL)."""
    if not jpegs:
        return None
    first = cv2.imdecode(np.frombuffer(jpegs[0], np.uint8), cv2.IMREAD_COLOR)
    # VP8 needs even dimensions.
    width, height = first.shape[1] // 2 * 2, first.shape[0] // 2 * 2
    fd, path = tempfile.mkstemp(suffix=".webm")
    os.close(fd)
    try:
        writer = cv2.VideoWriter(path, cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"VP80"), fps, (width, height))
        if not writer.isOpened():
            return None
        previous, frame = None, first
        for jpeg in jpegs:
            if jpeg is not previous:  # a repeated frame is decoded once
                frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                if frame.shape[:2] != (height, width):
                    frame = cv2.resize(frame, (width, height))
                previous = jpeg
            writer.write(frame)
        writer.release()
        with open(path, "rb") as f:
            return f.read() or None
    finally:
        os.unlink(path)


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
