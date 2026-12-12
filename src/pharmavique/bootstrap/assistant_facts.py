"""`DrugFacts` for the assistant's tools, over the other contexts' published contracts.

Lives in the composition root because it reads four contexts at once (search, catalog,
substitution, knowledge). Values are plain JSON-ready dicts; every record keeps its source.
"""

import asyncio
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from pharmavique.bootstrap.api_drugs import MAX_SAME_INGREDIENT, VERDICT_RANK
from pharmavique.bootstrap.api_shortage import shown, unstated_why
from pharmavique.catalog.contracts.queries import (
    CatalogDetails,
    CatalogListItems,
    CatalogQueries,
    ProductCard,
    ProductDetails,
)
from pharmavique.interactions.contracts.queries import (
    ContraindicationChecks,
    InteractionChecks,
    ProductIngredients,
)
from pharmavique.knowledge.application.retrieve import RetrievePassages
from pharmavique.knowledge.domain.sources import SOURCES
from pharmavique.search.contracts.queries import ProductSearch, SearchQuery
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.names import core_name
from pharmavique.shared_kernel.text import arabic_skeleton, arabic_word_forms, normalize_text
from pharmavique.substitution.contracts.queries import (
    EquivalenceQueries,
    IngredientFacts,
    ProductFacts,
)

CURRENCY_LABEL = {
    "owner_assumption": "ريال سعودي (افتراضي: العملة غير مذكورة في المصدر)",
    "source_stated": "ريال سعودي",
    "unconfirmed": "عملة غير مذكورة في المصدر",
}

# SFDA lists whose rows are facts about a product or its active ingredient (evaluation report
# 2026-12-03, root cause C): returned with the product, not left for a search by meaning to find.
NOTICE_LISTS = ("rmm", "safety-labeling", "dhpc", "safety-alert", "drugs-circulars")
MAX_NOTICES = 12
_NOTICE_ABOUT = {"product": "this product", "substance": "its active ingredient"}
_NOTICE_SKIPPED = frozenset({"#", "attachment"})


def _price(details: ProductDetails) -> dict[str, Any] | None:
    price = details.price
    if price is None:
        return None
    amount: Decimal = price.amount.normalize()
    return {"amount": format(amount, "f"), "currency": CURRENCY_LABEL.get(price.currency_basis)}


def _details(d: ProductDetails) -> dict[str, Any]:
    card = d.card
    return {
        "register_number": card.register_number,
        "trade_name_ar": card.trade_name_ar,
        "trade_name_en": card.trade_name_en,
        "ingredients": [
            {"name": i.name, "strength": i.strength, "unit": i.unit} for i in d.ingredients
        ],
        "dosage_form": card.dosage_form_ar or card.dosage_form_en,
        "route": d.route_ar or d.route_en,
        "package": {"type": d.package_type, "size": d.package_size},
        "legal_status": d.legal_status,
        "distribution": d.distribution_site,
        "atc_codes": list(card.atc_codes),
        "shelf_life_as_stated": d.shelf_life,
        "storage": d.storage_ar or d.storage_en,
        "marketing_company": card.marketing_company,
        "manufacturers": [m.name for m in d.manufacturers],
        "marketing_status": card.marketing_status,
        "authorization_status": card.authorization_status,
        "listing_status": card.listing_status,
        "registered_price": _price(d),
        "source_ref": d.source_ref,
        "fetched_at": d.fetched_at.isoformat() if d.fetched_at else None,
    }


def _facts(d: ProductDetails) -> ProductFacts:
    return ProductFacts(
        d.card.register_number,
        tuple(IngredientFacts(i.name, i.strength, i.unit) for i in d.ingredients),
        d.card.dosage_form_en,
        d.route_en,
        d.card.trade_name_en,
    )


def _number(text: str) -> str | None:
    try:
        return format(Decimal(text).normalize(), "f")
    except (InvalidOperation, ValueError):
        return None


