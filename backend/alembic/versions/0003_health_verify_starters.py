"""add data health, starter questions and answer verification columns

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("datasets", sa.Column("health", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("datasets", sa.Column("starter_questions", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("chat_exchanges", sa.Column("verification", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("chat_exchanges", sa.Column("verification_status", sa.String(length=12), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_exchanges", "verification_status")
    op.drop_column("chat_exchanges", "verification")
    op.drop_column("datasets", "starter_questions")
    op.drop_column("datasets", "health")
