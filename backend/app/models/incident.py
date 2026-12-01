from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

if TYPE_CHECKING:
    from app.models.alert import Alert, AlertClip, AlertImage


class Incident(Base):
    """A human-reviewed, confirmed security event. Per the proposal's
    privacy requirement, an AI alert only becomes an incident after a
    security operator/admin reviews it -- alerts are never auto-promoted.
    """

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # The alert(s) this incident was promoted from (alerts.incident_id).
    alerts: Mapped[list["Alert"]] = relationship(lazy="selectin", order_by="Alert.id")

    @property
    def images(self) -> list["AlertImage"]:
        """Evidence images of every alert linked to this incident."""
        return [image for alert in self.alerts for image in alert.images]

    @property
    def clips(self) -> list["AlertClip"]:
        """Evidence video of every alert linked to this incident."""
        return [alert.clip for alert in self.alerts if alert.clip is not None]