def _name_match(
    query: str, card: ProductCard, exact: bool, strengths: frozenset[str] = frozenset()
) -> str:
    """ "exact" when the search found the name exactly, or when every word typed starts a word of
    the product's own name or is its registered strength ("Panadol 500" for "PANADOL 500 mg ...",
    "كونكور 5" for "كونكور" with 5 mg) and the name has no product word that was not typed.
    "longer_name" when the typed words are all there but the name has more product words
    ("كونكور 5" for "كونكور 5 بلوس"): another product of the brand. Anything else the forgiving
    search returned is a look-alike name, not the medicine asked for."""
    if exact:
        return "exact"
    typed = normalize_text(query).split()
    names = [name for name in (card.trade_name_ar, card.trade_name_en) if name]
    words = [word for name in names for word in normalize_text(name).split()]

    def found(part: str) -> bool:
        if any(_same_word(word, part) for word in words):
            return True
        number = _number(part) if any(c.isdigit() for c in part) else None
        return number is not None and number in strengths

    if not typed or not all(found(part) for part in typed):
        return "similar_name_only"
    for name in names:
        brand = normalize_text(core_name(name)).split()
        if all(any(_same_word(word, part) for part in typed) for word in brand):
            return "exact"
    return "longer_name"


def _same_word(word: str, typed: str) -> bool:
    """The typed word starts the product's word (a shortened name), or is another spelling of it:
    the same consonants in the same order, at least three of them ("بنادول" for "بانادول"). A
    joined article or preposition ("للبنادول") is looked past."""
    for form in arabic_word_forms(typed):
        if word.startswith(form):
            return True
        skeleton = arabic_skeleton(form)
        if len(skeleton) >= 3 and skeleton == arabic_skeleton(word):
            return True
    return False


