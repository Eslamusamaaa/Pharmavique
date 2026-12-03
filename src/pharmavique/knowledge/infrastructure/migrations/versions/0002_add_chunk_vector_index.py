"""Add the HNSW index on the chunk vectors (cosine distance, the `<=>` the retrieval orders by).

Revision ID: knowledge_0002
Revises: knowledge_0001
Create Date: 2026-12-03

Without it every question compared the query with all 36,000 vectors (19 s measured on Neon).
The filters of the retrieval (model, register numbers) run after the index scan, so the query
turns on `hnsw.iterative_scan` to keep scanning until it has enough rows (pgvector 0.8).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "knowledge_0002"
down_revision: str | None = "knowledge_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "knowledge"


def upgrade() -> None:
    # the default 64 MB is smaller than the graph of 36,000 vectors of 1024 dimensions
    op.execute("SET LOCAL maintenance_work_mem = '256MB'")
    # a parallel build puts that memory in shared memory, which Docker caps at 64 MB
    op.execute("SET LOCAL max_parallel_maintenance_workers = 0")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_chunk_embedding_hnsw ON {SCHEMA}.chunk "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.ix_chunk_embedding_hnsw")
