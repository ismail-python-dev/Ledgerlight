"""documents.error_code and validation_errors.related_invoice_id (for the web app)

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("error_code", sa.String(32), nullable=True))
    op.add_column("validation_errors", sa.Column("related_invoice_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("validation_errors", "related_invoice_id")
    op.drop_column("documents", "error_code")
