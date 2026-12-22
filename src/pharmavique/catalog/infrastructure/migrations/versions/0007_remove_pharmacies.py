"""Remove the licensed pharmacies: their list rows and the city points (ADR-032).

Revision ID: catalog_0007
Revises: catalog_0006
Create Date: 2026-12-22

The pharmacy finder was removed on the owner's request. The downgrade creates the empty table again;
the rows came from SFDA's public list and from a geocoder, and are not brought back.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "catalog_0007"
down_revision: str | None = "catalog_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "catalog"


def upgrade() -> None:
    # links to products go with their row (ON DELETE CASCADE)
    op.execute("DELETE FROM catalog.source_list_rows WHERE list_name = 'pharmacies'")
    op.drop_table("city_locations", schema=SCHEMA)


def downgrade() -> None:
    op.create_table(
        "city_locations",
        sa.Column("market", sa.String(2), primary_key=True),
        sa.Column("city_key", sa.Text(), primary_key=True),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trust", sa.String(32), nullable=False),
        sa.CheckConstraint("latitude between -90 and 90", name="ck_city_locations_lat"),
        sa.CheckConstraint("longitude between -180 and 180", name="ck_city_locations_lon"),
        schema=SCHEMA,
    )
