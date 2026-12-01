"""Watchlist, restricted-area schedule, Telegram notifications, PDF report."""

from datetime import datetime

import numpy as np
import pytest
import requests
from fastapi.testclient import TestClient

from app.ai.prototypes.schedule import is_active
from app.db.session import SessionLocal
from app.models import FaceEmbedding
from app.services import notifier
from tests.conftest import auth
from tests.test_evidence import _upload, webm_bytes

# ---- Watchlist ----------------------------------------------------------------


def test_block_and_unblock(client: TestClient, admin_token: str, operator_token: str, ai_service_token: str) -> None:
    h = auth(admin_token)
    person = client.post("/people", json={"name": "Visitor"}, headers=h).json()
    assert person["is_blocked"] is False
    with SessionLocal() as db:
        db.add(FaceEmbedding(person_id=person["id"], embedding=[1.0, 0.0]))
        db.commit()

    path = f"/people/{person['id']}"
    assert client.patch(path, json={"is_blocked": True}, headers=auth(operator_token)).status_code == 403
    assert client.patch(path, json={}, headers=h).status_code == 422
    assert client.patch("/people/999", json={"is_blocked": True}, headers=h).status_code == 404
    assert client.patch(path, json={"is_blocked": True}, headers=h).json()["is_blocked"] is True
    rows = client.get("/face-embeddings", headers=auth(ai_service_token)).json()
    assert rows[0]["is_blocked"] is True

    assert client.patch(path, json={"is_blocked": False}, headers=h).json()["is_blocked"] is False
    log = client.get("/audit-logs?category=person", headers=h).json()["items"]
    assert [e["action"] for e in log][:2] == ["person.unblock", "person.block"]


def test_recognizer_knows_who_is_blocked() -> None:
    pytest.importorskip("insightface")
    from app.ai.prototypes.face_recognition import UNKNOWN, FaceIndex

    index = FaceIndex.from_backend(
        [
            {"person_id": 1, "name": "A", "is_blocked": False, "embedding": [1.0, 0.0]},
            {"person_id": 2, "name": "B", "is_blocked": True, "embedding": [0.0, 1.0]},
        ]
    )
    assert index.match(np.array([1.0, 0.1]), 0.45).blocked is False
    assert index.match(np.array([0.1, 1.0]), 0.45).blocked is True
    nobody = index.match(np.array([-1.0, -1.0]), 0.45)
    assert (nobody.name, nobody.blocked) == (UNKNOWN, False)


# ---- Schedule -------------------------------------------------------------------

MONDAY = "2026-11-30"


def at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}")


@pytest.mark.parametrize(
    ("now", "start", "end", "days", "expected"),
    [
        (at(MONDAY, "10:00"), "09:00", "17:00", "0", True),
        (at(MONDAY, "17:00"), "09:00", "17:00", "0", False),
        (at(MONDAY, "10:00"), "09:00", "17:00", "1", False),
        # Overnight: Monday's window covers early Tuesday, not early Monday.
        (at(MONDAY, "23:00"), "18:00", "08:00", "0", True),
        (at("2026-12-01", "07:59"), "18:00", "08:00", "0", True),
        (at("2026-12-01", "08:00"), "18:00", "08:00", "0", False),
        (at(MONDAY, "07:00"), "18:00", "08:00", "0", False),
        (at(MONDAY, "07:00"), "18:00", "08:00", "6", True),  # Sunday's window
        (at(MONDAY, "12:00"), "18:00", "08:00", "0123456", False),
        (at(MONDAY, "03:00"), "00:00", "00:00", "0", True),  # all day
    ],
)
def test_schedule(now: datetime, start: str, end: str, days: str, expected: bool) -> None:
    assert is_active(now, True, start, end, days) is expected
    assert is_active(now, False, start, end, days) is True


def test_schedule_settings(client: TestClient, admin_token: str, seeded: dict[str, int]) -> None:
    path, h = f"/cameras/{seeded['camera_id']}/settings", auth(admin_token)
    settings = client.get(path, headers=h).json()
    assert settings["schedule_enabled"] is False
    settings |= {"schedule_enabled": True, "schedule_start": "20:30", "schedule_end": "06:00", "schedule_days": "6655"}
    saved = client.put(path, json=settings, headers=h).json()
    assert (saved["schedule_start"], saved["schedule_days"]) == ("20:30", "56")
    for bad in ({"schedule_start": "25:00"}, {"schedule_end": "8am"}, {"schedule_days": ""}, {"schedule_days": "7"}):
        assert client.put(path, json=settings | bad, headers=h).status_code == 422


