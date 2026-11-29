"""add_media_objects_table

Revision ID: 0002_media_objects
Revises: 0001_clean_anki_fsrs
Create Date: 2026-11-29 18:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_media_objects"
down_revision: str | Sequence[str] | None = "0001_clean_anki_fsrs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Cria a tabela media_objects para persistência de mídias no PostgreSQL Always Free."""
    op.create_table(
        "media_objects",
        sa.Column("key", sa.String(length=512), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("mime_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_media_objects_owner_id", "media_objects", ["owner_id"], unique=False)


def downgrade() -> None:
    """Remove a tabela media_objects e seu índice."""
    op.drop_index("ix_media_objects_owner_id", table_name="media_objects")
    op.drop_table("media_objects")
