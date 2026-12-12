"""A chat model with a backup: used when the first one is rate limited or too slow."""

import asyncio
from collections.abc import Sequence
from typing import Any

import httpx2
import openai
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from pharmavique.assistant.infrastructure.fallback_model import FIRST_TIMEOUT, FallbackChatModel


class Model:
    def __init__(self, name: str, reply: AIMessage | Exception, delay: float = 0.0) -> None:
        self.model_name = name
        self.reply = reply
        self.delay = delay
        self.bound_with: list[str] = []
        self.calls = 0

    def bind_tools(self, tools: Sequence[Any]) -> "Model":
        self.bound_with = [str(t) for t in tools]
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def rate_limit() -> openai.RateLimitError:
    request = httpx2.Request("POST", "https://x.test")
    return openai.RateLimitError("limit", response=httpx2.Response(429, request=request), body=None)


async def ask(model: FallbackChatModel) -> AIMessage:
    return await model.bind_tools(["t"]).ainvoke([HumanMessage("q")])


async def test_the_first_model_answers_when_it_can() -> None:
    first, backup = Model("a", AIMessage("from a")), Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup))

    assert answer.content == "from a"
    assert backup.calls == 0


async def test_a_rate_limit_moves_to_the_backup_with_the_same_tools() -> None:
    first, backup = Model("a", rate_limit()), Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup))

    assert answer.content == "from b"
    assert backup.bound_with == ["t"]


async def test_a_model_that_is_too_slow_moves_to_the_backup() -> None:
    first, backup = Model("a", AIMessage("late"), delay=1), Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup, first_timeout=0.05))

    assert answer.content == "from b"


async def test_a_dropped_connection_moves_to_the_backup() -> None:
    request = httpx2.Request("POST", "https://x.test")
    first = Model("a", openai.APIConnectionError(request=request))
    backup = Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup))

    assert answer.content == "from b"


async def test_when_both_fail_the_backups_error_is_raised() -> None:
    first, backup = Model("a", rate_limit()), Model("b", rate_limit())

    with pytest.raises(openai.RateLimitError):
        await ask(FallbackChatModel(first, backup))


def test_the_model_name_is_the_first_models() -> None:
    assert (
        FallbackChatModel(Model("a", AIMessage("x")), Model("b", AIMessage("y"))).model_name == "a"
    )


def status_error(code: int) -> openai.APIStatusError:
    request = httpx2.Request("POST", "https://x.test")
    return openai.APIStatusError(
        "Request too large for model on tokens per minute (TPM): Limit 8000, Requested 8401",
        response=httpx2.Response(code, request=request),
        body=None,
    )


@pytest.mark.parametrize("code", [413, 500, 502, 503])
async def test_a_request_too_large_or_a_provider_error_moves_to_the_backup(code: int) -> None:
    # Real case (2026-11-23): Groq's free plan refused a long question with 413, and the
    # person got a 500 instead of the backup's answer.
    first, backup = Model("a", status_error(code)), Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup))

    assert answer.content == "from b"


async def test_any_error_of_a_model_moves_to_the_next() -> None:
    # The owner's rule (2026-11-24): no request may fail while a free backup can answer. Groq
    # answers 400 when its model writes a broken tool call, so a 400 is worth the backup too.
    first, backup = Model("a", status_error(400)), Model("b", AIMessage("from b"))

    answer = await ask(FallbackChatModel(first, backup))

    assert answer.content == "from b"


async def test_the_chain_goes_on_to_the_third_model() -> None:
    first, second = Model("a", status_error(413)), Model("b", rate_limit())
    third = Model("c", AIMessage("from c"))

    answer = await ask(FallbackChatModel(first, second, third))

    assert answer.content == "from c"
    assert third.bound_with == ["t"]


async def test_a_slow_middle_backup_moves_to_the_last() -> None:
    first = Model("a", rate_limit())
    second = Model("b", AIMessage("late"), delay=1)
    third = Model("c", AIMessage("from c"))

    answer = await ask(FallbackChatModel(first, second, third, backup_timeout=0.05))

    assert answer.content == "from c"


async def test_the_last_model_is_not_cut_short() -> None:
    first, backup = Model("a", rate_limit()), Model("b", AIMessage("from b"), delay=0.1)

    answer = await ask(FallbackChatModel(first, backup, first_timeout=0.01, backup_timeout=0.01))

    assert answer.content == "from b"


async def test_a_rate_limited_model_rests_for_a_minute() -> None:
    now = [0.0]
    first, backup = Model("a", rate_limit()), Model("b", AIMessage("from b"))
    model = FallbackChatModel(first, backup, clock=lambda: now[0])

    await ask(model)
    await ask(model)
    assert first.calls == 1  # skipped on the second question

    now[0] = 61.0
    await ask(model)
    assert first.calls == 2


async def test_when_every_model_rests_they_are_still_tried() -> None:
    first, backup = Model("a", rate_limit()), Model("b", rate_limit())
    model = FallbackChatModel(first, backup, clock=lambda: 0.0)

    for _ in range(2):
        with pytest.raises(openai.RateLimitError):
            await ask(model)
    assert (first.calls, backup.calls) == (2, 2)


