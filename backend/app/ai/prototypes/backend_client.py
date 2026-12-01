"""Shared HTTP client so the AI scripts can read camera_settings, report
camera status, write real alerts, stream live frames, and attach evidence
video clips through the running FastAPI backend.

Goes through the real REST API (not a direct DB connection) so camera_id
validation, priority validation, and the WebSocket broadcast on new alerts
all happen exactly as they do for any other API client.

Network work that happens every frame (live view) or after an alert
(evidence clips, face sightings) runs on background threads, so a
slow or unreachable backend never stalls the detection loop.

Credentials: pass --api-username/--api-password, or set the
UNIVERSE_API_USERNAME / UNIVERSE_API_PASSWORD env vars (the seed script's
`ai_service` account). No default credentials are hardcoded here.
"""

import argparse
import logging
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import cv2
import numpy as np
import requests
from dotenv import load_dotenv

from app.ai.prototypes.evidence_clip import (
    CLIP_JPEG_QUALITY,
    CLIP_MAX_WIDTH,
    ClipWriter,
    FrameBuffer,
)

load_dotenv()
logger = logging.getLogger("universe.backend_client")

# Live view is downscaled: it's for a dashboard tile, not a recording.
STREAM_MAX_WIDTH = 640
STREAM_JPEG_QUALITY = 70
# After a 409 (another script owns this camera's live view), wait before retrying.
STREAM_CONFLICT_BACKOFF_SECONDS = 2.0
# Frames per second kept for evidence clips (detection is usually slower than this).
BUFFER_MAX_FPS = 10.0
CLIP_UPLOAD_TIMEOUT_SECONDS = 120.0
# The same detection again within this time isn't listed twice in the activity's timeline.
REPEAT_SECONDS = 5.0
# Set by the API for scripts it starts: when this file appears, finish the video and exit.
STOP_FILE_ENV = "UNIVERSE_STOP_FILE"
# While frames flow, refresh the camera's "online" status and last_seen_at this often.
HEARTBEAT_SECONDS = 10.0


# Alert types that are one story: they share an activity. Every other type is its
# own, so a different kind of danger always gets its own alert and notification.
_STORIES = {
    "ROI_ENTRY": "restricted area",
    "LOITERING": "restricted area",
    "TAMPER_COVERED": "tampering",
    "TAMPER_MOVED": "tampering",
    "TAMPER_DEFOCUSED": "tampering",
}
_PRIORITY_RANK = {"low": 0, "medium": 1, "high": 2}

# (story or alert type, subject)
_Group = tuple[str, str]


def _group(alert_type: str, subject: object) -> _Group:
    return _STORIES.get(alert_type, alert_type), "" if subject is None else str(subject)


