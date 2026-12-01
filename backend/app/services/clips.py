"""Validate an uploaded evidence clip and cut its poster frame."""

import os
import tempfile
from dataclasses import dataclass

import cv2
import numpy as np
from fastapi import HTTPException, UploadFile, status

MAX_CLIP_BYTES = 200 * 1024 * 1024
MAX_CLIP_SECONDS = 360.0
# Every WebM (Matroska) file starts with this EBML header.
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


def extension(data: bytes) -> str | None:
    if data.startswith(WEBM_MAGIC):
        return "webm"
    # MP4: the first box is "ftyp".
    return "mp4" if data[4:8] == b"ftyp" else None


@dataclass
class ClipInfo:
    duration_seconds: float
    poster: np.ndarray


def _bad(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def read_upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_CLIP_BYTES + 1)
    if len(data) > MAX_CLIP_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Clip is larger than {MAX_CLIP_BYTES // (1024 * 1024)} MB",
        )
    if extension(data) is None:
        raise _bad("File is not an MP4 or WebM video")
    return data


def inspect(data: bytes, event_seconds: float) -> ClipInfo:
    """Decode the clip (rejecting anything that isn't really a video) and
    return its length plus the frame at the moment of the event."""
    fd, path = tempfile.mkstemp(suffix=f".{extension(data)}")
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(data)
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
        try:
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not cap.isOpened() or not 0 < fps <= 120:
                raise _bad("Video could not be read")
            poster, frames, target = None, 0, int(event_seconds * fps)
            while True:
                if not cap.grab():
                    break
                # Only the frames up to the event are needed as pictures.
                if frames <= target:
                    ok, frame = cap.retrieve()
                    if ok:
                        poster = frame
                frames += 1
                if frames / fps > MAX_CLIP_SECONDS:
                    raise _bad(f"Clip is longer than {MAX_CLIP_SECONDS:.0f} seconds")
        finally:
            cap.release()
    finally:
        os.unlink(path)
    if poster is None:
        raise _bad("Video has no frames")
    return ClipInfo(duration_seconds=round(frames / fps, 2), poster=poster)
