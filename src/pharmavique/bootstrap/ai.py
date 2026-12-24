"""Wiring of the AI adapters from settings (ADR-005): which provider, model and key go where.

Every builder returns None when its key is missing, so the API still starts and only that feature
answers 503. Keys never leave this module except in the provider's own Authorization header.

LangChain, LangGraph and the OpenAI client take about 1.7 s to import, most of a cold start on
Vercel. They are imported on the first question (`_LazyAgentRunner`, `_LazyNameExtractor`), never
at startup, so a search or a drug page on a fresh instance does not wait for them.
"""

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.assistant.application.ask import AskAssistant
from pharmavique.assistant.application.ports import (
    AgentRun,
    AgentRunner,
    AnswerCache,
    AnswerTracer,
    AssistantObserver,
    Progress,
    Review,
    SfdaSiteLookup,
)
from pharmavique.assistant.domain.answers import Level
from pharmavique.assistant.domain.conversation import Turn
from pharmavique.assistant.infrastructure.prompt_guard import GroqPromptGuard
from pharmavique.assistant.infrastructure.web_search import TavilyWebSearch
from pharmavique.bootstrap.assistant_facts import ContractDrugFacts
from pharmavique.bootstrap.features import get_features
from pharmavique.bootstrap.label_sections import KnowledgeLabelSections
from pharmavique.bootstrap.observability import LoggingRetrievalObserver, Metrics
from pharmavique.bootstrap.recognition_candidates import SearchCandidateFinder
from pharmavique.bootstrap.settings import Settings
from pharmavique.bootstrap.smart_search import CatalogProductFacts, HealthSiteLookup
from pharmavique.catalog.application.queries import ReadProductCardsHandler
from pharmavique.catalog.infrastructure.persistence.list_items import SqlAlchemyListItemReader
from pharmavique.interactions.application.check import CheckInteractions
from pharmavique.interactions.application.contraindications import ListContraindications
from pharmavique.interactions.infrastructure.postgres import (
    PostgresContraindicationStore,
    PostgresInteractionStore,
    PostgresMentionVerdicts,
)
from pharmavique.knowledge.application.retrieve import RetrievePassages
from pharmavique.knowledge.infrastructure.cloudflare_reranker import CloudflareReranker
from pharmavique.knowledge.infrastructure.openai_embedder import (
    FallbackEmbedder,
    OpenAICompatibleEmbedder,
    RememberingEmbedder,
)
from pharmavique.knowledge.infrastructure.postgres import (
    PostgresLabelSections,
    PostgresPassageSearch,
)
from pharmavique.recognition.application.corrections import CorrectionService
from pharmavique.recognition.application.extract import ExtractThenIdentify
from pharmavique.recognition.application.scan import ScanImage
from pharmavique.recognition.domain.scans import IdentifiedMedicine, ScanKind
from pharmavique.recognition.infrastructure.openai_vision import (
    FallbackTextReader,
    OpenAICompatibleTextReader,
)
from pharmavique.search.application.ports import SmartTools
from pharmavique.search.application.smart import SmartSearch
from pharmavique.search.contracts.queries import ProductSearch
from pharmavique.search.domain.smart import Resolution
from pharmavique.substitution.contracts.queries import EquivalenceQueries
from pharmavique.voice.application.ports import DrugNameExtractor, SpeechToText, TextToSpeech
from pharmavique.voice.application.speak import Speak, Transcribe
from pharmavique.voice.infrastructure.cloudflare_speech import CloudflareSpeechToText
from pharmavique.voice.infrastructure.elevenlabs_speech import ElevenLabsTextToSpeech
from pharmavique.voice.infrastructure.groq_speech import GroqSpeechToText

