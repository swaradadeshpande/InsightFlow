"""create chat_exchanges table (chat history + background job records)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_exchanges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dataset_id", sa.Integer(), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("grounded", sa.Boolean(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=True),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("chart", sa.JSON(), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_chat_exchanges_owner_id", "chat_exchanges", ["owner_id"])
    op.create_index("ix_chat_exchanges_dataset_id", "chat_exchanges", ["dataset_id"])


def downgrade() -> None:
    op.drop_index("ix_chat_exchanges_dataset_id", table_name="chat_exchanges")
    op.drop_index("ix_chat_exchanges_owner_id", table_name="chat_exchanges")
    op.drop_table("chat_exchanges")