# ---- Telegram -------------------------------------------------------------------


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    """Configured bot; calls are recorded, nothing leaves the computer."""
    sent: list[tuple[str, dict]] = []

    class Ok:
        ok = True
        status_code = 200

    def post(url: str, data: dict, files: dict | None, timeout: int) -> Ok:
        sent.append((url.rsplit("/", 1)[1], data))
        return Ok()

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:secret")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setenv("TELEGRAM_MIN_PRIORITY", "high")
    monkeypatch.setenv("TELEGRAM_SEND_PHOTO", "false")
    monkeypatch.setattr(notifier.requests, "post", post)
    return sent


def _alert(client: TestClient, token: str, cam: int, priority: str) -> int:
    body = {"camera_id": cam, "alert_type": "LOITERING", "priority": priority, "message": "hello"}
    resp = client.post("/alerts", json=body, headers=auth(token))
    assert resp.status_code == 201
    return resp.json()["id"]


def test_only_important_alerts_are_sent(
    client: TestClient, ai_service_token: str, seeded: dict[str, int], telegram: list
) -> None:
    _alert(client, ai_service_token, seeded["camera_id"], "medium")
    assert telegram == []
    alert_id = _alert(client, ai_service_token, seeded["camera_id"], "high")
    assert len(telegram) == 1
    method, data = telegram[0]
    assert (method, data["chat_id"]) == ("sendMessage", "42")
    assert "Cam A" in data["text"] and "hello" in data["text"]
    # Photos stay on this computer unless they were switched on.
    assert _upload(client, ai_service_token, alert_id, webm_bytes(0.5), 0.2).status_code == 201
    assert len(telegram) == 1


def test_photo_is_sent_when_switched_on(
    client: TestClient, ai_service_token: str, seeded: dict[str, int], telegram: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEGRAM_SEND_PHOTO", "true")
    alert_id = _alert(client, ai_service_token, seeded["camera_id"], "high")
    assert _upload(client, ai_service_token, alert_id, webm_bytes(0.5), 0.2).status_code == 201
    assert [m for m, _ in telegram] == ["sendMessage", "sendPhoto"]


def test_telegram_failure_never_breaks_an_alert_or_leaks_the_token(
    client: TestClient,
    ai_service_token: str,
    seeded: dict[str, int],
    telegram: list,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def down(url: str, **_kw: object) -> None:
        raise requests.ConnectionError(f"cannot reach {url}")

    monkeypatch.setattr(notifier.requests, "post", down)
    _alert(client, ai_service_token, seeded["camera_id"], "high")
    assert "ConnectionError" in caplog.text
    assert "secret" not in caplog.text


def test_telegram_status_and_test_message(
    client: TestClient, admin_token: str, operator_token: str, telegram: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = auth(admin_token)
    status = client.get("/notifications/telegram", headers=h)
    assert status.json() == {"configured": True, "min_priority": "high", "sends_photos": False}
    assert client.get("/notifications/telegram", headers=auth(operator_token)).status_code == 403
    assert client.post("/notifications/telegram/test", headers=auth(operator_token)).status_code == 403
    assert client.post("/notifications/telegram/test", headers=h).json() == {"sent": True}
    assert telegram[0][0] == "sendMessage"
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert client.get("/notifications/telegram", headers=h).json()["configured"] is False
    assert client.post("/notifications/telegram/test", headers=h).status_code == 400


# ---- PDF report -----------------------------------------------------------------


def test_incident_pdf(client: TestClient, operator_token: str, ai_service_token: str, seeded: dict[str, int]) -> None:
    cam = seeded["camera_id"]
    alert_id = _alert(client, ai_service_token, cam, "medium")
    assert _upload(client, ai_service_token, alert_id, webm_bytes(0.5), 0.2).status_code == 201
    h = auth(operator_token)
    incident = client.post(
        "/incidents",
        # Markup in user text must not break (or inject into) the PDF.
        json={"camera_id": cam, "title": "Break-in <b>& more</para>", "source_alert_id": alert_id},
        headers=h,
    ).json()
    path = f"/incidents/{incident['id']}/report.pdf"
    open_report = client.get(path, headers=h)
    assert open_report.status_code == 200
    assert open_report.headers["content-type"] == "application/pdf"
    assert f"incident-{incident['id']}.pdf" in open_report.headers["content-disposition"]
    assert open_report.content.startswith(b"%PDF")
    assert b"/Image" in open_report.content  # the event's frame

    client.patch(f"/incidents/{incident['id']}/acknowledge", headers=h)
    client.patch(f"/incidents/{incident['id']}/resolve", headers=h)
    assert client.get(path, headers=h).status_code == 200
    assert client.get("/incidents/999/report.pdf", headers=h).status_code == 404
    assert client.get(path).status_code == 401


def test_incident_pdf_without_alert(client: TestClient, operator_token: str, seeded: dict[str, int]) -> None:
    h = auth(operator_token)
    incident = client.post("/incidents", json={"camera_id": seeded["camera_id"], "title": "Manual"}, headers=h).json()
    assert client.get(f"/incidents/{incident['id']}/report.pdf", headers=h).content.startswith(b"%PDF")
