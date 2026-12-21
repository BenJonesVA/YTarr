"""Dependency watch: the third-party software YTarr runs, and whether any of it has known
vulnerabilities. Checked once a day and on demand from the Dependencies page.

What it lists:

- Python packages in YTarr's environment, and in the self-updated yt-dlp folder (PyPI)
- the web app's npm packages, which are bundled into the browser code (build tools are listed
  too, marked build-only: they never reach a running server)
- the PO token server's npm packages (bgutil, run by Deno)
- Debian packages in the image, ffmpeg among them, read from dpkg's status file
- the Python and Deno runtimes

Package names and versions go to OSV.dev (https://osv.dev), which merges the GitHub, PyPI, npm
and Debian advisories. Python's support status comes from endoflife.date and Deno's advisories
from GitHub. Nothing else about the install is sent. Turn it off in Settings.

Debian tracks hundreds of CVEs it has not fixed (or never will) in a stable release; YTarr can do
nothing about those until Debian ships a fix, so they are counted, not raised one by one.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cmp_to_key
from importlib import metadata
from pathlib import Path
from typing import Any

import httpx
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from ytarr.config import get_env
from ytarr.db.session import session_scope
from ytarr.logs import get_logger
from ytarr.services import jobs
from ytarr.services import settings as settings_svc
from ytarr.ytdlp_path import active_dir

log = get_logger(__name__)

OSV_URL = "https://api.osv.dev/v1"
PYTHON_EOL_URL = "https://endoflife.date/api/python/{cycle}.json"
DENO_ADVISORIES_URL = "https://api.github.com/repos/denoland/deno/security-advisories"
HEADERS = {"User-Agent": "YTarr dependency check"}
DPKG_STATUS = Path("/var/lib/dpkg/status")
OS_RELEASE = Path("/etc/os-release")

JOB = "dependency_check"
AUDIT_KEY = "dep_audit"
IGNORE_KEY = "dep_ignores"
CACHE_KEY = "dep_osv_cache"
STALE_AFTER = timedelta(days=3)  # warn when checks have stopped working
BATCH = 500  # OSV's querybatch limit is 1000
MAX_PAGES = 20
FETCH_CONCURRENCY = 8

SEVERITIES = ("critical", "high", "moderate", "low", "unknown")
COMPONENTS = {
    "python": "YTarr (Python)",
    "ytdlp": "yt-dlp update",
    "web": "Web app",
    "pot": "PO token server",
    "os": "Operating system",
    "runtime": "Runtime",
}


@dataclass
class Pkg:
    name: str
    version: str
    component: str  # a key of COMPONENTS
    ecosystem: str  # OSV's name: PyPI, npm, Debian:12
    direct: bool = False  # YTarr asks for it, rather than another package
    dev: bool = False  # build-only: not part of the running server
    # npm and PyPI: the packages that need this one. Debian: the binary packages built from
    # this source package (OSV tracks Debian by source package).
    via: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------ versions


def _semver_cmp(a: str, b: str) -> int:
    """x.y.z with optional pre-release; a pre-release sorts before its release."""

    def parse(v: str) -> tuple[list[int], str | None]:
        core, _, pre = v.strip().lstrip("v").partition("-")
        nums = [int(x) if x.isdigit() else 0 for x in core.split("+")[0].split(".")]
        return (nums + [0, 0, 0])[:3], pre or None

    (x, xp), (y, yp) = parse(a), parse(b)
    if x != y:
        return -1 if x < y else 1
    if xp == yp:
        return 0
    if xp is None:
        return 1
    if yp is None:
        return -1
    xs, ys = re.split(r"[.]", xp), re.split(r"[.]", yp)
    for p, q in zip(xs, ys, strict=False):
        if p == q:
            continue
        if p.isdigit() and q.isdigit():
            return -1 if int(p) < int(q) else 1
        return -1 if p < q else 1
    return (len(xs) > len(ys)) - (len(xs) < len(ys))


def _deb_order(c: str) -> int:
    if not c or c.isdigit():
        return 0
    if c.isalpha():
        return ord(c)
    if c == "~":
        return -1
    return ord(c) + 256


def _deb_part_cmp(a: str, b: str) -> int:
    """dpkg's verrevcmp: alternating non-digit and digit runs; '~' sorts before anything."""

    def at(s: str, k: int) -> str:
        return s[k] if k < len(s) else ""

    i = j = 0
    while i < len(a) or j < len(b):
        first_diff = 0
        while (at(a, i) and not at(a, i).isdigit()) or (at(b, j) and not at(b, j).isdigit()):
            ac, bc = _deb_order(at(a, i)), _deb_order(at(b, j))
            if ac != bc:
                return ac - bc
            i += 1
            j += 1
        while at(a, i) == "0":
            i += 1
        while at(b, j) == "0":
            j += 1
        while at(a, i).isdigit() and at(b, j).isdigit():
            if not first_diff:
                first_diff = ord(a[i]) - ord(b[j])
            i += 1
            j += 1
        if at(a, i).isdigit():
            return 1
        if at(b, j).isdigit():
            return -1
        if first_diff:
            return first_diff
    return 0