class ContractDrugFacts:
    def __init__(
        self,
        search: ProductSearch,
        catalog: CatalogQueries,
        details: CatalogDetails,
        equivalence: EquivalenceQueries,
        passages: RetrievePassages,
        market: Market = Market.SA,
        interactions: InteractionChecks | None = None,
        contraindication_checks: ContraindicationChecks | None = None,
        list_items: CatalogListItems | None = None,
    ) -> None:
        self._search = search
        self._catalog = catalog
        self._details = details
        self._equivalence = equivalence
        self._passages = passages
        self._retriever: Any = None  # the LangChain retriever, built on the first search
        self._market = market
        self._interactions = interactions
        self._contraindications = contraindication_checks
        self._list_items = list_items

    async def search_drugs(self, query: str, limit: int) -> list[dict[str, Any]]:
        result = await self._search.search(SearchQuery(query, self._market, limit, False))
        cards = await self._catalog.get_cards(
            self._market, [m.register_number for m in result.matches]
        )
        by_number = {c.register_number: c for c in cards}
        found = [
            (m, by_number[m.register_number])
            for m in result.matches
            if m.register_number in by_number
        ]
        # The registered strengths: the name often has none ("CONCOR" is 5 mg). Read together,
        # one round trip instead of one per product (assistant speed plan D18).
        all_details = (
            await asyncio.gather(
                *(self._details.get_details(self._market, c.register_number) for _, c in found)
            )
            if self._details is not None
            else [None] * len(found)
        )
        rows = []
        for (m, c), details in zip(found, all_details, strict=True):
            lines = details.ingredients if details else ()
            strengths = frozenset(
                n for line in lines if line.strength and (n := _number(line.strength))
            )
            rows.append(
                {
                    "register_number": c.register_number,
                    "trade_name_ar": c.trade_name_ar,
                    "trade_name_en": c.trade_name_en,
                    "ingredients": list(c.ingredient_names),
                    "strengths": [
                        f"{line.name} {line.strength} {line.unit or ''}".strip()
                        for line in lines
                        if line.strength
                    ],
                    "dosage_form": c.dosage_form_ar or c.dosage_form_en,
                    "marketing_company": c.marketing_company,
                    # the search is forgiving: a look-alike name is not the medicine asked for
                    "name_match": _name_match(query, c, m.exact, strengths),
                }
            )
        return rows

    async def drug_details(self, register_number: str) -> dict[str, Any] | None:
        found = await self._details.get_details(self._market, register_number.strip())
        if found is None:
            return None
        row = _details(found)
        if self._list_items is not None:
            row["sfda_notices"] = await self._notices(self._list_items, found.card.register_number)
        return row

    async def _notices(self, lists: CatalogListItems, register_number: str) -> list[dict[str, Any]]:
        """The list rows linked to this product or, by name, to its active ingredient; a row that
        may concern another brand or substance is left out."""
        items = await lists.list_items(self._market, register_number, NOTICE_LISTS)
        kept = sorted(
            (item for item in items if item.scope in _NOTICE_ABOUT),
            key=lambda item: item.scope != "product",
        )[:MAX_NOTICES]
        return [
            {
                "list": item.list_name,
                "about": _NOTICE_ABOUT[item.scope],
                "facts": {
                    label: value
                    for label, value in (*item.cells, *item.detail)
                    if value and value.strip() and label.strip().lower() not in _NOTICE_SKIPPED
                },
                "source_ref": item.source_ref,
            }
            for item in kept
        ]

    async def same_ingredient(self, register_number: str, limit: int) -> list[dict[str, Any]]:
        base = await self._details.get_details(self._market, register_number.strip())
        if base is None:
            return []
        # Compare every product with the ingredient set, then keep the closest verdicts first:
        # cutting the cheapest few first dropped the real equivalents (other strengths and forms
        # are often cheaper).
        found = await self._details.same_ingredients(
            self._market, base.card.register_number, MAX_SAME_INGREDIENT
        )
        verdicts = {
            c.product_id: c.verdict
            for c in self._equivalence.compare(_facts(base), [_facts(o) for o in found])
        }
        others = sorted(
            found,
            key=lambda o: (
                VERDICT_RANK.get(verdicts.get(o.card.register_number, ""), len(VERDICT_RANK)),
                o.price is None,
                o.price.amount if o.price else Decimal(0),
                o.card.register_number,
            ),
        )[:limit]
        rows = []
        for other in others:
            row = _details(other)
            rows.append(
                {
                    "register_number": row["register_number"],
                    "trade_name_ar": row["trade_name_ar"],
                    "trade_name_en": row["trade_name_en"],
                    "ingredients": row["ingredients"],
                    "dosage_form": row["dosage_form"],
                    "marketing_company": row["marketing_company"],
                    "registered_price": row["registered_price"],
                    "verdict": verdicts.get(row["register_number"]),
                    "source_ref": row["source_ref"],
                }
            )
        return rows

    async def documents(
        self,
        query: str,
        register_numbers: Sequence[str],
        limit: int,
        question: str = "",
        source: str = "",
    ) -> list[dict[str, Any]]:
        """Through the LangChain retriever over the hybrid search (speed plan D7). `source`:
        "sfda", "us_labels" or "" for every list."""
        if source and source not in SOURCES:
            raise ValueError(f"source must be one of {sorted(SOURCES)}, or empty for all")
        if self._retriever is None:
            # imported here: the API must start without the model libraries (cold starts)
            from pharmavique.knowledge.infrastructure.langchain_retriever import PassageRetriever

            self._retriever = PassageRetriever(passages=self._passages)
        from pharmavique.knowledge.infrastructure.langchain_retriever import document_record

        retriever = self._retriever.with_options(
            question=question,
            register_numbers=register_numbers,
            lists=SOURCES.get(source, ()),
            limit=limit,
        )
        return [document_record(found) for found in await retriever.ainvoke(query)]

    async def documents_naming(self, name: str, limit: int) -> list[dict[str, Any]]:
        passages = await self._passages.named(core_name(name), limit)
        return [
            {
                "chunk_id": p.chunk_id,
                "list": p.list_name,
                "title": p.title,
                "text": p.text,
                "source_ref": p.source_ref,
                "published": p.published,
                "trust": p.trust,
                "fetched_at": p.fetched_at,
            }
            for p in passages
        ]

    async def check_interactions(self, register_numbers: Sequence[str]) -> list[dict[str, Any]]:
        if self._interactions is None:
            raise ValueError("the interaction source is not available")
        wanted = list(dict.fromkeys(r.strip() for r in register_numbers))
        cards = await self._catalog.get_cards(self._market, wanted)
        names = {c.register_number: c.trade_name_en or c.trade_name_ar or "" for c in cards}
        report = await self._interactions.run(
            [
                ProductIngredients(c.register_number, names[c.register_number], c.ingredient_names)
                for c in cards
            ]
        )
        rows: list[dict[str, Any]] = [
            {
                "kind": f.kind,
                "severity": f.severity,
                "drugs": [names.get(r, r) for r in f.registers],
                "registers": list(f.registers),
                "ingredients": list(f.ingredients),
                "source": f.source,
                "source_ref": f.source_ref or ("https://ddinter2.scbdd.com/" if f.source else None),
                **(
                    {
                        "quote": f.quote,
                        "note": (
                            "The US label of one of the two names the other in its "
                            "drug-interactions section; the label does not grade how serious it is."
                        ),
                    }
                    if f.kind == "label_mention"
                    else {}
                ),
            }
            for f in report.findings
        ]
        rows.append(
            {
                "kind": "coverage",
                "checked_products": [names[c.register_number] for c in cards],
                "not_found_register_numbers": [r for r in wanted if r not in names],
                "not_covered": [
                    {"register_number": r, "ingredient": i} for r, i in report.unmatched
                ],
                "note": (
                    "A missing record is never a safety verdict: the source is incomplete and "
                    "ingredients listed here could not be judged at all."
                ),
            }
        )
        return rows

    async def shortage(self, register_number: str) -> list[dict[str, Any]]:
        if self._list_items is None:
            raise ValueError("the shortage lists are not available")
        number = register_number.strip()
        if not await self._catalog.get_cards(self._market, [number]):
            raise ValueError("no product with this register number")
        found = await self._list_items.list_items(
            self._market, number, ("drug-shortage", "drug-shortage-resolved")
        )
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, tuple[str, ...], bool]] = set()
        for item in found:
            if not shown(item):
                continue  # a row that names only the ingredient says nothing about this product
            names = tuple(sorted({v for k, v in item.detail if k.lower() == "trade name" and v}))
            sure = item.confidence == "matched"
            if (item.list_name, names, sure) in seen:
                continue
            seen.add((item.list_name, names, sure))
            resolved = item.list_name == "drug-shortage-resolved"
            kind = "shortage_resolved" if resolved else "shortage" if sure else "shortage_possible"
            rows.append(
                {
                    "kind": kind,
                    **({} if sure else {"why": unstated_why(list(names))}),
                    "register_number": number,
                    "list": item.list_name,
                    "availability": dict(item.facets).get("availability"),
                    "trade_names_on_the_list": list(names),
                    "source": "SFDA drug shortage list",
                    "source_ref": item.source_ref,
                    "fetched_at": item.fetched_at.isoformat() if item.fetched_at else None,
                }
            )
        current = any(r["kind"] == "shortage" and r["availability"] != "resolved" for r in rows)
        possible = any(r["kind"] == "shortage_possible" for r in rows)
        status = (
            "listed_in_shortage"
            if current
            else "possibly_listed"
            if possible
            else "resolved"
            if rows
            else "not_listed"
        )
        rows.append(
            {
                "kind": "coverage",
                "register_number": number,
                "status": status,
                "note": (
                    "This is SFDA's shortage list as we last read it. It says nothing about "
                    "stock at any pharmacy; no record means no record, not availability."
                ),
            }
        )
        return rows

    async def contraindications(self, register_number: str) -> list[dict[str, Any]]:
        if self._contraindications is None:
            raise ValueError("the contraindication source is not available")
        cards = await self._catalog.get_cards(self._market, [register_number.strip()])
        if not cards:
            raise ValueError("no product with this register number")
        card = cards[0]
        details = await self._details.get_details(self._market, card.register_number)
        report = await self._contraindications.run(
            [
                ProductIngredients(
                    card.register_number,
                    card.trade_name_en or card.trade_name_ar or "",
                    card.ingredient_names,
                    details.route_en if details else None,
                    card.dosage_form_en,
                )
            ]
        )
        rows: list[dict[str, Any]] = [
            {
                "register_number": item.register_number,
                "ingredient": item.ingredient,
                "disease": item.disease,
                "text": item.text,
                "source": item.source,
                "source_ref": "https://medic.renci.org/",
            }
            for item in report.items
        ]
        rows.append(
            {
                "kind": "coverage",
                "register_number": card.register_number,
                "note": (
                    "A missing record is never a clearance: the source covers only some "
                    "ingredients and only what drug labels state."
                ),
            }
        )
        return rows
