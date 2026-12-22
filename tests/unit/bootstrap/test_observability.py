"""Observability: metrics in Prometheus text, structured assistant events without health data,
and a request id on every response."""

import json
import logging

import httpx
import pytest

from pharmavique.assistant.application.ports import AssistantEvent
from pharmavique.bootstrap.api import create_app
from pharmavique.bootstrap.observability import (
    LoggingAssistantObserver,
    LoggingRetrievalObserver,
    Metrics,
    configure_logging,
)


def event(**overrides: object) -> AssistantEvent:
    values: dict[str, object] = {
        "outcome": "answered",
        "level": "patient",
        "spoken": False,
        "tool_calls": ("search_drugs", "drug_details"),
        "tool_errors": 0,
        "latency_ms": 1234,
        "model": "openai/gpt-oss-120b",
        "input_tokens": 900,
        "output_tokens": 80,
        "citations": 1,
        "question_chars": 25,
    }
    values.update(overrides)
    return AssistantEvent(**values)  # type: ignore[arg-type]


def test_counters_and_latency_render_as_prometheus_text() -> None:
    metrics = Metrics()
    metrics.inc("assistant_answers_total", {"outcome": "answered"})
    metrics.inc("assistant_answers_total", {"outcome": "answered"})
    metrics.observe("assistant_latency_seconds", 1.2)

    text = metrics.render()

    assert 'assistant_answers_total{outcome="answered"} 2' in text
    assert "assistant_latency_seconds_count 1" in text
    assert 'assistant_latency_seconds_bucket{le="2.5"} 1' in text


def test_an_assistant_event_is_logged_as_json_and_counted(caplog: pytest.LogCaptureFixture) -> None:
    metrics = Metrics()
    observer = LoggingAssistantObserver(metrics)

    with caplog.at_level(logging.INFO, logger="pharmavique.assistant"):
        observer.record(event(outcome="ungrounded", ungrounded_facts=2, tool_errors=1))

    record = json.loads(caplog.records[-1].getMessage())
    assert record["event"] == "assistant_answer"
    assert record["outcome"] == "ungrounded"
    assert record["tool_calls"] == ["search_drugs", "drug_details"]
    text = metrics.render()
    assert 'assistant_answers_total{outcome="ungrounded"} 1' in text
    assert 'assistant_guardrail_blocks_total{rule="ungrounded"} 1' in text
    assert 'assistant_tool_calls_total{tool="drug_details"} 1' in text
    assert "assistant_tool_errors_total 1" in text
    assert "assistant_tokens_total" in text


def test_each_tool_time_and_the_returned_chunk_ids_are_logged_never_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    metrics = Metrics()

    with caplog.at_level(logging.INFO, logger="pharmavique.assistant"):
        LoggingAssistantObserver(metrics).record(
            event(tool_ms=(("search_documents", 420, 4),), chunks=("a1b2", "c3d4"))
        )

    record = json.loads(caplog.records[-1].getMessage())
    assert record["tool_ms"] == [["search_documents", 420, 4]]
    assert record["chunks"] == ["a1b2", "c3d4"]
    assert 'assistant_tool_seconds_count{tool="search_documents"} 1' in metrics.render()


def test_a_failed_retrieval_stage_is_logged_and_counted(caplog: pytest.LogCaptureFixture) -> None:
    metrics = Metrics()

    with caplog.at_level(logging.WARNING, logger="pharmavique.retrieval"):
        LoggingRetrievalObserver(metrics).stage_failed("rerank", "TimeoutError")

    assert json.loads(caplog.records[-1].getMessage()) == {
        "event": "retrieval_stage_failed",
        "stage": "rerank",
        "error": "TimeoutError",
    }
    assert 'retrieval_stage_failed_total{stage="rerank"} 1' in metrics.render()


async def test_metrics_endpoint_and_request_ids() -> None:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        health = await client.get("/health", headers={"X-Request-ID": "abc-123"})
        fresh = await client.get("/health")
        metrics = await client.get("/metrics")

    assert health.headers["x-request-id"] == "abc-123"
    assert len(fresh.headers["x-request-id"]) == 32
    assert metrics.status_code == 200
    assert 'http_requests_total{route="/health",status="200"} 2' in metrics.text


def test_the_log_level_decides_whether_assistant_events_are_written(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # uvicorn sets up no logging for us: without this, the event lines went nowhere
    package = logging.getLogger("pharmavique")
    monkeypatch.setattr(package, "handlers", [])
    monkeypatch.setattr(package, "level", logging.NOTSET)
    monkeypatch.setattr(logging.getLogger(), "handlers", [])

    configure_logging("INFO")
    LoggingAssistantObserver(Metrics()).record(event())
    assert "assistant_answer" in capsys.readouterr().err

    configure_logging("WARNING")
    LoggingAssistantObserver(Metrics()).record(event())
    assert "assistant_answer" not in capsys.readouterr().err
    assert len(package.handlers) == 1
