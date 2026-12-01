import os
import time
from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.ai.prototypes import backend_client, evidence_clip
from app.ai.prototypes.backend_client import BackendClient
from app.ai.prototypes.evidence_clip import ClipWriter, FrameBuffer
from app.db.session import SessionLocal
from app.models import AlertClip, AlertImage
from app.services import media_store, retention
from tests.conftest import AI_SERVICE, auth, jpeg_bytes


def clip_bytes(seconds: float = 2.0) -> bytes:
    return video_bytes([jpeg_bytes()] * int(seconds * 10))


def video_bytes(jpegs: list[bytes]) -> bytes:
    writer = ClipWriter(fps=10)
    for i, jpeg in enumerate(jpegs):
        writer.add(i / 10, jpeg)
    video = writer.finish(len(jpegs) / 10)
    assert video is not None
    return video[0]


def gray(level: int) -> bytes:
    return cv2.imencode(".jpg", np.full((240, 320, 3), level, dtype=np.uint8))[1].tobytes()


def levels(data: bytes, path) -> list[float]:
    """Mean brightness of every frame."""
    path.write_bytes(data)
    cap, out = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG), []
    while (got := cap.read())[0]:
        out.append(float(got[1].mean()))
    cap.release()
    return out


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
        files={"file": ("clip.webm", data if data is not None else clip_bytes(), "video/webm")},
        data={"event_seconds": event_seconds},
        headers=auth(token),
    )


# ---- Cutting the clip -------------------------------------------------------


def test_buffer_keeps_only_the_last_seconds() -> None:
    buffer = FrameBuffer(seconds=10)
    for t in range(30):
        buffer.add(float(t), str(t).encode())
    assert [t for t, _ in buffer.between(0, 100)] == [float(t) for t in range(19, 30)]


@pytest.mark.parametrize("encoder", range(len(evidence_clip.ENCODERS)))
def test_clip_plays_in_real_time(tmp_path, monkeypatch: pytest.MonkeyPatch, encoder: int) -> None:
    """Uneven detection (0.5 s apart, then a 2 s pause) becomes a 10 FPS video."""
    api, codec, ext = evidence_clip.ENCODERS[encoder]
    monkeypatch.setattr(evidence_clip, "ENCODERS", ((api, codec, ext),))
    writer = ClipWriter(fps=10)
    for at, level in ((100.0, 20), (100.5, 80), (101.0, 140), (103.0, 230)):
        writer.add(at, gray(level))
    video = writer.finish(103.5)
    if video is None and encoder == 0:
        pytest.skip("no Media Foundation on this computer")
    data, got_ext = video
    assert got_ext == ext
    frames = levels(data, tmp_path / f"clip{ext}")
    assert len(frames) == 35
    for slot, expected in ((2, 20), (7, 80), (12, 140), (28, 140), (33, 230)):
        assert abs(frames[slot] - expected) < 25, (slot, frames[slot])


def test_encoding_is_much_faster_than_the_video() -> None:
    """The bug this replaced: moving, noisy video took longer to encode than to
    record, so videos were still queued when monitoring stopped."""
    if not _has_h264():
        pytest.skip("no Media Foundation on this computer")
    rng = np.random.default_rng(1)
    jpegs = []
    for i in range(50):
        noise = rng.integers(0, 60, (480, 640, 3), dtype=np.uint8)
        noise[:, i * 10 : i * 10 + 100] += 120
        jpegs.append(cv2.imencode(".jpg", noise)[1].tobytes())
    start = time.monotonic()
    video_bytes(jpegs)
    assert time.monotonic() - start < 4.0  # 5 s of video


def _has_h264() -> bool:
    writer = ClipWriter()
    writer.add(0.0, jpeg_bytes())
    video = writer.finish(0.2)
    return video is not None and video[1] == ".mp4"


def test_a_single_frame_is_a_video_and_none_is_not() -> None:
    writer = ClipWriter()
    writer.add(5.0, jpeg_bytes())
    assert writer.finish(5.0) is not None
    assert ClipWriter().finish(5.0) is None


