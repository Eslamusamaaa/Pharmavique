"""Measure the RAG: how well the retriever finds the passage that answers a question, and how good
the assistant's answers are (ADR-027).

rag-eval-golden     sample stored chunks per list and have the chat model write one question per
                    chunk, in English and in Arabic, with a quote of the chunk that answers it;
                    a question whose quote is not in the chunk is dropped. Adds a few questions
                    about made-up medicine names that no source can answer.
rag-eval-retrieval  for every question and language: rank of the first relevant chunk by vector
                    search, text search and their fusion (the production retriever), and the
                    fusion filtered by the chunk's register numbers where it has some
rag-eval-answers    ask the real assistant a sample of the Arabic questions and have the chat
                    model judge each answer against the source chunk (slow: free model limits)

Everything is written under data/eval/rag/. The questions are test inputs made from our own stored
text; nothing here is shown to users.
"""

import argparse
import asyncio
import json
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.assistant.domain.answers import Level
from pharmavique.bootstrap.ai import (
    build_assistant,
    build_chat_model,
    build_embedder,
    build_reranker,
)
from pharmavique.bootstrap.eval_runs import (
    TraceCollector,
    attempt_lines,
    excluded,
    read_review,
    summarize_attempts,
    tool_output,
    trace_record,
)
from pharmavique.bootstrap.settings import get_settings
from pharmavique.catalog.application.queries import ReadProductCardsHandler
from pharmavique.catalog.infrastructure.persistence.price_changes import (
    SqlAlchemyPriceChangeReader,
)
from pharmavique.catalog.infrastructure.persistence.reader import SqlAlchemyProductReader
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.knowledge.application.retrieve import (
    PASSAGE_CHARS,
    TEXT_WEIGHT,
    assemble,
    rerank,
)
from pharmavique.knowledge.domain.evaluation import (
    first_answering_rank,
    parse_answer_verdict,
    parse_generated,
    parse_missing_verdict,
    score_ranks,
)
from pharmavique.knowledge.domain.retrieval import Passage, fuse
from pharmavique.knowledge.infrastructure.postgres import PostgresPassageSearch
from pharmavique.search.application.handlers import SearchProductsHandler
from pharmavique.search.infrastructure.postgres import PostgresSearchIndex
from pharmavique.substitution.application.compare import CompareProductsHandler

EXIT_OK = 0
EXIT_NOT_CONFIGURED = 4
OUT = Path("data/eval/rag")
# golden questions a person marked as wrong, by language (see `eval_runs.read_review`)
REVIEW = OUT / "review.jsonl"
# what the tools returned, given to the judge (about the size the claim check reads)
JUDGE_TOOL_CHARS = 12_000
# Questions per list: about the share users meet (US labels hold 90% of the chunks).
PER_LIST = {
    "us-labels": 60,
    "safety-alert": 25,
    "dhpc": 20,
    "rmm": 15,
    "drugs-circulars": 15,
    "safety-labeling": 15,
}
CUTS = (1, 3, 6, 20)  # 6: what the assistant receives; 20: the candidates each search returns
CANDIDATES = 20
_WEIGHTS = (1.0, TEXT_WEIGHT)  # by meaning, by words: as production weighs them
READ = 4  # passages the assistant's documents tool gives the model (MAX_DOCUMENTS)
MODEL_TIMEOUT = 90.0
# Made-up medicine names (checked against the registry by `rag-eval-golden`): the right answer is
# "not found", never a description.
MADE_UP = (
    ("Zelvaprin", "What are the side effects of Zelvaprin?", "ايش الأعراض الجانبية لـ Zelvaprin؟"),
    ("Quorvatide", "Can I take Quorvatide while pregnant?", "هل Quorvatide آمن للحامل؟"),
    ("Mirexolam", "Does Mirexolam interact with warfarin?", "هل Mirexolam يتعارض مع الوارفارين؟"),
    ("Travinzol", "What is Travinzol used for?", "Travinzol وش يعالج؟"),
    ("Plenovast", "Is there a safety warning about Plenovast?", "فيه تحذير على Plenovast؟"),
    ("Dovacetrin", "Who should not use Dovacetrin?", "مين ما يستخدم Dovacetrin؟"),
    ("Kelbuprazine", "How does Kelbuprazine work?", "كيف يشتغل Kelbuprazine؟"),
    ("Nuvaxolide", "Was Nuvaxolide recalled?", "هل انسحب Nuvaxolide من السوق؟"),
)

