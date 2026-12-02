"""The Cloudflare OCR: a vision model told to transcribe only, with backups and a polite pause."""

import json
from pathlib import Path

import httpx
import pytest

from pharmavique.foundation.ocr import TRANSCRIBE, OcrError, VisionOcr


def ocr(handler: object, models: tuple[str, ...] = ("first", "second")) -> VisionOcr:
    client = httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]
    return VisionOcr("https://cf.test/v1", "k", models, client=client, sleep=lambda s: None)


def reply(text: object) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_a_picture_is_sent_with_the_transcribe_only_prompt() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return reply("يجب عدم استخدام فالبروات أثناء الحمل")

    text = ocr(handler).read_image(b"IMG", "image/png")

    assert text == "يجب عدم استخدام فالبروات أثناء الحمل"
    (body,) = seen
    assert body["model"] == "first"
    content = body["messages"][0]["content"]  # type: ignore[index]
    assert content[0]["text"] == TRANSCRIBE
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    # Cloudflare's own default answer length cut a full page off mid-text (AI audit 2026-12)
    assert isinstance(body["max_tokens"], int)
    assert body["max_tokens"] >= 4096


def test_a_failing_model_hands_over_to_the_next() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] == "first":
            return httpx.Response(429)
        return reply("```\nPanadol\n```")

    assert ocr(handler).read_image(b"IMG", "image/png") == "Panadol"


def test_when_every_model_fails_the_error_names_them() -> None:
    with pytest.raises(OcrError, match="first: HTTP 503; second: HTTP 503"):
        ocr(lambda r: httpx.Response(503)).read_image(b"IMG", "image/png")


def test_a_file_that_cannot_be_read_gives_none(tmp_path: Path) -> None:
    picture = tmp_path / "a.png"
    picture.write_bytes(b"IMG")
    other = tmp_path / "a.txt"
    other.write_text("x")
    reader = ocr(lambda r: httpx.Response(503))

    assert reader.read_file(picture) is None
    assert reader.read_file(other) is None
    assert reader.read_files([picture]) == {picture: None}


def test_every_page_of_a_pdf_is_drawn_and_read_in_order(tmp_path: Path) -> None:
    from pypdf import PdfWriter

    pdf = tmp_path / "two.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=100)
    writer.add_blank_page(width=200, height=100)
    with pdf.open("wb") as out:
        writer.write(out)
    pages = iter(["page one", "page two"])

    text = ocr(lambda r: reply(next(pages))).read_file(pdf)

    assert text == "page one\n\npage two"
