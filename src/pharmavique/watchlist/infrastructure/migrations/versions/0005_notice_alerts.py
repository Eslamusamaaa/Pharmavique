"""Alerts about shortages and safety notices, next to price changes and withdrawals.

Revision ID: watchlist_0005
Revises: watchlist_0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "watchlist_0005"
down_revision: str | None = "watchlist_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "'price_changed', 'withdrawn', 'relisted'"
NEW = "'shortage', 'shortage_resolved', 'safety_notice'"


def _allow(kinds: str) -> None:
    op.execute("ALTER TABLE watchlist.alerts DROP CONSTRAINT ck_alerts_kind")
    op.execute(
        f"ALTER TABLE watchlist.alerts ADD CONSTRAINT ck_alerts_kind CHECK (kind IN ({kinds}))"
    )


def upgrade() -> None:
    _allow(f"{OLD}, {NEW}")


def downgrade() -> None:
    # row-level security hides every row from a session that does not say it is the system
    op.execute("SELECT set_config('app.system', 'on', true)")
    op.execute(f"DELETE FROM watchlist.alerts WHERE kind IN ({NEW})")  # noqa: S608
    _allow(OLD)
