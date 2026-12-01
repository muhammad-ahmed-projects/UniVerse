"""On-disk storage for evidence clips/images and registered-face thumbnails.

Files live under MEDIA_DIR (env, default backend/media/, gitignored):
    evidence/  -- JPEGs: clip posters (AlertClip.poster_name) and older alerts' snapshots
    clips/     -- alert evidence videos, MP4 or WebM (AlertClip.file_name)
    faces/     -- cropped face thumbnails (FaceEmbedding.image_file)

File names are always generated here (random hex + extension), never taken
from the client, and every lookup re-checks that pattern, so a stored
name can't be used for path traversal.
"""

import os
import re
import uuid
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

Kind = Literal["evidence", "faces", "clips"]

_DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "media"
_NAME_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|webm|mp4)$")


def media_root() -> Path:
    # Read on every call (not at import) so tests can point it at a temp dir.
    return Path(os.getenv("MEDIA_DIR") or _DEFAULT_ROOT)


def _dir(kind: Kind) -> Path:
    path = media_root() / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def save(kind: Kind, data: bytes, ext: Literal["jpg", "webm", "mp4"] = "jpg") -> str:
    name = f"{uuid.uuid4().hex}.{ext}"
    (_dir(kind) / name).write_bytes(data)
    return name


def path_for(kind: Kind, name: str) -> Path | None:
    """Absolute path of a stored file, or None if the name is invalid or the file is gone."""
    if not _NAME_PATTERN.match(name):
        return None
    path = _dir(kind) / name
    return path if path.is_file() else None


def delete(kind: Kind, name: str | None) -> None:
    if name and _NAME_PATTERN.match(name):
        (_dir(kind) / name).unlink(missing_ok=True)


def list_files(kind: Kind) -> list[Path]:
    return [p for p in _dir(kind).iterdir() if p.is_file() and _NAME_PATTERN.match(p.name)]
