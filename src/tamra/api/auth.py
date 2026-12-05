"""Signup, login, logout — record 014."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.audit import record
from tamra.auth.deps import COOKIE, OptionalUser, get_session_store, token_from
from tamra.auth.passwords import hash_password, verify_password
from tamra.auth.sessions import SessionStore
from tamra.core.config import get_settings
from tamra.db.models import User
from tamra.db.session import get_session

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

Session = Annotated[AsyncSession, Depends(get_session)]
Store = Annotated[SessionStore, Depends(get_session_store)]

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip().lower()
        if not _EMAIL.match(value):
            raise ValueError("not an email address")
        return value


class Signup(Credentials):
    display_name: str = Field(min_length=1, max_length=100)


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str

    @classmethod
    def of(cls, user: User) -> "UserOut":
        return cls(id=str(user.id), email=user.email, display_name=user.display_name)


class LoggedIn(BaseModel):
    user: UserOut
    token: str


class Status(BaseModel):
    auth_required: bool
    user: UserOut | None


def _set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="strict",
        secure=settings.environment == "production",
    )


@router.post("/signup", status_code=status.HTTP_201_CREATED, response_model=LoggedIn)
async def signup(body: Signup, response: Response, session: Session, store: Store) -> LoggedIn:
    user = User(
        email=body.email, password_hash=hash_password(body.password), display_name=body.display_name
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "that email is already registered") from exc
    await record(session, actor_id=user.id, action="auth.signup", subject=("user", user.id))
    await session.commit()
    token = await store.create(user.id)
    _set_cookie(response, token)
    return LoggedIn(user=UserOut.of(user), token=token)


@router.post("/login", response_model=LoggedIn)
async def login(body: Credentials, response: Response, session: Session, store: Store) -> LoggedIn:
    user = await session.scalar(select(User).where(User.email == body.email))
    # One message for both cases, so the endpoint does not confirm which emails exist.
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong email or password")
    await record(session, actor_id=user.id, action="auth.login", subject=("user", user.id))
    await session.commit()
    token = await store.create(user.id)
    _set_cookie(response, token)
    return LoggedIn(user=UserOut.of(user), token=token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, store: Store) -> None:
    token = token_from(request)
    if token:
        await store.revoke(token)
    response.delete_cookie(COOKIE)


@router.get("/me", response_model=Status)
async def me(user: OptionalUser) -> Status:
    """Never 401: the web app reads this to decide whether to show the login page."""
    return Status(
        auth_required=get_settings().auth_required,
        user=UserOut.of(user) if user else None,
    )


__all__ = ["router"]