# ---- One activity = one alert + one video ----------------------------------------


@pytest.fixture
def script(client: TestClient, ai_service_token: str, seeded: dict[str, int], monkeypatch: pytest.MonkeyPatch):
    """The real BackendClient, with its HTTP calls routed into the test app."""

    class Session:
        def request(self, method, url, timeout=None, **kw):
            return client.request(method, url.removeprefix("http://test"), **kw)

    monkeypatch.setattr(backend_client.requests, "Session", Session)
    monkeypatch.setattr(BackendClient, "_login", lambda self: ai_service_token)

    def make(**kw) -> BackendClient:
        options = {"clip_before": 1.0, "clip_after": 0.5, "activity_gap": 1.5} | kw
        return BackendClient("http://test", AI_SERVICE[0], "x", seeded["camera_id"], "t", stream_fps=0, **options)

    return make


def play(c: BackendClient, seconds: float, actions: dict[float, object], keep: tuple[float, float] = (0, 0)) -> None:
    start, left = time.monotonic(), dict(actions)
    while (t := time.monotonic() - start) < seconds:
        c.publish_frame(np.full((240, 320, 3), int(t * 20), dtype=np.uint8))
        for at in [a for a in left if t >= a]:
            c.post_alert(*left.pop(at))
        if keep[0] < t < keep[1]:
            c.keep_activity("LOITERING")
        time.sleep(0.05)


def test_detections_close_together_are_one_alert_with_one_video(
    client: TestClient, ai_service_token: str, script
) -> None:
    c = script()
    moved, covered = ("TAMPER_MOVED", "medium", "moved"), ("TAMPER_COVERED", "high", "covered")
    # Moved twice (the repeat isn't listed), covered, then 1.2 s of quiet, moved; then over.
    play(c, 7.0, {1.5: moved, 1.7: moved, 2.0: covered, 3.2: ("TAMPER_DEFOCUSED", "high", "blurred")})
    alerts = client.get("/alerts", headers=auth(ai_service_token)).json()
    c.close()
    assert len(alerts) == 1
    alert = alerts[0]
    assert (alert["alert_type"], alert["priority"], alert["message"]) == ("TAMPER_COVERED", "high", "covered")
    assert [e["alert_type"] for e in alert["events"]] == ["TAMPER_MOVED", "TAMPER_COVERED", "TAMPER_DEFOCUSED"]
    assert 1.5 <= alert["events"][2]["at_seconds"] <= 1.9
    assert alert["ongoing"] is False and alert["ended_at"] is not None
    clip = alert["clip"]
    # 1 s before + 1.7 s of activity + 0.5 s after (not the 1.5 s that were waited).
    assert 2.8 <= clip["duration_seconds"] <= 3.6
    assert 0.8 <= clip["event_seconds"] <= 1.1
    assert len(clip["events"]) == 3


def test_different_kinds_of_events_are_separate_alerts(client: TestClient, ai_service_token: str, script) -> None:
    c = script()
    loitering, fall = ("LOITERING", "high", "here"), ("FALL_DETECTED", "high", "fell")
    play(c, 6.0, {1.2: ("ROI_ENTRY", "medium", "in"), 1.8: loitering, 2.2: fall})
    c.close()
    alerts = client.get("/alerts", headers=auth(ai_service_token)).json()
    # Entering and staying are one story; the fall during it is its own alert and video.
    assert [a["alert_type"] for a in alerts] == ["FALL_DETECTED", "LOITERING"]
    assert [len(a["events"]) for a in alerts] == [1, 2]
    assert all(a["clip"] for a in alerts)
    assert alerts[0]["clip"]["event_seconds"] >= 0.8
    assert alerts[1]["clip"]["duration_seconds"] > alerts[0]["clip"]["duration_seconds"]


def test_two_blocked_people_are_two_alerts(client: TestClient, ai_service_token: str, script) -> None:
    c = script()
    for person_id in (1, 2, 1):
        c.post_alert("BLOCKED_PERSON", "high", f"Blocked {person_id}", subject=person_id)
    c.close()
    assert len(client.get("/alerts", headers=auth(ai_service_token)).json()) == 2


