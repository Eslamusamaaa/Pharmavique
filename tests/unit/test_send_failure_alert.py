"""The failure alert says which run failed and stays silent until the owner sets an address."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "send_failure_alert", ROOT / "scripts" / "send_failure_alert.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ENV = {
    "RUN_URL": "https://github.com/o/r/actions/runs/1",
    "WORKFLOW_NAME": "Weekly refresh",
    "PHARMAVIQUE_EMAIL_FROM": "Pharmavique <alerts@example.test>",
    "PHARMAVIQUE_ALERT_EMAIL": "owner@example.test",
}


def test_without_an_alert_address_nothing_is_sent(capsys: pytest.CaptureFixture[str]) -> None:
    module = load()

    assert module.main({"RUN_URL": "https://example.test"}) == 0
    assert "no alert e-mail" in capsys.readouterr().out


def test_the_message_names_the_run_and_carries_the_attention_note() -> None:
    message = load().build_message(ENV, "drugs-update exit code: 3")

    assert message["To"] == "owner@example.test"
    assert message["Subject"] == "Pharmavique: Weekly refresh failed"
    body = message.get_content()
    assert "https://github.com/o/r/actions/runs/1" in body
    assert "drugs-update exit code: 3" in body


def test_a_long_attention_note_is_cut() -> None:
    message = load().build_message(ENV, "x" * 10_000)

    assert len(message.get_content()) < 4_200
