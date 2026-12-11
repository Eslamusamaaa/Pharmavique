"""Nahdi's real product pages (saved 2026-12-11, trimmed to the parts the parser reads).

A change of Nahdi's page layout fails these tests instead of loading a quiet zero (plan v4, 0.4).
The drug decision comes from the address of the product's category link: everything under
`/en-sa/rx-treatments/` or `/en-sa/otc-treatments/` is a medicine. The visible breadcrumb is not
enough: the prescription page shows only "Antibiotics".
"""

from decimal import Decimal
from pathlib import Path

import pytest

from pharmavique.offers.domain.category import classify_listing
from pharmavique.offers.domain.model import ListingCategory
from pharmavique.offers.infrastructure.config import load_retailer
from pharmavique.offers.infrastructure.parsing import parse_product

ROOT = Path(__file__).resolve().parents[3]
PAGES = ROOT / "tests" / "fixtures" / "offers" / "nahdi"
CONFIG = load_retailer(ROOT / "config" / "retailers" / "nahdi.toml")
BASE = "https://www.nahdionline.com/en-sa"
CASES = [
    (
        "rx_augmentin",
        f"{BASE}/augmentin-1-gm-tablet-14pcs/pdp/100007699",
        "100007699",
        "Augmentin 1 gm Tablet 14pcs",
        Decimal("78.3"),
        "/en-sa/rx-treatments/",
        ListingCategory.MEDICINE,
    ),
    (
        "otc_sterimar",
        f"{BASE}/sterimar-hypertonic-nasal-spray-100-ml/pdp/100768261",
        "100768261",
        "Sterimar Hypertonic Nasal Spray 100 ml",
        Decimal("62"),
        "/en-sa/otc-treatments/",
        ListingCategory.MEDICINE,
    ),
    (
        "cosmetic_chi",
        f"{BASE}/chi-hair-revitalizing-mask-with-argan-moringa-oil-237-ml/pdp/101363231",
        "101363231",
        "CHI Hair Revitalizing Mask With Argan & Moringa Oil 237 ml",
        Decimal("100.16"),
        "/en-sa/hair-care/",
        ListingCategory.COSMETIC,
    ),
]


@pytest.mark.parametrize(("page", "url", "sku", "name", "price", "section", "kind"), CASES)
def test_a_nahdi_page_is_read_and_classified_by_its_section(
    page: str,
    url: str,
    sku: str,
    name: str,
    price: Decimal,
    section: str,
    kind: ListingCategory,
) -> None:
    product = parse_product((PAGES / f"{page}.html").read_text(encoding="utf-8"), url, CONFIG)

    assert product is not None
    assert (product.source_id, product.name, product.price, product.currency) == (
        sku,
        name,
        price,
        "SAR",
    )
    assert any(section in link for link in product.category_urls)
    assert product.url not in product.category_urls  # the product itself is not a category
    assert (
        classify_listing(product.category_path, product.category_urls, CONFIG.drug_sections) is kind
    )


def test_nahdi_names_its_two_drug_sections() -> None:
    assert CONFIG.drug_sections == r"/en-sa/(rx|otc)-treatments/"


def test_a_medicine_section_still_keeps_vitamins_and_devices_out() -> None:
    links = (f"{BASE}/otc-treatments/vitamins-supplements/plp/1",)
    assert (
        classify_listing(("Vitamins & Supplements",), links, CONFIG.drug_sections)
        is ListingCategory.OTHER
    )


def test_outside_the_drug_sections_a_medicine_sounding_path_is_set_aside_not_kept() -> None:
    links = (f"{BASE}/personal-care/pain-relief/plp/2",)
    assert (
        classify_listing(("Pain Relief",), links, CONFIG.drug_sections)
        is ListingCategory.UNCLASSIFIED
    )


def test_a_page_without_any_category_link_is_unclassified() -> None:
    assert classify_listing(("Antibiotics",), (), CONFIG.drug_sections) is (
        ListingCategory.UNCLASSIFIED
    )


def test_a_retailer_without_drug_sections_keeps_the_word_rules() -> None:
    assert classify_listing(("Medicines", "Pain Relief"), (), None) is ListingCategory.MEDICINE


@pytest.mark.parametrize(
    ("path", "section"),
    [
        (("Toothpaste",), "oral-care/toothpaste"),
        (("Breast Pumps",), "mother-baby/breast-pumps"),
        (("Blasters",), "toys/blasters"),
    ],
)
def test_outside_the_drug_sections_an_unknown_path_is_not_a_drug(
    path: tuple[str, ...], section: str
) -> None:
    # the first real run set these aside as unknown (2026-12-11); the site's own sections already
    # say they are not drugs
    links = (f"{BASE}/{section}/plp/3",)
    assert classify_listing(path, links, CONFIG.drug_sections) is ListingCategory.OTHER
