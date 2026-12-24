"""An optional expiry date and buy-again date on a saved medicine, and their two alerts.

Revision ID: watchlist_0006
Revises: watchlist_0005
Create Date: 2026-12-24

Each date keeps when it was written, so nobody is reminded of what they have just typed. Row-level
security is unchanged: the table policy already limits every row to its owner.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "watchlist_0006"
down_revision: str | None = "watchlist_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "'price_changed', 'withdrawn', 'relisted', 'shortage', 'shortage_resolved', 'safety_notice'"
NEW = "'expiry_soon', 'buy_again_soon'"


def _allow(kinds: str) -> None:
    op.execute("ALTER TABLE watchlist.alerts DROP CONSTRAINT ck_alerts_kind")
    op.execute(
        f"ALTER TABLE watchlist.alerts ADD CONSTRAINT ck_alerts_kind CHECK (kind IN ({kinds}))"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE watchlist.saved_medicines "
        "ADD COLUMN expires_on date, ADD COLUMN expires_on_set_at timestamptz, "
        "ADD COLUMN buy_again_on date, ADD COLUMN buy_again_on_set_at timestamptz"
    )
    _allow(f"{OLD}, {NEW}")


def downgrade() -> None:
    # row-level security hides every row from a session that does not say it is the system
    op.execute("SELECT set_config('app.system', 'on', true)")
    op.execute(f"DELETE FROM watchlist.alerts WHERE kind IN ({NEW})")  # noqa: S608
    _allow(OLD)
    op.execute(
        "ALTER TABLE watchlist.saved_medicines "
        "DROP COLUMN expires_on, DROP COLUMN expires_on_set_at, "
        "DROP COLUMN buy_again_on, DROP COLUMN buy_again_on_set_at"
    )
