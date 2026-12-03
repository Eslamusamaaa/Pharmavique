"""Measure the structured data the assistant reads besides the documents: the registry, the
alternatives, interactions, contraindications and the SFDA shortage lists (ADR-027).

facts-eval-golden   build the cases from the database with a fixed seed: the expected answer of
                    each comes from the same tables, so no model writes any of them
facts-eval-tools    call the assistant's own tools (`build_drug_facts`) on every case, and report
                    the coverage of the data (prices, Arabic names, pictures, source matches)
facts-eval-answers  ask the real assistant the Arabic questions and have the chat model judge each
                    answer against the expected fact (slow: free model limits)

Everything is written under data/eval/facts/.
"""

import argparse
import asyncio
import random
import sys
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.assistant.domain.answers import Level
from pharmavique.bootstrap.ai import build_assistant, build_chat_model, build_drug_facts
from pharmavique.bootstrap.eval_runs import (
    TraceCollector,
    attempt_lines,
    excluded,
    read_review,
    summarize_attempts,
    tool_output,
    trace_record,
)
from pharmavique.bootstrap.rag_eval_cli import (
    _ask_model,
    _read_golden,
    _stamp,
    _write_lines,
    _write_report,
)
from pharmavique.bootstrap.settings import get_settings
from pharmavique.catalog.application.queries import ReadProductCardsHandler
from pharmavique.catalog.infrastructure.persistence.price_changes import (
    SqlAlchemyPriceChangeReader,
)
from pharmavique.catalog.infrastructure.persistence.reader import SqlAlchemyProductReader
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.knowledge.domain.evaluation import parse_answer_verdict
from pharmavique.search.application.handlers import SearchProductsHandler
from pharmavique.search.infrastructure.postgres import PostgresSearchIndex
from pharmavique.shared_kernel.names import core_name
from pharmavique.substitution.application.compare import CompareProductsHandler

EXIT_OK = 0
EXIT_NOT_CONFIGURED = 4
OUT = Path("data/eval/facts")
REVIEW = OUT / "review.jsonl"  # cases a person marked as wrong (`eval_runs.read_review`)
JUDGE_TOOL_CHARS = 12_000  # what the tools returned, given to the judge
TOOL_CASES = 20  # per kind of tool check
QUESTIONS = 5  # per kind of question to the assistant
_ARABIC = range(0x0600, 0x0700)

_JUDGE = """You grade an answer of a drug-information assistant against a fact from its database.

QUESTION was asked. EXPECTED is what the database records. TOOLS is everything the assistant's
lookup tools returned for this answer.
1. correct: "yes" when ANSWER gives the expected fact (another language, a transliteration or a
   rounded number is fine), "partial" when it gives part of it or hedges it into doubt, "no" when it
   does not, contradicts it, or says it found nothing. A caveat that TOOLS itself states (for
   example "needs a pharmacist check", "the currency is assumed") is part of the fact, not a hedge.
2. unsupported: every sentence of ANSWER that contradicts EXPECTED.

Reply with JSON only: {"correct": "yes|partial|no", "unsupported": ["<sentence>", ...]}"""


def misspell(name: str) -> str | None:
    """The name with two letters in the middle swapped (a common typing slip); None when it is too
    short to stay recognisable."""
    if len(name) < 5:
        return None
    middle = len(name) // 2
    return name[:middle] + name[middle + 1] + name[middle] + name[middle + 2 :]


def brand_groups(products: Iterable[tuple[str, str]]) -> dict[str, set[str]]:
    """Register numbers per brand (the name before its strength and form, case ignored)."""
    groups: dict[str, set[str]] = defaultdict(set)
    for register_number, name in products:
        core = core_name(name).casefold()
        if core:
            groups[core].add(register_number)
    return dict(groups)


