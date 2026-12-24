"""Family members of an account, and whose each medicine, allergy and alert is.

Revision ID: watchlist_0007
Revises: watchlist_0006
Create Date: 2026-12-24

`member_id` is null for the account holder, so every row there is now stays theirs. The foreign key
holds the account and the member together: a row can never name another account's member, and
deleting a member deletes their rows. The old keys stay until watchlist_0008, because the version
that runs while this is applied names them in its ON CONFLICT.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "watchlist_0007"
down_revision: str | None = "watchlist_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MEMBERS = "watchlist.members"
KEYS = {"saved_medicines": "register_number", "allergies": "key", "alerts": "event_id"}
VISIBLE = (
    "user_id::text = current_setting('app.user_id', true) "
    "OR current_setting('app.system', true) = 'on'"
)


def upgrade() -> None:
    op.execute(
        f"CREATE TABLE {MEMBERS} (user_id uuid NOT NULL, id uuid NOT NULL, "
        "label text NOT NULL CHECK (length(label) BETWEEN 1 AND 40), "
        "added_at timestamptz NOT NULL, PRIMARY KEY (user_id, id))"
    )
    op.execute(f"ALTER TABLE {MEMBERS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {MEMBERS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY own_rows ON {MEMBERS} USING ({VISIBLE}) WITH CHECK ({VISIBLE})")
    for table, key in KEYS.items():
        op.execute(
            f"ALTER TABLE watchlist.{table} ADD COLUMN member_id uuid, "
            f"ADD CONSTRAINT fk_{table}_member FOREIGN KEY (user_id, member_id) "
            f"REFERENCES {MEMBERS} (user_id, id) ON DELETE CASCADE, "
            f"ADD CONSTRAINT uq_{table}_person "
            f"UNIQUE NULLS NOT DISTINCT (user_id, member_id, {key})"
        )


def downgrade() -> None:
    # row-level security hides every row from a session that does not say it is the system
    op.execute("SELECT set_config('app.system', 'on', true)")
    op.execute(f"DELETE FROM {MEMBERS}")  # noqa: S608
    for table in KEYS:
        op.execute(f"ALTER TABLE watchlist.{table} DROP COLUMN member_id CASCADE")
    op.execute(f"DROP TABLE {MEMBERS}")
