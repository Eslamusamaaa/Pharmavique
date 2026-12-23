"""When SFDA published a row of one of its lists, as the row itself says."""

from collections.abc import Mapping
from datetime import date, datetime

# the site writes the day ("2026-11-04"), or the month in several ways ("Sep,2022", "Aug ,2026",
# "April, 2026"): the first day of that month stands for it
_FORMS = (("Date", "%Y-%m-%d"), ("Month", "%b,%Y"), ("Month", "%B,%Y"))


def published_on(cells: Mapping[str, str]) -> date | None:
    """The day (or the month's first day) the row states, or None when it states none readable."""
    for label, form in _FORMS:
        try:
            return datetime.strptime("".join(cells.get(label, "").split()), form).date()
        except ValueError:
            continue
    return None
