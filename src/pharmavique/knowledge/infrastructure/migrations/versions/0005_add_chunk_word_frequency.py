"""Add how many chunks hold each search word, so a rare word (a drug name) weighs more.

Revision ID: knowledge_0005
Revises: knowledge_0004
Create Date: 2026-12-06

The word search ranked by `ts_rank_cd`, where every query word counts the same: "patient" is in 68%
of the chunks and "Glypressin" in 2, so a question about Glypressin's risks found passages about
risks (evaluation 2026-12-06). The search now weighs each word by its rarity (the BM25 inverse
document frequency), read from this view; the chunk store refreshes it after every change.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "knowledge_0005"
down_revision: str | None = "knowledge_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE MATERIALIZED VIEW IF NOT EXISTS knowledge.word_frequency AS "
        "SELECT word, ndoc AS chunks FROM ts_stat('SELECT words FROM knowledge.chunk_search')"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_word_frequency_word "
        "ON knowledge.word_frequency (word)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS knowledge.word_frequency")