if TYPE_CHECKING:
    from pharmavique.foundation.ocr import VisionOcr
    from pharmavique.voice.infrastructure.llm_name import LlmDrugNameExtractor

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def build_embedder(settings: Settings) -> FallbackEmbedder | None:
    """bge-m3 on Cloudflare when it is configured (free, and its vectors are identical to the ones
    OpenRouter made: cosine 1.0 on six stored chunks), with OpenRouter as its backup. The label
    stored with the vectors stays `embedding_model` either way, so nothing is re-embedded."""
    embedders: list[OpenAICompatibleEmbedder] = []
    cloudflare_url = settings.cloudflare_base_url
    if cloudflare_url is not None and settings.cloudflare_api_token is not None:
        embedders.append(
            OpenAICompatibleEmbedder(
                cloudflare_url,
                settings.cloudflare_api_token.get_secret_value(),
                settings.embedding_model,
                settings.embedding_dimensions,
                api_model=settings.cloudflare_embedding_model,
                send_dimensions=False,
            )
        )
    if settings.openrouter_api_key is not None:
        embedders.append(
            OpenAICompatibleEmbedder(
                settings.embedding_base_url,
                settings.openrouter_api_key.get_secret_value(),
                settings.embedding_model,
                settings.embedding_dimensions,
            )
        )
    return FallbackEmbedder(embedders) if embedders else None


def build_reranker(settings: Settings) -> CloudflareReranker | None:
    """bge-reranker-base on the same Cloudflare account as the embeddings, when it is configured
    (free within the daily Workers AI allowance; retrieval keeps its own order without it)."""
    url, token = settings.cloudflare_base_url, settings.cloudflare_api_token
    if url is None or token is None:
        return None
    return CloudflareReranker(str(url), token.get_secret_value())


def has_chat_model(settings: Settings) -> bool:
    """Whether `build_chat_model` would build a model, without importing LangChain."""
    first = (
        settings.groq_api_key if settings.llm_provider == "groq" else settings.openrouter_api_key
    )
    return (
        first is not None
        or settings.cloudflare_base_url is not None
        or (settings.openrouter_api_key is not None and bool(settings.llm_backup_models))
    )


# Seconds the claim check gives each backup but the last. Measured 2026-12-06: with Groq rate
# limited after the answer, Nemotron used its 25 s and was cut off on 5 of 6 checks, while Gemma on
# Cloudflare, last in the chain, judged in 3 to 8 s.
CHECK_BACKUP_TIMEOUT = 12.0

# Assistant speed plan D15 (2026-12-12). Groq documents `reasoning_effort` low, medium (the default)
# and high for gpt-oss, and `max_completion_tokens` for the output cap; it does not say whether the
# hidden reasoning counts toward that cap (Q-46), so the cap is wide: an answer is a few hundred.
GROQ_REASONING = "low"
ANSWER_MAX_TOKENS = 2048

Profile = Literal["answer", "small"]


def build_chat_model(
    settings: Settings, backup_timeout: float | None = None, profile: Profile = "answer"
) -> Any | None:
    """The chain of `chat_models` as one model: a plain model when there is only one, else a
    `FallbackChatModel`; None without any key. `backup_timeout` shortens the wait on each backup
    but the last (the claim check). `profile` "small" is for short jobs (D17)."""
    from pharmavique.assistant.infrastructure.fallback_model import FallbackChatModel

    models = chat_models(settings, profile)
    if not models:
        return None
    if len(models) == 1:
        alone: Any = models[0]
        alone.max_retries = 4  # alone, wait out short limits instead of failing
        return alone
    if backup_timeout is None:
        return FallbackChatModel(*models)
    return FallbackChatModel(*models, backup_timeout=backup_timeout)


