"""The final drug-to-picture mapping, from the stored pictures and their stored checks."""

import json
from pathlib import Path

from pharmavique.bootstrap.images import build_mapping


def write_products(path: Path) -> None:
    rows = [
        {"market": "SA", "register_number": "1", "trade_name_en": "PANADOL EXTRA TAB",
         "trade_name_ar": "بنادول اكسترا",
         "ingredients": [{"name": "PARACETAMOL", "strength": "500", "unit": "mg"}],
         "dosage_form_en": "Tablet", "company": "Haleon"},
        {"market": "SA", "register_number": "2", "trade_name_en": "BRUFEN 400 MG TAB",
         "trade_name_ar": None,
         "ingredients": [{"name": "IBUPROFEN", "strength": "400", "unit": "mg"}],
         "dosage_form_en": "Tablet", "company": None},
        {"market": "SA", "register_number": "3", "trade_name_en": "RARE INJECTION",
         "trade_name_ar": None, "ingredients": [], "dosage_form_en": "Solution for injection",
         "company": None},
    ]  # fmt: skip
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")


def image_row(number: str, key: str, status: str = "matched") -> dict[str, object]:
    return {
        "market": "SA",
        "register_number": number,
        "image_url": f"https://shop.example.sa/{key}.jpg",
        "page_url": f"https://shop.example.sa/p/{key}",
        "query": "q",
        "status": status,
        "score": 0.8,
        "signals": ["name"],
        "content_hash": key * 8,
        "content_type": "image/jpeg",
        "size_bytes": 2000,
        "storage_key": f"products/SA/{number}/{key}.jpg",
        "provenance": {
            "source": "web-image-search",
            "source_ref": f"https://shop.example.sa/p/{key}",
            "fetched_at": "2026-01-01T00:00:00+00:00",
            "snapshot_id": "r",
            "trust": "unofficial_unverified",
        },
    }


def setup_media(tmp_path: Path) -> tuple[Path, Path]:
    products = tmp_path / "products.jsonl"
    write_products(products)
    media = tmp_path / "media"
    media.mkdir()
    rows = [image_row("1", "aa"), image_row("2", "bb"), image_row("2", "cc", "needs_review")]
    (media / "images.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    for row in rows:  # the picture files are there, as after a real run
        file = media / "images" / str(row["storage_key"])
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"\xff\xd8\xff")
    return products, media


def write_checks(media: Path, verdicts: dict[str, str]) -> None:
    """The stored result of the box-text check, one line per picture."""
    lines = [json.dumps({"storage_key": key, "verdict": v}) for key, v in verdicts.items()]
    (media / "verification.jsonl").write_text("\n".join(lines), encoding="utf-8")


def test_the_mapping_gives_every_drug_its_best_picture_and_lists_the_rest_as_missing(
    tmp_path: Path,
) -> None:
    products, media = setup_media(tmp_path)
    checks = {
        "products/SA/1/aa.jpg": "confirmed",
        "products/SA/2/bb.jpg": "not_confirmed",
        "products/SA/2/cc.jpg": "confirmed",
    }
    write_checks(media, checks)

    summary = build_mapping(products, media)

    mapping = {
        row["register_number"]: row
        for row in (
            json.loads(line) for line in (media / "mapping.jsonl").read_text("utf-8").splitlines()
        )
    }
    assert summary == {
        "drugs": 3,
        "with_picture": 2,
        "confirmed": 2,
        "unverified": 0,
        "missing": 1,
        "placeholders": 1,
    }
    # drug 2 has two pictures; the one whose box shows the brand wins over the text-only match
    assert mapping["2"]["picture"].endswith("cc.jpg")
    assert mapping["2"]["picture_check"] == "confirmed"
    assert mapping["1"]["scientific_names"] == ["PARACETAMOL"]
    assert mapping["1"]["trade_name_ar"] == "بنادول اكسترا"
    assert mapping["2"]["picture_kind"] == "real"
    # a drug with no real picture gets a generated card, marked as one
    assert mapping["3"]["picture_kind"] == "generated"
    assert mapping["3"]["picture_check"] == "no_picture"
    assert mapping["3"]["placeholder_form"] == "injection"
    card = Path(mapping["3"]["picture"])
    assert (card.parent.name, card.name) == ("generated", "3.svg")
    assert card.read_text("utf-8").startswith("<svg")
    assert (media / "placeholders" / "injection.svg").read_text("utf-8").startswith("<svg")
    assert mapping["3"]["source_page"] is None


