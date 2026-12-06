"""Add the synonyms of the diseases MeDIC names, from MONDO, and load the committed table.

Revision ID: interactions_0003
Revises: interactions_0002
Create Date: 2026-12-06

A label says "narrow-angle glaucoma" where MeDIC names "angle-closure glaucoma"; the
contraindication check reads the label with every exact synonym of the disease (evaluation
2026-12-03, root cause E). The rows come from `data/interactions/mondo/synonyms.tsv` (made by
`interactions-extract-mondo`), so the production database gets them with this migration; later
versions are loaded with `interactions-load-mondo`. Public ontology data only.
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "interactions_0003"
down_revision: str | None = "interactions_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "interactions"
TABLE = Path(__file__).resolve().parents[6] / "data" / "interactions" / "mondo" / "synonyms.tsv"


def _rows() -> tuple[str, list[dict[str, str]]]:
    if not TABLE.exists():
        return "", []
    version, rows = "", []
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if line.startswith("# MONDO "):
            version = line.removeprefix("# MONDO ").split(",", 1)[0]
        elif line and not line.startswith(("#", "disease_id\t")):
            term, name = line.split("\t", 1)
            rows.append({"disease_id": term, "synonym": name})
    return version, rows


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE {SCHEMA}.disease_synonym (
            disease_id text NOT NULL,
            synonym text NOT NULL,
            snapshot_id text NOT NULL,
            PRIMARY KEY (disease_id, synonym)
        )
        """
    )
    version, rows = _rows()
    if rows:
        table = sa.table(
            "disease_synonym",
            sa.column("disease_id", sa.Text),
            sa.column("synonym", sa.Text),
            sa.column("snapshot_id", sa.Text),
            schema=SCHEMA,
        )
        op.bulk_insert(table, [{**row, "snapshot_id": f"mondo-{version}"} for row in rows])


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.disease_synonym")
