import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import Chunk, Document, Page


def _doc(sha: str = "a" * 64) -> Document:
    return Document(filename="x.pdf", file_type="pdf", sha256=sha, size_bytes=10,
                    storage_key=f"documents/{sha}/original")


def test_document_sha_unique(db_session):
    db_session.add(_doc())
    db_session.flush()
    db_session.add(_doc())
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_page_tsv_matches(db_session):
    d = _doc()
    db_session.add(d)
    db_session.flush()
    db_session.add(Page(document_id=d.id, page_no=1, text="Acme Widgets invoice", method="text"))
    db_session.flush()
    q = select(Page).where(Page.tsv.op("@@")(func.plainto_tsquery("english", "widgets")))
    assert [p.page_no for p in db_session.scalars(q)] == [1]


def test_chunk_vector_roundtrip(db_session):
    d = _doc()
    db_session.add(d)
    db_session.flush()
    v = [0.0] * 384
    v[0] = 1.0
    db_session.add(Chunk(document_id=d.id, content="hello", embedding=v))
    db_session.flush()
    got = db_session.scalars(select(Chunk).order_by(Chunk.embedding.cosine_distance(v)).limit(1)).one()
    assert got.content == "hello"
