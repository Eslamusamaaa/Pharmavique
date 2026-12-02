"""`pharmavique knowledge-labels`: US label interaction text for our ingredients, as cited chunks.

For every ingredient of our catalog that the interaction source knows, ask openFDA for the
drug-interactions section of one single-ingredient label, keep the answer under
`data/knowledge/openfda-interactions/` and cut it into chunks the assistant can quote with the
DailyMed page as its source. Safe to repeat: ingredients already saved are not asked again.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from pharmavique.bootstrap.settings import get_settings
from pharmavique.catalog.application.queries import ReadProductCardsHandler
from pharmavique.catalog.infrastructure.persistence.reader import SqlAlchemyProductReader
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.interactions.domain.names import base_key
from pharmavique.knowledge.domain.chunks import SourceDocument, chunk_document
from pharmavique.knowledge.domain.label_routes import route_group
from pharmavique.knowledge.infrastructure.openfda import (
    OpenFdaLabels,
    is_homeopathic,
    is_label_of,
)
from pharmavique.knowledge.infrastructure.postgres import PostgresChunkStore
from pharmavique.shared_kernel.market import Market

EXIT_OK = 0
EXIT_NO_DATABASE = 4
LABELS_LIST = "us-labels"
OLD_LABELS_LIST = "label-interactions"
USER_AGENT = "DrugRegistrySync/0.1 (polite research crawler; throttled)"

SECTION_TITLES = {
    "drug_interactions": "drug interactions",
    "indications_and_usage": "indications and usage",
    "purpose": "purpose",
    "boxed_warning": "boxed warning",
    "warnings_and_cautions": "warnings and precautions",
    "warnings": "warnings",
    "precautions": "precautions",
    "adverse_reactions": "side effects (adverse reactions)",
    "contraindications": "contraindications",
    "do_not_use": "do not use",
    "ask_doctor": "ask a doctor before use",
    "ask_doctor_or_pharmacist": "ask a doctor or pharmacist before use",
    "stop_use": "stop use and ask a doctor",
    "when_using": "when using this product",
    "pregnancy": "pregnancy",
    "pregnancy_or_breast_feeding": "pregnancy or breastfeeding",
    "nursing_mothers": "nursing mothers",
    "lactation": "lactation",
    "information_for_patients": "information for patients",
}

# base key -> (a registry spelling, register numbers by group of uses; None: the form does not
# say how the product is used)
Registers = dict[str, tuple[str, dict[str | None, set[str]]]]


def add_arguments(commands: Any) -> None:
    labels = commands.add_parser(
        "knowledge-labels",
        help="fetch US label interaction text for our ingredients and chunk it (safe to repeat)",
    )
    labels.add_argument("--out", default="data/knowledge/openfda-labels")
    labels.add_argument("--delay", type=float, default=0.6, help="seconds between requests")
    labels.add_argument("--limit", type=int, help="fetch at most N ingredients (for a trial)")


async def _ingredient_registers(engine: Any) -> Registers:
    reader = ReadProductCardsHandler(SqlAlchemyProductReader(create_session_factory(engine)))
    found: Registers = {}
    after: str | None = None
    while True:
        page = await reader.export_cards(Market.SA, after, 5_000)
        for card in page.cards:
            for name in card.ingredient_names:
                key = base_key(name)
                if key:
                    groups = found.setdefault(key, (name, {}))[1]
                    group = route_group(card.dosage_form_en)
                    groups.setdefault(group, set()).add(card.register_number)
        if page.next_after is None:
            return found
        after = page.next_after


# The kept label sections changed in format 2 (side effects, warnings, uses, OTC sections): files
# saved in an older format are fetched again. Format 3 (2026-12) matches the whole label name, not
# its first word, and reads past the first page: a format-2 label that still names the ingredient
# is kept as it is (its chunks and their vectors stay), any other is fetched again.
LABEL_FORMAT = 3
KEPT_FORMAT = 2


def is_current(path: Path) -> bool:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(saved, dict) and saved.get("format") == LABEL_FORMAT


def kept_from_before(path: Path) -> bool:
    """A format-2 label that the format-3 rule still accepts: marked current, left unchanged."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    label = saved.get("label") if isinstance(saved, dict) else None
    if saved.get("format") != KEPT_FORMAT or not label:
        return False
    texts = [label.get("text") or "", *(label.get("sections") or {}).values()]
    if not is_label_of(label["generic_name"], saved["key"]) or is_homeopathic(texts):
        return False
    saved["format"] = LABEL_FORMAT
    path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    return True


_MAX_STEM = 80  # Windows refuses long paths; nutrition mixes list dozens of ingredients


