from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import token_digest
from app.database.models import User, UserSession
from app.database.session import get_session

COOKIE = "rp_session"
Session = Annotated[AsyncSession, Depends(get_session)]


async def current_user(request: Request, session: Session) -> User:
    token = request.cookies.get(COOKIE)
    if token:
        user = await session.scalar(
            select(User)
            .join(UserSession, UserSession.user_id == User.id)
            .where(UserSession.id == token_digest(token), UserSession.expires_at > func.now())
        )
        if user is not None:
            return user
    raise HTTPException(401, "Sign in to continue.")


CurrentUser = Annotated[User, Depends(current_user)]
