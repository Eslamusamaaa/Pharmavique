"""The scan evaluation tool: its drawing, its brand comparison and its label file."""

import importlib.util
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

from pharmavique.recognition.domain.scans import ScanKind

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "scan_eval.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("scan_eval", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_eval"] = module
    spec.loader.exec_module(module)
    return module


def items(tool, count: int):
    names = ["PANADOL EXTRA 500MG TAB", "BRUFEN 400 MG", "AUGMENTIN 625 MG TAB", "CONCOR 5 MG",
             "VOLTAREN 50 MG TAB", "NEXIUM 40MG", "ZYRTEC 10 MG", "LIPITOR 20MG"]  # fmt: skip
    return [tool.Item(str(i), n, tool.brand_of(n)) for i, n in enumerate(names[:count])]


@pytest.mark.parametrize(
    ("kind", "count", "size"),
    [
        (ScanKind.BOX, 1, (900, 600)),
        (ScanKind.PRESCRIPTION, 4, (1000, 1300)),
        (ScanKind.SHELF, 8, (1600, 1000)),
    ],
)
def test_each_kind_of_picture_is_drawn_as_a_real_png(tool, kind, count, size) -> None:
    import random

    data = tool.make_picture(kind, items(tool, count), random.Random(1))  # noqa: S311

    image = Image.open(io.BytesIO(data))
    assert image.format == "PNG"
    assert image.size == size


def test_a_brand_matches_however_the_model_wrote_the_rest(tool) -> None:
    brand = tool.brand_of("PANADOL EXTRA 500MG TAB")

    assert tool.same_brand("Panadol Extra", brand)
    assert tool.same_brand("PANADOL EXTRA 500 mg tablets", brand)
    assert not tool.same_brand("BRUFEN 400", brand)
    assert not tool.same_brand("", brand)


def test_the_label_file_gives_the_register_numbers_of_each_picture(tool, tmp_path: Path) -> None:
    (tmp_path / "labels.csv").write_text(
        "file,register_numbers\nshelf1.jpg,0902221712;0211234420\nbox.png,1802256914\n",
        encoding="utf-8",
    )

    rows = tool.read_labels(tmp_path)

    assert rows == [
        (tmp_path / "shelf1.jpg", ["0902221712", "0211234420"]),
        (tmp_path / "box.png", ["1802256914"]),
    ]


def test_the_tally_reports_nothing_expected_without_dividing_by_zero(tool, capsys) -> None:
    tool.report(ScanKind.BOX, tool.Tally())

    assert "n/a" in capsys.readouterr().out


# ---- real photos: labels with their source, failure cases, the confidence trade-off -----------


def test_the_committed_label_file_carries_kind_source_and_notes(tool, tmp_path: Path) -> None:
    labels = tmp_path / "labels.csv"
    labels.write_text(
        "file,kind,register_numbers,source_url,notes\n"
        "box1.jpg,box,0902221712,https://example.test/post/1,dim light\n"
        "rx1.jpg,prescription,0902221712;1802256914,,printed\n",
        encoding="utf-8",
    )

    rows = tool.read_label_rows(labels)

    assert [r.file for r in rows] == ["box1.jpg", "rx1.jpg"]
    assert rows[0].kind == "box"
    assert rows[0].numbers == ["0902221712"]
    assert rows[0].source_url == "https://example.test/post/1"
    assert rows[1].numbers == ["0902221712", "1802256914"]
    assert rows[1].source_url == ""


def test_a_label_file_without_the_optional_columns_still_reads(tool, tmp_path: Path) -> None:
    labels = tmp_path / "labels.csv"
    labels.write_text("file,register_numbers\nbox1.jpg,1\n", encoding="utf-8")

    (row,) = tool.read_label_rows(labels)

    assert (row.kind, row.source_url, row.notes) == ("", "", "")


def test_a_label_file_that_names_a_person_column_is_refused(tool, tmp_path: Path) -> None:
    labels = tmp_path / "labels.csv"
    labels.write_text("file,register_numbers,patient_name\nbox1.jpg,1,Ahmed\n", encoding="utf-8")

    with pytest.raises(ValueError, match="patient"):
        tool.read_label_rows(labels)


def test_the_sweep_shows_how_many_lines_each_threshold_calls_confident_and_how_many_are_right(
    tool,
) -> None:
    scored = [(0.97, True), (0.95, True), (0.72, True), (0.6, False), (0.4, False)]

    rows = {row["threshold"]: row for row in tool.sweep(scored, (0.5, 0.9))}

    assert rows[0.9] == {
        "threshold": 0.9,
        "confident": 2,
        "confident_right": 2,
        "uncertain": 3,
        "uncertain_right": 1,
    }
    assert rows[0.5]["confident"] == 4
    assert rows[0.5]["confident_right"] == 3