def _cache_path(folder: Path, key: str, group: str | None = None) -> Path:
    """`<key>.json` holds the label of any use (the one of before); `<key>@<group>.json` the label
    for one group of uses."""
    stem = key.replace(" ", "-")
    if len(stem) > _MAX_STEM:
        digest = hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]
        stem = f"{stem[:60]}-{digest}"
    return folder / (stem + (f"@{group}" if group else "") + ".json")


def _saved_label(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    label: dict[str, Any] | None = json.loads(path.read_text(encoding="utf-8"))["label"]
    return label


def _title(label: dict[str, Any], field: str) -> str:
    routes = ", ".join(route.lower() for route in label.get("routes") or ())
    where = f"US label for {routes} use" if routes else "US label"
    return f"{label['generic_name']}: {SECTION_TITLES[field]} ({where}, DailyMed)"


def _documents(folder: Path, by_key: Registers) -> list[SourceDocument]:
    """One document per label section. Products whose form says how they are used get the label
    for that use; the others the label of any use. Two uses with the same label share it. The label
    of before keeps its row key, so its chunks (and their vectors) stay."""
    documents = []
    for key in sorted(by_key):
        before = _saved_label(_cache_path(folder, key))
        chosen: dict[str, tuple[dict[str, Any], set[str]]] = {}
        for group, registers in by_key[key][1].items():
            label = before if group is None else _saved_label(_cache_path(folder, key, group))
            if label is None:
                continue  # no US label for this use: none rather than another use's
            chosen.setdefault(label["set_id"], (label, set()))[1].update(registers)
        for set_id, (label, registers) in sorted(chosen.items()):
            same = before is not None and set_id == before["set_id"]
            prefix = key if same else f"{key}@{set_id}"
            parts = {"drug_interactions": label["text"], **label.get("sections", {})}
            for field, body in parts.items():
                if not body or not body.strip():
                    continue  # a label without that section (often the interactions of OTC labels)
                documents.append(
                    SourceDocument(
                        list_name=LABELS_LIST,
                        row_key=f"{prefix}:{field}",
                        title=_title(label, field),
                        text=body,
                        source_ref=label["source_ref"],
                        snapshot_id=f"openfda-{label['effective_time'] or label['set_id']}",
                        fetched_at=label["fetched_at"],
                        trust="unofficial_unverified",
                        published=label["effective_time"],
                        register_numbers=tuple(sorted(registers)),
                    )
                )
    return documents


async def _fetch_missing(wanted: list[tuple[str, str | None]], folder: Path, delay: float) -> int:
    fetched = 0
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        source = OpenFdaLabels(client, delay)
        for key, group in wanted:
            path = _cache_path(folder, key, group)
            if is_current(path) or await asyncio.to_thread(kept_from_before, path):
                continue
            label = await source.interactions_for(key, group)
            record = (
                None
                if label is None
                else {
                    "generic_name": label.generic_name,
                    "set_id": label.set_id,
                    "effective_time": label.effective_time,
                    "text": label.text,
                    "sections": dict(label.sections),
                    "routes": list(label.routes),
                    "source_ref": label.source_ref,
                    "fetched_at": datetime.now(UTC).isoformat(),
                }
            )
            body = json.dumps(
                {"key": key, "label": record, "format": LABEL_FORMAT}, ensure_ascii=False
            )
            await asyncio.to_thread(path.write_text, body, "utf-8")
            fetched += 1
    return fetched


async def labels(args: argparse.Namespace) -> int:
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    folder = Path(args.out)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    engine = create_engine(secret.get_secret_value())
    try:
        session_factory = create_session_factory(engine)
        by_key = await _ingredient_registers(engine)
        # every registered ingredient: side effects and warnings matter for all of them, not
        # only for those with a recorded interaction
        keys = sorted(by_key)
        if args.limit:
            keys = keys[: args.limit]
        # the label of any use first (the one of before), then one for each use registered
        wanted: list[tuple[str, str | None]] = [(key, None) for key in keys]
        wanted += [(key, group) for key in keys for group in sorted(g for g in by_key[key][1] if g)]
        fetched = await _fetch_missing(wanted, folder, args.delay)
        documents = await asyncio.to_thread(_documents, folder, by_key)
        chunks = [chunk for document in documents for chunk in chunk_document(document)]
        chunk_store = PostgresChunkStore(session_factory)
        await chunk_store.replace(OLD_LABELS_LIST, [])  # the interactions-only chunks of before
        await chunk_store.replace(LABELS_LIST, chunks)
    finally:
        await engine.dispose()
    print(
        f"{len(keys)} ingredients wanted, {len(wanted)} labels by use, {fetched} fetched now, "
        f"{len(documents)} label sections, {len(chunks)} chunks"
    )
    return EXIT_OK