def test_long_stay_continues_as_its_most_serious_type(client: TestClient, ai_service_token: str, script) -> None:
    c = script(max_video=2.0)
    actions = {0.5: ("ROI_ENTRY", "medium", "in"), 1.0: ("LOITERING", "high", "stays")}
    play(c, 4.5, actions, keep=(0.5, 3.5))
    c.close()
    newest = client.get("/alerts", headers=auth(ai_service_token)).json()[0]
    assert (newest["alert_type"], newest["message"]) == ("LOITERING", "Still going on: stays")


def test_activity_after_a_pause_is_a_new_alert(client: TestClient, ai_service_token: str, script) -> None:
    c = script(activity_gap=0.6)
    play(c, 4.0, {1.0: ("CROWD", "medium", "a"), 2.5: ("CROWD", "medium", "a")})
    c.close()
    alerts = client.get("/alerts", headers=auth(ai_service_token)).json()
    assert len(alerts) == 2
    assert all(a["clip"] for a in alerts)


def test_video_lasts_as_long_as_the_activity(client: TestClient, ai_service_token: str, script) -> None:
    c = script(activity_gap=0.6)
    play(c, 5.5, {1.2: ("LOITERING", "high", "here")}, keep=(1.2, 4.2))
    c.close()
    alerts = client.get("/alerts", headers=auth(ai_service_token)).json()
    assert len(alerts) == 1
    assert 4.0 <= alerts[0]["clip"]["duration_seconds"] <= 5.0
    lasted = [datetime.fromisoformat(alerts[0][k]) for k in ("triggered_at", "ended_at")]
    assert 2.6 <= (lasted[1] - lasted[0]).total_seconds() <= 3.2


def test_very_long_activity_continues_in_a_new_alert(client: TestClient, ai_service_token: str, script) -> None:
    c = script(max_video=2.0)
    play(c, 5.0, {0.5: ("LOITERING", "high", "here")}, keep=(0.5, 4.0))
    c.close()
    messages = [a["message"] for a in client.get("/alerts", headers=auth(ai_service_token)).json()]
    assert messages == ["Still going on: here", "here"]


def test_closing_mid_activity_saves_its_video(client: TestClient, ai_service_token: str, script) -> None:
    c = script(clip_after=5.0, activity_gap=10.0)
    play(c, 2.0, {1.0: ("CROWD", "medium", "a")})
    c.close()
    alert = client.get("/alerts", headers=auth(ai_service_token)).json()[0]
    assert alert["ongoing"] is False
    assert 1.5 <= alert["clip"]["duration_seconds"] <= 2.2


def test_alerts_without_evidence_stay_separate(client: TestClient, ai_service_token: str, script) -> None:
    c = script()
    c.post_alert("CROWD", "medium", "a")
    c.post_alert("CAMERA_OFFLINE", "high", "gone", evidence=False)
    c.close()
    alerts = client.get("/alerts", headers=auth(ai_service_token)).json()
    assert [a["alert_type"] for a in alerts] == ["CAMERA_OFFLINE", "CROWD"]
    assert alerts[0]["events"] is None and alerts[0]["ongoing"] is False


