"""A chat model with backups, for the free plans' limits.

The first model is Groq's `gpt-oss-120b`, whose free plan allows 8,000 tokens a minute: one answer
takes most of that, so a second question in the same minute is refused, and a long conversation is
refused outright (HTTP 413). The backups are free models elsewhere (Gemma 4 on Cloudflare Workers
AI, then free models on OpenRouter), tried in order. Any failure of one model, whatever it is,
moves the same call to the next: a person gets an answer while any of them can give one. Only when
every model fails is the last error raised (the assistant turns it into a busy answer).

A model that answered "rate limited" is skipped for as long as its provider said (`retry-after`),
or a minute when it said nothing, so the next questions do not wait for a refusal first. When every
model is busy and one of them is free again within a few seconds, that wait is waited out once
instead of telling the person to come back. All are LangChain chat models with `bind_tools`.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import openai
from langchain_core.messages import AIMessage, BaseMessage

FIRST_TIMEOUT = 8.0  # seconds before the first model's backup is tried (25 s until 2026-12-12, D16)
BACKUP_TIMEOUT = 25.0  # for the backups that are not the last one (Gemma without thinking: 1-6 s)
RATE_LIMIT_PAUSE = 60.0  # seconds a rate-limited model is skipped when its provider gives no time
MAX_WAIT = 10.0  # seconds worth waiting, once, when every model is busy
GONE_PAUSE = 3600.0  # a model the provider no longer serves (or whose terms are not accepted)
_GONE_CODES = frozenset({"model_not_found", "model_decommissioned", "model_terms_required"})


def is_gone(error: Exception) -> bool:
    """The provider says this model cannot be used at all: removed (404) or blocked until someone
    acts (terms not accepted). Asking again in a minute would fail the same way."""
    if isinstance(error, openai.NotFoundError):
        return True
    return isinstance(error, openai.APIStatusError) and getattr(error, "code", None) in _GONE_CODES


def _retry_after(error: Exception) -> float | None:
    """The seconds a rate-limited provider asked to wait (its `retry-after` header), if any."""
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    value = headers.get("retry-after") if headers is not None else None
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


class _Chain:
    """What the bound and unbound models share: which model is resting until when."""

    def __init__(
        self,
        count: int,
        clock: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.resting_until = [0.0] * count
        self.clock = clock
        self.sleep = sleep

    def rest(self, index: int, error: Exception) -> None:
        if is_gone(error):
            self.resting_until[index] = self.clock() + GONE_PAUSE
        elif isinstance(error, openai.RateLimitError):
            pause = _retry_after(error)
            self.resting_until[index] = self.clock() + (
                RATE_LIMIT_PAUSE if pause is None else pause
            )


class _BoundWithBackup:
    def __init__(self, models: Sequence[Any], timeouts: Sequence[float | None], chain: _Chain):
        self._models = list(models)
        self._timeouts = list(timeouts)
        self._chain = chain

    async def ainvoke(
        self, messages: Sequence[BaseMessage], accept: Callable[[AIMessage], object] | None = None
    ) -> AIMessage:
        """The first answer of the ready models, in order. `accept` raises on a reply the caller
        cannot use (broken JSON): that model counts as failed and the next one is asked."""
        chain = self._chain
        now = chain.clock()
        ready = [i for i in range(len(self._models)) if chain.resting_until[i] <= now]
        # if every model is resting, try them all anyway: a refusal is no worse than not asking
        order = ready or list(range(len(self._models)))
        last = len(order) - 1
        failure: Exception | None = None
        for position, index in enumerate(order):
            timeout = self._timeouts[index] if position < last else None
            try:
                return await self._ask(index, messages, timeout, accept)
            except Exception as error:  # any failure of this model: the next one is asked
                chain.rest(index, error)
                failure = error
        # Every model failed. When one is free again within a few seconds, wait for it once.
        soonest = min(range(len(self._models)), key=lambda i: chain.resting_until[i])
        wait = chain.resting_until[soonest] - chain.clock()
        if 0 < wait <= MAX_WAIT:
            await chain.sleep(wait)
            try:
                return await self._ask(soonest, messages, None, accept)
            except Exception as error:
                chain.rest(soonest, error)
                raise
        if failure is None:
            raise RuntimeError("no model to ask")  # not reached: there are always two or more
        raise failure

    async def _ask(
        self,
        index: int,
        messages: Sequence[BaseMessage],
        seconds: float | None,
        accept: Callable[[AIMessage], object] | None,
    ) -> AIMessage:
        async with asyncio.timeout(seconds):
            answer: AIMessage = await self._models[index].ainvoke(messages)
        if accept is not None:
            accept(answer)
        return answer


class FallbackChatModel:
    def __init__(
        self,
        first: Any,
        *backups: Any,
        first_timeout: float = FIRST_TIMEOUT,
        backup_timeout: float = BACKUP_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not backups:
            raise ValueError("a fallback model needs at least one backup")
        self._models = [first, *backups]
        self._timeouts: list[float | None] = [first_timeout, *([backup_timeout] * len(backups))]
        self._chain = _Chain(len(self._models), clock, sleep)

    @property
    def model_name(self) -> str | None:
        name = getattr(self._models[0], "model_name", None)
        return str(name) if name is not None else None

    @property
    def model_names(self) -> list[str]:
        return [str(getattr(m, "model_name", "?")) for m in self._models]

    @property
    def timeouts(self) -> list[float | None]:
        """Seconds each model is given before the next is asked (the last one in line: no limit)."""
        return list(self._timeouts)

    def bind_tools(self, tools: Sequence[Any]) -> _BoundWithBackup:
        return _BoundWithBackup(
            [m.bind_tools(tools) for m in self._models], self._timeouts, self._chain
        )

    async def ainvoke(
        self, messages: Sequence[BaseMessage], accept: Callable[[AIMessage], object] | None = None
    ) -> AIMessage:
        return await _BoundWithBackup(self._models, self._timeouts, self._chain).ainvoke(
            messages, accept
        )
