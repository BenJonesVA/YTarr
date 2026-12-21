from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from ytarr.config import Env
from ytarr.main import create_app
from ytarr.services import deps
from ytarr.services.deps import Pkg, compare, in_range


@pytest.mark.parametrize(
    ("a", "b", "eco", "want"),
    [
        ("7:5.1.9-0+deb12u1", "7:5.1.10-0+deb12u1", "Debian:12", -1),
        ("1:2.0-1", "9.9-9", "Debian:12", 1),  # epoch wins
        ("1.0~rc1-1", "1.0-1", "Debian:12", -1),  # ~ sorts before the release
        ("2.38.1-5+deb12u3", "2.38.1-5+deb12u3", "Debian:12", 0),
        ("1.0a-1", "1.0-1", "Debian:12", 1),
        ("2.9.0", "2.10.0", "npm", -1),
        ("1.0.0-beta.2", "1.0.0-beta.10", "npm", -1),
        ("1.0.0-rc.1", "1.0.0", "npm", -1),
        ("2.0.0rc1", "2.0.0", "PyPI", -1),
        ("2026.12.12", "2026.2.1", "PyPI", 1),
    ],
)
def test_compare(a: str, b: str, eco: str, want: int) -> None:
    got = compare(a, b, eco)
    assert (got > 0) - (got < 0) == want


def test_in_range_reads_github_advisory_ranges() -> None:
    assert in_range("2.8.0", "<= 2.8.0")
    assert not in_range("2.9.9", "<= 2.8.0")
    assert in_range("2.7.14", "2.7.14")
    assert in_range("1.5.0", ">= 1.0.0, < 2.0.0")
    assert not in_range("2.0.0", ">= 1.0.0, < 2.0.0")
    assert not in_range("1.0.0", "")


def test_npm_lock_marks_direct_dev_and_who_needs_what(tmp_path: Path) -> None:
    lock = tmp_path / "package-lock.json"
    lock.write_text(
        json.dumps(
            {
                "packages": {
                    "": {"dependencies": {"app": "^1"}, "devDependencies": {"tool": "^1"}},
                    "node_modules/app": {"version": "1.0.0", "dependencies": {"qs": "^6"}},
                    "node_modules/qs": {"version": "6.1.0"},
                    "node_modules/tool": {
                        "version": "1.0.0",
                        "dev": True,
                        "dependencies": {"qs": "^5"},
                    },
                    # tool gets its own, older copy of qs.
                    "node_modules/tool/node_modules/qs": {"version": "5.0.0", "dev": True},
                    "node_modules/linked": {"link": True, "resolved": "../x"},
                }
            }
        )
    )
    pkgs = {(p.name, p.version): p for p in deps.npm_packages(lock, "web", installed_dev=True)}
    assert set(pkgs) == {("app", "1.0.0"), ("qs", "6.1.0"), ("tool", "1.0.0"), ("qs", "5.0.0")}
    assert pkgs["app", "1.0.0"].direct and not pkgs["app", "1.0.0"].dev
    assert pkgs["tool", "1.0.0"].direct and pkgs["tool", "1.0.0"].dev
    assert pkgs["qs", "6.1.0"].via == ["app"] and not pkgs["qs", "6.1.0"].direct
    assert pkgs["qs", "5.0.0"].via == ["tool"] and pkgs["qs", "5.0.0"].dev
    # Installed with --omit=dev: the build tools aren't there at all.
    prod = deps.npm_packages(lock, "pot", installed_dev=False)
    assert {(p.name, p.version) for p in prod} == {("app", "1.0.0"), ("qs", "6.1.0")}