def _deb_cmp(a: str, b: str) -> int:
    def split(v: str) -> tuple[int, str, str]:
        epoch, _, rest = v.partition(":") if ":" in v else ("0", "", v)
        upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "0")
        return (int(epoch) if epoch.isdigit() else 0), upstream, revision

    (ea, ua, ra), (eb, ub, rb) = split(a), split(b)
    if ea != eb:
        return ea - eb
    return _deb_part_cmp(ua, ub) or _deb_part_cmp(ra, rb)


def _pypi_cmp(a: str, b: str) -> int:
    try:
        x, y = Version(a), Version(b)
    except InvalidVersion:
        return _semver_cmp(a, b)
    return (x > y) - (x < y)


def compare(a: str, b: str, ecosystem: str) -> int:
    """Negative, zero or positive as version a is older than, the same as or newer than b."""
    if ecosystem.startswith("Debian"):
        return _deb_cmp(a, b)
    if ecosystem == "PyPI":
        return _pypi_cmp(a, b)
    return _semver_cmp(a, b)


def in_range(version: str, spec: str) -> bool:
    """GitHub advisory ranges: '<= 2.8.0', '>= 1.0.0, < 1.2.3' or one exact version."""
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        return False
    for p in parts:
        m = re.fullmatch(r"(>=|<=|>|<|=)?\s*v?(\S+)", p)
        if not m:
            return False
        c = _semver_cmp(version, m.group(2))
        ok = {">=": c >= 0, "<=": c <= 0, ">": c > 0, "<": c < 0, "=": c == 0}[m.group(1) or "="]
        if not ok:
            return False
    return True


# ----------------------------------------------------------------------------- inventory


def _dists(paths: list[str]) -> dict[str, metadata.Distribution]:
    out: dict[str, metadata.Distribution] = {}
    for d in metadata.distributions(path=paths):
        name = d.metadata["Name"]
        if name:
            out.setdefault(canonicalize_name(name), d)  # first on the path wins, as for imports
    return out


def _requires(d: metadata.Distribution) -> list[str]:
    names = []
    for r in d.requires or []:
        with contextlib.suppress(InvalidRequirement):
            names.append(canonicalize_name(Requirement(r).name))
    return names


def _python_component(
    dists: dict[str, metadata.Distribution], component: str, direct: set[str]
) -> list[Pkg]:
    needed_by: dict[str, set[str]] = {}
    for d in dists.values():
        for dep in _requires(d):
            needed_by.setdefault(dep, set()).add(d.metadata["Name"])
    return [
        Pkg(
            d.metadata["Name"],
            d.version,
            component,
            "PyPI",
            direct=key in direct,
            via=sorted(needed_by.get(key, ())),
        )
        for key, d in dists.items()
        if key != "ytarr"
    ]


def python_packages() -> list[Pkg]:
    updated = active_dir(get_env().config_dir)
    base = _dists([p for p in sys.path if not updated or Path(p) != updated])
    direct = set(_requires(base["ytarr"])) if "ytarr" in base else set()
    pkgs = _python_component(base, "python", direct)
    if updated:
        # yt-dlp's subprocesses put this folder first, so its packages win over the image's.
        pkgs += _python_component(_dists([str(updated)]), "ytdlp", {"yt-dlp"})
    return pkgs


def _npm_resolve(entries: dict[str, Any], base: str, dep: str) -> str | None:
    """The copy of dep a package at base gets: Node looks in the nearest node_modules upwards."""
    while True:
        candidate = f"{base}/node_modules/{dep}" if base else f"node_modules/{dep}"
        if candidate in entries:
            return candidate
        if not base:
            return None
        cut = base.rfind("/node_modules/")
        base = base[:cut] if cut >= 0 else ""


