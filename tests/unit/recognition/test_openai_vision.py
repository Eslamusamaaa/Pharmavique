"""The first stage of a scan: a vision model that only transcribes the text it sees."""

import asyncio
import io
import json

import httpx
import pytest
from PIL import Image

from pharmavique.recognition.domain.scans import ScanKind
from pharmavique.recognition.infrastructure.openai_vision import (
    SHELF_NAMES,
    TRANSCRIBE,
    FallbackTextReader,
    OpenAICompatibleTextReader,
    VisionError,
    shrink,
)


def endpoint(handler: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def answer(text: object, finish: str = "stop") -> httpx.Response:
    choice = {"message": {"content": text}, "finish_reason": finish}
    return httpx.Response(200, json={"choices": [choice]})


async def read_answer(text: str, kind: ScanKind = ScanKind.BOX, finish: str = "stop") -> str:
    reader = OpenAICompatibleTextReader(
        "https://or.test", "k", "m", endpoint(lambda r: answer(text, finish))
    )
    return await reader.read_text(b"IMG", "image/png", kind)


async def test_the_image_goes_as_a_data_url_with_the_transcribe_only_prompt() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return answer("Augmentin\n1 g film-coated tablets\nأوجمنتين")

    reader = OpenAICompatibleTextReader(
        "https://or.test/api/v1", "k", "vision-1", endpoint(handler)
    )

    text = await reader.read_text(b"IMG", "image/png", ScanKind.BOX)

    assert text == "Augmentin\n1 g film-coated tablets\nأوجمنتين"
    assert seen["url"] == "https://or.test/api/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["model"] == "vision-1"
    content = body["messages"][0]["content"]
    assert content[0]["text"] == TRANSCRIBE
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert body["max_tokens"] >= 2048  # a box or prescription is never cut off mid-text


def test_the_prompt_asks_for_all_text_and_forbids_interpreting_it() -> None:
    prompt = TRANSCRIBE.lower()
    assert "all the text" in prompt
    for forbidden in ("translate", "correct", "never guess"):
        assert forbidden in prompt


async def test_a_shelf_is_asked_for_the_names_only_and_any_other_photo_for_all_its_text() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return answer("Panadol")

    reader = OpenAICompatibleTextReader("https://or.test", "k", "m", endpoint(handler))
    for kind in (ScanKind.SHELF, ScanKind.BOX, ScanKind.PRESCRIPTION):
        await reader.read_text(b"IMG", "image/png", kind)

    asked = [body["messages"][0]["content"][0]["text"] for body in bodies]  # type: ignore[index]
    assert asked == [SHELF_NAMES, TRANSCRIBE, TRANSCRIBE]
    # a list of names is short: a reader that goes on is stopped early, not after a whole page
    assert int(str(bodies[0]["max_tokens"])) <= 500
    # one reader wrote the same name until its limit on 5 of 21 shelves without this
    assert float(str(bodies[0]["frequency_penalty"])) > 0
    assert "frequency_penalty" not in bodies[1]


def test_the_shelf_instruction_asks_for_printed_names_once_and_forbids_guessing() -> None:
    prompt = SHELF_NAMES.lower()
    for rule in ("exactly as printed", "once only", "never guess", "never add a name"):
        assert rule in prompt


@pytest.mark.parametrize("kind", list(ScanKind))
async def test_a_reader_that_writes_the_same_lines_again_and_again_has_failed(
    kind: ScanKind,
) -> None:
    loop = "Mylanta\nMisan\nMirabet\nMoor\n" * 20

    with pytest.raises(VisionError, match="again and again"):
        await read_answer(loop, kind)


async def test_a_text_where_a_few_lines_come_back_is_still_an_answer() -> None:
    table = "aut idem\n" * 3 + "\n".join(f"line {n}" for n in range(12))

    assert await read_answer(table, ScanKind.PRESCRIPTION) == table


async def test_a_shelf_list_cut_at_its_limit_has_failed_but_a_long_text_is_kept() -> None:
    names = "\n".join(f"Mucinex {n}" for n in range(30))

    with pytest.raises(VisionError, match="limit"):
        await read_answer(names, ScanKind.SHELF, finish="length")
    assert await read_answer(names, ScanKind.BOX, finish="length") == names


@pytest.mark.parametrize(
    "sentence",
    [
        "No text can be read.",
        "There is no text in the image.",
        "Unfortunately, I am unable to read any of the text on the medicine boxes in the image.",
        "I'm unable to read the names on these boxes.",
    ],
)
async def test_a_sentence_that_says_nothing_was_read_is_an_empty_answer(sentence: str) -> None:
    assert await read_answer(sentence, ScanKind.SHELF) == ""


async def test_a_medicine_name_is_never_taken_for_such_a_sentence() -> None:
    for name in ("Nolvadex-D 20 mg", "No-Spa 40 mg", "Iberogast"):
        assert await read_answer(name, ScanKind.SHELF) == name


async def test_a_code_fence_around_the_text_is_removed() -> None:
    reader = OpenAICompatibleTextReader(
        "https://or.test", "k", "m", endpoint(lambda r: answer("```\nPanadol\n```"))
    )

    assert await reader.read_text(b"IMG", "image/png", ScanKind.BOX) == "Panadol"


@pytest.mark.parametrize("content", [None, 5, ["x"]])
async def test_an_answer_without_text_is_a_failure(content: object) -> None:
    reader = OpenAICompatibleTextReader(
        "https://or.test", "k", "m", endpoint(lambda r: answer(content))
    )

    with pytest.raises(VisionError, match="no text"):
        await reader.read_text(b"IMG", "image/png", ScanKind.BOX)


async def test_an_http_error_names_the_model_and_status_but_never_the_key() -> None:
    reader = OpenAICompatibleTextReader(
        "https://or.test", "secret", "m", endpoint(lambda r: httpx.Response(429))
    )

    with pytest.raises(VisionError, match="HTTP 429") as raised:
        await reader.read_text(b"IMG", "image/png", ScanKind.BOX)
    assert "secret" not in str(raised.value)
    assert raised.value.status == 429


class Reader:
    def __init__(self, name: str, result: str | Exception, delay: float = 0.0) -> None:
        self.name = name
        self.result = result
        self.delay = delay
        self.calls = 0

    async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str:
        self.calls += 1
        self.kind = kind
        await asyncio.sleep(self.delay)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def test_a_failing_reader_hands_over_to_the_next() -> None:
    first, second = Reader("a", VisionError("a: HTTP 503", 503)), Reader("b", "Panadol")

    assert (
        await FallbackTextReader([first, second]).read_text(b"I", "image/png", ScanKind.BOX)
        == "Panadol"
    )


async def test_every_reader_is_told_what_kind_of_photo_it_reads() -> None:
    first, second = Reader("a", VisionError("a: HTTP 503", 503)), Reader("b", "Panadol")

    await FallbackTextReader([first, second]).read_text(b"I", "image/png", ScanKind.SHELF)

    assert (first.kind, second.kind) == (ScanKind.SHELF, ScanKind.SHELF)


async def test_an_empty_transcription_is_an_answer_not_a_failure() -> None:
    first, second = Reader("a", ""), Reader("b", "Panadol")

    assert (
        await FallbackTextReader([first, second]).read_text(b"I", "image/png", ScanKind.BOX) == ""
    )
    assert second.calls == 0


async def test_a_slow_reader_is_cut_and_the_next_one_answers() -> None:
    slow, fast = Reader("slow", "late", delay=1), Reader("fast", "Panadol")
    chain = FallbackTextReader([slow, fast], per_reader_seconds=0.05, total_seconds=1)

    assert await chain.read_text(b"I", "image/png", ScanKind.BOX) == "Panadol"


async def test_when_every_reader_fails_the_error_names_each_one() -> None:
    chain = FallbackTextReader(
        [Reader("first", VisionError("first: HTTP 429", 429)), Reader("second", TimeoutError())]
    )

    with pytest.raises(VisionError) as raised:
        await chain.read_text(b"I", "image/png", ScanKind.BOX)
    assert "first: HTTP 429" in str(raised.value)
    assert "second: timed out" in str(raised.value)


async def test_a_reader_whose_model_is_gone_is_set_aside_for_an_hour() -> None:
    now = [0.0]
    gone, backup = Reader("gone", VisionError("gone: HTTP 404", 404)), Reader("b", "Panadol")
    chain = FallbackTextReader([gone, backup], clock=lambda: now[0])

    await chain.read_text(b"I", "image/png", ScanKind.BOX)
    await chain.read_text(b"I", "image/png", ScanKind.BOX)
    assert gone.calls == 1
    now[0] = 3601.0
    await chain.read_text(b"I", "image/png", ScanKind.BOX)
    assert gone.calls == 2


def test_the_time_limits_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        FallbackTextReader([Reader("a", "x")], per_reader_seconds=0)


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_a_large_photo_is_shrunk_to_a_jpeg_before_it_goes_to_the_provider() -> None:
    data, media_type = shrink(_png(4000, 3000), "image/png")

    assert media_type == "image/jpeg"
    with Image.open(io.BytesIO(data)) as shrunk:
        assert max(shrunk.size) <= 1600
        assert shrunk.size[0] / shrunk.size[1] == pytest.approx(4 / 3, rel=0.01)


def test_a_small_picture_or_bytes_that_are_no_image_are_left_as_they_are() -> None:
    original = _png(640, 320)

    assert shrink(original, "image/png") == (original, "image/png")
    assert shrink(b"IMG", "image/png") == (b"IMG", "image/png")
