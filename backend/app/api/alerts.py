from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_role
from app.db.session import get_db
from app.models.alert import Alert, AlertClip, AlertImage
from app.models.camera import Camera
from app.models.user import User, UserRole
from app.schemas.alert import (
    AlertClipOut,
    AlertCreate,
    AlertEnd,
    AlertEvent,
    AlertOut,
    AlertReview,
    ReviewCounts,
    ReviewStats,
    ReviewStatsRow,
)
from app.services import clips, images, media_store, notifier
from app.services.audit import Auditor, get_auditor
from app.services.ws_manager import manager

router = APIRouter(prefix="/alerts", tags=["alerts"])

# Timeline entries kept per alert; an activity this busy is clear without more.
MAX_EVENTS = 200
scripts_only = Depends(require_role(UserRole.ADMIN, UserRole.AI_SERVICE))


@router.get("", response_model=list[AlertOut], dependencies=[Depends(get_current_user)])
def list_alerts(
    camera_id: int | None = Query(default=None, gt=0),
    unresolved_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[Alert]:
    q = db.query(Alert)
    if camera_id is not None:
        q = q.filter(Alert.camera_id == camera_id)
    if unresolved_only:
        q = q.filter(Alert.incident_id.is_(None))
    return q.order_by(Alert.triggered_at.desc(), Alert.id.desc()).offset(offset).limit(limit).all()


def _counts(confirmed: int, false_alarm: int, unreviewed: int) -> dict:
    reviewed = confirmed + false_alarm
    return {
        "total": reviewed + unreviewed,
        "confirmed": confirmed,
        "false_alarm": false_alarm,
        "unreviewed": unreviewed,
        "precision": round(confirmed / reviewed, 3) if reviewed else None,
        "false_alarm_rate": round(false_alarm / reviewed, 3) if reviewed else None,
    }


# Declared before /{alert_id} so "review-stats" isn't parsed as an alert id.
@router.get("/review-stats", response_model=ReviewStats, dependencies=[Depends(get_current_user)])
def review_stats(db: Session = Depends(get_db)) -> ReviewStats:
    """How many alerts operators confirmed vs marked as false alarms, per alert
    type: the measured precision / false-alarm rate for the evaluation report."""
    rows = (
        db.query(
            Alert.alert_type,
            func.count().filter(Alert.review_status == "confirmed"),
            func.count().filter(Alert.review_status == "false_alarm"),
            func.count().filter(Alert.review_status.is_(None)),
        )
        .group_by(Alert.alert_type)
        .order_by(Alert.alert_type)
        .all()
    )
    by_type = [ReviewStatsRow(alert_type=t, **_counts(c, f, u)) for t, c, f, u in rows]
    overall = _counts(
        sum(r.confirmed for r in by_type), sum(r.false_alarm for r in by_type), sum(r.unreviewed for r in by_type)
    )
    return ReviewStats(overall=ReviewCounts(**overall), by_type=by_type)


@router.get("/{alert_id}", response_model=AlertOut, dependencies=[Depends(get_current_user)])
def get_alert(alert_id: int, db: Session = Depends(get_db)) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    return alert


@router.post(
    "",
    response_model=AlertOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(get_current_user)],
)
def create_alert(
    payload: AlertCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Alert:
    camera = db.get(Camera, payload.camera_id)
    if camera is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="camera_id does not exist")

    alert = Alert(**payload.model_dump())
    if payload.ongoing:
        first = AlertEvent(
            alert_type=payload.alert_type, priority=payload.priority, message=payload.message, at_seconds=0
        )
        alert.events = [first.model_dump()]
    db.add(alert)
    db.commit()
    db.refresh(alert)

    background_tasks.add_task(
        manager.broadcast,
        {
            "type": "alert",
            "id": alert.id,
            "camera_id": alert.camera_id,
            "alert_type": alert.alert_type,
            "priority": alert.priority,
            "message": alert.message,
            "triggered_at": alert.triggered_at.isoformat(),
            "ongoing": alert.ongoing,
        },
    )
    if notifier.wants(alert.priority):
        _notify_phone(alert, camera.name, background_tasks)
    return alert


def _notify_phone(alert: Alert, camera_name: str, background_tasks: BackgroundTasks) -> None:
    when = alert.triggered_at.astimezone().strftime("%d %b %Y, %H:%M:%S")
    text = notifier.alert_text(alert.alert_type, alert.priority, alert.message, camera_name, when)
    background_tasks.add_task(notifier.send_text, text)


def _locked_or_404(alert_id: int, db: Session) -> Alert:
    alert = db.query(Alert).filter(Alert.id == alert_id).with_for_update().first()
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    return alert


def _broadcast_update(alert: Alert, background_tasks: BackgroundTasks) -> None:
    message = {"type": "alert_update", "alert": AlertOut.model_validate(alert).model_dump(mode="json")}
    background_tasks.add_task(manager.broadcast, message)