def npm_packages(lock: Path, component: str, *, installed_dev: bool) -> list[Pkg]:
    """Packages from a package-lock.json (v2/v3). installed_dev=False skips devDependencies,
    for an install made with --omit=dev."""
    entries: dict[str, Any] = json.loads(lock.read_text()).get("packages", {})
    root = entries.get("", {})
    top = set(root.get("dependencies", {})) | set(root.get("devDependencies", {}))
    by_key: dict[tuple[str, str], Pkg] = {}
    keys: dict[str, tuple[str, str]] = {}
    for path, e in entries.items():
        if not path or e.get("link") or "version" not in e or "node_modules/" not in path:
            continue
        if e.get("dev") and not installed_dev:
            continue
        name = path[path.rindex("node_modules/") + len("node_modules/") :]
        key = (name, e["version"])
        keys[path] = key
        is_top = path == f"node_modules/{name}" and name in top
        if p := by_key.get(key):
            p.dev = p.dev and bool(e.get("dev"))
            p.direct = p.direct or is_top
        else:
            by_key[key] = Pkg(name, e["version"], component, "npm", is_top, bool(e.get("dev")))
    needed_by: dict[str, set[str]] = {}
    for path, key in keys.items():
        e = entries[path]
        deps = {
            **e.get("dependencies", {}),
            **e.get("optionalDependencies", {}),
            **e.get("peerDependencies", {}),
        }
        for dep in deps:
            hit = _npm_resolve(entries, path, dep)
            if hit in keys:
                needed_by.setdefault(hit, set()).add(key[0])
    for path, key in keys.items():
        p = by_key[key]
        p.via = sorted(set(p.via) | needed_by.get(path, set()))
    return list(by_key.values())


def os_packages(status: Path = DPKG_STATUS, os_release: Path = OS_RELEASE) -> list[Pkg]:
    """Debian source packages with what is installed from each. Empty outside Debian."""
    if not status.exists() or not os_release.exists():
        return []
    info = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', os_release.read_text(), re.M))
    if info.get("ID") != "debian" or not info.get("VERSION_ID"):
        return []
    ecosystem = f"Debian:{info['VERSION_ID']}"
    sources: dict[str, Pkg] = {}
    for block in status.read_text(errors="replace").split("\n\n"):
        f = dict(re.findall(r"^([\w-]+): (.*)$", block, re.M))
        if "install ok installed" not in f.get("Status", ""):
            continue
        name, version = f.get("Package"), f.get("Version")
        if not name or not version:
            continue
        src, src_version = name, version
        if m := re.match(r"(\S+)(?: \((\S+)\))?", f.get("Source", "")):
            src, src_version = m.group(1), m.group(2) or version
        p = sources.setdefault(src, Pkg(src, src_version, "os", ecosystem))
        p.via.append(name)
    for p in sources.values():
        p.via.sort()
    return list(sources.values())


def _web_lock() -> Path | None:
    env = get_env()
    candidates = [env.sbom_dir / "web" / "package-lock.json"] if env.sbom_dir else []
    # Running from a checkout: the frontend sits next to the backend.
    candidates.append(Path(__file__).resolve().parents[3] / "frontend" / "package-lock.json")
    return next((p for p in candidates if p.is_file()), None)


def inventory() -> list[Pkg]:
    pkgs = python_packages()
    if lock := _web_lock():
        pkgs += npm_packages(lock, "web", installed_dev=True)
    pot_dir = get_env().pot_server_dir
    if pot_dir and (pot_dir / "package-lock.json").is_file():
        pkgs += npm_packages(pot_dir / "package-lock.json", "pot", installed_dev=False)
    pkgs += os_packages()
    order = list(COMPONENTS)
    pkgs.sort(key=lambda p: (order.index(p.component), p.name.lower(), p.version))
    return pkgs


# ----------------------------------------------------------------------------------- OSV


def _key(ecosystem: str, name: str) -> str:
    return f"{ecosystem}|{canonicalize_name(name) if ecosystem == 'PyPI' else name}"


def _severity(v: dict[str, Any]) -> str:
    if v["id"].startswith("MAL-"):
        return "critical"  # a known-malicious package version
    s = str((v.get("database_specific") or {}).get("severity") or "").lower()
    s = {"medium": "moderate"}.get(s, s)
    if s in SEVERITIES:
        return s
    for a in v.get("affected") or []:  # Debian's urgency
        u = str((a.get("ecosystem_specific") or {}).get("urgency") or "").lower()
        u = {"medium": "moderate", "unimportant": "low"}.get(u, u)
        if u in SEVERITIES:
            return u
    return "unknown"


