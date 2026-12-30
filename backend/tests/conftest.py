"""Shared pytest fixtures for API, database, and migration verification."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated test Settings using TEST_DATABASE_URL or temp SQLite."""
    db_url = os.environ.get("TEST_DATABASE_URL")
    if not db_url:
        db_url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    return Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        cors_origins=["http://localhost:5173"],
        worker_enabled=False,
    )


@pytest.fixture
def test_engine(test_settings: Settings) -> Generator[Engine, None, None]:
    """Create a schema-initialized engine for isolated tests."""
    connect_args = (
        {"check_same_thread": False}
        if test_settings.database_url.startswith("sqlite")
        else {}
    )
    engine = create_engine(test_settings.database_url, connect_args=connect_args)

    if test_settings.database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: object, _record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    """Provide a database session bound to the test engine."""
    factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def app_client(
    test_settings: Settings, db_session: Session
) -> Generator[tuple[FastAPI, TestClient], None, None]:
    """Create a FastAPI TestClient wired to the isolated test DB session."""
    app = create_app(test_settings)

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield app, client
