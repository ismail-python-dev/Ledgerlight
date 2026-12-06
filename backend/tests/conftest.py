"""Shared fixtures. Tests run inside the api container (Tesseract available):

    docker compose run --rm api pytest

They use database `invoices_test` and bucket `test-documents`, never the dev data.
"""
import os

os.environ["API_KEY"] = "test-key"
os.environ["LLM_MODE"] = "replay"
_base = os.environ.get("DATABASE_URL", "postgresql+psycopg://invoices:invoices@localhost:5432/invoices")
os.environ["DATABASE_URL"] = _base.rsplit("/", 1)[0] + "/invoices_test"
os.environ["S3_BUCKET"] = "test-documents"
os.environ["CELERY_EAGER"] = "1"  # tasks run synchronously in-process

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


def _fake_embed(texts):
    """Deterministic offline stand-in for the embedding model: hashed bag of words, L2-normalised."""
    import hashlib
    import math
    import re
    out = []
    for t in texts:
        v = [0.0] * 384
        for w in re.findall(r"[a-z0-9]+", t.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    return out


@pytest.fixture(autouse=True)
def fake_embed(monkeypatch):
    """No test downloads or runs the real embedding model."""
    monkeypatch.setattr("app.search.embed.embed_texts", _fake_embed)
    return _fake_embed


@pytest.fixture
def clean_db(migrated_db):
    """Committed data (Celery tasks use their own sessions); tables emptied before each test."""
    from app import storage
    from app.db import SessionLocal
    with migrated_db.begin() as c:
        c.execute(text("TRUNCATE documents RESTART IDENTITY CASCADE"))
    storage.ensure_bucket()
    session = SessionLocal()
    yield session
    session.close()
    with migrated_db.begin() as c:  # leave nothing behind for rollback-style tests
        c.execute(text("TRUNCATE documents RESTART IDENTITY CASCADE"))


class FakeLLM:
    """Answers with INVOICE_FIELDS, taking the invoice number from the text like a model would."""

    def __init__(self):
        self.calls = 0
        self.fail = False

    def __call__(self, messages):
        import json
        import re
        from tests.factories import INVOICE_FIELDS
        self.calls += 1
        if self.fail:
            raise TimeoutError("model timed out")
        text = messages[-1]["content"]
        m = re.search(r"Invoice No:\s*(\S+)", text)
        d = re.search(r"Invoice Date:\s*(\S+)", text)
        return json.dumps({**INVOICE_FIELDS, "invoice_number": m.group(1) if m else None,
                           "invoice_date": d.group(1) if d else None})


@pytest.fixture
def llm(monkeypatch):
    from app import pipeline
    from app.config import get_settings
    from app.extract.llm import LLMClient
    fake = FakeLLM()
    monkeypatch.setattr(pipeline, "make_llm_client",
                        lambda: LLMClient(get_settings(), transport=fake, mode="live", sleep=lambda s: None))
    return fake
