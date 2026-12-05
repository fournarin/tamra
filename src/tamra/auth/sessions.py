"""Opaque session tokens in Redis — record 014.

Only the token's hash is stored, so a Redis dump hands out no live sessions.
Revocation is deleting one key.
"""

import hashlib
import secrets
import uuid
from typing import Any, Protocol


def _key(token: str) -> str:
    return "session:" + hashlib.sha256(token.encode()).hexdigest()


class SessionStore(Protocol):
    async def create(self, user_id: uuid.UUID) -> str: ...

    async def resolve(self, token: str) -> uuid.UUID | None: ...

    async def revoke(self, token: str) -> None: ...

    async def close(self) -> None: ...


class RedisSessionStore:
    def __init__(self, redis_url: str, *, ttl_seconds: int) -> None:
        self._redis_url = redis_url
        self._ttl = ttl_seconds
        self._client: Any = None

    def _redis(self) -> Any:
        if self._client is None:
            from redis.asyncio import from_url

            self._client = from_url(self._redis_url)  # type: ignore[no-untyped-call]
        return self._client

    async def create(self, user_id: uuid.UUID) -> str:
        token = secrets.token_urlsafe(32)
        await self._redis().set(_key(token), str(user_id), ex=self._ttl)
        return token

    async def resolve(self, token: str) -> uuid.UUID | None:
        value = await self._redis().get(_key(token))
        return uuid.UUID(value.decode()) if value else None

    async def revoke(self, token: str) -> None:
        await self._redis().delete(_key(token))

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


class MemorySessionStore:
    """For tests: the same contract without a Redis."""

    def __init__(self) -> None:
        self.sessions: dict[str, uuid.UUID] = {}

    async def create(self, user_id: uuid.UUID) -> str:
        token = secrets.token_urlsafe(32)
        self.sessions[_key(token)] = user_id
        return token

    async def resolve(self, token: str) -> uuid.UUID | None:
        return self.sessions.get(_key(token))

    async def revoke(self, token: str) -> None:
        self.sessions.pop(_key(token), None)

    async def close(self) -> None:
        return None


__all__ = ["MemorySessionStore", "RedisSessionStore", "SessionStore"]
