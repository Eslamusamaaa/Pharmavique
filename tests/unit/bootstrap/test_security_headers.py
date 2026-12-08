"""Browser protection headers on every answer of the API and of the website it serves (audit
2026-12-07): the site keeps the sign-in refresh token in the browser, so it must not be framed by
another site (clickjacking on "delete my account") and no file may be guessed as another type."""

from pathlib import Path

from fastapi.testclient import TestClient

from pharmavique.bootstrap.api import create_app
from pharmavique.bootstrap.web_app import mount_web_app

EXPECTED = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "content-security-policy": "frame-ancestors 'none'",
    "referrer-policy": "strict-origin-when-cross-origin",
}


def _client(site: Path | None = None) -> TestClient:
    app = create_app(cors_origins=[], rate_limit_per_minute=1000)
    if site is not None:
        mount_web_app(app, site)
    return TestClient(app)


def _has_protection(headers: dict[str, str]) -> None:
    lowered = {name.lower(): value for name, value in headers.items()}
    for name, value in EXPECTED.items():
        assert lowered.get(name) == value, name


def test_an_api_answer_carries_the_protection_headers() -> None:
    response = _client().get("/health")

    assert response.status_code == 200
    _has_protection(dict(response.headers))


def test_an_error_answer_carries_them_too() -> None:
    response = _client().get("/v1/nothing-here")

    assert response.status_code == 404
    _has_protection(dict(response.headers))


def test_the_website_shell_and_its_files_carry_them(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>app shell</html>", encoding="utf-8")
    (tmp_path / "_expo" / "static").mkdir(parents=True)
    (tmp_path / "_expo" / "static" / "app.js").write_text("console.log(1)", encoding="utf-8")
    web = _client(tmp_path)

    _has_protection(dict(web.get("/").headers))
    _has_protection(dict(web.get("/drug/1-1").headers))
    _has_protection(dict(web.get("/_expo/static/app.js").headers))


def test_a_rate_limited_answer_carries_them() -> None:
    app = create_app(cors_origins=[], rate_limit_per_minute=1)
    web = TestClient(app)
    web.get("/v1/nothing-here")

    limited = web.get("/v1/nothing-here")

    assert limited.status_code == 429
    _has_protection(dict(limited.headers))
