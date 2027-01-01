"""The security headers on every kind of response."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.test_api import client  # noqa: F401  (fixture)


def directives(policy: str) -> dict[str, str]:
    return dict(d.split(" ", 1) for d in policy.split("; "))


@pytest.mark.parametrize("path", ["/", "/api/auth/state", "/api/videos", "/api/nope"])
def test_every_response_has_them(client: TestClient, path: str) -> None:  # noqa: F811
    h = client.get(path).headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "SAMEORIGIN"
    assert h["referrer-policy"] == "same-origin"
    policy = directives(h["content-security-policy"])
    assert policy["script-src"] == "'self' www.gstatic.com"
    assert policy["frame-ancestors"] == "'self'"


def test_only_the_docs_page_may_run_inline_scripts(client: TestClient) -> None:  # noqa: F811
    docs = directives(client.get("/api/docs").headers["content-security-policy"])
    assert "'unsafe-inline'" in docs["script-src"]
    schema = directives(client.get("/api/openapi.json").headers["content-security-policy"])
    assert "'unsafe-inline'" not in schema["script-src"]