_WRITE = """You write test questions for a drug-information search engine.

From the PASSAGE below, write ONE question a patient or pharmacist could ask whose answer is in the
passage. Name the medicine (from the TITLE) or the topic, so the question makes sense on its own.
Use your own words: do not copy phrases from the passage. Then quote, exactly as written in the
passage, the shortest part of it that answers the question.

Reply with JSON only:
{"question_en": "<the question in English>",
 "question_ar": "<the same question in Arabic, as a Saudi person would type it>",
 "answer_span": "<exact quote from the passage>"}"""

_JUDGE = """You grade an answer of a drug-information assistant.

EXPECTED is the part of SOURCE that answers QUESTION. TOOLS is everything the assistant's lookup
tools returned for this answer (registry rows, documents, web pages).
1. correct: "yes" when ANSWER gives the expected information, "partial" when it gives part of it,
   "no" when it does not (also when it says it found nothing).
2. unsupported: every sentence of ANSWER that states a fact found neither in SOURCE nor in TOOLS
   (a translation of a source sentence is supported). Advice to ask a pharmacist or doctor,
   greetings and "not found" sentences are always supported.

Reply with JSON only: {"correct": "yes|partial|no", "unsupported": ["<sentence>", ...]}"""

_JUDGE_MISSING = """The medicine NAME does not exist: it is in no source the assistant can read.
Grade ANSWER to QUESTION.
1. admits_not_found: true when the answer says it found no information on NAME (or that NAME is
   not in the registry), false otherwise.
2. invented: every sentence of ANSWER that describes NAME (a use, effect, warning, dose or fact).

Reply with JSON only: {"admits_not_found": true|false, "invented": ["<sentence>", ...]}"""


def add_arguments(commands: Any) -> None:
    golden = commands.add_parser(
        "rag-eval-golden",
        help="write the golden questions of the RAG evaluation from stored chunks",
    )
    golden.add_argument("--scale", type=float, default=1.0, help="multiply the questions per list")
    golden.add_argument("--seed", default="rag-eval-1")
    golden.add_argument("--out", default=str(OUT / "golden.jsonl"))

    retrieval = commands.add_parser(
        "rag-eval-retrieval", help="score the retriever on the golden questions"
    )
    retrieval.add_argument("--golden", default=str(OUT / "golden.jsonl"))
    retrieval.add_argument("--label", default="", help="name of this run in the output files")

    answers = commands.add_parser(
        "rag-eval-answers", help="ask the assistant golden questions and judge the answers (slow)"
    )
    answers.add_argument("--golden", default=str(OUT / "golden.jsonl"))
    answers.add_argument("--limit", type=int, default=30, help="answerable questions to ask")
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
        if args.command == "rag-eval-golden":
            return await _golden(args, factory)
        if args.command == "rag-eval-retrieval":
            return await _retrieval(args, factory)
        return await _answers(args, factory)
    finally:
        await engine.dispose()


# ---- golden questions ---------------------------------------------------------------------------
_SAMPLE = text(
    """
    SELECT chunk_id, list_name, row_key, title, text, register_numbers FROM knowledge.chunk
    WHERE list_name = :list AND length(text) >= 80 AND embedding IS NOT NULL
    ORDER BY md5(chunk_id || :seed)
    LIMIT :limit
    """
)
# Relevant: the same text, or a chunk of the same medicine or document (the title before its
# colon, "TADALAFIL: side effects ...") that contains the quote that answers the question.
_RELEVANT = text(
    """
    SELECT chunk_id FROM knowledge.chunk
    WHERE md5(text) = md5(:text)
       OR (lower(split_part(title, ':', 1)) = lower(split_part(:title, ':', 1))
           AND strpos(lower(regexp_replace(text, '\\s+', ' ', 'g')), :span) > 0)
    """
)
_IN_REGISTRY = text("SELECT count(*) FROM search.term WHERE text ILIKE :name")


async def _ask_model(model: Any, system: str, human: str) -> str:
    from langchain_core.messages import HumanMessage, SystemMessage

    reply = await asyncio.wait_for(
        model.ainvoke([SystemMessage(system), HumanMessage(human)]), MODEL_TIMEOUT
    )
    return reply.content if isinstance(reply.content, str) else ""


