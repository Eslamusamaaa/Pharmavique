"""The assistant's chat model: Groq alone, or Groq with Cloudflare as its backup."""

import pytest

from pharmavique.assistant.infrastructure.fallback_model import FallbackChatModel
from pharmavique.bootstrap.ai import (
    ANSWER_MAX_TOKENS,
    CHECK_BACKUP_TIMEOUT,
    build_chat_model,
    chat_models,
)
from pharmavique.bootstrap.settings import Settings


def settings(monkeypatch: pytest.MonkeyPatch, env: dict[str, str] | None = None) -> Settings:
    for name in (
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID",
    ):
        monkeypatch.delenv(f"PHARMAVIQUE_{name}", raising=False)
    for name, value in (env or {}).items():
        monkeypatch.setenv(f"PHARMAVIQUE_{name}", value)
    return Settings(_env_file=None)


def test_without_a_key_there_is_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_chat_model(settings(monkeypatch)) is None


def test_groq_alone_is_a_plain_model(monkeypatch: pytest.MonkeyPatch) -> None:
    model = build_chat_model(settings(monkeypatch, {"GROQ_API_KEY": "g", "GROQ_BACKUP_MODEL": ""}))

    assert model is not None
    assert not isinstance(model, FallbackChatModel)


def test_groq_s_second_model_backs_up_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    # each Groq model has its own 8,000 tokens a minute, and answers in about a second a call
    model = build_chat_model(settings(monkeypatch, {"GROQ_API_KEY": "g"}))

    assert isinstance(model, FallbackChatModel)
    assert model.model_names == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


def test_cloudflare_becomes_the_backup_of_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    model = build_chat_model(
        settings(
            monkeypatch,
            {
                "GROQ_API_KEY": "g",
                "CLOUDFLARE_API_TOKEN": "t",
                "CLOUDFLARE_ACCOUNT_ID": "abc123",
            },
        )
    )

    assert isinstance(model, FallbackChatModel)
    assert model.model_name == "openai/gpt-oss-120b"