def encode_jpeg(frame: np.ndarray, max_width: int, quality: int) -> bytes | None:
    height, width = frame.shape[:2]
    if width > max_width:
        frame = cv2.resize(frame, (max_width, int(height * max_width / width)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else None


@dataclass
class _Activity:
    """Detections of one group without a long enough pause in between: one alert,
    one video. Times are time.monotonic(). `writer` belongs to the media thread."""

    alert: dict
    subject: object
    alert_type: str  # of its most serious detection, like the alert's
    priority: str
    message: str
    started_at: float
    last_at: float
    recorded_to: float
    sent: dict[tuple[str, str], float] = field(default_factory=dict)
    writer: ClipWriter = field(default_factory=ClipWriter)


class BackendClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        camera_id: int,
        source_name: str,
        stream_fps: float = 5.0,
        stream_priority: int = 1,
        clip_before: float = 5.0,
        clip_after: float = 5.0,
        activity_gap: float = 10.0,
        max_video: float = 300.0,
        timeout: float = 5.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.camera_id = camera_id
        self.source_name = source_name
        self.stream_fps = stream_fps
        self.stream_priority = stream_priority
        self.clip_before = clip_before
        self.clip_after = clip_after
        self.activity_gap = max(activity_gap, clip_after)
        self.max_video = max_video
        self._username = username
        self._password = password
        # requests.Session isn't thread-safe: one per thread.
        self._session = requests.Session()
        self._worker_session = requests.Session()
        self._clip_session = requests.Session()
        self._token = self._login()

        self._cond = threading.Condition()
        self._latest_frame: np.ndarray | None = None
        self._latest_seq = 0
        self._activities: dict[_Group, _Activity] = {}
        # An activity that reached max_video, and when: if it goes on, it gets a new alert.
        self._cut: dict[_Group, tuple[_Activity, float]] = {}
        self._media: queue.SimpleQueue[Callable[[], None] | None] = queue.SimpleQueue()
        self._tasks: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._stopping = False
        self._last_warning: dict[str, float] = {}
        self._worker = threading.Thread(target=self._run_worker, name="universe-media", daemon=True)
        self._worker.start()
        # Its own thread: the live view's uploads would leave gaps in the recording.
        self._recorder = threading.Thread(target=self._run_recorder, name="universe-clips", daemon=True)
        self._recorder.start()

    # ---- HTTP -------------------------------------------------------------

    def _login(self) -> str:
        # Plain requests.post, not a session: either thread may need to re-login.
        resp = requests.post(
            f"{self.base_url}/auth/login",
            data={"username": self._username, "password": self._password},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["access_token"]

    def _send(
        self, method: str, path: str, session: requests.Session | None = None, **kwargs: Any
    ) -> requests.Response:
        """Authenticated request. JWTs expire (8h), and these scripts are meant
        to run unattended for longer than that, so a 401 triggers one re-login
        and retry instead of failing every call from then on.
        """
        session = session or self._session
        url = f"{self.base_url}{path}"
        headers = kwargs.pop("headers", {})
        kwargs.setdefault("timeout", self.timeout)
        resp = session.request(method, url, headers={**headers, **self._headers()}, **kwargs)
        if resp.status_code == 401:
            self._token = self._login()
            resp = session.request(method, url, headers={**headers, **self._headers()}, **kwargs)
        return resp

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = self._send(method, path, **kwargs)
        resp.raise_for_status()
        return resp.json()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def _warn(self, key: str, message: str, *args: Any) -> None:
        """Log a warning at most every 30s per key, so a down backend doesn't flood the console."""
        now = time.monotonic()
        if now - self._last_warning.get(key, float("-inf")) >= 30:
            self._last_warning[key] = now
            logger.warning(message, *args)

    # ---- Calls made from the detection loop -------------------------------

    def get_camera_settings(self) -> dict:
        # Called once at startup; let failures propagate so a misconfigured
        # camera_id or backend URL stops the script immediately.
        return self._request("GET", f"/cameras/{self.camera_id}/settings")

    def get_face_embeddings(self) -> list[dict]:
        resp = self._send("GET", "/face-embeddings")
        if resp.status_code == 403:
            raise PermissionError(
                f"user '{self._username}' may not read face embeddings: run face recognition with the "
                "ai_service account (UNIVERSE_API_USERNAME=ai_service in backend/.env) or an admin account"
            )
        resp.raise_for_status()
        return resp.json()

    def heartbeat(self, status: str) -> dict | None:
        try:
            return self._request("POST", f"/cameras/{self.camera_id}/heartbeat", json={"status": status})
        except requests.RequestException as exc:
            self._warn("heartbeat", "heartbeat for camera %s failed: %s", self.camera_id, exc)
            return None

    def post_alert(
        self,
        alert_type: str,
        priority: str,
        message: str,
        extra_data: dict | None = None,
        evidence: bool = True,
        subject: object = None,
    ) -> dict | None:
        """Report a detection. With evidence=True it belongs to an activity: the
        first detection raises the alert, later ones are added to that alert until
        nothing has been detected for `activity_gap` seconds. Then one video, from
        `clip_before` seconds before the activity to `clip_after` seconds after it,
        is attached to the alert. Different kinds of events (and different
        `subject`s, e.g. two blocked people) are separate activities.
        """
        recorded = evidence and self.clip_before + self.clip_after > 0
        event_at = time.monotonic()
        group = _group(alert_type, subject)
        if recorded:
            with self._cond:
                if self._stopping:
                    return None
                activity = self._activities.get(group)
                if activity is not None:
                    activity.last_at = event_at
                    self._add_to_activity(activity, event_at, alert_type, priority, message)
                    return activity.alert
        # Mid-loop call: a backend restart or network blip must not kill the
        # detection loop, so log and carry on (the console print still records it).
        try:
            alert = self._request(
                "POST",
                "/alerts",
                json={
                    "camera_id": self.camera_id,
                    "alert_type": alert_type,
                    "priority": priority,
                    "message": message,
                    "extra_data": extra_data,
                    "ongoing": recorded,
                },
            )
        except requests.RequestException as exc:
            logger.warning("posting %s alert for camera %s failed: %s", alert_type, self.camera_id, exc)
            return None
        if recorded:
            with self._cond:
                self._cut.pop(group, None)
                self._activities[group] = _Activity(
                    alert=alert,
                    subject=subject,
                    alert_type=alert_type,
                    priority=priority,
                    message=message,
                    started_at=event_at,
                    last_at=event_at,
                    recorded_to=event_at - self.clip_before,
                    sent={(alert_type, message): event_at},
                )
        return alert

    def _add_to_activity(self, activity: _Activity, at: float, alert_type: str, priority: str, message: str) -> None:
        """Queue a timeline entry. Called with the lock held."""
        key = (alert_type, message)
        if at - activity.sent.get(key, float("-inf")) < REPEAT_SECONDS:
            return
        activity.sent[key] = at
        if _PRIORITY_RANK[priority] > _PRIORITY_RANK[activity.priority]:
            activity.alert_type, activity.priority, activity.message = alert_type, priority, message
        path = f"/alerts/{activity.alert['id']}/events"
        body = {
            "alert_type": alert_type,
            "priority": priority,
            "message": message,
            "at_seconds": round(at - activity.started_at, 1),
        }
        self._media.put(partial(self._post_media, path, body))

    def keep_activity(self, alert_type: str, subject: object = None) -> None:
        """Call every frame while what was detected is still going on (e.g. someone
        is still in the restricted area), so the activity's video keeps recording."""
        now = time.monotonic()
        group = _group(alert_type, subject)
        with self._cond:
            if group in self._activities:
                self._activities[group].last_at = now
                return
            if group not in self._cut or self._stopping:
                return
            activity, cut_at = self._cut.pop(group)
        if now - cut_at < self.activity_gap:
            message = activity.message.removeprefix("Still going on: ")
            self.post_alert(
                activity.alert_type, activity.priority, f"Still going on: {message}", subject=activity.subject
            )

    def publish_frame(self, frame: np.ndarray) -> None:
        """Hand the latest annotated frame to the worker threads (live view + clips).
        Cheap: stores a reference, no copy or encoding on the caller's thread.
        Pass a frame you won't draw on afterwards."""
        with self._cond:
            self._latest_frame = frame
            self._latest_seq += 1
            self._cond.notify_all()

    def report_sighting(self, person_id: int, similarity: float) -> None:
        def task() -> None:
            resp = self._send(
                "POST",
                f"/people/{person_id}/sightings",
                session=self._worker_session,
                json={"camera_id": self.camera_id, "similarity": round(min(max(similarity, 0.0), 1.0), 4)},
            )
            resp.raise_for_status()

        self._tasks.put(task)
        with self._cond:
            self._cond.notify()

    def close(self) -> None:
        """Upload the running activity's video as recorded so far, then stop the threads."""
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        self._recorder.join(timeout=CLIP_UPLOAD_TIMEOUT_SECONDS + 10)
        self._worker.join(timeout=10)

    # ---- Background worker ------------------------------------------------

    def _run_recorder(self) -> None:
        # Frames after the last detection wait in the buffer until either the activity
        # goes on (they belong in the video) or it ends (only `clip_after` of them do).
        buffer = FrameBuffer(self.clip_before + self.activity_gap + 5.0)
        last_seq, next_frame_at = 0, 0.0
        # Encoding and uploading: not on the recording thread, which must not miss frames.
        media = threading.Thread(target=self._run_media, name="universe-upload", daemon=True)
        media.start()
        while True:
            with self._cond:
                self._cond.wait(timeout=0.05)
                now = time.monotonic()
                frame, seq, stopping = self._latest_frame, self._latest_seq, self._stopping
                current: list[tuple[_Activity, float, bool]] = []  # activity, record until, ended
                for group, activity in list(self._activities.items()):
                    too_long = now - activity.started_at >= self.max_video
                    ended = stopping or too_long or now - activity.last_at >= self.activity_gap
                    if ended:
                        del self._activities[group]
                        if too_long:
                            self._cut[group] = (activity, now)
                    current.append((activity, min(activity.last_at + self.clip_after, now), ended))
            if frame is not None and seq != last_seq and now >= next_frame_at:
                last_seq, next_frame_at = seq, now + 1.0 / BUFFER_MAX_FPS
                jpeg = encode_jpeg(frame, CLIP_MAX_WIDTH, CLIP_JPEG_QUALITY)
                if jpeg is not None:
                    buffer.add(now, jpeg)
            for activity, until, ended in current:
                for at, jpeg in buffer.between(activity.recorded_to, until):
                    activity.recorded_to = at + 1e-6
                    self._media.put(partial(activity.writer.add, at, jpeg))
                if ended:
                    self._media.put(partial(self._finish_activity, activity, until))
            if stopping:
                self._media.put(None)
                media.join(timeout=CLIP_UPLOAD_TIMEOUT_SECONDS)
                return

    def _run_media(self) -> None:
        """Encodes frames and sends timeline entries and videos, in order."""
        while (job := self._media.get()) is not None:
            try:
                job()
            except requests.RequestException as exc:
                self._warn("media", "sending activity data for camera %s failed: %s", self.camera_id, exc)
            except (cv2.error, OSError) as exc:
                self._warn("video", "recording the video for camera %s failed: %s", self.camera_id, exc)

    def _post_media(self, path: str, body: dict) -> None:
        self._send("POST", path, session=self._clip_session, json=body).raise_for_status()

    def _finish_activity(self, activity: _Activity, until: float) -> None:
        alert_id = activity.alert["id"]
        try:
            self._post_media(
                f"/alerts/{alert_id}/end", {"duration_seconds": round(activity.last_at - activity.started_at, 1)}
            )
        except requests.RequestException as exc:
            self._warn("end", "ending alert %s failed: %s", alert_id, exc)
        video = activity.writer.finish(until)
        if video is None:
            self._warn("clip", "no video recorded for alert %s", alert_id)
            return
        data, ext = video
        assert activity.writer.first_at is not None
        resp = self._send(
            "POST",
            f"/alerts/{alert_id}/clip",
            session=self._clip_session,
            files={"file": (f"clip{ext}", data, f"video/{ext[1:]}")},
            data={"event_seconds": round(max(activity.started_at - activity.writer.first_at, 0.0), 2)},
            timeout=CLIP_UPLOAD_TIMEOUT_SECONDS,  # the server decodes the clip to check it
        )
        resp.raise_for_status()
        print(f"Video saved for alert {alert_id}", flush=True)

    def _run_worker(self) -> None:
        last_streamed_seq = 0
        next_stream_at = 0.0
        # Frames arriving means the camera works: every script (not only
        # camera_health) keeps its status "online" while it reads frames.
        last_heartbeat = float("-inf")
        heartbeat_seq = 0
        while True:
            with self._cond:
                self._cond.wait(timeout=0.05)
                now = time.monotonic()
                frame, seq = self._latest_frame, self._latest_seq
                done = self._stopping and self._tasks.empty()

            while not self._tasks.empty():
                try:
                    self._tasks.get_nowait()()
                except requests.RequestException as exc:
                    self._warn("task", "background request failed: %s", exc)

            if (
                not self._stopping
                and self.stream_fps > 0
                and frame is not None
                and seq != last_streamed_seq
                and now >= next_stream_at
            ):
                last_streamed_seq = seq
                next_stream_at = now + 1.0 / self.stream_fps
                if not self._stream_frame(frame):
                    next_stream_at = now + STREAM_CONFLICT_BACKOFF_SECONDS

            if not self._stopping and seq != heartbeat_seq and now - last_heartbeat >= HEARTBEAT_SECONDS:
                heartbeat_seq, last_heartbeat = seq, now
                try:
                    self._send(
                        "POST",
                        f"/cameras/{self.camera_id}/heartbeat",
                        session=self._worker_session,
                        json={"status": "online"},
                    ).raise_for_status()
                except requests.RequestException as exc:
                    self._warn("heartbeat", "heartbeat for camera %s failed: %s", self.camera_id, exc)

            if done:
                return

    def _stream_frame(self, frame: np.ndarray) -> bool:
        jpeg = encode_jpeg(frame, STREAM_MAX_WIDTH, STREAM_JPEG_QUALITY)
        if jpeg is None:
            return True
        try:
            resp = self._send(
                "POST",
                f"/cameras/{self.camera_id}/frame",
                session=self._worker_session,
                params={"source": self.source_name, "priority": self.stream_priority},
                data=jpeg,
                headers={"Content-Type": "image/jpeg"},
            )
        except requests.RequestException as exc:
            self._warn("stream", "live view frame for camera %s failed: %s", self.camera_id, exc)
            return True
        if resp.status_code == 409:
            self._warn("stream-409", "camera %s's live view is coming from another script", self.camera_id)
            return False
        if not resp.ok:
            self._warn(
                "stream", "live view frame for camera %s rejected: %s %s", self.camera_id, resp.status_code, resp.text
            )
        return True


def add_backend_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--camera-id",
        type=int,
        default=None,
        help="If set, read thresholds from camera_settings, write real alerts, and stream to the dashboard",
    )
    # 127.0.0.1, not localhost: on this Windows setup "localhost" resolves to
    # ::1 first, which times out (~2s) before falling back to IPv4.
    parser.add_argument(
        "--api-base", default=os.getenv("UNIVERSE_API_BASE", "http://127.0.0.1:8000"), help="Backend base URL"
    )
    parser.add_argument("--api-username", default=os.getenv("UNIVERSE_API_USERNAME"))
    parser.add_argument("--api-password", default=os.getenv("UNIVERSE_API_PASSWORD"))
    parser.add_argument(
        "--stream-fps", type=float, default=5.0, help="Live-view frames per second sent to the dashboard (0 = off)"
    )
    parser.add_argument("--clip-before", type=float, default=5.0, help="Seconds of video kept from before an activity")
    parser.add_argument(
        "--clip-after", type=float, default=5.0, help="Seconds of video recorded after an activity (both 0 = no clip)"
    )
    parser.add_argument(
        "--activity-gap",
        type=float,
        default=10.0,
        help="Detections less than this many seconds apart are one activity: one alert, one video",
    )
    parser.add_argument(
        "--max-video", type=float, default=300.0, help="Longest video in seconds; a longer activity gets a new alert"
    )


def build_client(args: argparse.Namespace, source_name: str, stream_priority: int = 1) -> BackendClient | None:
    """`source_name` identifies the script in the live view (e.g. "roi_loitering").
    `stream_priority`: detection scripts 1; the health monitor 0, so a detection
    script's annotated frames win the camera's live view."""
    if args.camera_id is None:
        return None
    if not args.api_username or not args.api_password:
        raise SystemExit(
            "--camera-id given but no credentials: pass --api-username/--api-password "
            "or set UNIVERSE_API_USERNAME / UNIVERSE_API_PASSWORD"
        )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    client = BackendClient(
        args.api_base,
        args.api_username,
        args.api_password,
        camera_id=args.camera_id,
        source_name=source_name,
        stream_fps=max(args.stream_fps, 0.0),
        stream_priority=stream_priority,
        clip_before=min(max(args.clip_before, 0.0), 25.0),
        clip_after=min(max(args.clip_after, 0.0), 25.0),
        activity_gap=min(max(args.activity_gap, 1.0), 60.0),
        # The API accepts videos up to 360 s, "before" and "after" included.
        max_video=min(max(args.max_video, 10.0), 300.0),
    )
    stop_file = os.getenv(STOP_FILE_ENV)
    if stop_file:
        threading.Thread(target=_exit_when_asked, args=(client, stop_file), daemon=True).start()
    return client


def _exit_when_asked(client: BackendClient, stop_file: str) -> None:
    """Windows can only kill a process outright, which would lose the running
    activity's video. So the API asks by creating a file, and waits."""
    while not os.path.exists(stop_file):
        time.sleep(0.2)
    client.close()
    sys.stdout.flush()
    os._exit(0)
