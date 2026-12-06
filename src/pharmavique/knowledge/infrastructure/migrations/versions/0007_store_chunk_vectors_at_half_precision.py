"""Store the chunk vectors at half precision (`halfvec`) and index them again.

Revision ID: knowledge_0007
Revises: knowledge_0006
Create Date: 2026-12-06

A vector of 1,024 numbers took 4 KB, and its HNSW index 280 MB on Neon, whose free plan holds
1,024 MB in all (a migration failed for want of room on 2026-12-06). At 2 bytes a number the
vectors halve and the index went from 281 MB to 93 MB (measured locally). Changing the type
rewrites the chunk table, which also drops the space of the old row versions. The retrieval
evaluation was run again after the change (docs/RAG_EVALUATION.md).
"""

from collections.abc import Sequence

from alembic import op

from pharmavique.foundation.db.room import require_room

revision: str = "knowledge_0007"
down_revision: str | None = "knowledge_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"
# The rewritten table (160 MB for 36,000 chunks, measured) and the new index (93 MB) stand
# beside the old table until the commit; the old index went in knowledge_0006.
NEEDS_FREE_MB = 280


def _index(opclass: str) -> None:
    # the default 64 MB is smaller than the graph of 36,000 vectors of 1024 dimensions
    op.execute("SET LOCAL maintenance_work_mem = '256MB'")
    # a parallel build puts that memory in shared memory, which Docker caps at 64 MB
    op.execute("SET LOCAL max_parallel_maintenance_workers = 0")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_chunk_embedding_hnsw ON {SCHEMA}.chunk "
        f"USING hnsw (embedding {opclass})"
    )


def upgrade() -> None:
    require_room(op.get_bind(), NEEDS_FREE_MB, revision)
    op.execute(
        f"ALTER TABLE {SCHEMA}.chunk ALTER COLUMN embedding TYPE halfvec(1024) "
        "USING embedding::halfvec(1024)"
    )
    _index("halfvec_cosine_ops")


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.ix_chunk_embedding_hnsw")
    op.execute(
        f"ALTER TABLE {SCHEMA}.chunk ALTER COLUMN embedding TYPE vector(1024) "
        "USING embedding::vector(1024)"
    )
