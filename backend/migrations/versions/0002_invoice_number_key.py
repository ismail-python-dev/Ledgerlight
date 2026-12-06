"""index on the normalized invoice number (duplicate / cross-document lookup)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX ix_invoices_number_key ON invoices "
               "(regexp_replace(upper(invoice_number), '[^A-Z0-9]', '', 'g'))")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_invoices_number_key")
