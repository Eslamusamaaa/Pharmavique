"""Run health (plan v4, section 0.4): a run that brings back nothing, much less than usual, or no
drugs at all, or that the site refused, fails loudly instead of passing as a success."""

from datetime import UTC, datetime, timedelta

from pharmavique.offers.domain.health import Health, judge_run, silent_retailers
from pharmavique.offers.domain.model import RunStatus

NOW = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)


def counters(discovered: int, **more: int) -> dict[str, int]:
    return {"discovered": discovered, **more}


def test_a_normal_run_is_healthy() -> None:
    verdict = judge_run(
        RunStatus.COMPLETE, counters(1000, new=50, category_medicine=20), [990, 1000, 1010]
    )
    assert verdict.health is Health.OK
    assert verdict.ok
    assert verdict.reason is None


def test_a_refused_run_is_blocked_with_its_reason() -> None:
    verdict = judge_run(RunStatus.BLOCKED, counters(0), [], message="HTTP 403 for https://s/")
    assert verdict.health is Health.BLOCKED
    assert not verdict.ok
    assert verdict.reason is not None
    assert "HTTP 403" in verdict.reason


def test_no_product_address_at_all_is_a_failure_even_on_the_first_run() -> None:
    verdict = judge_run(RunStatus.FAILED, counters(0), [])
    assert verdict.health is Health.ZERO
    assert not verdict.ok


def test_a_drop_of_more_than_forty_percent_against_the_weeks_median_is_degraded() -> None:
    # median of the week is 1000; 599 is a 40.1 % drop
    verdict = judge_run(RunStatus.COMPLETE, counters(599), [1000, 980, 1020])
    assert verdict.health is Health.DEGRADED
    assert verdict.reason is not None
    assert "1000" in verdict.reason


def test_a_drop_of_exactly_forty_percent_is_still_healthy() -> None:
    assert judge_run(RunStatus.COMPLETE, counters(600), [1000]).health is Health.OK


def test_many_product_pages_and_not_one_medicine_means_the_category_rules_broke() -> None:
    # a quiet zero: the site renamed its medicine category, every page reads as unclassified
    verdict = judge_run(RunStatus.COMPLETE, counters(5000, unclassified=150), [5000])
    assert verdict.health is Health.NO_DRUGS


def test_a_short_trial_without_medicines_is_not_an_alarm() -> None:
    assert judge_run(RunStatus.PARTIAL, counters(5000, not_a_drug=20), []).health is Health.OK


def test_a_failed_run_with_addresses_is_still_a_failure() -> None:
    verdict = judge_run(RunStatus.FAILED, counters(10), [], message="sitemap answered 500")
    assert verdict.health is Health.FAILED
    assert verdict.reason is not None
    assert "500" in verdict.reason


def test_a_retailer_without_a_run_in_the_last_26_hours_is_reported() -> None:
    last = {
        "nahdi": NOW - timedelta(hours=3),
        "whites": NOW - timedelta(hours=27),
        "alaziz": None,
    }
    assert silent_retailers(last, ["nahdi", "whites", "alaziz"], NOW, hours=26) == [
        "whites",
        "alaziz",
    ]
