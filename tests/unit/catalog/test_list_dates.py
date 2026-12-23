"""The publication date of a list row, in the ways the site writes it."""

from datetime import date

import pytest

from pharmavique.catalog.domain.list_dates import published_on


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        ({"Date": "2026-11-04"}, date(2026, 11, 4)),
        ({"Month": "Sep,2022"}, date(2022, 9, 1)),
        ({"Month": "Aug, 2024"}, date(2024, 8, 1)),
        ({"Month": "Aug ,2026"}, date(2026, 8, 1)),
        ({"Month": "April, 2026"}, date(2026, 4, 1)),
        ({"Date": "soon"}, None),
        ({"Title": "x"}, None),
    ],
)
def test_every_way_the_site_writes_a_date_is_read(
    cells: dict[str, str], expected: date | None
) -> None:
    assert published_on(cells) == expected