def chat_models(settings: Settings, profile: Profile = "answer") -> list[Any]:
    """Every chat model that has a key, in the order they are asked: LangChain chat models with
    tool calling, over OpenAI-compatible endpoints.

    Every free model that has a key is in the chain, larger models first: Groq (or OpenRouter),
    then the free OpenRouter models of `llm_backup_models`, then Gemma on Cloudflare as the last
    resort (its 4B active parameters invented names in the AI audit, 2026-12-02). Groq's free plan
    allows 8,000 tokens a minute, about one answer, so the backups carry the rest.

    `profile` "small": the title, the spoken drug name and the claim check run on the models that
    have their own limit, Gemma on Cloudflare then Groq's second model, so they never spend the
    first model's minute (D17). Without either, the answer chain.
    """
    from langchain_openai import ChatOpenAI  # imported here: only the API process needs it

    from pharmavique.assistant.infrastructure.cloudflare_chat import CloudflareChatOpenAI

    if settings.llm_provider == "groq":
        key, base_url = settings.groq_api_key, GROQ_BASE_URL
    else:
        key, base_url = settings.openrouter_api_key, OPENROUTER_BASE_URL
    models: list[Any] = []
    if key is not None:
        models.append(
            ChatOpenAI(
                model=settings.llm_model,
                base_url=base_url,
                api_key=key,
                temperature=0,
                timeout=60,
                max_retries=0,  # hand over to the backup at once
                **_groq_settings(settings, settings.llm_model),
            )
        )
        backup = settings.groq_backup_model
        if settings.llm_provider == "groq" and backup and backup != settings.llm_model:
            second = ChatOpenAI(
                model=backup,
                base_url=base_url,
                api_key=key,
                temperature=0,
                timeout=60,
                max_retries=0,
                **_groq_settings(settings, backup),
            )
            models.append(second)
    if settings.openrouter_api_key is not None:
        models.extend(
            ChatOpenAI(
                model=name,
                base_url=OPENROUTER_BASE_URL,
                api_key=settings.openrouter_api_key,
                temperature=0,
                timeout=60,
                max_retries=0,
            )
            for name in settings.llm_backup_models
            if name != settings.llm_model
        )
    cloudflare_url = settings.cloudflare_base_url
    if cloudflare_url is not None:
        models.append(
            CloudflareChatOpenAI(
                model=settings.cloudflare_llm_model,
                base_url=cloudflare_url,
                api_key=settings.cloudflare_api_token,
                temperature=0,
                timeout=60,
                max_retries=0,
                extra_body={
                    "chat_template_kwargs": {"enable_thinking": settings.cloudflare_llm_thinking}
                },
            )
        )
    if profile == "small":
        small = [m for m in models if m.model_name == settings.cloudflare_llm_model]
        if settings.llm_provider == "groq":
            small += [m for m in models if m.model_name == settings.groq_backup_model]
        if small:
            return small
    return models


def _groq_settings(settings: Settings, model: str) -> dict[str, Any]:
    """Low reasoning and the answer cap, only where Groq documents them: its gpt-oss models."""
    if settings.llm_provider != "groq" or not model.startswith("openai/gpt-oss"):
        return {}
    return {"reasoning_effort": GROQ_REASONING, "max_tokens": ANSWER_MAX_TOKENS}


class _LazyNameExtractor:
    """Implements `DrugNameExtractor`: the model is built (and LangChain imported) on first use."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: LlmDrugNameExtractor | None = None

    async def extract(self, text: str) -> str | None:
        if self._inner is None:
            from pharmavique.voice.infrastructure.llm_name import LlmDrugNameExtractor

            self._inner = LlmDrugNameExtractor(build_chat_model(self._settings, profile="small"))
        return await self._inner.extract(text)


class _LazyTitleWriter:
    """Implements `TitleWriter`: the chat model is built (and LangChain imported) on first use."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: Any | None = None

    async def title(self, question: str, answer: str) -> str | None:
        if self._inner is None:
            from pharmavique.assistant.infrastructure.title_writer import ModelTitleWriter

            self._inner = ModelTitleWriter(build_chat_model(self._settings, profile="small"))
        result: str | None = await self._inner.title(question, answer)
        return result


