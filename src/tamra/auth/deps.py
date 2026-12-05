"""Who is making the request.

Phase 1 placeholder until password auth lands: every request is anonymous and
attributed to no one. Routes already declare the dependency so that turning
authentication on changes this module, not every router.
"""

from typing import Annotated

from fastapi import Depends

from tamra.db.models import User


async def current_user() -> User | None:
    return None


CurrentUser = Annotated[User | None, Depends(current_user)]

__all__ = ["CurrentUser", "current_user"]
