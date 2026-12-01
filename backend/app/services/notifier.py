"""Optional phone notifications through a Telegram bot.

Off unless TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set in .env. Alerts of
at least TELEGRAM_MIN_PRIORITY (default "high") are sent as text; with
TELEGRAM_SEND_PHOTO=true the frame of the event follows once its clip is in.
Photos are off by default because they leave this computer.

The bot token is part of every Telegram URL, so errors are logged by type
only, never with the URL.
"""

import logging
import os
from pathlib import Path

import requests

logger = logging.getLogger("universe.notifier")

TIMEOUT_SECONDS = 10
PRIORITIES = {"low": 0, "medium": 1, "high": 2}


def _config() -> tuple[str, str] | None:
    # Read on every call (not at import), so tests can change it.
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat) if token and chat else None


def min_priority() -> str:
    value = os.getenv("TELEGRAM_MIN_PRIORITY", "high").strip().lower()
    return value if value in PRIORITIES else "high"


def sends_photos() -> bool:
    return os.getenv("TELEGRAM_SEND_PHOTO", "false").strip().lower() in ("1", "true", "yes")


def is_configured() -> bool:
    return _config() is not None


def wants(priority: str) -> bool:
    return is_configured() and PRIORITIES.get(priority, 0) >= PRIORITIES[min_priority()]


def _post(method: str, data: dict, files: dict | None = None) -> bool:
    config = _config()
    if config is None:
        return False
    token, chat = config
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/{method}",
            data={"chat_id": chat, **data},
            files=files,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("Telegram %s failed: %s", method, type(exc).__name__)
        return False
    if not resp.ok:
        logger.warning("Telegram %s was rejected: HTTP %s", method, resp.status_code)
    return resp.ok


def send_text(text: str) -> bool:
    return _post("sendMessage", {"text": text})


def alert_text(alert_type: str, priority: str, message: str, camera: str, when: str) -> str:
    return f"UniVerse {priority.upper()} alert: {alert_type}\n{message}\nCamera: {camera}\nTime: {when}"


def send_photo(path: Path, caption: str) -> bool:
    with open(path, "rb") as f:
        return _post("sendPhoto", {"caption": caption}, files={"photo": ("alert.jpg", f, "image/jpeg")})
