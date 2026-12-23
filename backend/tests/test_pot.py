import pytest
from pydantic import ValidationError

from ytarr.config import Env, get_env
from ytarr.services import pot
from ytarr.services.settings import AppSettings
from ytarr.ytdlp_ops import base_opts


def test_base_url_goes_to_the_bgutil_plugin() -> None:
    opts = base_opts({"pot": {"base_url": "http://127.0.0.1:4416"}})
    assert opts["extractor_args"]["youtubepot-bgutilhttp"] == {
        "base_url": ["http://127.0.0.1:4416"]
    }
    assert "fetch_pot" not in opts["extractor_args"].get("youtube", {})


def test_off_tells_ytdlp_never_to_fetch_tokens_and_keeps_cookie_clients() -> None:
    opts = base_opts({"pot": {"off": True}, "cookiefile": "/tmp/c.txt"})
    yt = opts["extractor_args"]["youtube"]
    assert yt["fetch_pot"] == ["never"]
    assert yt["player_client"] == ["default", "mweb", "web_safari"]
    assert "youtubepot-bgutilhttp" not in opts["extractor_args"]


def test_no_pot_config_changes_nothing() -> None:
    assert "extractor_args" not in base_opts({})


@pytest.fixture
def bundled(env: Env, tmp_path, monkeypatch: pytest.MonkeyPatch):
    d = tmp_path / "pot"
    (d / "src").mkdir(parents=True)
    (d / "src" / "main.ts").write_text("")
    monkeypatch.setenv("YTARR_POT_SERVER_DIR", str(d))
    monkeypatch.setenv("YTARR_POT_PORT", "4999")
    get_env.cache_clear()
    yield d
    get_env.cache_clear()


def test_request_config_builtin(bundled) -> None:
    assert pot.server.request_config(AppSettings()) == {"base_url": "http://127.0.0.1:4999"}


def test_request_config_builtin_without_bundled_server_is_off(env: Env) -> None:
    assert pot.server.request_config(AppSettings()) == {"off": True}


def test_request_config_external_and_off(bundled) -> None:
    ext = AppSettings(pot_provider="external", pot_url="http://bgutil:4416/")
    assert pot.server.request_config(ext) == {"base_url": "http://bgutil:4416"}
    # External without an address falls back to no tokens rather than guessing.
    assert pot.server.request_config(AppSettings(pot_provider="external")) == {"off": True}
    assert pot.server.request_config(AppSettings(pot_provider="off")) == {"off": True}


@pytest.mark.parametrize("bad", ["bgutil:4416", "ftp://x", "http://a b", "http://h/?q=1"])
def test_pot_url_validation(bad: str) -> None:
    with pytest.raises(ValidationError):
        AppSettings(pot_url=bad)


def test_pot_url_blank_is_none() -> None:
    assert AppSettings(pot_url="  ").pot_url is None


FAKE_DENO = """import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"version": "2.0.2"}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _until(cond, timeout: float = 15) -> None:
    import asyncio

    for _ in range(int(timeout * 10)):
        if cond():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


async def test_builtin_server_starts_restarts_and_stops(
    db: Env, bundled, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "fake_deno.py").write_text(FAKE_DENO)
    fake = bindir / "deno"  # the project path has spaces, so no shebang straight to Python
    fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bindir}/fake_deno.py" "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("YTARR_POT_PORT", str(_free_port()))
    get_env.cache_clear()

    srv = pot.PotServer()
    srv.start()
    try:
        await _until(lambda: srv.status == "running")
        assert srv.version == "2.0.2"
        first = srv._proc
        assert first is not None
        first.kill()  # crash: restarted at once, not at the next minute's ping
        await _until(lambda: srv._proc is not None and srv._proc is not first)
        await _until(lambda: srv.status == "running")
    finally:
        await srv.stop()
    assert srv._proc is None


def test_bundled_server_matches_the_plugin_version() -> None:
    """The plugin refuses a server of another major version; keep both pins in step."""
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    docker = re.search(r"ARG BGUTIL_VERSION=(\S+)", (root / "Dockerfile").read_text())
    plugin = re.search(
        r'"bgutil-ytdlp-pot-provider==([^"]+)"', (root / "backend/pyproject.toml").read_text()
    )
    assert docker and plugin and docker.group(1) == plugin.group(1)
    # Our patched copy of the server's npm lockfile has to come from the same release.
    for name in ("package.json", "package-lock.json"):
        assert json.loads((root / "pot-server" / name).read_text())["version"] == docker.group(1)
