"""The label mention rules and the model's answers on 50 mentions read by hand (2026-12-06).

No model is called: the answers it gave are in the file. A new rule must not show a sentence the
review found wrong, nor hide more right ones. The rules were adjusted after reading this sample
(three wrong sentences), so it is no longer an unseen test of them; the model's answers are.
"""

import csv
from pathlib import Path

from pharmavique.interactions.application.mentions import _same_or_vehicle
from pharmavique.interactions.domain.label_mentions import mention
from pharmavique.interactions.domain.names import candidate_keys

SAMPLE = Path(__file__).with_name("reviewed_label_mentions.tsv")


def _rows() -> list[dict[str, str]]:
    with SAMPLE.open(encoding="utf-8") as handle:
        lines = [line for line in handle if not line.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


def _found_by_rules(row: dict[str, str]) -> bool:
    if _same_or_vehicle(row["label"], row["other"]):
        return False
    return mention([row["sentence"]], candidate_keys(row["other"])) is not None


def _count(shown: list[tuple[str, bool]]) -> dict[str, int]:
    return {
        f"{reviewed}_{'shown' if is_shown else 'hidden'}": sum(
            1 for r, s in shown if r == reviewed and s == is_shown
        )
        for reviewed in ("right", "wrong")
        for is_shown in (True, False)
    }


def test_the_sample_holds_50_reviewed_mentions() -> None:
    rows = _rows()
    assert len(rows) == 50
    assert {r["reviewed"] for r in rows} == {"right", "wrong"}
    assert sum(r["reviewed"] == "wrong" for r in rows) == 9


def test_the_rules_alone_show_every_right_mention_and_3_of_the_9_wrong_ones() -> None:
    counts = _count([(r["reviewed"], _found_by_rules(r)) for r in _rows()])

    assert counts == {"right_shown": 41, "right_hidden": 0, "wrong_shown": 3, "wrong_hidden": 6}


def test_with_the_model_answers_no_wrong_mention_is_shown_and_one_right_one_is_hidden() -> None:
    counts = _count([(r["reviewed"], _found_by_rules(r) and r["model"] != "no") for r in _rows()])

    # hidden right one: the lidocaine label lists benzocaine among drugs that add to the risk of
    # methemoglobinemia; the model read it as a list of examples
    assert counts == {"right_shown": 40, "right_hidden": 1, "wrong_shown": 0, "wrong_hidden": 9}
