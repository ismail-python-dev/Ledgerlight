"""Shared fixtures. Tests run inside the api container (Tesseract available):

    docker compose run --rm api pytest

They use database `invoices_test` and bucket `test-documents`, never the dev data.
"""
import os

os.environ.setdefault("API_KEY", "test-key")
os.environ["LLM_MODE"] = "replay"
_base = os.environ.get("DATABASE_URL", "postgresql+psycopg://invoices:invoices@localhost:5432/invoices")
os.environ["DATABASE_URL"] = _base.rsplit("/", 1)[0] + "/invoices_test"
os.environ["S3_BUCKET"] = "test-documents"

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402


def _create_test_database() -> None:
    admin = create_engine(_base.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.execute(text("select 1 from pg_database where datname='invoices_test'")).scalar():
            c.execute(text("create database invoices_test"))
    admin.dispose()


@pytest.fixture(scope="session")
def migrated_db():
    from alembic import command
    from alembic.config import Config

    _create_test_database()
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    command.upgrade(cfg, "head")
    from app.db import engine
    yield engine


@pytest.fixture
def db_session(migrated_db):
    """A session whose work is rolled back after the test."""
    conn = migrated_db.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    trans.rollback()
    conn.close()
