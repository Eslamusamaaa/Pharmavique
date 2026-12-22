"""Picture commands: give every SFDA product one picture row (composition root).

    sfda-images-export    append the drugs of a crawl run to data/media/products.jsonl
    sfda-images-map       write the mapping: the stored real picture of a drug, or a generated card
    sfda-images-report    coverage: which drugs have a real picture, which have none

The real pictures were collected in November and December 2026 and stay as they are. Nothing here
opens a website any more (owner's decision 2026-12-22): a new drug gets a generated card.
"""

import argparse
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pharmavique.catalog.domain.picture_page import page_names_another_product
from pharmavique.ingestion.infrastructure.connectors.sfda_web.mapping import map_records
from pharmavique.ingestion.infrastructure.connectors.sfda_web.store import SnapshotStore
from pharmavique.ingestion.infrastructure.connectors.sfda_web.stored_records import StoredRecords
from pharmavique.media.domain.placeholders import (
    FORMS,
    drug_card_svg,
    form_group,
    placeholder_svg,
)
from pharmavique.media.domain.product import ProductRef
from pharmavique.media.domain.same_medicine import Registered, Relation, brand_key, relation
from pharmavique.shared_kernel.currency import Currency
from pharmavique.shared_kernel.market import Market

EXIT_OK = 0
EXIT_NO_INPUT = 4
DEFAULT_PRODUCTS = "data/media/products.jsonl"


def add_arguments(commands: Any) -> None:
    export = commands.add_parser(
        "sfda-images-export", help="cache the stored SFDA products for the picture commands"
    )
    export.add_argument("--run-id", required=True, help="the SFDA crawl run to read")
    export.add_argument("--sfda-out", default="data/sfda")
    export.add_argument("--out", default=DEFAULT_PRODUCTS)

    mapping = commands.add_parser(
        "sfda-images-map", help="write the final drug-to-picture mapping and its summary"
    )
    mapping.add_argument("--products", default=DEFAULT_PRODUCTS)
    mapping.add_argument("--out", default="data/media")

    report = commands.add_parser(
        "sfda-images-report", help="how many drugs have a picture; write the list of those without"
    )
    report.add_argument("--products", default=DEFAULT_PRODUCTS)
    report.add_argument("--out", default="data/media")


def _strength(strength: str | None, unit: str | None) -> str | None:
    if not strength:
        return None
    plain = format(Decimal(strength).normalize(), "f")
    return f"{plain} {unit}".strip() if unit else plain


def load_product_refs(path: Path) -> list[ProductRef]:
    refs: list[ProductRef] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        ingredients = row.get("ingredients", [])
        strengths = tuple(
            text
            for text in (_strength(i.get("strength"), i.get("unit")) for i in ingredients)
            if text
        )
        refs.append(
            ProductRef(
                market=Market(row["market"]),
                register_number=row["register_number"],
                trade_name_en=row.get("trade_name_en"),
                trade_name_ar=row.get("trade_name_ar"),
                ingredient_names=tuple(i["name"] for i in ingredients),
                marketing_company=row.get("company"),
                strengths=strengths,
            )
        )
    return refs


def _load_or_explain(path: Path) -> list[ProductRef] | None:
    if not path.exists():
        print(
            f"no products file at {path}: run "
            "`pharmavique sfda-images-export --run-id <crawl run>` first",
            file=sys.stderr,
        )
        return None
    return load_product_refs(path)


def _existing_file(path: Path) -> Path | None:
    return path if path.is_file() else None


def _product_row(snapshot: Any) -> dict[str, Any]:
    company = snapshot.marketing_company
    return {
        "market": snapshot.market.value,
        "register_number": snapshot.register_number,
        "trade_name_en": snapshot.trade_name_en,
        "trade_name_ar": snapshot.trade_name_ar,
        "ingredients": [
            {
                "name": i.name,
                "strength": str(i.strength) if i.strength else None,
                "unit": i.unit,
            }
            for i in snapshot.ingredients
        ],
        "dosage_form_en": snapshot.dosage_form_en,
        "company": company.name if company else None,
    }