class _LazyQueryTranslator:
    """Implements `QueryTranslator` on the small model (D17), built on first use (RAG 5)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: Any | None = None

    async def english(self, text: str) -> str | None:
        if self._inner is None:
            from pharmavique.assistant.infrastructure.query_translator import (
                ModelQueryTranslator,
            )

            self._inner = ModelQueryTranslator(build_chat_model(self._settings, profile="small"))
        result: str | None = await self._inner.english(text)
        return result


class _LazyClaimChecker:
    """Implements `ClaimChecker`: the chat model is built (and LangChain imported) on first use."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: Any | None = None

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        if self._inner is None:
            from pharmavique.assistant.infrastructure.claim_checker import ModelClaimChecker

            self._inner = ModelClaimChecker(
                build_chat_model(
                    self._settings, backup_timeout=CHECK_BACKUP_TIMEOUT, profile="small"
                )
            )
        result: list[str] = await self._inner.unsupported(answer, sources)
        return result


def build_title_writer(settings: Settings) -> _LazyTitleWriter | None:
    """The model that names a saved conversation (ADR-022); None without a key."""
    return _LazyTitleWriter(settings) if has_chat_model(settings) else None


def build_name_extractor(settings: Settings) -> DrugNameExtractor | None:
    """The model that picks the drug name out of a spoken request; None without a key."""
    return _LazyNameExtractor(settings) if has_chat_model(settings) else None


def build_tts(settings: Settings) -> list[TextToSpeech]:
    """The voice: ElevenLabs when it has a key (Groq's Orpheus was removed on 2026-12-07)."""
    if settings.elevenlabs_api_key is None:
        return []
    return [
        ElevenLabsTextToSpeech(
            settings.elevenlabs_api_key.get_secret_value(),
            settings.elevenlabs_voice_id,
            settings.elevenlabs_model,
        )
    ]


def build_stt(settings: Settings) -> list[SpeechToText]:
    """Whisper on Groq, then the same Whisper on Cloudflare as its free backup."""
    listeners: list[SpeechToText] = []
    if settings.groq_api_key is not None:
        listeners.append(
            GroqSpeechToText(settings.groq_api_key.get_secret_value(), settings.stt_model)
        )
    if settings.cloudflare_api_token is not None and settings.cloudflare_account_id:
        listeners.append(
            CloudflareSpeechToText(
                settings.cloudflare_account_id,
                settings.cloudflare_api_token.get_secret_value(),
                settings.cloudflare_stt_model,
            )
        )
    return listeners


def build_voice(settings: Settings) -> tuple[Transcribe | None, Speak | None]:
    """Listening and the Saudi Arabic voice, each with every free backup that has a key."""
    listeners, voices = build_stt(settings), build_tts(settings)
    return (
        Transcribe(*listeners) if listeners else None,
        Speak(*voices) if voices else None,
    )


def text_readers(settings: Settings) -> list[OpenAICompatibleTextReader]:
    """The models that read the text on a picture, in order: two on Cloudflare first when it is
    configured (Llama 4 Scout, then Mistral Small), then the free models on OpenRouter."""
    readers: list[OpenAICompatibleTextReader] = []
    cloudflare_url = settings.cloudflare_base_url
    if cloudflare_url is not None and settings.cloudflare_api_token is not None:
        key = settings.cloudflare_api_token.get_secret_value()
        readers.extend(
            OpenAICompatibleTextReader(cloudflare_url, key, model)
            for model in (settings.cloudflare_vision_model, settings.cloudflare_vision_backup_model)
            if model
        )
    if settings.openrouter_api_key is not None:
        key = settings.openrouter_api_key.get_secret_value()
        readers.extend(
            OpenAICompatibleTextReader(OPENROUTER_BASE_URL, key, m) for m in settings.vision_models
        )
    return readers


def reading_pair(
    settings: Settings, readers: Sequence[OpenAICompatibleTextReader], total_seconds: float
) -> tuple[FallbackTextReader, FallbackTextReader] | None:
    """The two readers of a prescription or a shelf: the first model, with the others behind it, and
    the second model alone. They never share a model: one that agrees with itself proves nothing.
    None with fewer than two models."""
    if len(readers) < 2:
        return None
    first, second, *rest = readers
    each = settings.vision_pair_timeout_seconds
    return (
        FallbackTextReader([first, *rest], per_reader_seconds=each, total_seconds=total_seconds),
        FallbackTextReader([second], per_reader_seconds=each, total_seconds=total_seconds),
    )


