"""Let two people of one account have the same medicine, allergy or alert.

Revision ID: watchlist_0008
Revises: watchlist_0007
Create Date: 2026-12-24

Drops the keys that allowed one row an account. Apply it only when the version that names the keys
of watchlist_0007 is running. Going back deletes the members, whose rows the old keys may refuse.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "watchlist_0008"
down_revision: str | None = "watchlist_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = {
    "saved_medicines": ("saved_medicines_pkey", "PRIMARY KEY (user_id, register_number)"),
    "allergies": ("allergies_pkey", "PRIMARY KEY (user_id, key)"),
    "alerts": ("uq_alerts_user_event", "UNIQUE (user_id, event_id)"),
}


def upgrade() -> None:
    for table, (name, _) in OLD.items():
        op.execute(f"ALTER TABLE watchlist.{table} DROP CONSTRAINT {name}")


def downgrade() -> None:
    # row-level security hides every row from a session that does not say it is the system
    op.execute("SELECT set_config('app.system', 'on', true)")
    op.execute("DELETE FROM watchlist.members")
    for table, (name, key) in OLD.items():
        op.execute(f"ALTER TABLE watchlist.{table} ADD CONSTRAINT {name} {key}")