def _known_register_numbers(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    known: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            known.add(json.loads(line)["register_number"])
        except (ValueError, KeyError):
            continue
    return known


def export_new_products(store: SnapshotStore, out: Path) -> int:
    """Append the stored drugs that are not in `out` yet; pages already exported are not read."""
    known = _known_register_numbers(out)
    batch = map_records(StoredRecords(store).records(skip=known), Currency.owner_assumed("SAR"))
    fresh = [s for s in batch.snapshots if s.register_number not in known]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        for snapshot in fresh:
            handle.write(json.dumps(_product_row(snapshot), ensure_ascii=False) + "\n")
    return len(fresh)


def export_products(args: argparse.Namespace) -> int:
    store = SnapshotStore(Path(args.sfda_out), args.run_id)
    if not store.run_dir.exists():
        print(f"no stored crawl run at {store.run_dir}", file=sys.stderr)
        return EXIT_NO_INPUT
    out = Path(args.out)
    added = export_new_products(store, out)
    print(f"exported {added} new products to {out} ({len(_known_register_numbers(out))} in all)")
    return EXIT_OK


def report_coverage(args: argparse.Namespace) -> int:
    refs = _load_or_explain(Path(args.products))
    if refs is None:
        return EXIT_NO_INPUT
    named = [r for r in refs if r.trade_name_en or r.trade_name_ar]
    best: dict[str, str] = {}
    images_file = Path(args.out) / "images.jsonl"
    if images_file.is_file():
        for line in images_file.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            number, status = row["register_number"], row["status"]
            good = status in ("matched", "confirmed")
            if good or number not in best:
                best[number] = "matched" if good else "needs_review"
    matched = sum(1 for r in named if best.get(r.register_number) == "matched")
    review = sum(1 for r in named if best.get(r.register_number) == "needs_review")
    missing = [r for r in named if r.register_number not in best]
    (Path(args.out) / "missing.json").write_text(
        json.dumps(
            [
                {
                    "register_number": r.register_number,
                    "trade_name_en": r.trade_name_en,
                    "trade_name_ar": r.trade_name_ar,
                    "ingredients": list(r.ingredient_names),
                    "strengths": list(r.strengths),
                }
                for r in missing
            ],
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(
        f"{len(named)} products ({len(refs) - len(named)} without any name) | "
        f"matched: {matched} | only needs_review: {review} | no picture: {len(missing)}"
    )
    return EXIT_OK


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


_CHECK_RANK = {
    "confirmed": 0,
    "likely": 1,
    "unchecked": 2,
    "not_confirmed": 3,
    "strength_conflict": 4,
    "page_conflict": 5,
    "same_brand": 6,
}
_WRONG_PRODUCT = "wrong_product"  # set by a person who looked at the picture: never used
_CLOSE_RANK = _CHECK_RANK["strength_conflict"]  # from here on: another strength or variant
_SURE = ("confirmed", "likely")  # good enough to stand for another registration
_STATUS_RANK = {"confirmed": 0, "matched": 1, "needs_review": 2, "rejected": 3}


def build_mapping(products: Path, media: Path) -> dict[str, int]:
    """One row per drug: its names, ingredients and the best picture found, with how it was
    checked. In this order: its own picture, the one of another registration of the same product,
    then a box of the brand in another strength (its own, or another registration's). Drugs with
    no picture are in the file too (`picture_check` is `no_picture`)."""
    refs = [r for r in load_product_refs(products) if r.trade_name_en or r.trade_name_ar]
    forms = {row["register_number"]: row.get("dosage_form_en") for row in _jsonl(products)}
    placeholders = media / "placeholders"
    placeholders.mkdir(parents=True, exist_ok=True)
    cards = media / "generated"
    cards.mkdir(parents=True, exist_ok=True)
    form_names = {
        row["register_number"]: row.get("dosage_form_en") or "" for row in _jsonl(products)
    }
    for group in FORMS:
        (placeholders / f"{group}.svg").write_text(placeholder_svg(group), encoding="utf-8")
    checks = {row["storage_key"]: row["verdict"] for row in _jsonl(media / "verification.jsonl")}
    by_drug: dict[str, list[dict[str, Any]]] = {}
    for image in _jsonl(media / "images.jsonl"):
        # only a picture whose file is here can be served: a missing one is a broken image
        if (media / "images" / image["storage_key"]).is_file():
            by_drug.setdefault(image["register_number"], []).append(image)
    registered = [Registered(ref, forms.get(ref.register_number)) for ref in refs]
    brands: dict[object, list[Registered]] = {}
    for item in registered:
        if (key := brand_key(item)) is not None:
            brands.setdefault(key, []).append(item)

    def check_for(ref: ProductRef, image: dict[str, Any]) -> str:
        """The stored check of the box, and whether the page it came from is about this drug."""
        check: str = checks.get(image["storage_key"], "unchecked")
        if check in (_WRONG_PRODUCT, "strength_conflict"):
            return check
        amounts = [strength.split(" ")[0] for strength in ref.strengths]
        names = (ref.trade_name_en, ref.trade_name_ar)
        if page_names_another_product(image["page_url"], names, amounts):
            return "page_conflict"
        return check

    def candidates(item: Registered) -> list[tuple[str, dict[str, Any]]]:
        ref = item.ref
        own = by_drug.get(ref.register_number, [])
        found = [(check_for(ref, image), image) for image in own]
        found = [(check, image) for check, image in found if check != _WRONG_PRODUCT]
        if any(_CHECK_RANK[check] < _CLOSE_RANK for check, _ in found):
            return found
        for other in brands.get(brand_key(item), []):
            if other.ref.register_number == ref.register_number:
                continue
            link = relation(item, other)
            for image in by_drug.get(other.ref.register_number, []) if link else []:
                sure = check_for(other.ref, image) in _SURE
                if link is Relation.SAME and sure and check_for(ref, image) in _SURE:
                    found.append((check_for(ref, image), image))
                elif checks.get(image["storage_key"]) != _WRONG_PRODUCT:
                    found.append(("same_brand", image))
        return found

    def rank(candidate: tuple[str, dict[str, Any]]) -> tuple[int, int, float]:
        check, image = candidate
        return (_CHECK_RANK[check], _STATUS_RANK.get(image["status"], 9), -image["score"])

    summary = {
        "drugs": len(refs),
        "with_picture": 0,
        "confirmed": 0,
        "unverified": 0,
        "missing": 0,
        "placeholders": 0,
    }
    all_rows: list[dict[str, Any]] = []
    with (media / "mapping.jsonl").open("w", encoding="utf-8") as handle:
        for item in registered:
            ref = item.ref
            check, best = min(candidates(item), key=rank, default=("no_picture", None))
            group = form_group(forms.get(ref.register_number))
            row = {
                "market": ref.market.value,
                "register_number": ref.register_number,
                "trade_name_en": ref.trade_name_en,
                "trade_name_ar": ref.trade_name_ar,
                "scientific_names": list(ref.ingredient_names),
                "strengths": list(ref.strengths),
                "company": ref.marketing_company,
                "picture": (
                    _write_card(cards, ref, group, form_names.get(ref.register_number, ""))
                    if best is None
                    else str(media / "images" / best["storage_key"])
                ),
                "picture_kind": "generated" if best is None else "real",
                "placeholder_form": group if best is None else None,
                "picture_status": None if best is None else best["status"],
                "picture_check": check,
                "source_page": None if best is None else best["page_url"],
                "source_image_url": None if best is None else best["image_url"],
                "trust": None if best is None else best["provenance"]["trust"],
            }
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            all_rows.append(row)
            if best is None:
                summary["missing"] += 1
                summary["placeholders"] += 1
            else:
                summary["with_picture"] += 1
                summary["confirmed" if check == "confirmed" else "unverified"] += 1
    _write_mapping_csv(media / "mapping.csv", all_rows)
    return summary


def _write_card(folder: Path, ref: ProductRef, group: str, form: str) -> str:
    """The generated card of a drug with no real picture; returns its path."""
    path = folder / f"{ref.register_number}.svg"
    path.write_text(
        drug_card_svg(
            group=group,
            name_en=ref.trade_name_en or "",
            name_ar=ref.trade_name_ar or "",
            strength=", ".join(ref.strengths[:2]),
            form=form,
            company=ref.marketing_company or "",
        ),
        encoding="utf-8",
    )
    return str(path)


_CSV_COLUMNS = (
    "register_number", "trade_name_en", "trade_name_ar", "scientific_names", "strengths",
    "company", "picture_kind", "picture_check", "picture", "source_page",
)  # fmt: skip


def _write_mapping_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """The same mapping for people: UTF-8 with a BOM so Excel shows the Arabic names right."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            flat = dict(row)
            flat["scientific_names"] = "; ".join(row["scientific_names"])
            flat["strengths"] = "; ".join(row["strengths"])
            writer.writerow(flat)


def run_map(args: argparse.Namespace) -> int:
    products = Path(args.products)
    if not products.is_file():
        print(f"no products file at {products}", file=sys.stderr)
        return EXIT_NO_INPUT
    summary = build_mapping(products, Path(args.out))
    print(
        f"{summary['drugs']} drugs | with a picture: {summary['with_picture']} "
        f"(confirmed by the text on the box: {summary['confirmed']}, "
        f"not confirmed: {summary['unverified']}) | no real picture, generated card: "
        f"{summary['missing']}"
    )
    return EXIT_OK