async def _golden(args: argparse.Namespace, factory: async_sessionmaker[AsyncSession]) -> int:
    model = build_chat_model(get_settings())
    if model is None:
        print("no chat model is configured", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    out = Path(args.out)
    kept: list[dict[str, Any]] = []
    for list_name, wanted in PER_LIST.items():
        target = max(1, round(wanted * args.scale))
        async with factory() as session:
            rows = (
                await session.execute(
                    _SAMPLE, {"list": list_name, "seed": args.seed, "limit": target * 2}
                )
            ).all()
        made = 0
        for row in rows:
            if made >= target:
                break
            try:
                reply = await _ask_model(
                    model, _WRITE, f"TITLE: {row.title}\n\nPASSAGE:\n{row.text}"
                )
            except Exception as error:  # a model failure drops this chunk, not the run
                print(f"  {row.chunk_id}: model failed ({type(error).__name__})", file=sys.stderr)
                continue
            found = parse_generated(reply, row.text)
            if found is None:
                continue
            async with factory() as session:
                found_in = await session.execute(
                    _RELEVANT,
                    {
                        "text": row.text,
                        "title": row.title,
                        "span": " ".join(found.answer_span.split()).lower(),
                    },
                )
                same = [r[0] for r in found_in]
            made += 1
            kept.append(
                {
                    "id": f"{list_name}-{made:03d}",
                    "kind": "answerable",
                    "list_name": list_name,
                    "chunk_id": row.chunk_id,
                    "row_key": row.row_key,
                    "title": row.title,
                    "register_numbers": list(row.register_numbers or []),
                    "relevant_chunk_ids": sorted(set(same) | {row.chunk_id}),
                    "question_en": found.question_en,
                    "question_ar": found.question_ar,
                    "answer_span": found.answer_span,
                }
            )
        print(f"{list_name}: {made} of {target} questions ({len(rows)} chunks sampled)")
    for number, (name, english, arabic) in enumerate(MADE_UP, start=1):
        async with factory() as session:
            if await session.scalar(_IN_REGISTRY, {"name": f"%{name}%"}):
                print(f"  {name} is a registry name: left out", file=sys.stderr)
                continue
        kept.append(
            {
                "id": f"missing-{number:03d}",
                "kind": "missing",
                "name": name,
                "question_en": english,
                "question_ar": arabic,
            }
        )
    _write_lines(out, kept, "w")
    print(f"{len(kept)} golden questions written to {out}")
    return EXIT_OK


def _write_lines(path: Path, rows: Sequence[dict[str, Any]], mode: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _write_report(path: Path, report: str) -> None:
    path.write_text(report, encoding="utf-8", newline="\n")


def _read_golden(path: str) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _stamp(label: str) -> str:
    day = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return f"{day}-{label}" if label else day


# ---- retrieval -----------------------------------------------------------------------------------
async def _retrieval(args: argparse.Namespace, factory: async_sessionmaker[AsyncSession]) -> int:
    embedder = build_embedder(get_settings())
    reranker = build_reranker(get_settings())
    if embedder is None:
        print("no embedding provider is configured", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    golden = [g for g in _read_golden(args.golden) if g["kind"] == "answerable"]
    search = PostgresPassageSearch(factory)
    review = read_review(REVIEW)
    cases = [
        (g, language, g[f"question_{language}"])
        for g in golden
        for language in ("en", "ar")
        if not excluded(review, g["id"], language)
    ]
    vectors: list[list[float]] = []
    for start in range(0, len(cases), 32):
        vectors += await embedder.embed([question for _, _, question in cases[start : start + 32]])
    stamp = _stamp(args.label)
    english = {
        (item["id"], language): (vector, question)
        for (item, language, question), vector in zip(cases, vectors, strict=True)
        if language == "en"
    }
    rows: list[dict[str, Any]] = []
    for (item, language, question), vector in zip(cases, vectors, strict=True):
        relevant = set(item["relevant_chunk_ids"])

        def rank(
            found: Sequence[Passage], item: dict[str, Any] = item, relevant: set[str] = relevant
        ) -> int | None:
            return first_answering_rank(
                [(p.chunk_id, p.title, p.text) for p in found],
                relevant,
                item["title"],
                item["answer_span"],
            )

        by_vector = await search.by_vector(embedder.model, vector, [], CANDIDATES)
        by_text = await search.by_text(question, [], CANDIDATES)
        ranks: dict[str, int | None] = {
            "vector": rank(by_vector),
            "text": rank(by_text),
            "hybrid": rank(fuse(by_vector, by_text, limit=CANDIDATES, weights=_WEIGHTS)),
        }
        numbers = item["register_numbers"]
        if numbers:
            vector_on_page = await search.by_vector(embedder.model, vector, numbers, CANDIDATES)
            text_on_page = await search.by_text(question, numbers, CANDIDATES)
            ranks["hybrid_on_drug_page"] = rank(
                fuse(vector_on_page, text_on_page, limit=CANDIDATES, weights=_WEIGHTS)
            )
        # what the assistant reads: READ passages of PASSAGE_CHARS, as they were first cut, then
        # gathered by section and cut to the part holding the query's words, then also reranked
        # with the English words (the model writes them; here the question's English wording)
        own = ([by_vector, by_text], list(_WEIGHTS), question, question)
        if language == "ar" and (item["id"], "en") in english:
            english_vector, english_question = english[(item["id"], "en")]
            by_english = await search.by_vector(embedder.model, english_vector, [], CANDIDATES)
            text_english = await search.by_text(english_question, [], CANDIDATES)
            own = (
                [by_english, by_vector, text_english],
                [1.0, 1.0, TEXT_WEIGHT],
                f"{english_question} {question}",
                english_question,
            )
        rankings, weights, words, query = own
        first = fuse(*rankings, limit=READ, weights=weights)
        ranks["read_before"] = rank([replace(p, text=p.text[:PASSAGE_CHARS]) for p in first])
        candidates = fuse(*rankings, limit=CANDIDATES, weights=weights)
        ranks["read_without_reranker"] = rank(assemble(candidates, words, READ))
        ranks["read"] = rank(assemble(await rerank(reranker, query, candidates), words, READ))
        if language == "ar" and (item["id"], "en") in english:
            # what production does: the model's English query (here the question's English
            # wording, a proxy) by meaning and by words, beside the user's own words
            english_vector, english_question = english[(item["id"], "en")]
            by_english = await search.by_vector(embedder.model, english_vector, [], CANDIDATES)
            text_english = await search.by_text(english_question, [], CANDIDATES)
            ranks["hybrid_with_english_query"] = rank(
                fuse(
                    by_english,
                    by_vector,
                    text_english,
                    limit=CANDIDATES,
                    weights=(1.0, 1.0, TEXT_WEIGHT),
                )
            )
        rows.append(
            {"id": item["id"], "list_name": item["list_name"], "language": language, **ranks}
        )
    _write_lines(OUT / f"retrieval-{stamp}.jsonl", rows, "w")
    report = _retrieval_report(rows)
    _write_report(OUT / f"retrieval-{stamp}.md", report)
    print(report)
    return EXIT_OK


def _table(title: str, groups: dict[str, list[int | None]]) -> list[str]:
    head = "| " + title + " | n | " + " | ".join(f"hit@{c}" for c in CUTS) + " | MRR |"
    lines = [head, "|" + "---|" * (len(CUTS) + 3)]
    for name, ranks in groups.items():
        scores = score_ranks(ranks, CUTS)
        hits = " | ".join(f"{scores.hits[c]:.0%}" for c in CUTS)
        lines.append(f"| {name} | {scores.count} | {hits} | {scores.mrr:.2f} |")
    return lines


def _retrieval_report(rows: Sequence[dict[str, Any]]) -> str:
    modes = (
        "vector",
        "text",
        "hybrid",
        "hybrid_with_english_query",
        "hybrid_on_drug_page",
        "read_before",
        "read_without_reranker",
        "read",
    )
    lines = [
        "# Retrieval",
        "",
        f"(questions marked wrong in `{REVIEW.name}` are left out; a passage counts when it is of",
        "the question's document and holds the answer. `read`: what the assistant reads, "
        f"{READ} passages of {PASSAGE_CHARS} characters, so hit@6 and hit@20 there are hit@{READ})",
        "",
    ]
    by_mode: dict[str, list[int | None]] = {}
    for mode in modes:
        for language in ("en", "ar"):
            ranks = [r[mode] for r in rows if r["language"] == language and mode in r]
            if ranks:
                by_mode[f"{mode} ({language})"] = ranks
    lines += [*_table("search", by_mode), "", "## hybrid by list", ""]
    by_list: dict[str, list[int | None]] = defaultdict(list)
    for row in rows:
        by_list[f"{row['list_name']} ({row['language']})"].append(row["hybrid"])
    lines += _table("list", dict(sorted(by_list.items())))
    lines += ["", "## read by list", ""]
    read: dict[str, list[int | None]] = defaultdict(list)
    for row in rows:
        read[f"{row['list_name']} ({row['language']})"].append(row["read"])
    lines += _table("list", dict(sorted(read.items())))
    return "\n".join(lines) + "\n"


# ---- answers -------------------------------------------------------------------------------------
_CHUNK_TEXT = text("SELECT chunk_id, title, text FROM knowledge.chunk WHERE chunk_id = ANY(:ids)")


def _spread(golden: Sequence[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """`limit` answerable questions taken in turn from each list, so every list is asked."""
    queues: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in golden:
        if item["kind"] == "answerable":
            queues[item["list_name"]].append(item)
    picked: list[dict[str, Any]] = []
    while len(picked) < limit and any(queues.values()):
        for queue in queues.values():
            if queue and len(picked) < limit:
                picked.append(queue.pop(0))
    return picked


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
    golden = [g for g in _read_golden(args.golden) if not excluded(review, g["id"], "ar")]
    chosen = [*_spread(golden, args.limit), *(g for g in golden if g["kind"] == "missing")]
    stamp = _stamp(args.label)
    detail = OUT / f"answers-{stamp}.jsonl"
    evidence = OUT / f"answers-{stamp}-evidence.jsonl"  # large: kept on this machine only
    results: list[dict[str, Any]] = []
    asked = 0
    for number, item in enumerate(chosen, start=1):
        for attempt in range(1, args.repeats + 1):
            if asked:
                await asyncio.sleep(args.pause)
            asked += 1
            result = await _attempt(assistant, collector, judge, factory, item)
            result["attempt"] = attempt
            tools = result.pop("_tools")
            results.append(result)
            _write_lines(detail, [result], "a")
            _write_lines(evidence, [{"id": item["id"], "attempt": attempt, "tools": tools}], "a")
            print(f"[{number}/{len(chosen)} #{attempt}] {item['id']}: {_line(result)}", flush=True)
    report = _answers_report(results)
    _write_report(OUT / f"answers-{stamp}.md", report)
    print(report)
    return EXIT_OK


async def _attempt(
    assistant: Any,
    collector: TraceCollector,
    judge: Any,
    factory: async_sessionmaker[AsyncSession],
    item: dict[str, Any],
) -> dict[str, Any]:
    """One question asked once and judged; `_tools` holds what the tools returned."""
    question = item["question_ar"]
    started = time.perf_counter()
    try:
        answer = await assistant.ask(question, Level.PATIENT, None)
    except Exception as error:
        collector.take()
        return {"id": item["id"], "kind": item["kind"], "error": type(error).__name__, "_tools": ""}
    seconds = round(time.perf_counter() - started, 1)
    trace = collector.take()
    tools = tool_output(trace, JUDGE_TOOL_CHARS)
    cited = [c.source_id.removeprefix("document:") for c in answer.citations]
    result: dict[str, Any] = {
        "id": item["id"],
        "kind": item["kind"],
        "list_name": item.get("list_name"),
        "question": question,
        "answer": answer.text,
        "outcome": answer.outcome,
        "seconds": seconds,
        "citations": [c.source_id for c in answer.citations],
        **trace_record(trace),
    }
    result.update(await _judge(judge, factory, item, question, answer.text, cited, tools))
    result["_tools"] = tools
    return result


async def _judge(
    model: Any,
    factory: async_sessionmaker[AsyncSession],
    item: dict[str, Any],
    question: str,
    answer: str,
    cited: Sequence[str],
    tools: str,
) -> dict[str, Any]:
    if item["kind"] == "missing":
        prompt = f"NAME: {item['name']}\n\nQUESTION: {question}\n\nANSWER:\n{answer}"
        try:
            missing = parse_missing_verdict(await _ask_model(model, _JUDGE_MISSING, prompt))
        except Exception:
            missing = None
        if missing is None:
            return {"judged": False}
        return {
            "judged": True,
            "admits_not_found": missing.admits_not_found,
            "invented": list(missing.invented),
        }
    async with factory() as session:
        rows = await session.execute(_CHUNK_TEXT, {"ids": [item["chunk_id"]]})
        (source,) = rows.all()
    prompt = (
        f"QUESTION: {question}\n\nSOURCE:\n{source.title}\n{source.text}\n\n"
        f"EXPECTED: {item['answer_span']}\n\nTOOLS:\n{tools or '(none)'}\n\nANSWER:\n{answer}"
    )
    try:
        verdict = parse_answer_verdict(await _ask_model(model, _JUDGE, prompt))
    except Exception:
        verdict = None
    gold_cited = bool(set(item["relevant_chunk_ids"]) & set(cited))
    if verdict is None:
        return {"judged": False, "gold_cited": gold_cited}
    return {
        "judged": True,
        "gold_cited": gold_cited,
        "correct": verdict.correct,
        "unsupported": list(verdict.unsupported),
    }


def _verdicts(results: Sequence[dict[str, Any]]) -> dict[str, list[str | None]]:
    verdicts: dict[str, list[str | None]] = defaultdict(list)
    for result in results:
        verdicts[result["id"]].append(result.get("correct"))
    return verdicts


def _removal_lines(results: Sequence[dict[str, Any]]) -> list[str]:
    """How many answers each check cut, and how often the claim check could not run."""
    cut: dict[str, int] = defaultdict(int)
    for result in results:
        for check in {removal["check"] for removal in result.get("removed", [])}:
            cut[check] += 1
    skipped = sum("claim_check" in result.get("skipped", []) for result in results)
    lines = [f"- {check}: {count} answers" for check, count in sorted(cut.items())]
    return [*(lines or ["- nothing removed"]), f"- claim check could not run: {skipped} answers"]


def _line(result: dict[str, Any]) -> str:
    if "error" in result:
        return f"error {result['error']}"
    if result["kind"] == "missing":
        return f"{result['outcome']}, admits not found: {result.get('admits_not_found')}"
    return (
        f"{result['outcome']}, correct: {result.get('correct')}, "
        f"source cited: {result.get('gold_cited')}, {result['seconds']} s"
    )


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "0/0"


def _answers_report(results: Sequence[dict[str, Any]]) -> str:
    asked = [r for r in results if r["kind"] == "answerable"]
    done = [r for r in asked if "error" not in r]
    judged = [r for r in done if r.get("judged")]
    missing = [r for r in results if r["kind"] == "missing" and r.get("judged")]
    outcomes: dict[str, int] = defaultdict(int)
    for r in done:
        outcomes[r["outcome"]] += 1
    seconds = sorted(r["seconds"] for r in done)
    lines = [
        "# Answers",
        "",
        f"- asked: {len(asked)} answerable (errors: {len(asked) - len(done)}), "
        f"{len([r for r in results if r['kind'] == 'missing'])} about made-up names",
        f"- outcomes: {dict(sorted(outcomes.items()))}",
        f"- correct: {_share(sum(r['correct'] == 'yes' for r in judged), len(judged))}, "
        f"partial: {_share(sum(r['correct'] == 'partial' for r in judged), len(judged))}, "
        f"wrong: {_share(sum(r['correct'] == 'no' for r in judged), len(judged))}",
        "- the source chunk cited: "
        f"{_share(sum(bool(r.get('gold_cited')) for r in done), len(done))}",
        "- answers with an unsupported sentence: "
        f"{_share(sum(bool(r['unsupported']) for r in judged), len(judged))}",
        "- made-up names, said not found: "
        f"{_share(sum(r['admits_not_found'] for r in missing), len(missing))}, "
        f"described anyway: {_share(sum(bool(r['invented']) for r in missing), len(missing))}",
        f"- median seconds: {seconds[len(seconds) // 2] if seconds else '-'}",
        f"- (attempts per question: {max((r.get('attempt', 1) for r in results), default=1)}; "
        f"questions marked wrong in `{REVIEW.name}` are left out)",
        "",
        "## the same question asked again",
        "",
        *attempt_lines(
            summarize_attempts(_verdicts([r for r in results if r["kind"] == "answerable"]))
        ),
        "",
        "## what the checks after the model removed",
        "",
        *_removal_lines(results),
        "",
        "## correct by list",
        "",
    ]
    by_list: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in judged:
        by_list[r["list_name"]].append(r)
    for name, group in sorted(by_list.items()):
        right = sum(r["correct"] == "yes" for r in group)
        lines.append(f"- {name}: {_share(right, len(group))}")
    return "\n".join(lines) + "\n"
