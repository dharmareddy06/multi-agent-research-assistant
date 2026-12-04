import asyncio
import time
from collections import deque
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.api.deps import COOKIE, CurrentUser, Session
from app.core.security import (
    MIN_PASSWORD,
    hash_password,
    new_token,
    normalize_email,
    token_digest,
    verify_password,
)
from app.database.models import User, UserSession

router = APIRouter(prefix="/api/auth", tags=["auth"])
SESSION_DAYS = 14


class Login(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1000)


class Account(BaseModel):
    email: str


class LoginLimiter:
    """Counts failed sign-ins per email and per address. One API process keeps one count."""

    def __init__(self, attempts: int = 10, window: float = 15 * 60, clock=time.monotonic):
        self._attempts, self._window, self._clock = attempts, window, clock
        self._failures: dict[str, deque[float]] = {}

    def blocked(self, keys: tuple[str, ...]) -> bool:
        now = self._clock()
        for key in keys:
            times = self._failures.get(key)
            while times and times[0] <= now - self._window:
                times.popleft()
            if times is not None and len(times) >= self._attempts:
                return True
        return False

    def fail(self, keys: tuple[str, ...]) -> None:
        for key in keys:
            self._failures.setdefault(key, deque()).append(self._clock())

    def clear(self, key: str) -> None:
        self._failures.pop(key, None)


@router.post("/login", response_model=Account)
async def login(body: Login, session: Session, request: Request, response: Response):
    email = normalize_email(body.email)
    address = request.client.host if request.client else "unknown"
    keys = (f"email:{email}", f"address:{address}")
    limiter: LoginLimiter = request.app.state.login_limiter
    if limiter.blocked(keys):
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.")
    user = await session.scalar(select(User).where(func.lower(User.email) == email))
    # Hashing takes tens of milliseconds, so it runs off the event loop.
    ok = await asyncio.to_thread(
        verify_password, user.password_hash if user else None, body.password
    )
    if not ok or user is None:
        limiter.fail(keys)
        raise HTTPException(401, "The email or password is incorrect.")
    limiter.clear(keys[0])
    token = new_token()
    now = datetime.now(UTC)
    await session.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now)
    )
    session.add(
        UserSession(
            id=token_digest(token), user_id=user.id, expires_at=now + timedelta(days=SESSION_DAYS)
        )
    )
    await session.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.cookie_secure,
        path="/",
    )
    return Account(email=user.email)


@router.post("/logout", status_code=204)
async def logout(session: Session, request: Request, response: Response):
    if token := request.cookies.get(COOKIE):
        await session.execute(delete(UserSession).where(UserSession.id == token_digest(token)))
        await session.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", response_model=Account)
async def me(user: CurrentUser):
    return Account(email=user.email)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=1000)
    new_password: str = Field(max_length=1000)


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChange, session: Session, user: CurrentUser, request: Request
):
    """Signs out every other browser, so a stolen session stops working too."""
    keys = (f"password:{user.id}",)
    limiter: LoginLimiter = request.app.state.login_limiter
    if limiter.blocked(keys):
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    if not await asyncio.to_thread(verify_password, user.password_hash, body.current_password):
        limiter.fail(keys)
        raise HTTPException(403, "The current password is incorrect.")
    if len(body.new_password) < MIN_PASSWORD:
        raise HTTPException(422, f"Use at least {MIN_PASSWORD} characters.")
    user.password_hash = await asyncio.to_thread(hash_password, body.new_password)
    current = token_digest(request.cookies.get(COOKIE, ""))
    await session.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != current)
    )
    await session.commit()


@router.post("/logout-all", status_code=204)
async def logout_everywhere(session: Session, user: CurrentUser, response: Response):
    await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    await session.commit()
    response.delete_cookie(COOKIE, path="/")
