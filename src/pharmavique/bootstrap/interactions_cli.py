"""`pharmavique interactions-load`: put DDInter's downloaded files into the interactions schema."""

import argparse
import asyncio
import hashlib
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pharmavique.bootstrap.settings import get_settings
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.interactions.domain.records import ContraindicationRecord, InteractionRecord
from pharmavique.interactions.infrastructure.ddinter import SOURCE, read_ddinter
from pharmavique.interactions.infrastructure.medic import SOURCE as MEDIC_SOURCE
from pharmavique.interactions.infrastructure.medic import read_contraindications
from pharmavique.interactions.infrastructure.mondo import (
    read_synonym_table,
    read_synonyms,
    write_synonym_table,
)
from pharmavique.interactions.infrastructure.postgres import (
    PostgresContraindicationStore,
    PostgresInteractionStore,
)

EXIT_OK = 0
EXIT_NO_DATABASE = 4
EXIT_NO_INPUT = 5
DDINTER_PAGE = "https://ddinter2.scbdd.com/download/"
MEDIC_FILE = "data/interactions/medic/contraindicationList.xlsx"
SYNONYM_TABLE = "data/interactions/mondo/synonyms.tsv"


def add_arguments(commands: Any) -> None:
    load = commands.add_parser(
        "interactions-load",
        help="load DDInter's downloaded interaction files into the database (safe to repeat)",
    )
    load.add_argument("--folder", default="data/interactions/ddinter")
    medic = commands.add_parser(
        "interactions-load-medic",
        help="load MeDIC's contraindication list (drug-disease) into the database (safe to repeat)",
    )
    medic.add_argument("--file", default=MEDIC_FILE)
    extract = commands.add_parser(
        "interactions-extract-mondo",
        help="write the exact MONDO synonyms of MeDIC's diseases to a small table (no database)",
    )
    extract.add_argument("--obo", default="data/interactions/mondo/mondo.obo")
    extract.add_argument("--medic", default=MEDIC_FILE)
    extract.add_argument("--out", default=SYNONYM_TABLE)
    mondo = commands.add_parser(
        "interactions-load-mondo",
        help="load the table of disease synonyms into the database (safe to repeat)",
    )
    mondo.add_argument("--file", default=SYNONYM_TABLE)


def _snapshot_id(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.glob("*.csv")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return f"ddinter-{digest.hexdigest()[:12]}"


def _read(folder: Path) -> tuple[list[InteractionRecord], str] | None:
    """The records and the snapshot id of the files in `folder`, or None when there are none."""
    if not any(folder.glob("*.csv")):
        return None
    return read_ddinter(folder), _snapshot_id(folder)


async def load(args: argparse.Namespace) -> int:
    folder = Path(args.folder)
    read = await asyncio.to_thread(_read, folder)
    if read is None:
        print(f"no DDInter CSV files in {folder}", file=sys.stderr)
        return EXIT_NO_INPUT
    records, snapshot_id = read
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    engine = create_engine(secret.get_secret_value())
    try:
        await PostgresInteractionStore(create_session_factory(engine)).replace_source(
            SOURCE,
            records,
            source_ref=DDINTER_PAGE,
            snapshot_id=snapshot_id,
            fetched_at=datetime.now(UTC),
            trust="unofficial_unverified",
        )
    finally:
        await engine.dispose()
    print(f"{SOURCE}: {len(records)} interaction pairs loaded")
    return EXIT_OK


MEDIC_PAGE = "https://medic.renci.org/"


def _read_medic(path: Path) -> tuple[list[ContraindicationRecord], str] | None:
    if not path.exists():
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    return read_contraindications(path), f"medic-{digest}"


async def load_medic(args: argparse.Namespace) -> int:
    path = Path(args.file)
    read = await asyncio.to_thread(_read_medic, path)
    if read is None:
        print(f"no MeDIC file at {path}", file=sys.stderr)
        return EXIT_NO_INPUT
    records, snapshot_id = read
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    engine = create_engine(secret.get_secret_value())
    try:
        await PostgresContraindicationStore(create_session_factory(engine)).replace_source(
            MEDIC_SOURCE,
            records,
            source_ref=MEDIC_PAGE,
            snapshot_id=snapshot_id,
            fetched_at=datetime.now(UTC),
            trust="unofficial_unverified",
        )
    finally:
        await engine.dispose()
    print(f"{MEDIC_SOURCE}: {len(records)} drug-disease contraindications loaded")
    return EXIT_OK


def extract_mondo(args: argparse.Namespace) -> int:
    obo, medic = Path(args.obo), Path(args.medic)
    if not obo.exists() or not medic.exists():
        print(f"need both {obo} and {medic}", file=sys.stderr)
        return EXIT_NO_INPUT
    wanted = {r.disease_id for r in read_contraindications(medic) if r.disease_id}
    with obo.open(encoding="utf-8") as lines:
        version, synonyms = read_synonyms(lines, wanted)
    write_synonym_table(Path(args.out), version, synonyms)
    count = sum(len(names) for names in synonyms.values())
    print(f"MONDO {version}: {count} synonyms of {len(synonyms)} of {len(wanted)} diseases")
    return EXIT_OK


def _read_mondo(path: Path) -> tuple[str, list[tuple[str, str]]] | None:
    return read_synonym_table(path) if path.exists() else None


async def load_mondo(args: argparse.Namespace) -> int:
    path = Path(args.file)
    read = await asyncio.to_thread(_read_mondo, path)
    if read is None:
        print(f"no synonym table at {path}", file=sys.stderr)
        return EXIT_NO_INPUT
    version, rows = read
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    engine = create_engine(secret.get_secret_value())
    try:
        store = PostgresContraindicationStore(create_session_factory(engine))
        await store.replace_synonyms(rows, snapshot_id=f"mondo-{version}")
    finally:
        await engine.dispose()
    print(f"mondo: {len(rows)} disease synonyms loaded")
    return EXIT_OK
