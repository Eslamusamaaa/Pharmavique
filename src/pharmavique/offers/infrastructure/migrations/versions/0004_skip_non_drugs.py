"""Remember the addresses of products that are not drugs, so a crawl does not fetch them again.

Revision ID: offers_0004
Revises: offers_0003
Create Date: 2026-12-11

Owner's decision 2026-12-11: drugs only. `not_a_drug` is a cosmetic, device or supplement page;
`unclassified` is a product whose category the rules do not know yet. Downgrade deletes those rows
(they are only a "do not fetch" memory) and restores the old reasons.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "offers_0004"
down_revision: str | None = "offers_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "offers"
OLD = "'not_a_product', 'gone', 'duplicate_url'"
NEW = OLD + ", 'not_a_drug', 'unclassified'"


def _reasons(allowed: str) -> None:
    op.execute(f"ALTER TABLE {SCHEMA}.skipped_url DROP CONSTRAINT ck_skipped_url_reason")
    op.execute(
        f"ALTER TABLE {SCHEMA}.skipped_url ADD CONSTRAINT ck_skipped_url_reason "
        f"CHECK (reason IN ({allowed}))"
    )


def upgrade() -> None:
    _reasons(NEW)


def downgrade() -> None:
    op.execute("DELETE FROM offers.skipped_url WHERE reason IN ('not_a_drug', 'unclassified')")
    _reasons(OLD)
