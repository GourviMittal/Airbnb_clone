"""Request dependencies for database sessions, authentication, and role authorization.

Authentication is mocked for development/demo use (allowed by the assignment): the
frontend sends the id of the user picked in the "switch account" menu as an `X-User-Id`
header. All user resolution and role enforcement happen centrally here rather than inside
business logic. Swapping this for real JWT/session auth only requires replacing
`_resolve_user` and `current_user`.
"""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from .database import get_db
from .models import User

DB = Annotated[Session, Depends(get_db)]


def _parse_user_id(raw_user_id: str) -> int:
    value = raw_user_id.strip()
    if not value:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Log in to continue")
    try:
        user_id = int(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid authentication credentials") from exc
    if user_id <= 0:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid authentication credentials")
    return user_id


def _resolve_user(db: Session, raw_user_id: str) -> User:
    user_id = _parse_user_id(raw_user_id)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown user")
    return user


def current_user(
    db: DB,
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> User:
    """Resolve and validate the authenticated user from the demo X-User-Id header."""
    if x_user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Log in to continue")
    return _resolve_user(db, x_user_id)


def optional_user(
    db: DB,
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> User | None:
    """Resolve the user if X-User-Id is provided; reject invalid headers with 401."""
    if x_user_id is None:
        return None
    return _resolve_user(db, x_user_id)


def require_guest(user: Annotated[User, Depends(current_user)]) -> User:
    """Verify the authenticated user is allowed to perform guest actions.

    In this marketplace model, every valid user account can travel and book stays.
    """
    return user


def require_host(user: Annotated[User, Depends(current_user)]) -> User:
    """Verify the authenticated user has the Host role (`is_host=True`)."""
    if not user.is_host:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Host account required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
CurrentGuest = Annotated[User, Depends(require_guest)]
CurrentHost = Annotated[User, Depends(require_host)]
OptionalUser = Annotated[User | None, Depends(optional_user)]
