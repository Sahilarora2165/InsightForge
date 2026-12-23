"""Allow identical document bytes in different permission scopes."""

import sqlalchemy as sa
from alembic import op

revision = "90ab14ce3f28"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_documents_collection_checksum",
        "documents",
        ["collection_id", "checksum"],
        unique=True,
    )
    op.drop_index("ix_documents_checksum", table_name="documents")
    op.create_index("ix_documents_checksum", "documents", ["checksum"])


def downgrade() -> None:
    documents = sa.table("documents", sa.column("checksum"))
    duplicate = (
        sa.select(documents.c.checksum)
        .group_by(documents.c.checksum)
        .having(sa.func.count() > 1)
        .limit(1)
    )
    if op.get_bind().execute(duplicate).first() is not None:
        raise RuntimeError(
            "Cannot restore global checksum uniqueness while document copies exist"
        )
    op.drop_index("ix_documents_checksum", table_name="documents")
    op.create_index("ix_documents_checksum", "documents", ["checksum"], unique=True)
    op.drop_index("uq_documents_collection_checksum", table_name="documents")
