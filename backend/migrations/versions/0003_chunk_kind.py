"""chunks.kind: 'summary' chunks can be re-embedded alone after a correction

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chunks", sa.Column("kind", sa.String(8), nullable=False, server_default="page"))
    op.create_index("ix_chunks_invoice_kind", "chunks", ["invoice_id", "kind"])


def downgrade() -> None:
    op.drop_index("ix_chunks_invoice_kind", table_name="chunks")
    op.drop_column("chunks", "kind")