def test_a_fallback_needs_a_backup() -> None:
    with pytest.raises(ValueError, match="backup"):
        FallbackChatModel(Model("a", AIMessage("x")))


def rate_limit_for(seconds: float) -> openai.RateLimitError:
    request = httpx2.Request("POST", "https://x.test")
    response = httpx2.Response(429, request=request, headers={"retry-after": str(seconds)})
    return openai.RateLimitError("limit", response=response, body=None)


class Sequenced(Model):
    """Gives its replies in order, one per call (the last one repeats)."""

    def __init__(self, name: str, *replies: AIMessage | Exception) -> None:
        super().__init__(name, replies[0])
        self.replies = list(replies)

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        self.reply = self.replies[min(self.calls, len(self.replies) - 1)]
        return await super().ainvoke(messages)


async def test_a_model_rests_as_long_as_its_provider_says() -> None:
    now = [0.0]
    first, backup = Model("a", rate_limit_for(5)), Model("b", AIMessage("from b"))
    model = FallbackChatModel(first, backup, clock=lambda: now[0])

    await ask(model)
    now[0] = 4.0
    await ask(model)
    assert first.calls == 1  # still resting
    now[0] = 6.0
    await ask(model)
    assert first.calls == 2  # 5 s, not a whole minute


async def test_when_every_model_is_busy_a_short_wait_is_waited_out_once() -> None:
    now = [0.0]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    first = Sequenced("a", rate_limit_for(3), AIMessage("from a after the wait"))
    backup = Model("b", rate_limit_for(40))
    model = FallbackChatModel(first, backup, clock=lambda: now[0], sleep=sleep)

    answer = await ask(model)

    assert answer.content == "from a after the wait"
    assert slept == [3.0]


async def test_a_long_wait_is_not_waited_the_busy_error_comes_at_once() -> None:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    first, backup = Model("a", rate_limit_for(30)), Model("b", rate_limit_for(40))
    model = FallbackChatModel(first, backup, clock=lambda: 0.0, sleep=sleep)

    with pytest.raises(openai.RateLimitError):
        await ask(model)
    assert slept == []


def gone(code: int, error_code: str | None) -> openai.APIStatusError:
    request = httpx2.Request("POST", "https://x.test")
    # the OpenAI client keeps the inner "error" object of the reply as the body
    body = {"code": error_code} if error_code else None
    cls = openai.NotFoundError if code == 404 else openai.BadRequestError
    return cls("gone", response=httpx2.Response(code, request=request), body=body)


@pytest.mark.parametrize(
    ("code", "error_code"),
    [(404, None), (400, "model_terms_required"), (400, "model_decommissioned")],
)
async def test_a_model_that_is_gone_is_set_aside_for_an_hour(
    code: int, error_code: str | None
) -> None:
    now = [0.0]
    first, backup = Model("a", gone(code, error_code)), Model("b", AIMessage("from b"))
    model = FallbackChatModel(first, backup, clock=lambda: now[0])

    await ask(model)
    now[0] = 600.0
    await ask(model)
    assert first.calls == 1
    now[0] = 3601.0
    await ask(model)
    assert first.calls == 2


async def test_a_plain_bad_request_is_not_taken_for_a_gone_model() -> None:
    # Groq answers 400 for a broken tool call written by the model: the next question retries it
    now = [0.0]
    first, backup = Model("a", status_error(400)), Model("b", AIMessage("from b"))
    model = FallbackChatModel(first, backup, clock=lambda: now[0])

    await ask(model)
    await ask(model)
    assert first.calls == 2


def broken(reply: AIMessage) -> None:
    if reply.content != "good":
        raise ValueError("broken reply")


async def test_a_reply_the_caller_rejects_moves_to_the_backup() -> None:
    # measured 2026-12-06: gpt-oss-20b stopped before its JSON and Gemma copied quotes unescaped,
    # so the claim check failed while the next model in the chain could have answered
    first, backup = Model("a", AIMessage("bad")), Model("b", AIMessage("good"))

    answer = await FallbackChatModel(first, backup).ainvoke([HumanMessage("q")], accept=broken)

    assert answer.content == "good"
    assert first.calls == backup.calls == 1


async def test_when_every_reply_is_rejected_the_rejection_is_raised() -> None:
    first, backup = Model("a", AIMessage("bad")), Model("b", AIMessage("worse"))

    with pytest.raises(ValueError, match="broken reply"):
        await FallbackChatModel(first, backup).ainvoke([HumanMessage("q")], accept=broken)


def test_the_first_model_gets_eight_seconds_before_the_backup() -> None:
    # assistant speed plan D16: a 4k-token prompt not answered in 8 s is not the fast path, and
    # the backups measured 1 to 8 s a call; it was 25 s
    assert FIRST_TIMEOUT == 8.0
    chain = FallbackChatModel(object(), object())
    assert chain.timeouts[0] == 8.0
