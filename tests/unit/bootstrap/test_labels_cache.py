"""A label saved before the kept sections changed is fetched again; a current one is kept."""

import json
from pathlib import Path

from pharmavique.bootstrap.labels_cli import LABEL_FORMAT, is_current


def test_a_label_saved_in_the_current_format_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "warfarin.json"
    path.write_text(json.dumps({"key": "warfarin", "label": None, "format": LABEL_FORMAT}))

    assert is_current(path)


def test_an_older_or_missing_file_is_fetched_again(tmp_path: Path) -> None:
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"key": "old", "label": None}))

    assert not is_current(old)
    assert not is_current(tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert not is_current(broken)


def test_a_long_ingredient_key_gets_a_short_stable_file_name(tmp_path: Path) -> None:
    from pharmavique.bootstrap.labels_cli import _cache_path

    key = " ".join(f"ingredient{i}" for i in range(40))  # a nutrition mix lists dozens

    path = _cache_path(tmp_path, key)

    assert len(path.name) <= 100
    assert path == _cache_path(tmp_path, key)
    assert path != _cache_path(tmp_path, key + " other")
    assert _cache_path(tmp_path, "warfarin").name == "warfarin.json"


def _saved(path: Path, key: str, generic_name: str | None, fmt: int) -> Path:
    label = None
    if generic_name is not None:
        label = {"generic_name": generic_name, "text": "Interactions.", "sections": {}}
    path.write_text(json.dumps({"key": key, "label": label, "format": fmt}))
    return path


def test_a_label_of_before_that_still_names_the_ingredient_is_kept_as_it_is(
    tmp_path: Path,
) -> None:
    from pharmavique.bootstrap.labels_cli import kept_from_before

    path = _saved(tmp_path / "zorvastatin.json", "zorvastatin", "ZORVASTATIN SODIUM", 2)

    assert kept_from_before(path)
    saved = json.loads(path.read_text())
    assert saved["format"] == LABEL_FORMAT  # upgraded in place: its chunks and vectors stay
    assert saved["label"]["generic_name"] == "ZORVASTATIN SODIUM"
    assert is_current(path)


def test_a_label_of_before_for_another_product_or_none_is_fetched_again(tmp_path: Path) -> None:
    from pharmavique.bootstrap.labels_cli import kept_from_before

    combo = _saved(tmp_path / "a.json", "zorvastatin", "ZORVASTATIN-PLENAZIDE", 2)
    nothing = _saved(tmp_path / "b.json", "plenol", None, 2)

    assert not kept_from_before(combo)
    assert not kept_from_before(nothing)
    assert not is_current(combo)
