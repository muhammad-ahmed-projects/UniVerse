import os
import time
from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.ai.prototypes import backend_client
from app.ai.prototypes.backend_client import BackendClient
from app.ai.prototypes.evidence_clip import FrameBuffer, encode_webm, select_frames
from app.db.session import SessionLocal
from app.models import AlertClip, AlertImage
from app.services import media_store, retention
from tests.conftest import AI_SERVICE, auth, jpeg_bytes


def webm_bytes(seconds: float = 2.0) -> bytes:
    data = encode_webm([jpeg_bytes()] * int(seconds * 10))
    assert data is not None
    return data


def _alert(client: TestClient, token: str, camera_id: int) -> int:
    resp = client.post(
        "/alerts",
        json={"camera_id": camera_id, "alert_type": "LOITERING", "priority": "high", "message": "test"},
        headers=auth(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _upload(client: TestClient, token: str, alert_id: int, data: bytes | None = None, event_seconds: float = 1.0):
    return client.post(
        f"/alerts/{alert_id}/clip",
        files={"file": ("clip.webm", data if data is not None else webm_bytes(), "video/webm")},
        data={"event_seconds": event_seconds},
        headers=auth(token),
    )


# ---- Cutting the clip -------------------------------------------------------


def test_buffer_keeps_only_the_last_seconds() -> None:
    buffer = FrameBuffer(seconds=10)
    for t in range(30):
        buffer.add(float(t), str(t).encode())
    assert [t for t, _ in buffer.between(0, 100)] == [float(t) for t in range(19, 30)]


def test_clip_covers_five_seconds_each_side_in_real_time() -> None:
    # Uneven detection, about 4 FPS, event at t=20.
    frames = [(t / 4 + (0.05 if t % 2 else 0.0), f"{t}".encode()) for t in range(200)]
    slots = select_frames(frames, 15.0, 25.0, fps=10)
    assert len(slots) == 101  # 10 s at 10 FPS
    assert slots[0][0] == 15.0
    assert slots[-1][0] >= 24.99
    for t, jpeg in slots:  # each slot shows the newest frame at that moment
        assert jpeg == max((f for f in frames if 15.0 <= f[0] <= t + 1e-9), key=lambda f: f[0])[1]


def test_clip_of_a_script_that_just_started_begins_at_its_first_frame() -> None:
    slots = select_frames([(19.0, b"a"), (20.0, b"b")], 15.0, 25.0, fps=10)
    assert slots[0] == (19.0, b"a")
    assert slots[-1][1] == b"b"
    assert select_frames([], 15.0, 25.0) == []
    assert encode_webm([]) is None


def test_scripts_client_uploads_a_clip_with_before_and_after(
    client: TestClient, ai_service_token: str, seeded: dict[str, int], monkeypatch
) -> None:
    """The real BackendClient, with its HTTP calls routed into the test app."""

    class Session:
        def request(self, method, url, timeout=None, **kw):
            return client.request(method, url.removeprefix("http://test"), **kw)

    monkeypatch.setattr(backend_client.requests, "Session", Session)
    monkeypatch.setattr(BackendClient, "_login", lambda self: ai_service_token)
    # httpx's responses raise httpx errors; nothing here is expected to fail.
    c = BackendClient(
        "http://test", AI_SERVICE[0], "x", seeded["camera_id"], "t", stream_fps=0, clip_before=1.0, clip_after=1.0
    )
    alert_id = None
    start = time.monotonic()
    while time.monotonic() - start < 4.0:
        t = time.monotonic() - start
        c.publish_frame(np.full((240, 320, 3), int(min(t, 4) * 60), dtype=np.uint8))
        if t > 2.0 and alert_id is None:
            alert_id = c.post_alert("CROWD", "medium", "test")["id"]
        time.sleep(0.1)
    c.close()

    clip = client.get(f"/alerts/{alert_id}", headers=auth(ai_service_token)).json()["clip"]
    assert 1.6 <= clip["duration_seconds"] <= 2.3
    assert 0.7 <= clip["event_seconds"] <= 1.1


# ---- API ---------------------------------------------------------------------


def test_upload_list_and_play_clip(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    assert client.get(f"/alerts/{alert_id}", headers=auth(operator_token)).json()["clip"] is None
    video = webm_bytes(2.0)
    created = _upload(client, ai_service_token, alert_id, video)
    assert created.status_code == 201, created.text
    assert created.json()["duration_seconds"] == 2.0
    assert created.json()["event_seconds"] == 1.0

    listed = client.get("/alerts", headers=auth(operator_token)).json()
    assert listed[0]["clip"]["alert_id"] == alert_id
    file = client.get(f"/alerts/{alert_id}/clip", headers=auth(operator_token))
    assert file.headers["content-type"] == "video/webm"
    assert file.content == video
    poster = client.get(f"/alerts/{alert_id}/clip/poster", headers=auth(operator_token))
    assert poster.headers["content-type"] == "image/jpeg"
    assert poster.content.startswith(b"\xff\xd8")


def test_poster_is_the_frame_of_the_event(client: TestClient, ai_service_token: str, seeded: dict[str, int]) -> None:
    def gray(level: int) -> bytes:
        return cv2.imencode(".jpg", np.full((240, 320, 3), level, dtype=np.uint8))[1].tobytes()

    video = encode_webm([gray(20)] * 10 + [gray(220)] * 10)
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    assert _upload(client, ai_service_token, alert_id, video, event_seconds=1.5).status_code == 201
    data = client.get(f"/alerts/{alert_id}/clip/poster", headers=auth(ai_service_token)).content
    assert cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR).mean() > 180


def test_incident_carries_its_alert_clip(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    cam = seeded["camera_id"]
    alert_id = _alert(client, ai_service_token, cam)
    incident = client.post(
        "/incidents",
        json={"camera_id": cam, "title": "Loitering", "source_alert_id": alert_id},
        headers=auth(operator_token),
    ).json()
    assert incident["clips"] == []
    # A clip that arrives after promotion shows up on the incident too.
    clip_id = _upload(client, ai_service_token, alert_id).json()["id"]
    listed = client.get("/incidents", headers=auth(operator_token)).json()
    assert [c["id"] for c in listed[0]["clips"]] == [clip_id]


def test_clip_upload_validation(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    video = webm_bytes(0.5)
    before = len(media_store.list_files("clips"))
    assert _upload(client, ai_service_token, alert_id, b"").status_code == 422
    assert _upload(client, ai_service_token, alert_id, jpeg_bytes()).status_code == 422
    assert _upload(client, ai_service_token, alert_id, video[:4] + b"not really a video").status_code == 422
    assert _upload(client, ai_service_token, alert_id, video, event_seconds=-1).status_code == 422
    assert _upload(client, ai_service_token, 9999, video).status_code == 404
    assert client.post(f"/alerts/{alert_id}/clip", files={"file": ("a.webm", video)}).status_code == 401
    # Evidence comes from the detection scripts; an operator can't attach any.
    assert _upload(client, operator_token, alert_id, video).status_code == 403
    # Nothing rejected above left a file behind.
    assert len(media_store.list_files("clips")) == before

    assert _upload(client, ai_service_token, alert_id, video).status_code == 201
    assert _upload(client, ai_service_token, alert_id, video).status_code == 409


def test_clip_download_needs_auth_and_a_clip(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    for path in (f"/alerts/{alert_id}/clip", f"/alerts/{alert_id}/clip/poster"):
        assert client.get(path, headers=auth(operator_token)).status_code == 404
        assert client.get(path).status_code == 401


def test_new_clip_is_broadcast(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    with client.websocket_connect(f"/ws/alerts?token={operator_token}") as ws:
        clip_id = _upload(client, ai_service_token, alert_id).json()["id"]
        msg = ws.receive_json()
    assert msg["type"] == "alert_clip"
    assert msg["alert_id"] == alert_id
    assert msg["incident_id"] is None
    assert msg["clip"]["id"] == clip_id


def test_older_alerts_keep_their_images(client: TestClient, operator_token: str, seeded: dict[str, int]) -> None:
    """Snapshots can't be uploaded any more, but the ones already stored are still served."""
    cam = seeded["camera_id"]
    a1, a2 = _alert(client, operator_token, cam), _alert(client, operator_token, cam)
    with SessionLocal() as db:
        image = AlertImage(alert_id=a1, file_name=media_store.save("evidence", jpeg_bytes()))
        db.add(image)
        db.commit()
        image_id, name = image.id, image.file_name
    assert client.get(f"/alerts/{a1}", headers=auth(operator_token)).json()["images"][0]["id"] == image_id
    assert client.get(f"/alerts/{a1}/images/{image_id}", headers=auth(operator_token)).status_code == 200
    assert client.get(f"/alerts/{a2}/images/{image_id}", headers=auth(operator_token)).status_code == 404
    assert client.get(f"/alerts/{a1}/images/{image_id}").status_code == 401
    gone = client.post(f"/alerts/{a1}/images", files={"file": ("a.jpg", jpeg_bytes())}, headers=auth(operator_token))
    assert gone.status_code in (404, 405)
    media_store.delete("evidence", name)


# ---- Retention ----------------------------------------------------------------


def test_retention_purges_expired_clips_and_orphans(
    client: TestClient, ai_service_token: str, seeded: dict[str, int]
) -> None:
    cam = seeded["camera_id"]
    keep, old = _alert(client, ai_service_token, cam), _alert(client, ai_service_token, cam)
    for alert_id in (keep, old):
        assert _upload(client, ai_service_token, alert_id).status_code == 201

    with SessionLocal() as db:
        expired = db.query(AlertClip).filter(AlertClip.alert_id == old).one()
        expired.created_at = datetime.now(UTC) - timedelta(days=31)
        old_files = (expired.file_name, expired.poster_name)
        kept = db.query(AlertClip).filter(AlertClip.alert_id == keep).one()
        keep_files = (kept.file_name, kept.poster_name)
        db.commit()

    orphan = media_store.save("clips", webm_bytes(0.5))
    stale = time.time() - retention.ORPHAN_GRACE_SECONDS - 60
    for name in (orphan, keep_files[0]):  # an old file that still has its row is not an orphan
        os.utime(media_store.media_root() / "clips" / name, (stale, stale))
    fresh_orphan = media_store.save("clips", webm_bytes(0.5))  # within the grace period: kept

    with SessionLocal() as db:
        result = retention.purge(db, days=30)

    assert result == {"expired": 1, "orphans": 1}
    assert media_store.path_for("clips", old_files[0]) is None
    assert media_store.path_for("evidence", old_files[1]) is None
    assert media_store.path_for("clips", orphan) is None
    assert media_store.path_for("clips", keep_files[0]) is not None
    assert media_store.path_for("evidence", keep_files[1]) is not None
    assert media_store.path_for("clips", fresh_orphan) is not None
    assert client.get(f"/alerts/{old}", headers=auth(ai_service_token)).json()["clip"] is None
    for name in (keep_files[0], fresh_orphan):
        media_store.delete("clips", name)


def test_retention_zero_keeps_everything(client: TestClient, ai_service_token: str, seeded: dict[str, int]) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    assert _upload(client, ai_service_token, alert_id).status_code == 201
    with SessionLocal() as db:
        clip = db.query(AlertClip).filter(AlertClip.alert_id == alert_id).one()
        clip.created_at = datetime.now(UTC) - timedelta(days=3650)
        db.commit()
        assert retention.purge(db, days=0)["expired"] == 0
