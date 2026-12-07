"""Speech adapters over Groq's OpenAI-compatible audio endpoints (ADR-005).

- Speech to text: Whisper (`/audio/transcriptions`, multipart upload, language hint).
  Groq's text to speech (Orpheus Arabic Saudi) was removed on 2026-12-07 (owner): ElevenLabs speaks.
Audio stays in memory; nothing is written to disk or logs. The key goes only in the header.
"""

import httpx

from pharmavique.foundation.http.client import async_client

BASE_URL = "https://api.groq.com/openai/v1"


class SpeechError(RuntimeError):
    pass


def _error(response: httpx.Response) -> SpeechError:
    code = ""
    try:
        code = response.json().get("error", {}).get("code") or ""
    except ValueError:
        code = ""
    detail = f" ({code})" if code else ""
    return SpeechError(f"speech provider answered HTTP {response.status_code}{detail}")


class GroqSpeechToText:
    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient | None = None) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._model = model
        self._client = client or async_client(timeout=60.0)

    async def transcribe(self, audio: bytes, filename: str, language: str) -> str:
        try:
            response = await self._client.post(
                f"{BASE_URL}/audio/transcriptions",
                headers=self._headers,
                data={"model": self._model, "language": language, "response_format": "json"},
                files={"file": (filename, audio)},
            )
        except httpx.HTTPError as error:
            raise SpeechError(f"speech provider unreachable ({type(error).__name__})") from error
        if response.status_code != 200:
            raise _error(response)
        return str(response.json().get("text", ""))
