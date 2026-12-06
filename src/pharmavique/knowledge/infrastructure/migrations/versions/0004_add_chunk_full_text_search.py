"""Add full-text search over the chunks: their English and Arabic words in a table of their own.

Revision ID: knowledge_0004
Revises: knowledge_0003
Create Date: 2026-12-03

The text search compared a whole question with a 1,200-character chunk by trigram similarity: it
scored near zero by construction, found the right passage for 20% of English and 3% of Arabic
questions, and read the whole table (evaluation report 2026-12-03, root cause C). The US labels are
English and part of the SFDA lists is Arabic, so each chunk is indexed with both stemmers, the
title weighted above the text.

The words are kept in `chunk_search`, one row per chunk that a trigger keeps in step, not in a new
column of `chunk`: adding a stored column rewrites the chunk table and all its indexes, which
needed about 670 MB free on Neon where 150 MB were left (run of 2026-12-06 failed with "project
size limit exceeded"). An index on the words worked out at query time was tried and ranked a
common word ("patient", 24,000 chunks) in 6.5 s, against milliseconds with the words stored.
"""

from collections.abc import Sequence

from alembic import op

from pharmavique.foundation.db.room import require_room

revision: str = "knowledge_0004"
down_revision: str | None = "knowledge_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"
# the words of 36,000 chunks with their GIN index (103 MB measured), and room to grow
NEEDS_FREE_MB = 130


def upgrade() -> None:
    require_room(op.get_bind(), NEEDS_FREE_MB, revision)
    # IMMUTABLE: the text search configurations are named, so the result depends on the text alone
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {SCHEMA}.chunk_words(title text, body text) RETURNS tsvector
        LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
            SELECT setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A')
                || setweight(to_tsvector('arabic'::regconfig, coalesce(title, '')), 'A')
                || setweight(to_tsvector('english'::regconfig, coalesce(body, '')), 'B')
                || setweight(to_tsvector('arabic'::regconfig, coalesce(body, '')), 'B')
        $$
        """
    )
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.chunk_search (
            chunk_id text PRIMARY KEY REFERENCES {SCHEMA}.chunk (chunk_id) ON DELETE CASCADE,
            words tsvector NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION knowledge.keep_chunk_words() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO knowledge.chunk_search (chunk_id, words)
            VALUES (NEW.chunk_id, knowledge.chunk_words(NEW.title, NEW.text))
            ON CONFLICT (chunk_id) DO UPDATE SET words = EXCLUDED.words;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        f"CREATE TRIGGER chunk_words_on_insert AFTER INSERT ON {SCHEMA}.chunk "
        f"FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.keep_chunk_words()"
    )
    # only when the words can differ: the daily refresh upserts every chunk it reads again
    op.execute(
        f"CREATE TRIGGER chunk_words_on_update AFTER UPDATE OF title, text ON {SCHEMA}.chunk "
        "FOR EACH ROW WHEN (OLD.title IS DISTINCT FROM NEW.title OR OLD.text IS DISTINCT FROM "
        f"NEW.text) EXECUTE FUNCTION {SCHEMA}.keep_chunk_words()"
    )
    op.execute(
        "INSERT INTO knowledge.chunk_search (chunk_id, words) "
        "SELECT chunk_id, knowledge.chunk_words(title, text) FROM knowledge.chunk "
        "ON CONFLICT (chunk_id) DO NOTHING"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_chunk_search_words ON {SCHEMA}.chunk_search "
        "USING gin (words)"
    )


def downgrade() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS chunk_words_on_update ON {SCHEMA}.chunk")
    op.execute(f"DROP TRIGGER IF EXISTS chunk_words_on_insert ON {SCHEMA}.chunk")
    op.execute(f"DROP FUNCTION IF EXISTS {SCHEMA}.keep_chunk_words()")
    op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.chunk_search")
    op.execute(f"DROP FUNCTION IF EXISTS {SCHEMA}.chunk_words(text, text)")
