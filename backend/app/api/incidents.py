from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.alert import Alert
from app.models.camera import Camera
from app.models.incident import Incident
from app.models.user import User
from app.schemas.incident import IncidentCreate, IncidentOut, IncidentStatus
from app.services import incident_report, media_store
from app.services.audit import Auditor, get_auditor
from app.services.ws_manager import manager

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _get_incident_or_404(incident_id: int, db: Session, lock: bool = False) -> Incident:
    # lock=True takes a row lock so concurrent acknowledge/resolve calls are serialized
    # and the status check below can't be raced.
    q = db.query(Incident).filter(Incident.id == incident_id)
    incident = (q.with_for_update() if lock else q).first()
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return incident


@router.get("", response_model=list[IncidentOut], dependencies=[Depends(get_current_user)])
def list_incidents(
    status_filter: IncidentStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[Incident]:
    q = db.query(Incident)
    if status_filter is not None:
        q = q.filter(Incident.status == status_filter)
    return q.order_by(Incident.created_at.desc(), Incident.id.desc()).offset(offset).limit(limit).all()


@router.get("/{incident_id}", response_model=IncidentOut, dependencies=[Depends(get_current_user)])
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> Incident:
    return _get_incident_or_404(incident_id, db)


@router.post(
    "",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(get_current_user)],
)
def create_incident(
    payload: IncidentCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    audit: Auditor = Depends(get_auditor),
) -> Incident:
    """Promote an AI alert to a human-reviewed incident. Per the proposal's
    privacy requirement, this is an explicit human action -- alerts never
    auto-promote themselves.
    """
    if db.get(Camera, payload.camera_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="camera_id does not exist")

    source_alert = None
    if payload.source_alert_id is not None:
        # Row lock so two operators promoting the same alert at once can't both succeed.
        source_alert = db.query(Alert).filter(Alert.id == payload.source_alert_id).with_for_update().first()
        if source_alert is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="source_alert_id does not exist")
        if source_alert.incident_id is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This alert is already linked to an incident",
            )
        if source_alert.camera_id != payload.camera_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="source_alert_id belongs to a different camera",
            )

    incident = Incident(
        camera_id=payload.camera_id,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
    )
    db.add(incident)
    db.flush()  # assign incident.id before linking the alert

    if source_alert is not None:
        source_alert.incident_id = incident.id
        # Promoting an alert is a human confirming it was a real event.
        source_alert.review_status = "confirmed"
        source_alert.reviewed_by = actor.id
        source_alert.reviewed_at = datetime.now(UTC)

    audit.log(
        actor, "incident.create", "incident", incident.id, title=incident.title, source_alert_id=payload.source_alert_id
    )
    db.commit()
    db.refresh(incident)

    background_tasks.add_task(
        manager.broadcast, {"type": "incident_update", "id": incident.id, "status": incident.status}
    )
    return incident


@router.get("/{incident_id}/report.pdf", response_class=Response)
def incident_report_pdf(
    incident_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    audit: Auditor = Depends(get_auditor),
) -> Response:
    incident = _get_incident_or_404(incident_id, db)
    camera = db.get(Camera, incident.camera_id)

    def by(user_id: int | None, at: datetime | None) -> str:
        if at is None:
            return "Not yet"
        user = db.get(User, user_id) if user_id else None
        return f"{incident_report.when(at)} by {user.username if user else 'a deleted user'}"

    names = [c.poster_name for c in incident.clips] + [i.file_name for i in incident.images]
    photos = [p for name in names[:6] if (p := media_store.path_for("evidence", name)) is not None]
    pdf = incident_report.build(
        incident_report.ReportData(
            incident_id=incident.id,
            title=incident.title,
            description=incident.description,
            camera=f"{camera.name} (#{camera.id})" if camera else f"#{incident.camera_id}",
            priority=incident.priority,
            status=incident.status,
            created_at=incident.created_at,
            acknowledged=by(incident.acknowledged_by, incident.acknowledged_at),
            resolved=by(incident.resolved_by, incident.resolved_at),
            generated_by=actor.username,
            generated_at=datetime.now(UTC),
            alerts=[
                incident_report.AlertRow(
                    a.alert_type,
                    a.message,
                    a.triggered_at,
                    a.review_status or "not reviewed",
                    a.ended_at,
                    len(a.events or [1]),
                )
                for a in incident.alerts
            ],
            photos=photos,
            has_video=bool(incident.clips),
        )
    )
    audit.log(actor, "incident.report", "incident", incident.id, commit=True)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="incident-{incident.id}.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.patch("/{incident_id}/acknowledge", response_model=IncidentOut)
def acknowledge_incident(
    incident_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    audit: Auditor = Depends(get_auditor),
) -> Incident:
    incident = _get_incident_or_404(incident_id, db, lock=True)
    if incident.status != "open":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incident is not open")

    incident.status = "acknowledged"
    incident.acknowledged_by = current_user.id
    incident.acknowledged_at = datetime.now(UTC)
    audit.log(current_user, "incident.acknowledge", "incident", incident.id)
    db.commit()
    db.refresh(incident)

    background_tasks.add_task(
        manager.broadcast, {"type": "incident_update", "id": incident.id, "status": incident.status}
    )
    return incident


@router.patch("/{incident_id}/resolve", response_model=IncidentOut)
def resolve_incident(
    incident_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    audit: Auditor = Depends(get_auditor),
) -> Incident:
    incident = _get_incident_or_404(incident_id, db, lock=True)
    if incident.status == "resolved":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incident is already resolved")
    if incident.status != "acknowledged":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incident must be acknowledged before it can be resolved",
        )

    incident.status = "resolved"
    incident.resolved_by = current_user.id
    incident.resolved_at = datetime.now(UTC)
    audit.log(current_user, "incident.resolve", "incident", incident.id)
    db.commit()
    db.refresh(incident)

    background_tasks.add_task(
        manager.broadcast, {"type": "incident_update", "id": incident.id, "status": incident.status}
    )
    return incident
