"""Track document index publication and processing attempts."""

import sqlalchemy as sa
from alembic import op

revision = "b705dd474a20"
down_revision = "da04490af318"
branch_labels = None
depends_on = None

documents = sa.table("documents", sa.column("status"), sa.column("index_attempt"))


def upgrade() -> None:
    op.add_column("documents", sa.Column("index_version", sa.String(64), nullable=True))
    op.add_column("documents", sa.Column("index_attempt", sa.String(32), nullable=True))
    # SQL status alone never verified the corresponding legacy vectors.
    for previous in ("PROCESSED", "PROCESSING"):
        op.execute(
            documents.update()
            .where(documents.c.status == previous)
            .values(status="FAILED", index_attempt=f"legacy-{previous.lower()}")
        )


def downgrade() -> None:
    for previous in ("PROCESSED", "PROCESSING"):
        op.execute(
            documents.update()
            .where(
                documents.c.status == "FAILED",
                documents.c.index_attempt == f"legacy-{previous.lower()}",
            )
            .values(status=previous)
        )
    op.drop_column("documents", "index_attempt")
    op.drop_column("documents", "index_version")
