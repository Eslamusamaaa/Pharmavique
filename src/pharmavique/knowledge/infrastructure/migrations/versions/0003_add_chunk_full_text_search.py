"""Add full-text search over the chunks: a stored English and Arabic `tsvector` with a GIN index.

Revision ID: knowledge_0003
Revises: knowledge_0002
Create Date: 2026-12-03

The text search compared a whole question with a 1,200-character chunk by trigram similarity: it
scored near zero by construction, found the right passage for 20% of English and 3% of Arabic
questions, and read the whole table (evaluation report 2026-12-03, root cause C). The US labels are
English and part of the SFDA lists is Arabic, so each chunk is indexed with both stemmers, the
title weighted above the text.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "knowledge_0003"
down_revision: str | None = "knowledge_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"


def upgrade() -> None:
    op.execute(
        f"""
        ALTER TABLE {SCHEMA}.chunk ADD COLUMN IF NOT EXISTS search tsvector
        GENERATED ALWAYS AS (
            setweight(to_tsvector('english', coalesce(title, '')), 'A')
            || setweight(to_tsvector('arabic', coalesce(title, '')), 'A')
            || setweight(to_tsvector('english', coalesce(text, '')), 'B')
            || setweight(to_tsvector('arabic', coalesce(text, '')), 'B')
        ) STORED
        """
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_chunk_search ON {SCHEMA}.chunk USING gin (search)")


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.ix_chunk_search")
    op.execute(f"ALTER TABLE {SCHEMA}.chunk DROP COLUMN IF EXISTS search")
