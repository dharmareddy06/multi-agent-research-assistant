from fastapi import APIRouter

from app.api.deps import CurrentUser, Session
from app.services.metrics import compute

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


@router.get("")
async def metrics(session: Session, user: CurrentUser):
    """Your runs and agents: success rate, time, tokens, failures and retries."""
    return await compute(session, user.id)
