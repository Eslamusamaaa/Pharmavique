"""What misread names turned out to be, and who agreed to that being kept.

Revision ID: recognition_0002
Revises: recognition_0001
Create Date: 2026-12-24

One row a person and word. Row-level security as in recognition_0001.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "recognition_0002"
down_revision: str | None = "recognition_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSENTS = "recognition.correction_consents"
CORRECTIONS = "recognition.corrections"
VISIBLE = (
    "user_id::text = current_setting('app.user_id', true) "
    "OR current_setting('app.system', true) = 'on'"
)


def upgrade() -> None:
    op.execute(
        f"CREATE TABLE {CONSENTS} (user_id uuid PRIMARY KEY, agreed boolean NOT NULL, "
        "answered_at timestamptz NOT NULL)"
    )
    op.execute(
        f"CREATE TABLE {CORRECTIONS} (word text NOT NULL, user_id uuid NOT NULL, "
        "brand text NOT NULL, corrected_at timestamptz NOT NULL, PRIMARY KEY (word, user_id), "
        "CONSTRAINT ck_corrections_word CHECK (length(word) BETWEEN 4 AND 60))"
    )
    op.execute(f"CREATE INDEX ix_corrections_user ON {CORRECTIONS} (user_id)")
    for table in (CONSENTS, CORRECTIONS):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY own_rows ON {table} USING ({VISIBLE}) WITH CHECK ({VISIBLE})")


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {CORRECTIONS}")
    op.execute(f"DROP TABLE IF EXISTS {CONSENTS}")
