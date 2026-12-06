"""Drop the trigram index on the chunk text: no search reads it since the word search.

Revision ID: knowledge_0003
Revises: knowledge_0002
Create Date: 2026-12-06

The text search compared a question with each chunk by trigram similarity until the word search
replaced it (evaluation report 2026-12-03, root cause C). The index stayed and took 86 MB on Neon,
whose free plan holds 1,024 MB in all; 150 MB were left when a migration failed for want of room
(2026-12-06). `pg_trgm` stays: the product search uses it.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "knowledge_0003"
down_revision: str | None = "knowledge_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"


def upgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.ix_chunk_text_trgm")


def downgrade() -> None:
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_chunk_text_trgm ON {SCHEMA}.chunk "
        "USING gin (text gin_trgm_ops)"
    )
