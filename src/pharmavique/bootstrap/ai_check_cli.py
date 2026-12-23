"""`pharmavique ai-check`: ask every configured AI model one small question and say which answer.

Free models are removed, renamed or blocked (terms to accept) without notice, and a dead backup is
only noticed when the models before it fail. This command finds them before a person does: each
chat model, the embedders, the vision and text readers and the voices are tried one by one, and
the result is printed per model (status and seconds, never a key, a URL or an account id: the
report may land in a public CI log). Nothing is stored.

A model that answers "too many requests" (HTTP 429) is BUSY, not dead: free plans do that all day,
and the app moves on to the next model. It does not fail the check unless no model of its kind
answers.
"""

import argparse
import asyncio
import io
import math
import re
import time
import wave
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pharmavique.bootstrap.settings import Settings, get_settings
from pharmavique.recognition.domain.scans import ScanKind

EXIT_OK = 0
EXIT_SOME_DEAD = 6  # at least one model failed; the others still answered
EXIT_ALL_DEAD = 7  # a whole kind of model has none that answers
PROBE_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class Probe:
    kind: str  # chat, embedding, reader, speech-to-text, text-to-speech
    name: str
    run: Callable[[], Awaitable[object]]


State = Literal["ok", "busy", "dead"]
_RATE_LIMITED = re.compile(r"\b429\b|rate.?limit", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Outcome:
    kind: str
    name: str
    state: State
    seconds: float
    detail: str

    @property
    def ok(self) -> bool:
        return self.state == "ok"


# A provider's error text can name the account ("organization `org_...`"), a URL with the account
# id, or a key: the report may land in a public CI log, so those are replaced.
_PRIVATE = re.compile(
    r"https?://\S+|\borg_[A-Za-z0-9]+|\b(?:gsk|sk|pk|rk)[-_][A-Za-z0-9_-]{6,}|\b[0-9a-fA-F]{32,}\b"
)


def _redacted(text: str) -> str:
    return _PRIVATE.sub("[hidden]", text)


def _state_of(error: Exception) -> State:
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    return "busy" if status == 429 or _RATE_LIMITED.search(str(error)) else "dead"


async def run_probes(probes: Sequence[Probe], seconds: float = PROBE_SECONDS) -> list[Outcome]:
    """One probe at a time (the free plans count requests per minute)."""
    outcomes = []
    for probe in probes:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(seconds):
                await probe.run()
            state: State = "ok"
            detail = ""
        except Exception as error:
            reason = _redacted(str(error))[:160]
            state, detail = _state_of(error), f"{type(error).__name__}: {reason}"
        outcomes.append(
            Outcome(probe.kind, probe.name, state, time.perf_counter() - started, detail)
        )
    return outcomes


def exit_code(outcomes: Sequence[Outcome]) -> int:
    kinds = {o.kind for o in outcomes}
    if any(not any(o.ok for o in outcomes if o.kind == kind) for kind in kinds):
        return EXIT_ALL_DEAD
    return EXIT_SOME_DEAD if any(o.state == "dead" for o in outcomes) else EXIT_OK


def report(outcomes: Sequence[Outcome]) -> str:
    lines = []
    for o in outcomes:
        mark = {"ok": "ok  ", "busy": "BUSY", "dead": "DEAD"}[o.state]
        tail = f"  {o.detail}" if o.detail else ""
        lines.append(f"{mark} {o.kind:<15} {o.name:<45} {o.seconds:5.1f}s{tail}")
    return "\n".join(lines)


def _test_picture() -> bytes:
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (640, 200), "white")
    ImageDraw.Draw(picture).text((40, 80), "TEST MEDICINE 500 mg tablets", fill="black")
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def _test_sound() -> bytes:
    """One second of a quiet tone as a WAV file."""
    rate = 16_000
    samples = (int(3000 * math.sin(2 * math.pi * 440 * n / rate)) for n in range(rate))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"".join(sample.to_bytes(2, "little", signed=True) for sample in samples))
    return buffer.getvalue()


def probes_for(settings: Settings) -> list[Probe]:
    """Every model the settings configure, in the order the app asks them."""
    from pharmavique.bootstrap import ai

    found: list[Probe] = []
    for model in ai.chat_models(settings):
        name = str(getattr(model, "model_name", "?"))

        async def chat(model: Any = model) -> object:
            from langchain_core.messages import HumanMessage

            return await model.ainvoke([HumanMessage("Reply with the word OK.")])

        found.append(Probe("chat", name, chat))
    embedder = ai.build_embedder(settings)
    for inner in embedder.embedders if embedder is not None else ():

        async def embed(inner: Any = inner) -> object:
            return await inner.embed(["paracetamol"])

        found.append(Probe("embedding", inner.model, embed))
    picture = _test_picture()
    for reader in ai.text_readers(settings):

        async def read(reader: Any = reader) -> object:
            return await reader.read_text(picture, "image/png", ScanKind.BOX)

        found.append(Probe("reader", reader.name, read))
    voices = ai.build_tts(settings)
    for voice in voices:

        async def speak(voice: Any = voice) -> object:
            return await voice.synthesize(["اختبار"])

        found.append(Probe("text-to-speech", type(voice).__name__, speak))
    for listener in ai.build_stt(settings):

        async def listen(listener: Any = listener, voices: Any = voices) -> object:
            if not voices:  # no voice key here (GitHub Actions): a tone is enough to get an answer
                return await listener.transcribe(_test_sound(), "test.wav", "ar")
            audio = await voices[0].synthesize(["اختبار"])
            return await listener.transcribe(audio, "test.mp3", "ar")

        found.append(Probe("speech-to-text", type(listener).__name__, listen))
    return found


def add_arguments(commands: Any) -> None:
    commands.add_parser(
        "ai-check", help="ask every configured AI model one small question and report dead ones"
    )


async def check(args: argparse.Namespace) -> int:
    outcomes = await run_probes(probes_for(get_settings()))
    print(report(outcomes))
    return exit_code(outcomes)