def test_cloudflare_alone_still_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    model = build_chat_model(
        settings(monkeypatch, {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc123"})
    )

    assert model is not None
    assert not isinstance(model, FallbackChatModel)


def test_the_embedder_uses_cloudflare_but_keeps_the_stored_model_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmavique.bootstrap.ai import build_embedder

    cloud = settings(
        monkeypatch,
        {
            "OPENROUTER_API_KEY": "o",
            "CLOUDFLARE_API_TOKEN": "t",
            "CLOUDFLARE_ACCOUNT_ID": "abc123",
        },
    )
    embedder = build_embedder(cloud)

    assert embedder is not None
    assert embedder.model == "baai/bge-m3"
    assert embedder.url == "https://api.cloudflare.com/client/v4/accounts/abc123/ai/v1/embeddings"


def test_the_embedder_falls_back_to_openrouter_without_cloudflare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmavique.bootstrap.ai import build_embedder

    embedder = build_embedder(settings(monkeypatch, {"OPENROUTER_API_KEY": "o"}))

    assert embedder is not None
    assert embedder.url == "https://openrouter.ai/api/v1/embeddings"


def test_the_scanner_can_run_on_cloudflare_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    from typing import Any, cast

    from pharmavique.bootstrap.ai import build_scanner

    nothing = cast(Any, None)
    cloud = settings(monkeypatch, {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc123"})

    assert build_scanner(cloud, search=nothing, catalog=nothing) is not None
    assert build_scanner(settings(monkeypatch), search=nothing, catalog=nothing) is None


SCOUT = "@cf/meta/llama-4-scout-17b-16e-instruct"
MISTRAL = "@cf/mistralai/mistral-small-3.1-24b-instruct"
CLOUDFLARE = {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc123"}


def test_two_cloudflare_models_read_pictures_before_the_openrouter_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmavique.bootstrap.ai import text_readers

    both = settings(monkeypatch, {**CLOUDFLARE, "OPENROUTER_API_KEY": "o"})

    names = [reader.name for reader in text_readers(both)]
    assert names == [SCOUT, MISTRAL, *both.vision_models]
    monkeypatch.setenv("PHARMAVIQUE_CLOUDFLARE_VISION_BACKUP_MODEL", "")
    assert [r.name for r in text_readers(settings(monkeypatch, CLOUDFLARE))] == [SCOUT]


def test_a_prescription_or_a_shelf_is_read_by_two_different_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmavique.bootstrap.ai import reading_pair, text_readers

    both = settings(monkeypatch, {**CLOUDFLARE, "OPENROUTER_API_KEY": "o"})

    pair = reading_pair(both, text_readers(both), 45.0)

    assert pair is not None
    first, second = pair
    # the second model never reads for the first too: agreeing with itself would prove nothing
    assert first.name == " > ".join([SCOUT, *both.vision_models])
    assert second.name == MISTRAL


def test_one_model_alone_makes_no_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    from pharmavique.bootstrap.ai import reading_pair, text_readers

    monkeypatch.setenv("PHARMAVIQUE_CLOUDFLARE_VISION_BACKUP_MODEL", "")
    one = settings(monkeypatch, CLOUDFLARE)

    assert reading_pair(one, text_readers(one), 45.0) is None


def test_every_free_model_with_a_key_joins_the_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    model = build_chat_model(
        settings(
            monkeypatch,
            {
                "GROQ_API_KEY": "g",
                "OPENROUTER_API_KEY": "o",
                "CLOUDFLARE_API_TOKEN": "t",
                "CLOUDFLARE_ACCOUNT_ID": "abc123",
            },
        )
    )

    assert isinstance(model, FallbackChatModel)
    assert model.model_names == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "google/gemma-4-31b-it:free",
        "@cf/google/gemma-4-26b-a4b-it",
    ]
    assert all(name.endswith(":free") for name in model.model_names[2:4])


def test_the_embedder_has_openrouter_as_its_backup(monkeypatch: pytest.MonkeyPatch) -> None:
    from pharmavique.bootstrap.ai import build_embedder

    embedder = build_embedder(
        settings(
            monkeypatch,
            {"OPENROUTER_API_KEY": "o", "CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "a"},
        )
    )

    assert embedder is not None
    assert [e.url for e in embedder._embedders] == [
        "https://api.cloudflare.com/client/v4/accounts/a/ai/v1/embeddings",
        "https://openrouter.ai/api/v1/embeddings",
    ]


def test_voice_has_a_backup_for_listening_and_speaking(monkeypatch: pytest.MonkeyPatch) -> None:
    from pharmavique.bootstrap.ai import build_stt, build_tts
    from pharmavique.voice.infrastructure.cloudflare_speech import CloudflareSpeechToText
    from pharmavique.voice.infrastructure.elevenlabs_speech import ElevenLabsTextToSpeech
    from pharmavique.voice.infrastructure.groq_speech import GroqSpeechToText

    env = settings(
        monkeypatch,
        {
            "GROQ_API_KEY": "g",
            "ELEVENLABS_API_KEY": "e",
            "CLOUDFLARE_API_TOKEN": "t",
            "CLOUDFLARE_ACCOUNT_ID": "a",
        },
    )

    assert [type(s) for s in build_stt(env)] == [GroqSpeechToText, CloudflareSpeechToText]
    assert [type(v) for v in build_tts(env)] == [ElevenLabsTextToSpeech]


def test_the_larger_models_answer_before_the_small_cloudflare_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Gemma 4 26B-A4B (4B active) invented drug names and earlier turns in the AI audit
    # (2026-12-02): it stays as the last resort, after every larger model with a key.
    model = build_chat_model(
        settings(
            monkeypatch,
            {
                "GROQ_API_KEY": "g",
                "OPENROUTER_API_KEY": "o",
                "CLOUDFLARE_API_TOKEN": "t",
                "CLOUDFLARE_ACCOUNT_ID": "abc123",
                "LLM_BACKUP_MODELS": '["big/model:free"]',
            },
        )
    )

    assert isinstance(model, FallbackChatModel)
    assert model.model_names == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "big/model:free",
        "@cf/google/gemma-4-26b-a4b-it",
    ]


def test_the_reranker_runs_on_the_cloudflare_account_and_is_off_without_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmavique.bootstrap.ai import build_reranker

    cloud = settings(monkeypatch, {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc123"})
    reranker = build_reranker(cloud)

    assert reranker is not None
    assert reranker.url == (
        "https://api.cloudflare.com/client/v4/accounts/abc123/ai/run/@cf/baai/bge-reranker-base"
    )
    assert build_reranker(settings(monkeypatch, {"OPENROUTER_API_KEY": "o"})) is None


def test_the_claim_check_gives_up_on_a_slow_backup_sooner(monkeypatch: pytest.MonkeyPatch) -> None:
    # measured 2026-12-06: with Groq rate limited, Nemotron took 25 s to be cut off on 5 of 6
    # checks, while Gemma on Cloudflare then judged in 3 to 8 s
    env = {"GROQ_API_KEY": "g", "OPENROUTER_API_KEY": "o"}
    answer = build_chat_model(settings(monkeypatch, env))
    check = build_chat_model(settings(monkeypatch, env), backup_timeout=CHECK_BACKUP_TIMEOUT)

    assert isinstance(answer, FallbackChatModel)
    assert isinstance(check, FallbackChatModel)
    assert check.model_names == answer.model_names
    assert check.timeouts[1:-1] == [CHECK_BACKUP_TIMEOUT] * 2  # Groq's second model, Nemotron
    assert CHECK_BACKUP_TIMEOUT <= 12
    assert all(t is not None and t > 12 for t in answer.timeouts[1:-1])


GROQ_AND_CLOUDFLARE = {
    "GROQ_API_KEY": "g",
    "CLOUDFLARE_API_TOKEN": "t",
    "CLOUDFLARE_ACCOUNT_ID": "a",
}


def test_groq_s_models_reason_little_and_cap_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    # assistant speed plan D15; Groq documents low, medium and high for gpt-oss (default medium)
    # and `max_completion_tokens`, which LangChain sends for `max_tokens` (checked 2026-12-12)
    groq = [
        m
        for m in chat_models(settings(monkeypatch, GROQ_AND_CLOUDFLARE))
        if "gpt-oss" in m.model_name
    ]

    assert [m.model_name for m in groq] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert all(m.reasoning_effort == "low" for m in groq)
    assert all(m.max_tokens == ANSWER_MAX_TOKENS for m in groq)


def test_models_on_other_providers_get_no_groq_only_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    others = chat_models(settings(monkeypatch, {"OPENROUTER_API_KEY": "o", **GROQ_AND_CLOUDFLARE}))

    assert all(m.reasoning_effort is None for m in others if "gpt-oss" not in m.model_name)


def test_small_work_runs_on_models_with_their_own_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    # D17: the title, the spoken name and the claim check never spend the big model's minute
    small = build_chat_model(settings(monkeypatch, GROQ_AND_CLOUDFLARE), profile="small")

    assert isinstance(small, FallbackChatModel)
    assert small.model_names == ["@cf/google/gemma-4-26b-a4b-it", "openai/gpt-oss-20b"]


def test_small_work_on_groq_alone_uses_its_second_model(monkeypatch: pytest.MonkeyPatch) -> None:
    small = build_chat_model(settings(monkeypatch, {"GROQ_API_KEY": "g"}), profile="small")

    assert small is not None
    assert not isinstance(small, FallbackChatModel)
    assert small.model_name == "openai/gpt-oss-20b"


def test_small_work_without_a_small_model_uses_the_answer_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = {"OPENROUTER_API_KEY": "o"}
    small = build_chat_model(settings(monkeypatch, env), profile="small")
    answer = build_chat_model(settings(monkeypatch, env))

    assert isinstance(small, FallbackChatModel)
    assert isinstance(answer, FallbackChatModel)
    assert small.model_names == answer.model_names
