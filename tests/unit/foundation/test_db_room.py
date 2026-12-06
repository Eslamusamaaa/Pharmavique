"""The room a migration needs on a database with a size limit (Neon's free plan: 1,024 MB)."""

import re
from pathlib import Path

import pytest

from pharmavique.foundation.db.room import NotEnoughRoom, check_room

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = sorted(ROOT.glob("src/pharmavique/*/infrastructure/migrations/versions/*.py"))
# statements that write a table or a large index again in full before the old one is let go
_REWRITES = re.compile(
    r"GENERATED ALWAYS AS[\s\S]*?STORED|ALTER COLUMN \w+ TYPE|\bTYPE \w+\(\d+\) USING"
    r"|VACUUM FULL|\bCLUSTER\b|USING hnsw",
    re.IGNORECASE,
)


def test_there_is_room_when_the_limit_minus_what_is_used_covers_the_need() -> None:
    check_room(limit_mb=1024, used_mb=600, needs_mb=380, what="knowledge_0007")


def test_a_migration_without_room_stops_with_the_numbers() -> None:
    with pytest.raises(NotEnoughRoom) as raised:
        check_room(limit_mb=1024, used_mb=874, needs_mb=380, what="knowledge_0007")

    message = str(raised.value)
    assert "knowledge_0007" in message
    assert "380 MB" in message
    assert "150 MB" in message  # what is free
    assert "1024 MB" in message


def test_no_limit_means_no_check() -> None:
    check_room(limit_mb=None, used_mb=5000, needs_mb=380, what="anything")


def test_the_migrations_are_found() -> None:
    assert len(MIGRATIONS) > 20


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_a_migration_that_rewrites_a_table_or_builds_a_vector_index_checks_the_room(
    path: Path,
) -> None:
    source = path.read_text(encoding="utf-8")
    upgrade = source.split("def upgrade", 1)[-1].split("def downgrade", 1)[0]
    if path.name == "0002_add_chunk_vector_index.py":
        return  # applied on Neon 2026-12-03, before the check existed
    if _REWRITES.search(upgrade):
        assert "NEEDS_FREE_MB" in source
        assert "require_room(" in upgrade
