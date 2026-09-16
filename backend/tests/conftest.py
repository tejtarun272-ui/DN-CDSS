"""Pytest fixtures.

Test isolation strategy
-----------------------
Tests run against a **file-backed SQLite database** created fresh per session, not
against the development PostgreSQL. Reasons:

* the suite must pass on a machine with no database running;
* it must never mutate real assessment data;
* the ORM layer is deliberately dialect-neutral (portable ``JSON``, ``Uuid`` and
  ``LargeBinary`` column types), and running the suite on SQLite continuously
  verifies that portability instead of letting it rot.

Schema is created through **Alembic migrations**, not ``create_all``. That way the
migrations themselves are exercised on every test run - a migration that fails to
apply is a test failure rather than a production surprise.

Model loading is real. Tests that need extraction genuinely load the sentence
encoder once per session and are marked ``slow``, so ``-m "not slow"`` gives a fast
feedback loop while the full run still covers real inference.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(scope="session", autouse=True)
def _test_environment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Point settings at a throwaway SQLite database before anything imports them."""
    database_path = tmp_path_factory.mktemp("db") / "test.sqlite3"
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{database_path}"
    os.environ["APP_ENV"] = "test"
    os.environ["APP_DEBUG"] = "true"
    os.environ["LOG_LEVEL"] = "WARNING"
    os.environ["MODEL_LOAD_ON_STARTUP"] = "false"
    # Keep runs comparable with the documented defaults.
    os.environ.setdefault("EXTRACTION_BACKEND", "embedding_similarity")

    from app.core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def settings(_test_environment: None):
    from app.core.config import get_settings

    return get_settings()


@pytest.fixture(scope="session")
def migrated_database(settings) -> Iterator[None]:
    """Apply Alembic migrations to the test database."""
    from alembic import command
    from alembic.config import Config

    from app.db.session import reset_engine

    reset_engine()
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")
    yield
    reset_engine()


@pytest.fixture(scope="session")
def seeded_database(migrated_database: None, settings) -> Iterator[None]:
    """Ingest terminology, knowledge corpus and the decision ruleset.

    Session-scoped because embedding ~500 terminology variants takes a few seconds
    and the content is read-only for the tests that use it.
    """
    from app.db.session import session_scope
    from app.knowledge.loader import ingest_all
    from app.knowledge.retriever import invalidate_vector_index
    from app.nlp.terminology import invalidate_terminology_cache

    invalidate_terminology_cache()
    invalidate_vector_index()
    with session_scope(settings) as session:
        ingest_all(session, settings)
    yield
    invalidate_terminology_cache()
    invalidate_vector_index()


@pytest.fixture
def db_session(migrated_database: None, settings) -> Iterator:
    """A transactional session that is rolled back after each test."""
    from app.db.session import get_session_factory

    factory = get_session_factory(settings)
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def resources():
    from app.nlp.resources import get_linguistic_resources

    return get_linguistic_resources()


@pytest.fixture
def ruleset_definition():
    """The decision ruleset as plain data, no database required."""
    from app.core.config import get_settings
    from app.nlp.resources import load_yaml

    return load_yaml(get_settings().decision_rules_path)


@pytest.fixture
def client(seeded_database: None, settings) -> Iterator:
    """FastAPI test client against the seeded test database."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture
def api(settings) -> str:
    """Configured API prefix, so tests never hardcode ``/api``."""
    return settings.api_prefix


@pytest.fixture
def linguistic_resources():
    """Alias for :func:`resources`, named for readability in language tests."""
    from app.nlp.resources import get_linguistic_resources

    return get_linguistic_resources()


@pytest.fixture
def terminology_index(seeded_database: None, settings):
    """The loaded terminology index, including its provenance fields.

    Session-scoped seeding means this exercises the same rows the API serves,
    which is what makes the provenance assertions meaningful rather than testing
    a fixture built for the test.
    """
    from app.db.session import session_scope
    from app.nlp.terminology import get_terminology_index

    with session_scope() as session:
        yield get_terminology_index(session, settings)
