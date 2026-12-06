"""`interactions-judge-mentions` and `interactions-load-verdicts`: a language model's answers about
the US label sentences that name another ingredient.

Judging reads every registry ingredient the interaction source lacks, finds each label sentence
naming another registry ingredient (both labels of each pair), asks the model about each sentence
not judged before, and saves the committed table after every answer, so it can be run in parts
(`--limit`). Loading puts the table into the database. Only
counts are printed: the label text is public, but the run's log may be too.
"""

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pharmavique.bootstrap.label_sections import KnowledgeLabelSections
from pharmavique.bootstrap.labels_cli import _ingredient_registers
from pharmavique.bootstrap.settings import get_settings
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.interactions.application.mentions import FindMentions
from pharmavique.interactions.application.ports import MentionJudge
from pharmavique.interactions.domain.label_mentions import quote_id
from pharmavique.interactions.domain.names import candidate_keys
from pharmavique.interactions.domain.records import LabelMention, MentionVerdict
from pharmavique.interactions.infrastructure.mention_verdicts import (
    GroqMentionJudge,
    read_verdict_table,
    write_verdict_table,
)
from pharmavique.interactions.infrastructure.postgres import (
    PostgresInteractionStore,
    PostgresMentionVerdicts,
)
from pharmavique.knowledge.infrastructure.postgres import PostgresLabelSections

EXIT_OK = 0
EXIT_NO_DATABASE = 4
EXIT_NO_INPUT = 5
EXIT_NO_MODEL = 6
VERDICT_TABLE = "data/interactions/label-mentions/verdicts.tsv"

Key = tuple[str, str, str]  # label key, other key, sentence fingerprint


def add_arguments(commands: Any) -> None:
    judge = commands.add_parser(
        "interactions-judge-mentions",
        help="ask the language model about every US label mention not judged yet (safe to repeat)",
    )
    judge.add_argument("--out", default=VERDICT_TABLE)
    judge.add_argument("--limit", type=int, help="judge at most N new sentences (for a trial)")
    load = commands.add_parser(
        "interactions-load-verdicts",
        help="load the table of label mention answers into the database (safe to repeat)",
    )
    load.add_argument("--file", default=VERDICT_TABLE)


async def judge_mentions(args: argparse.Namespace) -> int:
    settings = get_settings()
    if settings.database_url is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    if settings.groq_api_key is None:
        print("set PHARMAVIQUE_GROQ_API_KEY (see .env.example)", file=sys.stderr)
        return EXIT_NO_MODEL
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        session_factory = create_session_factory(engine)
        names = [name for name, _ in (await _ingredient_registers(engine)).values()]
        keys = {name: candidate_keys(name) for name in names}
        known = await PostgresInteractionStore(session_factory).known(
            {k for own in keys.values() for k in own}
        )
        lacking = [name for name in names if not set(keys[name]) & known]
        pairs = [((a, keys[a]), (b, keys[b])) for a in lacking for b in names if b != a]
        finder = FindMentions(KnowledgeLabelSections(PostgresLabelSections(session_factory)))
        mentions = {
            (m.label_key, m.other_key, quote_id(m.quote)): m
            for both in await finder.every(pairs)
            for m in both
        }
    finally:
        await engine.dispose()

    out = Path(args.out)
    _, before = read_verdict_table(out)
    judged = {(v.label_key, v.other_key, v.quote_id): v for v in before}
    model = f"groq {settings.llm_model}"
    judge = GroqMentionJudge(settings.groq_api_key.get_secret_value(), settings.llm_model)
    new = [key for key in mentions if key not in judged]
    if args.limit is not None:
        new = new[: args.limit]

    def save() -> None:  # sentences no longer quoted are dropped
        write_verdict_table(out, model, [judged[key] for key in mentions if key in judged])

    await judge_new(new, mentions, judged, judge, save)
    save()
    current = [judged[key] for key in mentions if key in judged]
    counts = {v: sum(1 for row in current if row.verdict == v) for v in ("yes", "no", "unclear")}
    print(
        f"{len(mentions)} mentions, {len(new)} newly judged, {len(mentions) - len(current)} not "
        f"judged; yes {counts['yes']}, no {counts['no']}, unclear {counts['unclear']}"
    )
    return EXIT_OK


async def judge_new(
    new: Sequence[Key],
    mentions: Mapping[Key, LabelMention],
    judged: dict[Key, MentionVerdict],
    judge: MentionJudge,
    save: Callable[[], None],
) -> None:
    """Ask about each new sentence and save after every answer: the free plan's rate limit makes a
    run of 375 sentences take hours (a run stopped at 300 on 2026-12-06 had saved none), and a
    later run asks only about what is not saved."""
    for done, key in enumerate(new, 1):
        mention = mentions[key]
        verdict = await judge.judge(mention.label_key, mention.other_key, mention.quote)
        judged[key] = MentionVerdict(*key, verdict)
        save()
        if done % 10 == 0 or done == len(new):
            print(f"{done} of {len(new)} judged", flush=True)


async def load_verdicts(args: argparse.Namespace) -> int:
    path = Path(args.file)
    model, rows = read_verdict_table(path)
    if not rows:
        print(f"no answers at {path}", file=sys.stderr)
        return EXIT_NO_INPUT
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    engine = create_engine(secret.get_secret_value())
    try:
        await PostgresMentionVerdicts(create_session_factory(engine)).replace(rows, model=model)
    finally:
        await engine.dispose()
    print(f"label mentions: {len(rows)} answers loaded")
    return EXIT_OK
