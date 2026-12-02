"""`pharmavique ai-check`: every configured model answers one small question, or is named dead."""

import pytest

from pharmavique.bootstrap.ai_check_cli import (
    EXIT_ALL_DEAD,
    EXIT_OK,
    EXIT_SOME_DEAD,
    Outcome,
    Probe,
    exit_code,
    probes_for,
    report,
    run_probes,
)
from pharmavique.bootstrap.settings import Settings


async def ok() -> object:
    return "fine"


async def dead() -> object:
    raise RuntimeError("HTTP 404 model not found")


async def test_each_probe_is_run_and_a_failure_is_named() -> None:
    outcomes = await run_probes([Probe("chat", "a", ok), Probe("chat", "b", dead)])

    assert [(o.name, o.state) for o in outcomes] == [("a", "ok"), ("b", "dead")]
    assert "404" in outcomes[1].detail
    text = report(outcomes)
    assert "DEAD" in text
    assert "b" in text


async def busy() -> object:
    raise RuntimeError("Error code: 429 - Provider returned error")


async def test_a_rate_limited_model_is_busy_not_dead() -> None:
    outcomes = await run_probes([Probe("chat", "a", ok), Probe("chat", "b", busy)])

    assert [o.state for o in outcomes] == ["ok", "busy"]
    assert "BUSY" in report(outcomes)
    assert "DEAD" not in report(outcomes)
    # a busy free model is normal: it is reported, but it does not fail the check
    assert exit_code(outcomes) == EXIT_OK
    assert exit_code([Outcome("reader", "m", "busy", 0.1, "")]) == EXIT_ALL_DEAD


def test_the_exit_code_says_whether_some_or_a_whole_kind_is_dead() -> None:
    def outcome(kind: str, ok: bool) -> Outcome:
        return Outcome(kind, "m", "ok" if ok else "dead", 0.1, "")

    assert exit_code([outcome("chat", True), outcome("reader", True)]) == EXIT_OK
    assert exit_code([outcome("chat", True), outcome("chat", False)]) == EXIT_SOME_DEAD
    assert exit_code([outcome("chat", True), outcome("reader", False)]) == EXIT_ALL_DEAD


def test_every_configured_model_gets_a_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "CLOUDFLARE_API_TOKEN"):
        monkeypatch.delenv(f"PHARMAVIQUE_{name}", raising=False)
    monkeypatch.setenv("PHARMAVIQUE_CLOUDFLARE_API_TOKEN", "t")
    monkeypatch.setenv("PHARMAVIQUE_CLOUDFLARE_ACCOUNT_ID", "abc123")
    monkeypatch.delenv("PHARMAVIQUE_ELEVENLABS_API_KEY", raising=False)

    probes = probes_for(Settings(_env_file=None))

    kinds = {p.kind for p in probes}
    assert {"chat", "embedding", "reader"} <= kinds
    # the report may land in a public CI log: names are model ids, never an account id or URL
    assert all("abc123" not in p.name and "://" not in p.name for p in probes)
