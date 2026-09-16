"""Engine and session lifecycle.

Why this file exists
--------------------
Two concerns that are easy to get wrong are isolated here:

1. **Connection arguments differ per dialect.** PostgreSQL accepts a
   ``connect_timeout``; SQLite (used by the test suite) does not and needs
   ``check_same_thread=False`` plus a ``StaticPool`` when running in-memory.
   Branching lives here instead of being sprinkled through the app.

2. **A dead database must produce HTTP 503, not a 500 with a stack trace.**
   :func:`session_scope` and :func:`get_session` translate SQLAlchemy's
   ``OperationalError`` into :class:`~app.core.errors.DatabaseUnavailableError`.

The engine is created lazily so importing the package never opens a socket -
important for unit tests of the NLP layer, which need no database at all.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.errors import DatabaseUnavailableError
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _connect_args(settings: Settings) -> dict[str, Any]:
    """Dialect-specific connection arguments."""
    if settings.is_sqlite:
        # Needed because FastAPI's threadpool touches the same connection.
        return {"check_same_thread": False}
    return {"connect_timeout": settings.database_connect_timeout}


def _engine_kwargs(settings: Settings) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "echo": settings.database_echo,
        "future": True,
        "connect_args": _connect_args(settings),
        # Verify a pooled connection before handing it out; without this, a
        # database restart leaves the pool full of dead sockets.
        "pool_pre_ping": True,
    }
    if settings.is_sqlite:
        # An in-memory SQLite database only survives if every session shares
        # the one connection.
        if ":memory:" in settings.database_url:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_size"] = settings.database_pool_size
        kwargs["max_overflow"] = settings.database_max_overflow
        kwargs["pool_recycle"] = 1800
    return kwargs


def get_engine(settings: Settings | None = None) -> Engine:
    """Return the process-wide engine, creating it on first use."""
    global _engine  # noqa: PLW0603 - module-level singleton
    if _engine is None:
        settings = settings or get_settings()
        _engine = create_engine(settings.database_url, **_engine_kwargs(settings))
        logger.info(
            "database engine created",
            extra={"url": settings.redacted_database_url(), "dialect": settings.database_dialect},
        )
    return _engine


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    """Return the process-wide session factory."""
    global _session_factory  # noqa: PLW0603 - module-level singleton
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(settings),
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _session_factory


def reset_engine() -> None:
    """Dispose the engine and clear the singletons.

    Used by tests that repoint ``DATABASE_URL``, and by scripts that change
    configuration mid-process.
    """
    global _engine, _session_factory  # noqa: PLW0603
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


@contextmanager
def session_scope(settings: Settings | None = None) -> Iterator[Session]:
    """Transactional scope: commit on success, roll back on any exception.

    Preferred entry point for scripts and services. FastAPI routes use
    :func:`get_session` instead, which is the dependency-injection flavour.
    """
    factory = get_session_factory(settings)
    session = factory()
    try:
        yield session
        session.commit()
    except OperationalError as exc:
        session.rollback()
        raise DatabaseUnavailableError(
            "Database operation failed", detail={"cause": type(exc).__name__}
        ) from exc
    except SQLAlchemyError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a request-scoped session.

    The route handler is responsible for committing through the service layer;
    this wrapper guarantees rollback-and-close even when a handler raises.
    """
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    except OperationalError as exc:
        session.rollback()
        raise DatabaseUnavailableError(
            "Database operation failed", detail={"cause": type(exc).__name__}
        ) from exc
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database(settings: Settings | None = None) -> tuple[bool, str | None]:
    """Lightweight liveness probe used by ``/api/health``.

    Returns ``(ok, error_type)`` and never raises, so the health endpoint can
    report a degraded system instead of failing outright.
    """
    try:
        engine = get_engine(settings)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("database health check failed", extra={"cause": type(exc).__name__})
        return False, type(exc).__name__
    except Exception as exc:  # noqa: BLE001 - health probe must not raise
        logger.warning("database health check errored", extra={"cause": type(exc).__name__})
        return False, type(exc).__name__
    return True, None


__all__ = [
    "check_database",
    "get_engine",
    "get_session",
    "get_session_factory",
    "reset_engine",
    "session_scope",
]


def object_session_of(instance: object) -> Session | None:
    """The Session an ORM instance is attached to, if any.

    Used where a serialiser needs the session that loaded a row without having it
    threaded through every call site.
    """
    from sqlalchemy import inspect as sa_inspect

    state = sa_inspect(instance)
    return state.session