class _LazyIdentifier:
    """Implements `MedicineIdentifier`: the chat model is built (and LangChain imported) on the
    first scan."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: Any | None = None

    async def identify(self, text: str, kind: ScanKind) -> list[IdentifiedMedicine]:
        if self._inner is None:
            from pharmavique.recognition.infrastructure.llm_identifier import (
                LlmMedicineIdentifier,
            )

            self._inner = LlmMedicineIdentifier(
                build_chat_model(self._settings),
                timeout=self._settings.scan_identify_timeout_seconds,
            )
        found: list[IdentifiedMedicine] = await self._inner.identify(text, kind)
        return found


def build_ocr(settings: Settings) -> "VisionOcr | None":
    """The OCR of documents and pictures: Cloudflare vision models that only transcribe; None
    without a Cloudflare account and token."""
    from pharmavique.foundation.ocr import VisionOcr

    cloudflare_url = settings.cloudflare_base_url
    if cloudflare_url is None or settings.cloudflare_api_token is None or not settings.ocr_models:
        return None
    return VisionOcr(
        cloudflare_url, settings.cloudflare_api_token.get_secret_value(), settings.ocr_models
    )


def build_scanner(
    settings: Settings,
    *,
    search: ProductSearch,
    catalog: ReadProductCardsHandler,
    corrections: CorrectionService | None = None,
) -> ScanImage | None:
    """A scan in two stages (AI audit 2026-12): a vision model only reads all the text on the
    picture, then the chat model finds the medicines in that text. Without a chat model, each read
    line is searched as it is. A box is read by one model, a prescription and a shelf by two at the
    same time (`reading_pair`)."""
    readers = text_readers(settings)
    if not readers:
        return None
    finder = SearchCandidateFinder(search, catalog)
    left = settings.answer_timeout_seconds - settings.scan_identify_timeout_seconds
    reading_seconds = max(5.0, min(settings.vision_total_timeout_seconds, left))
    reader = FallbackTextReader(
        readers,
        per_reader_seconds=settings.vision_reader_timeout_seconds,
        total_seconds=reading_seconds,
    )
    identifier = _LazyIdentifier(settings) if has_chat_model(settings) else None
    return ScanImage(
        ExtractThenIdentify(
            reader,
            identifier,
            finder,
            pair=reading_pair(settings, readers, reading_seconds),
            min_score=settings.scan_min_score,
        ),
        finder,
        min_score=settings.scan_min_score,
        corrections=corrections,
    )


class _LazyResolver:
    """Implements `ProductResolver`: the chat model is built (and LangChain imported) on the first
    smart search."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._inner: Any | None = None

    async def resolve(self, query: str, tools: SmartTools) -> Resolution:
        if self._inner is None:
            from pharmavique.search.infrastructure.llm_resolver import LlmProductResolver

            self._inner = LlmProductResolver(build_chat_model(self._settings))
        found: Resolution = await self._inner.resolve(query, tools)
        return found


def build_smart_search(
    settings: Settings, *, search: ProductSearch, catalog: ReadProductCardsHandler
) -> SmartSearch | None:
    """The search for what the name search cannot find: a chat model looks a need or a foreign
    brand up on health sites and searches the registry by the active ingredients they name. None
    without a chat model; without a web key it can still try other spellings of a name."""
    if not has_chat_model(settings):
        return None
    web = (
        HealthSiteLookup(
            TavilyWebSearch(
                settings.tavily_api_key.get_secret_value(), domains=settings.web_search_domains
            )
        )
        if settings.tavily_api_key is not None
        else None
    )
    return SmartSearch(search, CatalogProductFacts(catalog), _LazyResolver(settings), web)