def _trim(v: dict[str, Any]) -> dict[str, Any]:
    """What a finding needs from an OSV record, kept between checks."""
    fixes: dict[str, list[str]] = {}
    for a in v.get("affected") or []:
        pk = a.get("package") or {}
        eco, name = str(pk.get("ecosystem") or ""), str(pk.get("name") or "")
        if eco not in ("PyPI", "npm") and not eco.startswith("Debian:"):
            continue
        found = [e["fixed"] for r in a.get("ranges") or [] for e in r["events"] if "fixed" in e]
        fixes.setdefault(_key(eco, name), []).extend(found)
    refs = v.get("references") or []
    advisory = next((r["url"] for r in refs if r.get("type") == "ADVISORY"), None)
    return {
        "summary": (v.get("summary") or (v.get("details") or "").split("\n")[0])[:200] or v["id"],
        "aliases": v.get("aliases") or v.get("upstream") or [],
        "severity": _severity(v),
        "url": advisory or f"https://osv.dev/vulnerability/{v['id']}",
        "published": v.get("published"),
        "withdrawn": bool(v.get("withdrawn")),
        "fixes": fixes,
    }


async def _osv_hits(c: httpx.AsyncClient, pkgs: list[Pkg]) -> list[tuple[Pkg, str, str]]:
    """(package, advisory id, modified) for every advisory that affects an installed version."""
    hits: list[tuple[Pkg, str, str]] = []
    for i in range(0, len(pkgs), BATCH):
        chunk = pkgs[i : i + BATCH]
        queries: list[dict[str, Any]] = [
            {"package": {"name": p.name, "ecosystem": p.ecosystem}, "version": p.version}
            for p in chunk
        ]
        pending = list(range(len(chunk)))
        for _ in range(MAX_PAGES):
            if not pending:
                break
            r = await c.post(
                f"{OSV_URL}/querybatch", json={"queries": [queries[k] for k in pending]}
            )
            r.raise_for_status()
            more = []
            for k, res in zip(pending, r.json()["results"], strict=True):
                hits += [(chunk[k], v["id"], v.get("modified", "")) for v in res.get("vulns") or []]
                if token := res.get("next_page_token"):
                    queries[k] = {**queries[k], "page_token": token}
                    more.append(k)
            pending = more
    return hits


async def _osv_details(
    c: httpx.AsyncClient, wanted: dict[str, str], cache: dict[str, Any]
) -> dict[str, Any]:
    """Advisory details by id, fetching only those new or changed since the last check."""
    stale = [i for i, mod in wanted.items() if cache.get(i, {}).get("modified") != mod]
    gate = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def fetch(vid: str) -> None:
        async with gate:
            r = await c.get(f"{OSV_URL}/vulns/{vid}")
            r.raise_for_status()
            # The batch's timestamp, not the record's: OSV formats them differently.
            cache[vid] = {**_trim(r.json()), "modified": wanted[vid]}

    await asyncio.gather(*(fetch(i) for i in stale))
    for gone in set(cache) - set(wanted):  # keep only what still applies
        del cache[gone]
    return cache


def _finding(p: Pkg, vid: str, rec: dict[str, Any], fixed: str | None) -> dict[str, Any]:
    return {
        "id": vid,
        "aliases": rec["aliases"],
        "summary": rec["summary"],
        "severity": rec["severity"],
        "component": p.component,
        "ecosystem": p.ecosystem,
        "pkg": p.name,
        "version": p.version,
        "direct": p.direct,
        "dev": p.dev,
        "via": p.via,
        "fixed": fixed,
        "url": rec["url"],
        "published": rec["published"],
    }


def _by_severity(f: dict[str, Any]) -> tuple[int, str, str]:
    return SEVERITIES.index(f["severity"]), f["pkg"].lower(), f["id"]


