"""Add a language model's answers about US label mentions, and load the committed table.

Revision ID: interactions_0004
Revises: interactions_0003
Create Date: 2026-12-06

A sentence of a US label that names another ingredient is not always about the two used together
("can be started after discontinuation of glatiramer"). `interactions-judge-mentions` asks a
language model about each and writes `data/interactions/label-mentions/verdicts.tsv`; the check
hides a sentence judged `no`, and only that sentence (by its fingerprint). The production database
gets the answers with this migration; later ones are loaded with `interactions-load-verdicts`.
Public label text only.
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "interactions_0004"
down_revision: str | None = "interactions_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "interactions"
TABLE = (
    Path(__file__).resolve().parents[6]
    / "data"
    / "interactions"
    / "label-mentions"
    / "verdicts.tsv"
)


def _rows() -> tuple[str, list[dict[str, str]]]:
    if not TABLE.exists():
        return "", []
    model, rows = "", []
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if line.startswith("# judged by "):
            model = line.removeprefix("# judged by ")
        elif line and not line.startswith(("#", "label_key\t")):
            label_key, other_key, quote_id, verdict = line.split("\t")
            rows.append(
                {
                    "label_key": label_key,
                    "other_key": other_key,
                    "quote_id": quote_id,
                    "verdict": verdict,
                }
            )
    return model, rows


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE {SCHEMA}.mention_verdict (
            label_key text NOT NULL,
            other_key text NOT NULL,
            quote_id text NOT NULL,
            verdict text NOT NULL CHECK (verdict IN ('yes', 'no', 'unclear')),
            model text NOT NULL,
            PRIMARY KEY (label_key, other_key, quote_id)
        )
        """
    )
    model, rows = _rows()
    if rows:
        table = sa.table(
            "mention_verdict",
            sa.column("label_key", sa.Text),
            sa.column("other_key", sa.Text),
            sa.column("quote_id", sa.Text),
            sa.column("verdict", sa.Text),
            sa.column("model", sa.Text),
            schema=SCHEMA,
        )
        op.bulk_insert(table, [{**row, "model": model} for row in rows])


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.mention_verdict")