def make_scanner(tool, lines, candidates):
    from pharmavique.recognition.application.scan import ScanImage

    class Reader:
        async def read(self, image, media_type, kind):
            return lines

    class Finder:
        async def find(self, query, limit):
            return candidates

    return ScanImage(Reader(), Finder())


async def test_a_picture_gives_failure_cases_for_a_missed_name_a_wrong_product_and_an_extra_line(
    tool,
) -> None:
    from pharmavique.recognition.domain.scans import ExtractedLine, MatchCandidate

    scanner = make_scanner(
        tool,
        [
            ExtractedLine("Panadol Extra", "Panadol Extra", None, None),
            ExtractedLine("Mystery", "Mystery", None, None),
        ],
        [MatchCandidate("999", "x", "OTHER", 0.6)],
    )
    expected = [
        tool.Item("1", "PANADOL EXTRA 500MG TAB", tool.brand_of("PANADOL EXTRA 500MG TAB")),
        tool.Item("2", "BRUFEN 400 MG", tool.brand_of("BRUFEN 400 MG")),
    ]
    tally = tool.Tally()

    await tool.evaluate(scanner, ScanKind.BOX, b"x", "image/png", expected, tally, "box1.jpg")

    kinds = sorted(case["problem"] for case in tally.cases)
    assert kinds == ["extra_line", "name_not_read", "wrong_product"]
    wrong = next(c for c in tally.cases if c["problem"] == "wrong_product")
    assert wrong["file"] == "box1.jpg"
    assert wrong["expected"] == "1"
    assert wrong["top3"] == ["999"]
    assert tally.scored == [(0.6, False)]


def test_the_report_file_holds_numbers_and_failure_cases_but_no_image_or_text(
    tool, tmp_path: Path
) -> None:
    tally = tool.Tally(expected=2, read=1, top1=1, top3=1)
    tally.scored = [(0.95, True)]
    tally.cases = [{"file": "box1.jpg", "problem": "name_not_read", "expected": "2"}]
    out = tmp_path / "result.json"

    tool.write_report(out, ScanKind.BOX, tally, photos=3, labelled_by="the owner")

    import json

    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["kind"] == "box"
    assert data["photos"] == 3
    assert data["labelled_by"] == "the owner"
    assert data["metrics"]["expected"] == 2
    assert data["cases"] == tally.cases
    assert data["sweep"]


# ---- names on the picture that SFDA has not registered, products registered twice ---------------


def test_the_label_file_may_list_other_names_and_products_registered_twice(
    tool, tmp_path: Path
) -> None:
    labels = tmp_path / "labels.csv"
    labels.write_text(
        "file,kind,register_numbers,other_names,unsure_lines,source_url,notes\n"
        "rx1.jpg,prescription,2801256773|2801256772;1,Evastin;Novirus 400,2,,\n",
        encoding="utf-8",
    )

    (row,) = tool.read_label_rows(labels)

    assert row.numbers == ["2801256773|2801256772", "1"]
    assert row.others == ["Evastin", "Novirus 400"]
    assert row.unsure == 2


def product(number: str, score: float = 1.0):
    from pharmavique.recognition.domain.scans import MatchCandidate

    return MatchCandidate(number, None, f"PRODUCT {number}", score)


async def measure(tool, lines, candidates, expected, others=(), unsure=0, kind=ScanKind.SHELF):
    """The tally of one picture; `candidates`: what the registry search gives for each name."""
    from pharmavique.recognition.application.scan import ScanImage
    from pharmavique.recognition.domain.scans import ExtractedLine

    class Reader:
        async def read(self, image, media_type, kind):
            return [ExtractedLine(name, name, None, None) for name in lines]

    class Finder:
        async def find(self, query, limit):
            return candidates.get(query, [])

    tally = tool.Tally()
    await tool.evaluate(
        ScanImage(Reader(), Finder()),
        kind,
        b"x",
        "image/png",
        expected,
        tally,
        "shelf1.jpg",
        others,
        unsure,
    )
    return tally


async def test_a_name_that_is_not_registered_counts_as_read_and_is_not_called_invented(
    tool,
) -> None:
    tally = await measure(tool, ["Lomis", "Lucid", "Zorvex"], {}, [], ["Lomis", "Lucid", "Rast"])

    assert (tally.others, tally.others_read) == (3, 2)
    assert tally.extra == 1  # Zorvex is on no box of the picture
    assert tally.extra_confident == 0
    assert {"file": "shelf1.jpg", "problem": "name_not_read", "expected": "Rast"} in tally.cases


async def test_an_invented_name_called_confident_is_counted_apart(tool) -> None:
    tally = await measure(tool, ["Motilium"], {"Motilium": [product("9")]}, [], ["Mobitil"])

    assert (tally.extra, tally.extra_confident) == (1, 1)


