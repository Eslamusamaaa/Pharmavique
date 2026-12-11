"""Is a crawl run healthy, and has every scheduled retailer been crawled (plan v4, section 0.4).

A run that brings back nothing, far fewer addresses than usual, or not one medicine, or that the
site refused, is a failure the job reports with a non-zero exit, never a quiet success. The run's
own status (`lifecycle.classify_run`) still decides what the data may be used for; this decides
whether a person must be told.
"""

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from pharmavique.offers.domain.model import RunStatus

__all__ = ["DROP_ALARM", "NO_DRUG_SAMPLE", "Health", "Verdict", "judge_run", "silent_retailers"]

DROP_ALARM = 0.40  # fewer product addresses than 60 % of the week's median is an alarm
HISTORY_DAYS = 7
NO_DRUG_SAMPLE = 100  # product pages read in one run before "no medicine at all" means something
_READ = ("new", "changed", "unchanged", "not_a_drug", "unclassified")


class Health(StrEnum):
    OK = "ok"
    BLOCKED = "blocked"  # the site refused (401, 403, 429) or robots.txt could not be read
    FAILED = "failed"  # the run could not do its work (the sitemap could not be read)
    ZERO = "zero"  # not one product address
    DEGRADED = "degraded"  # far fewer addresses than this week's runs saw
    NO_DRUGS = "no_drugs"  # many product pages and not one medicine: the category rules broke


@dataclass(frozen=True, slots=True)
class Verdict:
    health: Health
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.health is Health.OK


def judge_run(
    status: RunStatus,
    counters: Mapping[str, int],
    week: Sequence[int],
    message: str | None = None,
) -> Verdict:
    """`week`: the product addresses seen by this retailer's earlier runs of the last 7 days."""
    if status is RunStatus.BLOCKED:
        return Verdict(Health.BLOCKED, f"the site refused: {message or 'no reason given'}")
    discovered = counters.get("discovered", 0)
    if discovered == 0:
        why = f" ({message})" if message else ""
        return Verdict(Health.ZERO, f"not one product address{why}")
    if status is RunStatus.FAILED:
        return Verdict(Health.FAILED, message or "the run failed")
    if week:
        median = statistics.median(week)
        if discovered < (1 - DROP_ALARM) * median:
            drop = 1 - discovered / median
            return Verdict(
                Health.DEGRADED,
                f"{discovered} product addresses, {drop:.0%} fewer than this week's median "
                f"of {median:g}",
            )
    read = sum(counters.get(key, 0) for key in _READ)
    if read >= NO_DRUG_SAMPLE and counters.get("category_medicine", 0) == 0:
        return Verdict(
            Health.NO_DRUGS,
            f"{read} product pages read and not one medicine: the site's category names may "
            "have changed",
        )
    return Verdict(Health.OK)


def history_start(now: datetime) -> datetime:
    return now - timedelta(days=HISTORY_DAYS)


def silent_retailers(
    last_runs: Mapping[str, datetime | None], wanted: Sequence[str], now: datetime, hours: float
) -> list[str]:
    """The scheduled retailers with no run started in the last `hours`, in the order asked."""
    limit = now - timedelta(hours=hours)
    return [r for r in wanted if (last := last_runs.get(r)) is None or last < limit]