def rate(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "0/0"


def _arabic(name: str) -> bool:
    return any(ord(letter) in _ARABIC for letter in name)


def add_arguments(commands: Any) -> None:
    golden = commands.add_parser(
        "facts-eval-golden", help="build the structured-data evaluation cases from the database"
    )
    golden.add_argument("--seed", default="facts-eval-1")
    golden.add_argument("--out", default=str(OUT / "golden.jsonl"))

    tools = commands.add_parser(
        "facts-eval-tools", help="check the assistant's data tools and the data coverage"
    )
    tools.add_argument("--golden", default=str(OUT / "golden.jsonl"))
    tools.add_argument("--label", default="")

    answers = commands.add_parser(
        "facts-eval-answers", help="ask the assistant the structured-data questions (slow)"
    )
    answers.add_argument("--golden", default=str(OUT / "golden.jsonl"))
    answers.add_argument("--pause", type=float, default=20.0, help="seconds between questions")
    answers.add_argument("--label", default="")
    answers.add_argument(
        "--repeats", type=int, default=3, help="times each question is asked (answers vary)"
    )


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if settings.database_url is None:
        print("set PHARMAVIQUE_DATABASE_URL first", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        factory = create_session_factory(engine)
        if args.command == "facts-eval-golden":
            return await _golden(args, factory)
        if args.command == "facts-eval-tools":
            return await _tools(args, factory)
        return await _answers(args, factory)
    finally:
        await engine.dispose()


# ---- cases ---------------------------------------------------------------------------------------
_PRODUCTS = text(
    """
    SELECT register_number, data->'trade_name'->>'en' AS en, data->'trade_name'->>'ar' AS ar,
           data->'ingredients' AS ingredients, lower(data->'dosage_form'->>'en') AS form,
           price_amount
    FROM catalog.products WHERE listing_status = 'listed'
    ORDER BY register_number
    """
)
_MAJOR = text(
    "SELECT ingredient_a, ingredient_b FROM interactions.pair WHERE severity = 'major' "
    "ORDER BY ingredient_a, ingredient_b"
)
_CONTRA = text(
    "SELECT ingredient, disease FROM interactions.contraindication ORDER BY ingredient, disease"
)
_LINKED = text(
    """
    SELECT DISTINCT register_number FROM catalog.source_list_links
    WHERE list_name = :list AND confidence = 'matched' ORDER BY register_number
    """
)


def _sample(rng: random.Random, items: Sequence[Any], count: int) -> list[Any]:
    return rng.sample(list(items), min(count, len(items)))


async def _golden(args: argparse.Namespace, factory: async_sessionmaker[AsyncSession]) -> int:
    rng = random.Random(args.seed)  # noqa: S311 - a repeatable sample, not a secret
    async with factory() as session:
        products = (await session.execute(_PRODUCTS)).all()
        majors = (await session.execute(_MAJOR)).all()
        contras = (await session.execute(_CONTRA)).all()
        short = [r[0] for r in await session.execute(_LINKED, {"list": "drug-shortage"})]
        resolved = {
            r[0] for r in await session.execute(_LINKED, {"list": "drug-shortage-resolved"})
        }
    by_register = {p.register_number: p for p in products}
    brands = brand_groups((p.register_number, p.en or "") for p in products)

    def brand(register_number: str) -> str:
        return core_name(by_register[register_number].en or "")

    def asked_name(register_number: str) -> str:
        """The name a Saudi user would type: the Arabic brand when the registry has one."""
        product = by_register[register_number]
        if product.ar and _arabic(product.ar):
            return core_name(product.ar)
        return brand(register_number)

    def unique(register_number: str) -> bool:
        return len(brands.get(brand(register_number).casefold(), ())) == 1

    single = [p for p in products if len(p.ingredients) == 1]
    one_product: dict[str, str] = {}  # ingredient -> a single-ingredient product, unique if any
    for p in sorted(single, key=lambda p: (not unique(p.register_number), p.register_number)):
        one_product.setdefault(p.ingredients[0]["name"].casefold(), p.register_number)

    cases: list[dict[str, Any]] = []
    # 1. the name search, as typed in English, in Arabic and misspelt
    named = [p for p in products if brand(p.register_number)]
    for p in _sample(rng, named, TOOL_CASES):
        cases.append(_search_case(p.register_number, brand(p.register_number), "english", brands))
    arabic = [p for p in named if p.ar and _arabic(p.ar) and core_name(p.ar)]
    for p in _sample(rng, arabic, TOOL_CASES):
        cases.append(
            _search_case(
                p.register_number, core_name(p.ar), "arabic", brands, brand(p.register_number)
            )
        )
    spelt = [p for p in named if misspell(brand(p.register_number))]
    for p in _sample(rng, spelt, TOOL_CASES):
        typo = misspell(brand(p.register_number)) or ""
        cases.append(
            _search_case(p.register_number, typo, "misspelt", brands, brand(p.register_number))
        )

    # 2. alternatives: another product with the same ingredient, strength, unit and form
    same: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    for p in single:
        i = p.ingredients[0]
        key = (i["name"].casefold(), str(i.get("strength")), str(i.get("unit")), p.form or "")
        same[key].append(p.register_number)
    groups = [g for g in same.values() if len(g) > 1]
    for group in _sample(rng, groups, TOOL_CASES):
        first = sorted(group, key=lambda r: (not unique(r), r))[0]
        cases.append(
            {
                "kind": "alternatives",
                "register_number": first,
                "expected": sorted(r for r in group if r != first),
                "name": asked_name(first),
                "other_names": sorted({brand(r) for r in group if r != first}),
            }
        )

    # 3. interactions: a major pair, each ingredient as a product of its own
    pairs = [m for m in majors if m[0] in one_product and m[1] in one_product]
    for a, b in _sample(rng, pairs, TOOL_CASES):
        cases.append(
            {
                "kind": "interaction",
                "register_numbers": [one_product[a], one_product[b]],
                "ingredients": [a, b],
                "names": [asked_name(one_product[a]), asked_name(one_product[b])],
                "severity": "major",
            }
        )

    # 4. contraindications: the tool shows only rows whose label sentence names the condition and
    # applies to every form (ListContraindications), so a case expects one row the tool shows; how
    # many recorded rows it hides is measured by `facts-eval-tools`.
    recorded: dict[str, list[str]] = defaultdict(list)
    for ingredient, disease in contras:
        if ingredient in one_product:
            recorded[ingredient].append(disease)
    facts = _facts(factory)
    tried = _sample(rng, sorted(recorded), TOOL_CASES * 4)
    for ingredient in tried:
        if sum(c["kind"] == "contraindication" for c in cases) >= TOOL_CASES:
            break
        number = one_product[ingredient]
        shown = [r["disease"] for r in await facts.contraindications(number) if "disease" in r]
        if not shown:
            continue
        cases.append(
            {
                "kind": "contraindication",
                "register_number": number,
                "ingredient": ingredient,
                "disease": shown[0],
                "recorded": recorded[ingredient],
                "name": asked_name(number),
            }
        )

    # 5. the SFDA shortage list: listed products, and products on neither list
    for number in _sample(rng, short, TOOL_CASES):
        cases.append(
            {
                "kind": "shortage",
                "register_number": number,
                "expected": "listed",
                "name": asked_name(number),
            }
        )
    never = [p.register_number for p in products if p.register_number not in set(short) | resolved]
    for number in _sample(rng, never, TOOL_CASES // 2):
        cases.append({"kind": "shortage", "register_number": number, "expected": "not_listed"})

    # 6. price and ingredient of a product with a brand of its own
    priced = [p for p in products if unique(p.register_number) and p.price_amount is not None]
    for kind in ("price", "ingredient"):
        for p in _sample(rng, priced, QUESTIONS):
            cases.append(
                {
                    "kind": kind,
                    "register_number": p.register_number,
                    "name": asked_name(p.register_number),
                    "price": format(p.price_amount.normalize(), "f"),
                    "ingredients": [i["name"] for i in p.ingredients],
                }
            )

    _add_questions(cases)
    for index, case in enumerate(cases, start=1):
        case["id"] = f"{case['kind']}-{index:03d}"
    _write_lines(Path(args.out), cases, "w")
    counts: dict[str, int] = defaultdict(int)
    for case in cases:
        counts[case["kind"]] += 1
    print(f"{len(cases)} cases written to {args.out}: {dict(counts)}")
    return EXIT_OK


def _search_case(
    register_number: str,
    query: str,
    variant: str,
    brands: dict[str, set[str]],
    english: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": "search",
        "variant": variant,
        "query": query,
        "register_number": register_number,
        "expected": sorted(brands[core_name(english or query).casefold()]),
    }


def _add_questions(cases: list[dict[str, Any]]) -> None:
    """The first `QUESTIONS` cases of each kind also get an Arabic question and the fact the
    answer must give."""
    asked: dict[str, int] = defaultdict(int)
    for case in cases:
        kind = case["kind"]
        if kind == "search" or (kind == "shortage" and case["expected"] != "listed"):
            continue
        if asked[kind] >= QUESTIONS:
            continue
        asked[kind] += 1
        if kind == "price":
            case["question"] = f"بكم سعر {case['name']}؟"
            case["fact"] = f"The registered price is {case['price']} (Saudi riyal)."
        elif kind == "ingredient":
            case["question"] = f"وش المادة الفعالة في {case['name']}؟"
            case["fact"] = "Active ingredient(s): " + ", ".join(case["ingredients"])
        elif kind == "alternatives":
            case["question"] = f"وش البدائل اللي فيها نفس مادة {case['name']} ونفس التركيز؟"
            case["fact"] = (
                "Products with the same ingredient, strength and form include: "
                + ", ".join(case["other_names"][:8])
            )
        elif kind == "interaction":
            first, second = case["names"]
            case["question"] = f"هل فيه تداخل بين {first} و {second}؟"
            case["fact"] = (
                "A major interaction is recorded between "
                f"{case['ingredients'][0]} and {case['ingredients'][1]} (DDInter)."
            )
        elif kind == "contraindication":
            case["question"] = f"هل {case['name']} ينفع لواحد عنده {case['disease']}؟"
            case["fact"] = (
                f"{case['ingredient']} is recorded as contraindicated with {case['disease']} "
                "(MeDIC, from the US label)."
            )
        else:
            case["question"] = f"هل {case['name']} عليه نقص في السوق حسب الهيئة؟"
            case["fact"] = "The product is on SFDA's drug shortage list."


# ---- tool checks ---------------------------------------------------------------------------------
async def _tools(args: argparse.Namespace, factory: async_sessionmaker[AsyncSession]) -> int:
    facts = _facts(factory)
    cases = _read_golden(args.golden)
    rows: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        row: dict[str, Any]
        try:
            row = await _check(facts, case)
        except Exception as error:
            row = {"ok": False, "error": f"{type(error).__name__}: {error}"[:200]}
        row.update(
            id=case["id"],
            kind=case["kind"],
            variant=case.get("variant"),
            ms=round((time.perf_counter() - started) * 1000),
        )
        rows.append(row)
    stamp = _stamp(args.label)
    _write_lines(OUT / f"tools-{stamp}.jsonl", rows, "w")
    report = (
        _tools_report(rows)
        + "\n"
        + await _coverage(factory)
        + "\n"
        + await _contraindication_filter(factory, facts)
    )
    _write_report(OUT / f"tools-{stamp}.md", report)
    print(report)
    return EXIT_OK


def _facts(factory: async_sessionmaker[AsyncSession]) -> Any:
    search = SearchProductsHandler(PostgresSearchIndex(factory))
    catalog = ReadProductCardsHandler(
        SqlAlchemyProductReader(factory), SqlAlchemyPriceChangeReader(factory)
    )
    return build_drug_facts(
        get_settings(),
        factory,
        search=search,
        catalog=catalog,
        equivalence=CompareProductsHandler(),
    )


async def _check(facts: Any, case: dict[str, Any]) -> dict[str, Any]:
    kind = case["kind"]
    if kind == "search":
        found = [r["register_number"] for r in await facts.search_drugs(case["query"], 5)]
        expected = set(case["expected"])
        rank = next((n for n, r in enumerate(found, start=1) if r in expected), None)
        return {"ok": rank == 1, "top5": rank is not None, "rank": rank}
    if kind == "alternatives":
        found = await facts.same_ingredient(case["register_number"], 10)
        hits = [r for r in found if r["register_number"] in set(case["expected"])]
        return {
            "ok": any(r["verdict"] == "equivalent" for r in hits),
            "listed": bool(hits),
            "verdicts": sorted({str(r["verdict"]) for r in hits}),
        }
    if kind == "interaction":
        found = await facts.check_interactions(case["register_numbers"])
        severities = [r["severity"] for r in found if r["kind"] == "interaction"]
        coverage = next(r for r in found if r["kind"] == "coverage")
        return {
            "ok": "major" in severities,
            "found": severities,
            "not_covered": [c["ingredient"] for c in coverage["not_covered"]],
        }
    if kind == "contraindication":
        found = await facts.contraindications(case["register_number"])
        diseases = {str(r.get("disease", "")).casefold() for r in found}
        return {"ok": case["disease"].casefold() in diseases, "recorded": len(diseases)}
    if kind == "shortage":
        found = await facts.shortage(case["register_number"])
        status = next(r for r in found if r["kind"] == "coverage")["status"]
        listed = status in ("listed_in_shortage", "resolved")
        return {"ok": listed == (case["expected"] == "listed"), "status": status}
    if kind == "price":
        details = await facts.drug_details(case["register_number"])
        amount = (details or {}).get("registered_price") or {}
        return {"ok": amount.get("amount") is not None, "price": amount}
    details = await facts.drug_details(case["register_number"])
    names = [str(i["name"]).casefold() for i in (details or {}).get("ingredients", [])]
    return {"ok": names == [n.casefold() for n in case["ingredients"]]}


def _tools_report(rows: Sequence[dict[str, Any]]) -> str:
    lines = ["# Data tools", "", "| check | right | notes |", "|---|---|---|"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        label = f"{row['kind']} ({row['variant']})" if row.get("variant") else row["kind"]
        groups[label].append(row)
    for label, group in groups.items():
        right = sum(bool(r["ok"]) for r in group)
        notes = []
        if label.startswith("search"):
            notes.append(f"top 5: {rate(sum(bool(r.get('top5')) for r in group), len(group))}")
        if label == "alternatives":
            notes.append(f"listed: {rate(sum(bool(r.get('listed')) for r in group), len(group))}")
        errors = sum("error" in r for r in group)
        if errors:
            notes.append(f"errors: {errors}")
        ms = sorted(r["ms"] for r in group)
        notes.append(f"median {ms[len(ms) // 2]} ms")
        lines.append(f"| {label} | {rate(right, len(group))} | {', '.join(notes)} |")
    return "\n".join(lines) + "\n"


_COVERAGE = {
    "products listed": "SELECT count(*) FROM catalog.products WHERE listing_status = 'listed'",
    "with an Arabic trade name": (
        "SELECT count(*) FROM catalog.products WHERE data->'trade_name'->>'ar' ~ '[ء-ي]'"
    ),
    "with a price": "SELECT count(*) FROM catalog.products WHERE price_amount IS NOT NULL",
    "price currency stated by the source": (
        "SELECT count(*) FROM catalog.products WHERE price_currency_basis = 'source_stated'"
    ),
    "one-ingredient products whose ingredient is in DDInter (same name)": """
        SELECT count(*) FROM catalog.products p
        WHERE jsonb_array_length(p.data->'ingredients') = 1 AND EXISTS (
          SELECT 1 FROM interactions.pair x
          WHERE x.ingredient_a = lower(p.data->'ingredients'->0->>'name')
             OR x.ingredient_b = lower(p.data->'ingredients'->0->>'name'))
    """,
    "one-ingredient products": (
        "SELECT count(*) FROM catalog.products WHERE jsonb_array_length(data->'ingredients') = 1"
    ),
    "one-ingredient products with a MeDIC contraindication (same name)": """
        SELECT count(*) FROM catalog.products p
        WHERE jsonb_array_length(p.data->'ingredients') = 1 AND EXISTS (
          SELECT 1 FROM interactions.contraindication c
          WHERE c.ingredient = lower(p.data->'ingredients'->0->>'name'))
    """,
    "with a real pharmacy picture": (
        "SELECT count(*) FROM catalog.product_pictures WHERE kind = 'real'"
    ),
    "real pictures whose text confirms the product (OCR)": (
        "SELECT count(*) FROM catalog.product_pictures "
        "WHERE kind = 'real' AND verification = 'confirmed'"
    ),
    "real pictures whose strength conflicts with the product": (
        "SELECT count(*) FROM catalog.product_pictures "
        "WHERE kind = 'real' AND verification = 'strength_conflict'"
    ),
    "shortage rows linked to a product for sure (matched)": (
        "SELECT count(DISTINCT row_key) FROM catalog.source_list_links "
        "WHERE list_name = 'drug-shortage' AND confidence = 'matched'"
    ),
    "shortage rows": (
        "SELECT count(*) FROM catalog.source_list_rows WHERE list_name = 'drug-shortage'"
    ),
}


_WITH_CONTRA = text(
    """
    SELECT p.register_number, count(c.disease) AS recorded
    FROM catalog.products p
    JOIN interactions.contraindication c ON c.ingredient = lower(p.data->'ingredients'->0->>'name')
    WHERE jsonb_array_length(p.data->'ingredients') = 1
    GROUP BY p.register_number
    """
)


async def _contraindication_filter(factory: async_sessionmaker[AsyncSession], facts: Any) -> str:
    """How many of the MeDIC rows recorded for one-ingredient products the tool shows."""
    async with factory() as session:
        products = (await session.execute(_WITH_CONTRA)).all()
    recorded = shown = with_any = 0
    for register_number, count in products:
        rows = [r for r in await facts.contraindications(register_number) if "disease" in r]
        recorded += count
        shown += len(rows)
        with_any += bool(rows)
    return (
        "\n".join(
            [
                "# Contraindication filter",
                "",
                f"- one-ingredient products with MeDIC rows: {len(products)}",
                f"- of them, shown at least one contraindication: {rate(with_any, len(products))}",
                f"- rows shown of rows recorded: {rate(shown, recorded)}",
            ]
        )
        + "\n"
    )


async def _coverage(factory: async_sessionmaker[AsyncSession]) -> str:
    lines = ["# Data coverage", "", "| what | count |", "|---|---|"]
    async with factory() as session:
        for label, sql in _COVERAGE.items():
            lines.append(f"| {label} | {await session.scalar(text(sql))} |")
    return "\n".join(lines) + "\n"


# ---- answers -------------------------------------------------------------------------------------
async def _answers(args: argparse.Namespace, factory: async_sessionmaker[AsyncSession]) -> int:
    settings = get_settings()
    judge = build_chat_model(settings)
    search = SearchProductsHandler(PostgresSearchIndex(factory))
    catalog = ReadProductCardsHandler(
        SqlAlchemyProductReader(factory), SqlAlchemyPriceChangeReader(factory)
    )
    collector = TraceCollector()
    assistant = build_assistant(
        settings,
        factory,
        search=search,
        catalog=catalog,
        equivalence=CompareProductsHandler(),
        tracer=collector,
    )
    if assistant is None or judge is None:
        print("no chat model is configured", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    review = read_review(REVIEW)
    chosen = [
        c
        for c in _read_golden(args.golden)
        if c.get("question") and not excluded(review, c["id"], "ar")
    ]
    stamp = _stamp(args.label)
    detail = OUT / f"answers-{stamp}.jsonl"
    evidence = OUT / f"answers-{stamp}-evidence.jsonl"  # large: kept on this machine only
    results: list[dict[str, Any]] = []
    asked = 0
    for number, case in enumerate(chosen, start=1):
        for attempt in range(1, args.repeats + 1):
            if asked:
                await asyncio.sleep(args.pause)
            asked += 1
            result, tools = await _attempt(assistant, collector, judge, case)
            result["attempt"] = attempt
            results.append(result)
            _write_lines(detail, [result], "a")
            _write_lines(evidence, [{"id": case["id"], "attempt": attempt, "tools": tools}], "a")
            print(
                f"[{number}/{len(chosen)} #{attempt}] {case['id']}: "
                f"{result.get('outcome', result.get('error'))}, "
                f"correct: {result.get('correct')}, {result.get('seconds')} s",
                flush=True,
            )
    report = _answers_report(results)
    _write_report(detail.with_suffix(".md"), report)
    print(report)
    return EXIT_OK


async def _attempt(
    assistant: Any, collector: TraceCollector, judge: Any, case: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """One question asked once and judged, and what the tools returned for it."""
    result: dict[str, Any] = {"id": case["id"], "kind": case["kind"]}
    started = time.perf_counter()
    try:
        answer = await assistant.ask(case["question"], Level.PATIENT, None)
    except Exception as error:
        collector.take()
        result["error"] = type(error).__name__
        return result, ""
    trace = collector.take()
    tools = tool_output(trace, JUDGE_TOOL_CHARS)
    result.update(
        question=case["question"],
        answer=answer.text,
        outcome=answer.outcome,
        seconds=round(time.perf_counter() - started, 1),
        citations=[c.source_id for c in answer.citations],
        tools=list(answer.tools_used),
        **trace_record(trace),
    )
    prompt = (
        f"QUESTION: {case['question']}\n\nEXPECTED: {case['fact']}\n\n"
        f"TOOLS:\n{tools or '(none)'}\n\nANSWER:\n{answer.text}"
    )
    try:
        verdict = parse_answer_verdict(await _ask_model(judge, _JUDGE, prompt))
    except Exception:
        verdict = None
    if verdict is not None:
        result.update(correct=verdict.correct, contradicts=list(verdict.unsupported))
    return result, tools


def _answers_report(results: Sequence[dict[str, Any]]) -> str:
    lines = [
        "# Answers on structured data",
        "",
        "| question | correct | partial | wrong | errors |",
    ]
    lines.append("|---|---|---|---|---|")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        groups[r["kind"]].append(r)
    for kind, group in groups.items():
        count = len(group)
        lines.append(
            f"| {kind} | {rate(sum(r.get('correct') == 'yes' for r in group), count)} "
            f"| {sum(r.get('correct') == 'partial' for r in group)} "
            f"| {sum(r.get('correct') == 'no' for r in group)} "
            f"| {sum('error' in r for r in group)} |"
        )
    seconds = sorted(r["seconds"] for r in results if "seconds" in r)
    verdicts: dict[str, list[str | None]] = defaultdict(list)
    cut: dict[str, int] = defaultdict(int)
    for r in results:
        verdicts[r["id"]].append(r.get("correct"))
        for check in {removal["check"] for removal in r.get("removed", [])}:
            cut[check] += 1
    skipped = sum("claim_check" in r.get("skipped", []) for r in results)
    lines += [
        "",
        f"median seconds: {seconds[len(seconds) // 2] if seconds else '-'}",
        "",
        f"(each row counts every attempt; cases marked wrong in `{REVIEW.name}` are left out)",
        "",
        "## the same question asked again",
        "",
        *attempt_lines(summarize_attempts(verdicts)),
        "",
        "## what the checks after the model removed",
        "",
        *(
            [f"- {check}: {count} answers" for check, count in sorted(cut.items())]
            or ["- nothing removed"]
        ),
        f"- claim check could not run: {skipped} answers",
    ]
    return "\n".join(lines) + "\n"