def test_a_picture_whose_file_is_missing_is_not_mapped_as_real(tmp_path: Path) -> None:
    products, media = setup_media(tmp_path)
    (media / "images" / "products" / "SA" / "1" / "aa.jpg").unlink()  # the file is gone

    summary = build_mapping(products, media)

    mapping = {
        row["register_number"]: row
        for row in (
            json.loads(line) for line in (media / "mapping.jsonl").read_text("utf-8").splitlines()
        )
    }
    # a real picture that cannot be served would be a broken image in the app: a card instead
    assert mapping["1"]["picture_kind"] == "generated"
    assert mapping["2"]["picture_kind"] == "real"
    assert summary["with_picture"] == 1


def test_the_mapping_is_also_written_as_a_csv_that_excel_opens_with_arabic_intact(
    tmp_path: Path,
) -> None:
    import csv

    products, media = setup_media(tmp_path)
    write_checks(media, {"products/SA/1/aa.jpg": "confirmed"})

    build_mapping(products, media)

    raw = (media / "mapping.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # a BOM, so Excel reads it as UTF-8
    with (media / "mapping.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 3
    first = next(r for r in rows if r["register_number"] == "1")
    assert first["trade_name_ar"] == "بنادول اكسترا"
    assert first["scientific_names"] == "PARACETAMOL"
    assert first["picture_kind"] == "real"
    assert next(r for r in rows if r["register_number"] == "3")["picture_kind"] == "generated"


def product(number: str, name: str, strength: str, company: str = "SPIMACO") -> dict[str, object]:
    return {"market": "SA", "register_number": number, "trade_name_en": name,
            "trade_name_ar": None,
            "ingredients": [{"name": "ATENOLOL", "strength": strength, "unit": "mg"}],
            "dosage_form_en": "Tablet", "company": company}  # fmt: skip


def map_of(
    tmp_path: Path, products: list[dict[str, object]], pictures: list[tuple[str, str, str]]
) -> dict[str, dict[str, object]]:
    """Build the mapping from (register number, last part of the page address, verdict) rows."""
    media = tmp_path / "media"
    rows = [image_row(number, page) for number, page, _ in pictures]
    for row in rows:
        file = media / "images" / str(row["storage_key"])
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"\xff\xd8\xff")
    (media / "images.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    write_checks(media, {f"products/SA/{n}/{page}.jpg": v for n, page, v in pictures})
    (tmp_path / "p.jsonl").write_text("\n".join(json.dumps(p) for p in products), encoding="utf-8")

    build_mapping(tmp_path / "p.jsonl", media)

    lines = (media / "mapping.jsonl").read_text("utf-8").splitlines()
    return {row["register_number"]: row for row in map(json.loads, lines)}


def test_a_picture_whose_page_names_the_right_strength_wins(tmp_path: Path) -> None:
    mapping = map_of(
        tmp_path,
        [product("1", "BETATEN 100MG", "100")],
        [("1", "betaten-50-mg", "confirmed"), ("1", "betaten-100-mg", "not_confirmed")],
    )

    assert str(mapping["1"]["picture"]).endswith("betaten-100-mg.jpg")
    assert mapping["1"]["picture_check"] == "not_confirmed"


def test_a_drug_borrows_the_picture_of_its_other_registration(tmp_path: Path) -> None:
    mapping = map_of(
        tmp_path,
        [product("1", "BETATEN 100MG", "100"), product("2", "Betaten", "100")],
        [("1", "betaten-100-mg", "confirmed"), ("2", "betaten-50-mg", "confirmed")],
    )

    # its own picture is another strength, the other registration has the right box
    assert mapping["2"]["picture"] == mapping["1"]["picture"]
    assert mapping["2"]["picture_check"] == "confirmed"


def test_the_box_of_another_strength_is_used_when_nothing_better_is_stored(tmp_path: Path) -> None:
    mapping = map_of(
        tmp_path,
        [
            product("1", "BETATEN 100MG", "100"),
            product("2", "BETATEN 50MG", "50"),
            product("3", "BETATEN 100MG", "100", company="Other"),
        ],
        [("1", "betaten-100-mg", "confirmed")],
    )

    assert mapping["2"]["picture"] == mapping["1"]["picture"]
    assert mapping["2"]["picture_check"] == "same_brand"
    assert mapping["3"]["picture_kind"] == "generated"


def test_a_picture_of_another_product_is_never_used(tmp_path: Path) -> None:
    # PROF had a pack of nappies, ROSA a perfume: worse than no picture
    mapping = map_of(
        tmp_path,
        [product("1", "BETATEN 100MG", "100"), product("2", "Betaten", "100")],
        [("1", "betaten-100-mg", "wrong_product")],
    )

    assert mapping["1"]["picture_kind"] == "generated"
    assert mapping["2"]["picture_kind"] == "generated"
