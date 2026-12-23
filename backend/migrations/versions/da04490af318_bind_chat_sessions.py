"""Bind future chat sessions to an owner and their original scope."""

import sqlalchemy as sa
from alembic import op

revision = "da04490af318"
down_revision = "90ab14ce3f28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("collection_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_chat_sessions_user_id", "chat_sessions", ["user_id"])


def downgrade() -> None:
    sessions = sa.table("chat_sessions", sa.column("id"))
    if op.get_bind().execute(sa.select(sessions.c.id).limit(1)).first() is not None:
        raise RuntimeError("Cannot drop existing chat scope bindings")
    op.drop_index("ix_chat_sessions_user_id", table_name="chat_sessions")
    op.drop_table("chat_sessions")
