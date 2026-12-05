"""Who is making the request — record 014.

A bearer token or the session cookie identifies a user. With
``TAMRA_AUTH_REQUIRED=false`` an anonymous request is attributed to a demo user,
so uploads and chat still have an owner; the app refuses to start that way in
production (see :func:`tamra.main.create_app`).
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.auth.sessions import SessionStore
from tamra.core.config import get_settings
from tamra.db.models import User
from tamra.db.session import get_session

COOKIE = "tamra_session"
DEMO_EMAIL = "demo@tamra.local"


def get_session_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.sessions
    return store


def token_from(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(COOKIE)


async def demo_user(session: AsyncSession) -> User:
    user = await session.scalar(select(User).where(User.email == DEMO_EMAIL))
    if user is not None:
        return user
    # "!" is not a hash verify_password accepts, so the demo user cannot log in.
    user = User(email=DEMO_EMAIL, password_hash="!", display_name="Demo user")
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        user = await session.scalar(select(User).where(User.email == DEMO_EMAIL))
        assert user is not None
    return user


async def optional_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[SessionStore, Depends(get_session_store)],
) -> User | None:
    token = token_from(request)
    if token:
        user_id = await store.resolve(token)
        if user_id is not None:
            user = await session.get(User, user_id)
            if user is not None and user.is_active:
                return user
    if not get_settings().auth_required:
        return await demo_user(session)
    return None


async def current_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]
OptionalUser = Annotated[User | None, Depends(optional_user)]

__all__ = [
    "COOKIE",
    "DEMO_EMAIL",
    "CurrentUser",
    "OptionalUser",
    "current_user",
    "demo_user",
    "get_session_store",
    "optional_user",
    "token_from",
]
