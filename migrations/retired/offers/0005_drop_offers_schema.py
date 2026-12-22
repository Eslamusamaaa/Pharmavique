"""Drop the pharmacy listings: the offers context was removed (ADR-029).

Revision ID: offers_0005
Revises: offers_0004
Create Date: 2026-12-22

The owner asked for everything about pharmacies to go, stored listings included. The older offers
migrations moved to this folder unchanged, because databases record `offers_0004` and Alembic must
still find it. The downgrade creates the tables again, empty: the listings cannot come back.
"""

import runpy
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "offers_0005"
down_revision: str | None = "offers_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BEFORE = (
    "0001_create_offers_schema.py",
    "0002_skipped_urls_and_run_counters.py",
    "0003_listing_images.py",
    "0004_skip_non_drugs.py",
)


def upgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS offers CASCADE")


def downgrade() -> None:
    for name in _BEFORE:
        runpy.run_path(str(Path(__file__).with_name(name)))["upgrade"]()
