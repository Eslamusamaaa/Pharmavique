"""A label saved before the kept sections changed is fetched again; a current one is kept."""

import json
from pathlib import Path

from pharmavique.bootstrap.labels_cli import LABEL_FORMAT, Registers, is_current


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


def _label_file(path: Path, key: str, set_id: str, routes: list[str] | None = None) -> None:
    label = {
        "generic_name": key.upper(),
        "set_id": set_id,
        "effective_time": "2025-01-01",
        "text": "Interactions.",
        "sections": {"adverse_reactions": f"Side effects of {set_id}."},
        "source_ref": f"https://dailymed.example/{set_id}",
        "fetched_at": "2026-12-02T00:00:00+00:00",
    }
    if routes is not None:
        label["routes"] = routes
    path.write_text(json.dumps({"key": key, "label": label, "format": LABEL_FORMAT}))


def test_each_use_of_an_ingredient_gets_the_label_for_that_use(tmp_path: Path) -> None:
    from pharmavique.bootstrap.labels_cli import _cache_path, _documents

    _label_file(tmp_path / "zorvamycin.json", "zorvamycin", "old")  # the label of before
    _label_file(_cache_path(tmp_path, "zorvamycin", "eye"), "zorvamycin", "drops", ["OPHTHALMIC"])
    _label_file(
        _cache_path(tmp_path, "zorvamycin", "injection"), "zorvamycin", "old", ["INTRAVENOUS"]
    )
    by_key = {
        "zorvamycin": ("ZORVAMYCIN", {"eye": {"E1", "E2"}, "injection": {"I1"}, None: {"U1"}})
    }

    documents = {(d.row_key, d.register_numbers) for d in _documents(tmp_path, by_key)}
    titles = {d.row_key: d.title for d in _documents(tmp_path, by_key)}

    # the label of before keeps its row key (its chunks and vectors stay) and serves both the
    # injection and the products whose form says nothing about their use
    assert ("zorvamycin:adverse_reactions", ("I1", "U1")) in documents
    assert ("zorvamycin@drops:adverse_reactions", ("E1", "E2")) in documents
    assert "ophthalmic" in titles["zorvamycin@drops:adverse_reactions"]


def test_a_use_without_its_own_label_gets_none(tmp_path: Path) -> None:
    from pharmavique.bootstrap.labels_cli import _cache_path, _documents

    _label_file(tmp_path / "zorvamycin.json", "zorvamycin", "old")
    _cache_path(tmp_path, "zorvamycin", "eye").write_text(
        json.dumps({"key": "zorvamycin", "label": None, "format": LABEL_FORMAT})
    )
    by_key: Registers = {"zorvamycin": ("ZORVAMYCIN", {"eye": {"E1"}})}

    assert _documents(tmp_path, by_key) == []