def build_drug_facts(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    search: ProductSearch,
    catalog: ReadProductCardsHandler,
    equivalence: EquivalenceQueries,
    metrics: Metrics | None = None,
) -> ContractDrugFacts:
    """What the assistant's tools read: registry, documents, interactions, contraindications and
    the SFDA shortage lists (also used by the structured-data evaluation, ADR-027). `metrics`:
    where a failed retrieval stage is counted (the API's)."""
    embedder = build_embedder(settings)
    passages = RetrievePassages(
        PostgresPassageSearch(session_factory),
        RememberingEmbedder(embedder) if embedder is not None else None,
        build_reranker(settings) if settings.rerank else None,
        LoggingRetrievalObserver(metrics),
    )
    return ContractDrugFacts(
        search,
        catalog,
        catalog,
        equivalence,
        passages,
        interactions=CheckInteractions(
            PostgresInteractionStore(session_factory),
            KnowledgeLabelSections(PostgresLabelSections(session_factory)),
            PostgresMentionVerdicts(session_factory),
        ),
        contraindication_checks=ListContraindications(
            PostgresContraindicationStore(session_factory)
        ),
        list_items=SqlAlchemyListItemReader(session_factory),
    )


def answer_budget(settings: Settings) -> float:
    """Seconds for one whole answer (assistant speed plan D18)."""
    return float(settings.answer_timeout_seconds)


def build_assistant(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    search: ProductSearch,
    catalog: ReadProductCardsHandler,
    equivalence: EquivalenceQueries,
    observer: AssistantObserver | None = None,
    tracer: AnswerTracer | None = None,
    metrics: Metrics | None = None,
    answer_cache: AnswerCache | None = None,
) -> AskAssistant | None:
    """`tracer`: the evaluation's (ADR-027); the API passes none. `answer_cache`: the API's,
    over the shared store (speed plan D12); none elsewhere (the evaluation must ask the model)."""
    if not has_chat_model(settings):
        return None
    facts = build_drug_facts(
        settings,
        session_factory,
        search=search,
        catalog=catalog,
        equivalence=equivalence,
        metrics=metrics,
    )
    detector = None
    if settings.groq_api_key is not None and settings.prompt_guard_model:
        detector = GroqPromptGuard(
            settings.groq_api_key.get_secret_value(), settings.prompt_guard_model
        )
    web = (
        TavilyWebSearch(
            settings.tavily_api_key.get_secret_value(), domains=settings.web_search_domains
        )
        if settings.tavily_api_key is not None
        else None
    )

    def runner() -> AgentRunner:
        from pharmavique.assistant.infrastructure.langgraph_agent import LangGraphAgentRunner
        from pharmavique.assistant.infrastructure.sfda_site import SfdaSiteSearch

        site: SfdaSiteLookup | None = SfdaSiteSearch() if settings.sfda_site_check else None
        return LangGraphAgentRunner(
            build_chat_model(settings),
            facts,
            web=web,
            site=site,
            translator=_LazyQueryTranslator(settings),
        )

    features = get_features()
    return AskAssistant(
        _LazyAgentRunner(runner),
        detector=detector,
        observer=observer,
        triage=features.triage,
        checker=_LazyClaimChecker(settings) if features.claim_check else None,
        tracer=tracer,
        budget=answer_budget(settings),
        cache=answer_cache,
    )


class _LazyAgentRunner:
    """Implements `AgentRunner`: the LangGraph runner is built on the first question."""

    def __init__(self, build: Callable[[], AgentRunner]) -> None:
        self._build = build
        self._inner: AgentRunner | None = None

    async def run(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        *,
        spoken: bool = False,
        history: Sequence[Turn] = (),
        guidance: str = "",
        review: Review | None = None,
        progress: Progress | None = None,
    ) -> AgentRun:
        if self._inner is None:
            self._inner = self._build()
        return await self._inner.run(
            question,
            level,
            register_number,
            spoken=spoken,
            history=history,
            guidance=guidance,
            review=review,
            progress=progress,
        )