async def check_packages(
    c: httpx.AsyncClient, pkgs: list[Pkg], cache: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Findings, and the count per Debian package of advisories Debian has not fixed."""
    hits = await _osv_hits(c, pkgs)
    details = await _osv_details(c, {vid: mod for _, vid, mod in hits}, cache)
    findings: list[dict[str, Any]] = []
    unfixed: dict[str, int] = {}
    seen: set[tuple[str, str, str]] = set()
    for p, vid, _ in hits:
        rec = details[vid]
        if rec["withdrawn"] or (vid, p.component, p.name) in seen:
            continue
        seen.add((vid, p.component, p.name))
        fixes = rec["fixes"].get(_key(p.ecosystem, p.name), [])
        newer = sorted(
            (f for f in fixes if compare(f, p.version, p.ecosystem) > 0),
            key=_version_key(p.ecosystem),
        )
        if p.component == "os" and not newer:
            unfixed[p.name] = unfixed.get(p.name, 0) + 1
            continue
        # The lowest fix above the installed version is the smallest upgrade that helps.
        findings.append(_finding(p, vid, rec, newer[0] if newer else None))
    findings.sort(key=_by_severity)
    return findings, dict(sorted(unfixed.items(), key=lambda kv: (-kv[1], kv[0])))


def _version_key(ecosystem: str) -> Callable[[str], Any]:
    return cmp_to_key(lambda a, b: compare(a, b, ecosystem))


# ------------------------------------------------------------------------------ runtimes


def patch_for(running: str, patched: list[str]) -> str | None:
    """The patched version that applies to running: the one in its major line if the fix was
    backported there, else the lowest."""
    major = running.split(".")[0]
    line = [p for p in patched if p.split(".")[0] == major]
    candidates = sorted(line or patched, key=cmp_to_key(_semver_cmp))
    return candidates[0] if candidates else None


async def python_status(c: httpx.AsyncClient) -> dict[str, Any]:
    running = platform.python_version()
    out: dict[str, Any] = {
        "name": "Python",
        "running": running,
        "latest": None,
        "eol": None,
        "is_eol": False,
        "behind": False,
        "error": None,
    }
    try:
        r = await c.get(PYTHON_EOL_URL.format(cycle=".".join(running.split(".")[:2])))
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError) as e:
        out["error"] = f"endoflife.date: {e}"
        return out
    eol = d.get("eol")
    latest = d.get("latest")
    out["latest"] = latest if isinstance(latest, str) else None
    out["eol"] = eol if isinstance(eol, str) else None
    past = isinstance(eol, str) and date.fromisoformat(eol) <= date.today()
    out["is_eol"] = eol is True or past
    out["behind"] = bool(out["latest"] and _pypi_cmp(out["latest"], running) > 0)
    return out


def _deno_version() -> str | None:
    exe = shutil.which("deno")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "DENO_NO_UPDATE_CHECK": "1"},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"deno (\S+)", out)
    return m.group(1) if m else None


async def deno_status(c: httpx.AsyncClient) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Deno's version, and GitHub's advisories that affect it (Deno isn't in OSV)."""
    running = await asyncio.to_thread(_deno_version)
    if not running:
        return None, []
    status: dict[str, Any] = {
        "name": "Deno",
        "running": running,
        "latest": None,
        "eol": None,
        "is_eol": False,
        "behind": False,
        "error": None,
    }
    try:
        r = await c.get(
            DENO_ADVISORIES_URL,
            params={"per_page": 100},
            headers={"Accept": "application/vnd.github+json"},
        )
        r.raise_for_status()
        advisories = r.json()
    except (httpx.HTTPError, ValueError) as e:
        status["error"] = f"GitHub: {e}"
        return status, []
    pkg = Pkg("deno", running, "runtime", "Deno", direct=True)
    findings = []
    for a in advisories:
        if a.get("withdrawn_at"):
            continue
        for v in a.get("vulnerabilities") or []:
            if str((v.get("package") or {}).get("name") or "").lower() != "deno":
                continue
            if not in_range(running, v.get("vulnerable_version_range") or ""):
                continue
            patched = re.findall(r"\d+\.\d+(?:\.\d+)?", v.get("patched_versions") or "")
            fixed = patch_for(running, patched)
            if fixed and _semver_cmp(running, fixed) >= 0:
                continue  # many ranges are open-ended ('>= 2.0.0'); the patched version decides
            sev = {"medium": "moderate"}.get(a.get("severity") or "", a.get("severity"))
            rec = {
                "aliases": [a["cve_id"]] if a.get("cve_id") else [],
                "summary": (a.get("summary") or a["ghsa_id"])[:200],
                "severity": sev if sev in SEVERITIES else "unknown",
                "url": a.get("html_url") or f"https://github.com/advisories/{a['ghsa_id']}",
                "published": a.get("published_at"),
            }
            findings.append(_finding(pkg, a["ghsa_id"], rec, fixed))
            break
    return status, findings


# ------------------------------------------------------------------------------- storage


def _get(key: str, default: Any) -> Any:
    with session_scope() as s:
        return settings_svc.get_value(s, key, default) or default


def _set(key: str, value: Any) -> None:
    with session_scope() as s:
        settings_svc.set_value(s, key, value)


def enabled() -> bool:
    with session_scope() as s:
        return settings_svc.load_settings(s).dependency_check


def get_audit() -> dict[str, Any] | None:
    return _get(AUDIT_KEY, None)


def get_ignores() -> dict[str, dict[str, str]]:
    return _get(IGNORE_KEY, {})


def ignore_key(f: dict[str, Any]) -> str:
    """Per advisory and package, so the same advisory in another package still alerts."""
    return f"{f['id']}|{f['component']}|{f['pkg']}"


def set_ignore(key: str, reason: str | None) -> None:
    ignores = get_ignores()
    if reason is None:
        ignores.pop(key, None)
    else:
        ignores[key] = {"reason": reason, "at": datetime.now(UTC).isoformat()}
    _set(IGNORE_KEY, ignores)


# --------------------------------------------------------------------------------- check

_lock = asyncio.Lock()


async def check() -> dict[str, Any]:
    """Run a full check now and store it. A failed check keeps the last good results."""
    async with _lock:
        now = datetime.now(UTC).isoformat()
        prev = get_audit() or {}
        try:
            pkgs = await asyncio.to_thread(inventory)
            cache: dict[str, Any] = _get(CACHE_KEY, {})
            async with httpx.AsyncClient(timeout=30, headers=HEADERS) as c:
                (findings, unfixed), py, (deno, deno_findings) = await asyncio.gather(
                    check_packages(c, pkgs, cache), python_status(c), deno_status(c)
                )
            findings = sorted(findings + deno_findings, key=_by_severity)
            _set(CACHE_KEY, cache)
            audit = {
                "checked_at": now,
                "last_success": now,
                "ok": True,
                "error": None,
                "packages": [asdict(p) for p in pkgs],
                "findings": findings,
                "os_unfixed": unfixed,
                "runtimes": [r for r in (py, deno) if r],
            }
        except (httpx.HTTPError, ValueError, KeyError, OSError) as e:
            log.warning("dependency check failed", error=str(e))
            audit = {
                "packages": [],
                "findings": [],
                "os_unfixed": {},
                "runtimes": [],
                "last_success": None,
                **prev,
                "checked_at": now,
                "ok": False,
                "error": f"{type(e).__name__}: {e}"[:300],
            }
        _set(AUDIT_KEY, audit)
        return audit


async def scheduled_check() -> None:
    if not enabled():
        return
    with jobs.track(JOB) as run:
        audit = await check()
        if not audit["ok"]:
            raise RuntimeError(audit["error"])
        n = len(open_findings(audit, get_ignores()))
        run.summary = (
            f"{len(audit['packages'])} packages; {n} open vulnerabilit{'y' if n == 1 else 'ies'}"
        )


def open_findings(audit: dict[str, Any], ignores: dict[str, Any]) -> list[dict[str, Any]]:
    """Unignored findings in what the server runs (build-only tools don't count)."""
    return [f for f in audit["findings"] if not f["dev"] and ignore_key(f) not in ignores]


def health() -> list[dict[str, Any]]:
    """Checks for the System page and the nav badge."""
    if not enabled():
        return []
    audit = get_audit()
    if not audit:
        return []
    out: list[dict[str, Any]] = []
    last = audit.get("last_success")
    if not last or datetime.now(UTC) - datetime.fromisoformat(last) > STALE_AFTER:
        since = f"since {last[:10]}" if last else "yet"
        out.append(
            {
                "level": "warning",
                "source": "dependency-check",
                "message": f"The dependency check hasn't worked {since}: {audit.get('error')}",
                "link": "/dependencies",
            }
        )
    found = open_findings(audit, get_ignores())
    if found:
        worst = found[0]["severity"]
        n = len(found)
        out.append(
            {
                "level": "error" if worst == "critical" else "warning",
                "source": "dependencies",
                "message": f"{n} known vulnerabilit{'y' if n == 1 else 'ies'} in software "
                f"YTarr runs (worst: {worst}). Updating YTarr usually fixes them.",
                "link": "/dependencies",
            }
        )
    for r in audit.get("runtimes", []):
        if r.get("is_eol"):
            out.append(
                {
                    "level": "warning",
                    "source": "runtime",
                    "message": f"{r['name']} {r['running']} no longer gets security fixes "
                    f"(end of life {r['eol']}).",
                    "link": "/dependencies",
                }
            )
    return out
