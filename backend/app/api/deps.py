"""FastAPI dependency providers.

Keeping these in one module means route signatures stay declarative and the
wiring (session lifecycle, settings singleton, request-scoped values) is
testable and overridable via ``app.dependency_overrides`` in the test suite.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_session


def get_settings_dep() -> Settings:
    """Injected settings singleton."""
    return get_settings()


def get_db() -> Generator[Session, None, None]:
    """Injected request-scoped database session."""
    yield from get_session()


def get_request_id(request: Request) -> str:
    """Correlation id assigned by the middleware."""
    return getattr(request.state, "request_id", "")


class Pagination:
    """Validated offset pagination, shared by every list endpoint."""

    def __init__(
        self,
        limit: Annotated[
            int, Query(ge=1, le=200, description="Maximum rows to return.")
        ] = 20,
        offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    ) -> None:
        self.limit = limit
        self.offset = offset


SessionDep = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
PaginationDep = Annotated[Pagination, Depends(Pagination)]
RequestIdDep = Annotated[str, Depends(get_request_id)]

__all__ = [
    "Pagination",
    "PaginationDep",
    "RequestIdDep",
    "SessionDep",
    "SettingsDep",
    "get_db",
    "get_request_id",
    "get_settings_dep",
]