def test_debian_packages_group_by_source(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text(
        "Package: libavcodec59\nStatus: install ok installed\n"
        "Source: ffmpeg (7:5.1.9-0+deb12u1)\nVersion: 7:5.1.9-0+deb12u1\n\n"
        "Package: ffmpeg\nStatus: install ok installed\nVersion: 7:5.1.9-0+deb12u1\n\n"
        "Package: curl\nStatus: install ok installed\nVersion: 7.88.1-10+deb12u14\n\n"
        "Package: gone\nStatus: deinstall ok config-files\nVersion: 1.0\n"
    )
    release = tmp_path / "os-release"
    release.write_text('ID=debian\nVERSION_ID="12"\n')
    pkgs = {p.name: p for p in deps.os_packages(status, release)}
    assert set(pkgs) == {"ffmpeg", "curl"}
    assert pkgs["ffmpeg"].ecosystem == "Debian:12"
    assert pkgs["ffmpeg"].version == "7:5.1.9-0+deb12u1"
    assert pkgs["ffmpeg"].via == ["ffmpeg", "libavcodec59"]
    release.write_text("ID=alpine\nVERSION_ID=3.20\n")
    assert deps.os_packages(status, release) == []


# Advisories as OSV.dev serves them, trimmed to what the check reads.
VULNS: dict[str, dict[str, Any]] = {
    "GHSA-aaaa": {
        "id": "GHSA-aaaa",
        "summary": "qs prototype pollution",
        "aliases": ["CVE-2026-1"],
        "modified": "m1",
        "database_specific": {"severity": "HIGH"},
        "affected": [
            {
                "package": {"name": "qs", "ecosystem": "npm"},
                "ranges": [
                    {"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "6.2.4"}]},
                    {"type": "SEMVER", "events": [{"introduced": "6.3.0"}, {"fixed": "6.3.2"}]},
                ],
            }
        ],
        "references": [{"type": "ADVISORY", "url": "https://example.test/GHSA-aaaa"}],
    },
    "DEBIAN-CVE-fixed": {
        "id": "DEBIAN-CVE-fixed",
        "details": "curl leaks\nmore",
        "modified": "m1",
        "affected": [
            {
                "package": {"name": "curl", "ecosystem": "Debian:12"},
                "ranges": [
                    {
                        "type": "ECOSYSTEM",
                        "events": [{"introduced": "0"}, {"fixed": "7.88.1-10+deb12u15"}],
                    }
                ],
                "ecosystem_specific": {"urgency": "medium"},
            }
        ],
    },
    "DEBIAN-CVE-unfixed": {
        "id": "DEBIAN-CVE-unfixed",
        "modified": "m1",
        "affected": [
            {
                "package": {"name": "ffmpeg", "ecosystem": "Debian:12"},
                "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}]}],
            },
            # Fixed only in the next Debian release: not a fix for this server.
            {
                "package": {"name": "ffmpeg", "ecosystem": "Debian:13"},
                "ranges": [
                    {"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "7:7.1-1"}]}
                ],
            },
        ],
    },
    "GHSA-gone": {"id": "GHSA-gone", "modified": "m1", "withdrawn": "2026-01-01T00:00:00Z"},
}
HITS = {
    ("qs", "npm"): ["GHSA-aaaa", "GHSA-gone"],
    ("curl", "Debian:12"): ["DEBIAN-CVE-fixed"],
    ("ffmpeg", "Debian:12"): ["DEBIAN-CVE-unfixed"],
}
PKGS = [
    Pkg("qs", "6.1.0", "pot", "npm", via=["express"]),
    Pkg("qs", "6.1.0", "web", "npm", dev=True),
    Pkg("curl", "7.88.1-10+deb12u14", "os", "Debian:12", via=["curl", "libcurl4"]),
    Pkg("ffmpeg", "7:5.1.9-0+deb12u1", "os", "Debian:12", via=["ffmpeg"]),
    Pkg("react", "19.0.0", "web", "npm", direct=True),
]


def osv_transport(fetched: list[str]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/querybatch":
            queries = json.loads(req.content)["queries"]
            results = []
            for q in queries:
                ids = HITS.get((q["package"]["name"], q["package"]["ecosystem"]), [])
                vulns = [{"id": i, "modified": VULNS[i]["modified"]} for i in ids]
                results.append({"vulns": vulns} if vulns else {})
            return httpx.Response(200, json={"results": results})
        if req.url.path.startswith("/v1/vulns/"):
            vid = req.url.path.rsplit("/", 1)[1]
            fetched.append(vid)
            # OSV gives the record more digits of time than the batch result.
            return httpx.Response(
                200, json={**VULNS[vid], "modified": VULNS[vid]["modified"] + "173"}
            )
        if req.url.host == "endoflife.date":
            return httpx.Response(200, json={"eol": "2000-01-01", "latest": "9.9.9"})
        raise AssertionError(req.url)

    return httpx.MockTransport(handler)


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """OSV.dev and endoflife.date answered locally; returns the advisories fetched."""
    fetched: list[str] = []
    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=osv_transport(fetched), **kw)
    )
    monkeypatch.setattr(deps, "inventory", lambda: list(PKGS))
    monkeypatch.setattr(deps, "_deno_version", lambda: None)
    return fetched


@pytest.fixture
def client(env: Env) -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        c.post("/api/auth/setup", json={"username": "admin", "password": "correct horse"})
        yield c


async def test_check_reports_fixable_issues_and_counts_what_debian_hasnt_fixed(
    client: TestClient, offline: list[str]
) -> None:
    audit = await deps.check()
    assert audit["ok"], audit["error"]
    got = [
        (f["component"], f["pkg"], f["id"], f["fixed"], f["severity"]) for f in audit["findings"]
    ]
    assert got == [
        ("pot", "qs", "GHSA-aaaa", "6.2.4", "high"),
        ("web", "qs", "GHSA-aaaa", "6.2.4", "high"),
        ("os", "curl", "DEBIAN-CVE-fixed", "7.88.1-10+deb12u15", "moderate"),
    ]
    assert audit["findings"][0]["url"] == "https://example.test/GHSA-aaaa"
    assert audit["findings"][2]["summary"] == "curl leaks"
    assert audit["os_unfixed"] == {"ffmpeg": 1}
    assert audit["runtimes"][0]["is_eol"] and audit["runtimes"][0]["behind"]

    # Advisory details are kept, and fetched again only when OSV says they changed.
    assert sorted(offline) == sorted(VULNS)
    offline.clear()
    await deps.check()
    assert offline == []

    # The build-only copy doesn't count towards the warning; the runtime is past its EOL.
    checks = {c["source"]: c for c in deps.health()}
    assert checks["dependencies"]["level"] == "warning"
    assert checks["dependencies"]["message"].startswith("2 known vulnerabilities")
    assert "end of life" in checks["runtime"]["message"]


async def test_ignoring_needs_a_reason_and_clears_the_warning(
    client: TestClient, offline: list[str]
) -> None:
    await deps.check()
    data = client.get("/api/system/dependencies").json()
    assert data["enabled"] and len(data["audit"]["findings"]) == 3
    open_ = [f for f in data["audit"]["findings"] if not f["dev"]]
    keys = [f"{f['id']}|{f['component']}|{f['pkg']}" for f in open_]
    r = client.put("/api/system/dependencies/ignore", json={"key": keys[0], "reason": "  "})
    assert r.status_code == 422
    for k in keys:
        r = client.put(
            "/api/system/dependencies/ignore", json={"key": k, "reason": "not reachable"}
        )
        assert r.status_code == 200
    data = client.get("/api/system/dependencies").json()
    assert all(f["ignored"] for f in data["audit"]["findings"] if not f["dev"])
    assert "dependencies" not in {c["source"] for c in client.get("/api/system/health").json()}
    client.put("/api/system/dependencies/ignore", json={"key": keys[0], "reason": None})
    assert "dependencies" in {c["source"] for c in client.get("/api/system/health").json()}

    client.post("/api/auth/logout")
    assert client.get("/api/system/dependencies").status_code == 401


async def test_failed_check_keeps_last_results_and_can_be_turned_off(
    client: TestClient, offline: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    await deps.check()

    def boom() -> list[Pkg]:
        raise OSError("lockfile unreadable")

    monkeypatch.setattr(deps, "inventory", boom)
    audit = await deps.check()
    assert not audit["ok"] and "lockfile unreadable" in audit["error"]
    assert len(audit["findings"]) == 3 and audit["last_success"]

    client.put("/api/settings", json={"dependency_check": False})
    assert deps.health() == []
    assert client.post("/api/system/dependencies/check").status_code == 409


async def test_deno_advisories_from_github(monkeypatch: pytest.MonkeyPatch) -> None:
    advisories = [
        {
            "ghsa_id": "GHSA-old",
            "severity": "high",
            "summary": "old",
            "vulnerabilities": [
                {
                    "package": {"name": "deno"},
                    "vulnerable_version_range": "<= 2.7.13",
                    "patched_versions": "2.7.14",
                }
            ],
        },
        {
            "ghsa_id": "GHSA-new",
            "severity": "medium",
            "summary": "permission bypass",
            "cve_id": "CVE-2026-9",
            "vulnerabilities": [
                {
                    "package": {"name": "Deno"},
                    "vulnerable_version_range": "<= 2.8.0",
                    "patched_versions": "2.8.1",
                }
            ],
        },
        # Open-ended range: only the patched version says 2.8.0 is safe.
        {
            "ghsa_id": "GHSA-open",
            "severity": "high",
            "summary": "fixed long ago",
            "vulnerabilities": [
                {
                    "package": {"name": "deno"},
                    "vulnerable_version_range": ">= 1.9",
                    "patched_versions": ">= 1.29.3",
                }
            ],
        },
        # Backported: 2.8.0 is past the 1.x fix but not the 2.x one.
        {
            "ghsa_id": "GHSA-backport",
            "severity": "low",
            "summary": "backported",
            "vulnerabilities": [
                {
                    "package": {"name": "deno"},
                    "vulnerable_version_range": ">= 1.0.0",
                    "patched_versions": "1.46.4, 2.8.2",
                }
            ],
        },
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url).startswith(deps.DENO_ADVISORIES_URL)
        return httpx.Response(200, json=advisories)

    monkeypatch.setattr(deps, "_deno_version", lambda: "2.8.0")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        status, found = await deps.deno_status(c)
    assert status and status["running"] == "2.8.0"
    assert [(f["id"], f["fixed"], f["severity"], f["aliases"]) for f in found] == [
        ("GHSA-new", "2.8.1", "moderate", ["CVE-2026-9"]),
        ("GHSA-backport", "2.8.2", "low", []),
    ]
