"""Create the recognition schema: which product each person says a barcode is.

Revision ID: recognition_0001
Revises:
Create Date: 2026-12-24

One row a person and barcode (`user_id`; no foreign key, the person lives in the identity schema).
Row-level security is on and forced, as in the watchlist schema: a query sees only the rows whose
`user_id` equals the transaction's `app.user_id`, or every row when it sets `app.system` to 'on'
(counting how many people agree). With neither set, nothing is visible.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "recognition_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("recognition",)
depends_on: str | Sequence[str] | None = None

SCHEMA = "recognition"
TABLE = f"{SCHEMA}.barcode_confirmations"
VISIBLE = (
    "user_id::text = current_setting('app.user_id', true) "
    "OR current_setting('app.system', true) = 'on'"
)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    op.execute(
        f"""
        CREATE TABLE {TABLE} (
            gtin text NOT NULL,
            user_id uuid NOT NULL,
            register_number text NOT NULL,
            confirmed_at timestamptz NOT NULL,
            PRIMARY KEY (gtin, user_id),
            CONSTRAINT ck_barcode_confirmations_gtin CHECK (gtin ~ '^[0-9]{{14}}$')
        )
        """
    )
    op.execute(f"CREATE INDEX ix_barcode_confirmations_user ON {TABLE} (user_id)")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY own_rows ON {TABLE} USING ({VISIBLE}) WITH CHECK ({VISIBLE})")


def downgrade() -> None:
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