@router.post("/{alert_id}/events", response_model=AlertOut, dependencies=[scripts_only])
def add_alert_event(
    alert_id: int, payload: AlertEvent, background_tasks: BackgroundTasks, db: Session = Depends(get_db)
) -> Alert:
    """Another detection in the same activity. A more serious one becomes the
    alert's type, priority and message."""
    alert = _locked_or_404(alert_id, db)
    events = alert.events or []
    if len(events) < MAX_EVENTS:
        alert.events = [*events, payload.model_dump()]
    if notifier.PRIORITIES[payload.priority] > notifier.PRIORITIES.get(alert.priority, 0):
        notified = notifier.wants(alert.priority)
        alert.alert_type, alert.priority, alert.message = payload.alert_type, payload.priority, payload.message
        # "False alarm" was said about something less serious: ask again.
        if alert.review_status == "false_alarm":
            alert.review_status = alert.reviewed_by = alert.reviewed_at = None
        if not notified and notifier.wants(alert.priority):
            camera = db.get(Camera, alert.camera_id)
            _notify_phone(alert, camera.name if camera else f"#{alert.camera_id}", background_tasks)
    db.commit()
    db.refresh(alert)
    _broadcast_update(alert, background_tasks)
    return alert


@router.post("/{alert_id}/end", response_model=AlertOut, dependencies=[scripts_only])
def end_alert(
    alert_id: int, payload: AlertEnd, background_tasks: BackgroundTasks, db: Session = Depends(get_db)
) -> Alert:
    """The activity is over; its video follows."""
    alert = _locked_or_404(alert_id, db)
    alert.ongoing = False
    alert.ended_at = alert.triggered_at + timedelta(seconds=payload.duration_seconds)
    db.commit()
    db.refresh(alert)
    _broadcast_update(alert, background_tasks)
    return alert


@router.patch("/{alert_id}/review", response_model=AlertOut)
def review_alert(
    alert_id: int,
    payload: AlertReview,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    audit: Auditor = Depends(get_auditor),
) -> Alert:
    """Operator verdict on a detection: a real event or a false alarm."""
    alert = db.query(Alert).filter(Alert.id == alert_id).with_for_update().first()
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if alert.incident_id is not None and payload.review_status != "confirmed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This alert became an incident, so it was confirmed. Resolve the incident instead.",
        )
    alert.review_status = payload.review_status
    alert.reviewed_by = actor.id if payload.review_status else None
    alert.reviewed_at = datetime.now(UTC) if payload.review_status else None
    audit.log(
        actor, "alert.review", "alert", alert.id, verdict=payload.review_status or "cleared", type=alert.alert_type
    )
    db.commit()
    db.refresh(alert)
    background_tasks.add_task(
        manager.broadcast,
        {"type": "alert_review", "alert_id": alert.id, "review_status": alert.review_status},
    )
    return alert


@router.post(
    "/{alert_id}/clip",
    response_model=AlertClipOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[scripts_only],
)
def upload_alert_clip(
    alert_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    event_seconds: float = Form(ge=0, le=clips.MAX_CLIP_SECONDS, allow_inf_nan=False),
    db: Session = Depends(get_db),
) -> AlertClip:
    """Attach the evidence video to an alert (sent by the detection scripts once
    the activity is over)."""
    # Decoding takes a while, so it happens before the row lock.
    data = clips.read_upload(file)
    info = clips.inspect(data, event_seconds)

    alert = db.query(Alert).filter(Alert.id == alert_id).with_for_update().first()
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if alert.clip is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This alert already has a clip")

    poster_name = media_store.save("evidence", images.encode_jpeg(info.poster))
    file_name = media_store.save("clips", data, clips.extension(data) or "webm")
    clip = AlertClip(
        alert_id=alert.id,
        file_name=file_name,
        poster_name=poster_name,
        duration_seconds=info.duration_seconds,
        event_seconds=min(event_seconds, info.duration_seconds),
    )
    db.add(clip)
    try:
        db.commit()
    except Exception:
        media_store.delete("evidence", poster_name)
        media_store.delete("clips", file_name)
        raise
    db.refresh(clip)

    background_tasks.add_task(
        manager.broadcast,
        {
            "type": "alert_clip",
            "alert_id": alert.id,
            "incident_id": alert.incident_id,
            "clip": AlertClipOut.model_validate(clip).model_dump(mode="json"),
        },
    )
    if notifier.sends_photos() and notifier.wants(alert.priority):
        poster = media_store.path_for("evidence", poster_name)
        if poster is not None:
            background_tasks.add_task(notifier.send_photo, poster, f"{alert.alert_type}: {alert.message}")
    return clip


def _clip_file(kind: media_store.Kind, alert_id: int, db: Session) -> FileResponse:
    clip = db.query(AlertClip).filter(AlertClip.alert_id == alert_id).first()
    name = None if clip is None else clip.file_name if kind == "clips" else clip.poster_name
    path = media_store.path_for(kind, name) if name else None
    if path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")
    media_type = {".jpg": "image/jpeg", ".mp4": "video/mp4"}.get(path.suffix, "video/webm")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{alert_id}/clip", response_class=FileResponse, dependencies=[Depends(get_current_user)])
def get_alert_clip(alert_id: int, db: Session = Depends(get_db)) -> FileResponse:
    return _clip_file("clips", alert_id, db)


@router.get("/{alert_id}/clip/poster", response_class=FileResponse, dependencies=[Depends(get_current_user)])
def get_alert_clip_poster(alert_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """The frame at the moment of the alert, used as the thumbnail."""
    return _clip_file("evidence", alert_id, db)


@router.get(
    "/{alert_id}/images/{image_id}",
    response_class=FileResponse,
    dependencies=[Depends(get_current_user)],
)
def get_alert_image(alert_id: int, image_id: int, db: Session = Depends(get_db)) -> FileResponse:
    image = db.get(AlertImage, image_id)
    path = media_store.path_for("evidence", image.file_name) if image and image.alert_id == alert_id else None
    if path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    # Evidence never changes once stored, so the browser may cache it.
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
