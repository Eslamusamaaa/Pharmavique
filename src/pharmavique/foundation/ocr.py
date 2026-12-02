"""OCR with a vision model on Cloudflare Workers AI (or any OpenAI-compatible endpoint with image
input): the text of a picture or of every page of a PDF.

It replaces the OCR built into Windows (AI audit 2026-12): that engine reversed Arabic word order
and read Arabic letters as noise, and it only ran on a Windows PC. Here a vision model is told to
transcribe only (`TRANSCRIBE`), the same instruction the scan's first stage uses. Pages of a PDF are
drawn as pictures with PDFium (`pypdfium2`), in memory. Everything read here is public material
(SFDA documents, product pictures); a person's photo never goes through this module.

The text is still OCR: callers keep marking it `ocr: true`, because a model can misread a letter.
"""

import base64
import io
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

TRANSCRIBE = (
    "Transcribe ALL the text visible in this image, exactly as printed or handwritten, line by "
    "line, in its own language and script (Arabic, English or both). Include every word, number "
    "and unit you can read. Do not translate, correct, explain, summarize or add anything, and do "
    "not describe the image. Leave out what you cannot read; never guess. Answer with the text "
    "only. If there is no text, answer with nothing."
)
PAGE_WIDTH = 1600  # pixels a PDF page is drawn at: enough for body text, small for the model
MAX_PAGES = 30  # pages read from one PDF (SFDA letters have 1 to 6)
# The longest answer asked for. Without it Cloudflare answers at most a few hundred tokens and a
# full page was cut off mid-text (AI audit 2026-12); a dense A4 page is about 1500 to 3000 tokens.
MAX_TOKENS = 4096
_FENCE = re.compile(r"^```[a-zA-Z]*\n?|\n?```$")
_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


class OcrError(RuntimeError):
    """Every model failed for this picture (status and model names only, never the text)."""


class VisionOcr:
    """Reads pictures with the first model that answers; a pause between calls keeps the free
    plans' per-minute limits."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        models: Sequence[str],
        *,
        client: httpx.Client | None = None,
        timeout: float = 90.0,
        pause: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not models:
            raise ValueError("at least one OCR model is needed")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._models = list(models)
        self._client = client or httpx.Client(timeout=timeout)
        self._pause = pause
        self._sleep = sleep

    def read_image(self, image: bytes, media_type: str) -> str:
        data_url = f"data:{media_type};base64,{base64.b64encode(image).decode('ascii')}"
        failures = []
        for model in self._models:
            payload = {
                "model": model,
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
                response = self._client.post(self._url, json=payload, headers=self._headers)
            except httpx.HTTPError as error:
                failures.append(f"{model}: {type(error).__name__}")
                continue
            finally:
                self._sleep(self._pause)
            text = _content(response)
            if text is not None:
                return text
            failures.append(f"{model}: HTTP {response.status_code}")
        raise OcrError("; ".join(failures))

    def read_file(self, path: Path) -> str | None:
        """The text of a picture file or of every page of a PDF (pages joined in order); None
        when the file cannot be read."""
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                pages = [self.read_image(page, "image/png") for page in pdf_pages(path)]
                return "\n\n".join(page for page in pages if page.strip())
            media_type = _MEDIA.get(suffix)
            if media_type is None:
                return None
            return self.read_image(path.read_bytes(), media_type)
        except (OcrError, OSError, ValueError):
            return None

    def read_files(self, paths: list[Path]) -> dict[Path, str | None]:
        return {path: self.read_file(path) for path in paths}


def pdf_pages(path: Path, width: int = PAGE_WIDTH, limit: int = MAX_PAGES) -> list[bytes]:
    """Each page of a PDF as a PNG picture `width` pixels wide, in memory."""
    import pypdfium2  # imported here: only the OCR commands need it

    document = pypdfium2.PdfDocument(str(path))
    try:
        pictures = []
        for index in range(min(len(document), limit)):
            page = document[index]
            scale = width / max(page.get_width(), 1.0)
            bitmap = page.render(scale=scale)
            buffer = io.BytesIO()
            bitmap.to_pil().save(buffer, format="PNG")
            pictures.append(buffer.getvalue())
        return pictures
    finally:
        document.close()


def _content(response: httpx.Response) -> str | None:
    if response.status_code != 200:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    choices = (body.get("choices") if isinstance(body, dict) else None) or []
    message = choices[0].get("message") if choices and isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        return None
    return _FENCE.sub("", content.strip()).strip()