async def test_a_line_nobody_can_read_for_sure_is_not_called_invented_unless_confident(
    tool,
) -> None:
    found = {"Motilium": [product("9")]}

    tally = await measure(tool, ["Regulax", "Motilium", "Zorvex"], found, [], [], unsure=1)

    # one of the uncertain lines may be the unreadable one; the confident one never is
    assert (tally.extra, tally.extra_confident) == (2, 1)


async def test_a_picture_the_scan_failed_on_counts_as_nothing_read(tool) -> None:
    class Fails:
        async def run(self, image, media_type, kind):
            raise TimeoutError

    tally = tool.Tally()
    items = [tool.Item("7", "NOLVADEX-D TAB 20MG", tool.brand_of("NOLVADEX-D TAB 20MG"))]
    await tool.evaluate(
        Fails(), ScanKind.SHELF, b"x", "image/png", items, tally, "shelf1.jpg", ["Lomis"]
    )

    assert (tally.failures, tally.expected, tally.read) == (1, 1, 0)
    assert (tally.others, tally.others_read) == (1, 0)
    assert [case["problem"] for case in tally.cases] == ["scan_failed"]


async def test_a_misread_name_that_still_offers_the_right_product_counts_for_the_product_only(
    tool,
) -> None:
    # read as "Novadex-D 20 mg", with NOLVADEX-D as the closest registered name
    found = {"Novadex-D": [product("7")], "Novodex": [product("8"), product("7")]}
    expected = [tool.Item("7", "NOLVADEX-D TAB 20MG", tool.brand_of("NOLVADEX-D TAB 20MG"))]

    tally = await measure(tool, ["Novodex", "Novadex-D"], found, expected)

    assert (tally.read, tally.top1, tally.top3) == (0, 1, 1)
    assert [case["problem"] for case in tally.cases] == ["name_not_read", "extra_line"]
    assert tally.extra == 1  # the other line, which the right product does not come first for


def test_a_misread_letter_is_another_name_but_a_moved_space_is_not(tool) -> None:
    assert tool.same_brand("LES COL 40 mg", tool.brand_of("LESCOL XL 80 MG"))
    assert tool.same_brand("PanD 40mg", tool.brand_of("Pan-D"))
    assert not tool.same_brand("Lomisir", tool.brand_of("Lomis"))
    assert not tool.same_brand("Unesta", tool.brand_of("Linesta"))


async def test_among_several_strengths_the_line_of_the_right_product_is_taken(tool) -> None:
    lamictal = tool.Item("2", "LAMICTAL 100 MG", tool.brand_of("LAMICTAL 100 MG"))
    found = {"Lamictal 50": [product("1")], "Lamictal 100": [product("2")]}

    tally = await measure(tool, ["Lamictal 50", "Lamictal 100"], found, [lamictal])

    assert (tally.read, tally.top1, tally.top3) == (1, 1, 1)
    assert tally.extra == 0  # the 50 is really on the shelf too


async def test_a_product_taken_with_one_press_is_counted_with_whether_it_was_the_right_one(
    tool,
) -> None:
    lamictal = tool.Item("2", "LAMICTAL 100 MG", tool.brand_of("LAMICTAL 100 MG"))
    found = {
        "Lamictal 100": [product("2")],  # one product left, the right one
        "Lamictal": [product("1"), product("2")],  # two left: the person picks
        "Mobitil": [product("9")],  # not registered, so no product is right
    }

    async def one_press(kind: ScanKind):
        return await measure(tool, list(found), found, [lamictal], ["Mobitil"], kind=kind)

    tally = await one_press(ScanKind.PRESCRIPTION)
    assert (tally.one_press, tally.one_press_wrong) == (2, 1)
    assert {"file": "shelf1.jpg", "problem": "wrong_with_one_press", "taken": "9"} in tally.cases
    # on the shelf screen a pharmacist ticks every product, so none is taken without a choice
    assert (await one_press(ScanKind.SHELF)).one_press == 0


async def test_a_product_registered_twice_is_right_with_either_number(tool) -> None:
    zovirax = tool.Item("2801256773", "ZOVIRAX 5% CREAM", "zovirax", ("2801256772",))

    tally = await measure(tool, ["Zovirax"], {"Zovirax": [product("2801256772")]}, [zovirax])

    assert (tally.top1, tally.top3) == (1, 1)


def test_the_report_file_keeps_the_other_names_and_the_confident_inventions(
    tool, tmp_path: Path
) -> None:
    import json

    out = tmp_path / "result.json"
    tally = tool.Tally(
        others=5, others_read=4, extra=2, extra_confident=1, one_press=3, one_press_wrong=1
    )

    tool.write_report(out, ScanKind.SHELF, tally, photos=1)

    metrics = json.loads(out.read_text(encoding="utf-8"))["metrics"]
    assert metrics["other_names"] == 5
    assert metrics["other_names_read"] == 4
    assert metrics["extra_lines_confident"] == 1
    assert (metrics["one_press"], metrics["one_press_wrong"]) == (3, 1)
