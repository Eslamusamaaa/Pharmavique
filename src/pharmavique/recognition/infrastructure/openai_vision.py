"""`TextReader` over an OpenAI-compatible chat endpoint with image input (Cloudflare Workers AI or
OpenRouter): the first stage of a scan, extraction only.

The model only transcribes every piece of text it sees, line by line, as printed or written. It does
not decide what is a medicine, does not correct, translate or search: that is the second stage's
job (`MedicineIdentifier`). The image is sent as a data URL in memory; it is never written to disk
or logs, and the key goes only in the header. The transcription is never stored or logged either.
"""

import asyncio
import base64
import io
import re
import time
from collections.abc import Callable, Sequence

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from pharmavique.foundation.http.client import async_client
from pharmavique.foundation.ocr import TRANSCRIBE
from pharmavique.recognition.application.ports import TextReader

__all__ = [
    "TRANSCRIBE",
    "FallbackTextReader",
    "OpenAICompatibleTextReader",
    "VisionError",
    "shrink",
]

MAX_SIDE = 1600  # pixels: enough to read a printed name, small enough for a free model to answer
_KEEP_AS_IS_BYTES = 1_500_000
# The longest answer asked for: the provider's own default (a few hundred tokens on Cloudflare) cut
# a crowded box or a long prescription off mid-text (AI audit 2026-12).
MAX_TOKENS = 2048
GONE_SECONDS = 3600.0  # a model the provider no longer serves (HTTP 404) is set aside this long


def shrink(image: bytes, media_type: str) -> tuple[bytes, str]:
    """A phone photo is many megapixels and several MB: free vision models often time out or refuse
    it. Shrink what is large to a JPEG whose longer side is at most `MAX_SIDE`, upright as the phone
    meant it. A small picture, or bytes that are not an image, are returned untouched."""
    try:
        with Image.open(io.BytesIO(image)) as opened:
            if max(opened.size) <= MAX_SIDE and len(image) <= _KEEP_AS_IS_BYTES:
                return image, media_type
            upright = ImageOps.exif_transpose(opened).convert("RGB")
            upright.thumbnail((MAX_SIDE, MAX_SIDE))
            buffer = io.BytesIO()
            upright.save(buffer, format="JPEG", quality=85)
            return buffer.getvalue(), "image/jpeg"
    except (UnidentifiedImageError, OSError, ValueError):
        return image, media_type


_FENCE = re.compile(r"^```[a-zA-Z]*\n?|\n?```$")


class VisionError(RuntimeError):
    """The provider failed or answered something unusable; never carries the image or the text."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class OpenAICompatibleTextReader:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        client: httpx.AsyncClient | None = None,
        timeout: float = 90.0,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._model = model
        self._client = client or async_client(timeout=timeout)

    @property
    def name(self) -> str:
        return self._model

    async def read_text(self, image: bytes, media_type: str) -> str:
        image, media_type = shrink(image, media_type)
        data_url = f"data:{media_type};base64,{base64.b64encode(image).decode('ascii')}"
        payload = {
            "model": self._model,
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": TRANSCRIBE},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        }
        try:
            response = await self._client.post(self._url, json=payload, headers=self._headers)
        except httpx.TransportError as error:
            # a dropped or refused connection, also in the middle of the answer: a failure of this
            # provider like any other, so the next model is tried and the API answers 502, not 500
            raise VisionError(
                f"{self._model}: vision provider connection failed ({type(error).__name__})"
            ) from error
        if response.status_code != 200:
            raise VisionError(
                f"{self._model}: vision provider answered HTTP {response.status_code}",
                response.status_code,
            )
        try:
            body = response.json()
        except ValueError as error:
            raise VisionError(f"{self._model}: answered something that is not JSON") from error
        choices = (body.get("choices") if isinstance(body, dict) else None) or []
        message = choices[0].get("message") if choices and isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise VisionError(f"{self._model}: answered no text")
        return _FENCE.sub("", content.strip()).strip()


class FallbackTextReader:
    """Tries each reader in order until one answers: free models are often busy (HTTP 429), slow,
    or gone. Each reader gets at most `per_reader_seconds`, and the whole chain stops at
    `total_seconds`, which must stay below the job timeout and Vercel's limit (audit 2026-11, A2).
    A reader the provider no longer serves (HTTP 404) is skipped for an hour. An empty
    transcription ("no text here") is a result, not a failure."""

    def __init__(
        self,
        readers: Sequence[TextReader],
        *,
        per_reader_seconds: float = 20.0,
        total_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not readers:
            raise ValueError("at least one text reader is needed")
        if per_reader_seconds <= 0 or total_seconds <= 0:
            raise ValueError("the vision time limits must be positive")
        self._readers = list(readers)
        self._per_reader = per_reader_seconds
        self._total = total_seconds
        self._clock = clock
        self._gone_until = [0.0] * len(self._readers)

    @property
    def name(self) -> str:
        return " > ".join(reader.name for reader in self._readers)

    async def read_text(self, image: bytes, media_type: str) -> str:
        failures: list[str] = []
        deadline = self._clock() + self._total
        for index, reader in enumerate(self._readers):
            if self._gone_until[index] > self._clock():
                failures.append(f"{reader.name}: set aside (gone)")
                continue
            left = deadline - self._clock()
            if left <= 0:
                failures.append("the scan timed out before every model was tried")
                break
            try:
                async with asyncio.timeout(min(self._per_reader, left)):
                    return await reader.read_text(image, media_type)
            except VisionError as failure:
                if failure.status == 404:
                    self._gone_until[index] = self._clock() + GONE_SECONDS
                failures.append(str(failure))
            except (TimeoutError, httpx.TimeoutException):
                failures.append(f"{reader.name}: timed out")
        raise VisionError("; ".join(failures))
