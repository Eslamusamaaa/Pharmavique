"""Drop the HNSW index on the chunk vectors, before they are stored at half precision.

Revision ID: knowledge_0006
Revises: knowledge_0005
Create Date: 2026-12-06

A migration of its own so that its 280 MB are free before `knowledge_0007` rewrites the table:
space a dropped index held comes back only when its transaction commits, and every migration
commits on its own (`transaction_per_migration` in `migrations/env.py`). Until `knowledge_0007`
builds the new index, the search by meaning reads every vector (19 s measured on Neon).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "knowledge_0006"
down_revision: str | None = "knowledge_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"


def upgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.ix_chunk_embedding_hnsw")


def downgrade() -> None:
    # the same index as knowledge_0002, on the full-precision vectors knowledge_0007 gives back
    op.execute("SET LOCAL maintenance_work_mem = '256MB'")
    op.execute("SET LOCAL max_parallel_maintenance_workers = 0")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_chunk_embedding_hnsw ON {SCHEMA}.chunk "
        "USING hnsw (embedding vector_cosine_ops)"
    )
