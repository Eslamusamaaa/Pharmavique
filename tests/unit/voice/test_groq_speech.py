"""Groq speech to text against a fake endpoint: the request and its errors."""

import httpx
import pytest

from pharmavique.voice.infrastructure.groq_speech import GroqSpeechToText, SpeechError


def client(handler: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


async def test_a_provider_refusal_names_its_code_but_not_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "model_decommissioned"}})

    stt = GroqSpeechToText("secret", "m", client(handler))

    with pytest.raises(SpeechError, match="model_decommissioned") as raised:
        await stt.transcribe(b"AUDIO", "q.m4a", "ar")
    assert "secret" not in str(raised.value)


async def test_transcription_uploads_the_audio_with_an_arabic_hint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
        body = request.content
        assert b'name="language"' in body
        assert b"whisper-large-v3-turbo" in body
        assert b"AUDIO" in body
        return httpx.Response(200, json={"text": " بنادول اكسترا "})

    stt = GroqSpeechToText("k", "whisper-large-v3-turbo", client(handler))

    assert await stt.transcribe(b"AUDIO", "q.m4a", "ar") == " بنادول اكسترا "
