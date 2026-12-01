from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.services import notifier
from app.services.audit import Auditor, get_auditor

router = APIRouter(prefix="/notifications", tags=["notifications"])


class TelegramStatus(BaseModel):
    """The token and chat id are never returned."""

    configured: bool
    min_priority: str
    sends_photos: bool


class SentOut(BaseModel):
    sent: bool


@router.get("/telegram", response_model=TelegramStatus, dependencies=[Depends(require_role(UserRole.ADMIN))])
def telegram_status() -> TelegramStatus:
    return TelegramStatus(
        configured=notifier.is_configured(),
        min_priority=notifier.min_priority(),
        sends_photos=notifier.sends_photos(),
    )


@router.post("/telegram/test", response_model=SentOut)
def telegram_test(
    db: Session = Depends(get_db),
    actor: User = Depends(require_role(UserRole.ADMIN)),
    audit: Auditor = Depends(get_auditor),
) -> SentOut:
    if not notifier.is_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in backend/.env, then restart the backend",
        )
    if not notifier.send_text(f"UniVerse test message, sent by {actor.username}."):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Telegram did not accept the message. Check the token, the chat id and the internet connection.",
        )
    audit.log(actor, "notification.test", commit=True)
    return SentOut(sent=True)