def test_asked_to_stop_the_script_saves_the_video_and_exits(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    done = []
    monkeypatch.setattr(backend_client.os, "_exit", done.append)

    class Client:
        def close(self) -> None:
            done.append("closed")

    stop = tmp_path / "stop"
    stop.touch()
    backend_client._exit_when_asked(Client(), str(stop))
    assert done == ["closed", 0]


def _event(client: TestClient, token: str, alert_id: int, priority: str = "high", **kw):
    body = {"alert_type": "FALL_DETECTED", "priority": priority, "message": "fell", "at_seconds": 4.2} | kw
    return client.post(f"/alerts/{alert_id}/events", json=body, headers=auth(token))


def test_event_rules(client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]) -> None:
    body = {"camera_id": seeded["camera_id"], "alert_type": "ROI_ENTRY", "message": "in", "ongoing": True}
    alert_id = client.post("/alerts", json=body, headers=auth(ai_service_token)).json()["id"]
    h = auth(operator_token)
    client.patch(f"/alerts/{alert_id}/review", json={"review_status": "false_alarm"}, headers=h)
    # Less or equally serious: listed, but the alert and its review stay.
    same = _event(client, ai_service_token, alert_id, "medium").json()
    assert (same["alert_type"], same["review_status"], len(same["events"])) == ("ROI_ENTRY", "false_alarm", 2)
    with client.websocket_connect(f"/ws/alerts?token={operator_token}") as ws:
        worse = _event(client, ai_service_token, alert_id).json()
        msg = ws.receive_json()
    assert (worse["alert_type"], worse["priority"], worse["review_status"]) == ("FALL_DETECTED", "high", None)
    assert msg["type"] == "alert_update" and msg["alert"]["id"] == alert_id

    assert _event(client, operator_token, alert_id).status_code == 403
    assert _event(client, ai_service_token, 9999).status_code == 404
    assert _event(client, ai_service_token, alert_id, at_seconds=-1).status_code == 422
    end = f"/alerts/{alert_id}/end"
    assert client.post(end, json={"duration_seconds": 5}, headers=h).status_code == 403
    assert client.post(end, json={"duration_seconds": -5}, headers=auth(ai_service_token)).status_code == 422
    assert client.post(end, json={"duration_seconds": 5}, headers=auth(ai_service_token)).json()["ongoing"] is False


def test_stopping_monitoring_ends_an_abandoned_alert(
    client: TestClient, admin_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    cam = seeded["camera_id"]
    body = {"camera_id": cam, "alert_type": "ROI_ENTRY", "message": "in", "ongoing": True}
    alert_id = client.post("/alerts", json=body, headers=auth(ai_service_token)).json()["id"]
    client.delete(f"/cameras/{cam}/runner", headers=auth(admin_token))
    alert = client.get(f"/alerts/{alert_id}", headers=auth(admin_token)).json()
    assert alert["ongoing"] is False and alert["ended_at"] is not None


# ---- API ---------------------------------------------------------------------


def test_upload_list_and_play_clip(
    client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]
) -> None:
    alert_id = _alert(client, ai_service_token, seeded["camera_id"])
    assert client.get(f"/alerts/{alert_id}", headers=auth(operator_token)).json()["clip"] is None
    video = clip_bytes(2.0)
    created = _upload(client, ai_service_token, alert_id, video)
    assert created.status_code == 201, created.text
    assert created.json()["duration_seconds"] == 2.0
    assert created.json()["event_seconds"] == 1.0

    listed = client.get("/alerts", headers=auth(operator_token)).json()
    assert listed[0]["clip"]["alert_id"] == alert_id
    file = client.get(f"/alerts/{alert_id}/clip", headers=auth(operator_token))
    assert file.headers["content-type"] in ("video/mp4", "video/webm")
    assert file.content == video
    poster = client.get(f"/alerts/{alert_id}/clip/poster", headers=auth(operator_token))
    assert poster.headers["content-type"] == "image/jpeg"
    assert poster.content.startswith(b"\xff\xd8")


def test_poster_is_the_frame_of_the_event(client: TestClient, ai_service_token: str, seeded: dict[str, int]) -> None:
    video = video_bytes([gray(20)] * 10 + [gray(220)] * 10)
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
    video = clip_bytes(0.5)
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

    orphan = media_store.save("clips", clip_bytes(0.5))
    stale = time.time() - retention.ORPHAN_GRACE_SECONDS - 60
    for name in (orphan, keep_files[0]):  # an old file that still has its row is not an orphan
        os.utime(media_store.media_root() / "clips" / name, (stale, stale))
    fresh_orphan = media_store.save("clips", clip_bytes(0.5))  # within the grace period: kept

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
