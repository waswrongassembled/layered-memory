"""Simplified PyPI dependency resolution (ADR-0023), shared by fetch and derivers.

Rules, deliberately simpler than pip (deviations documented, not rebuilt):
- fixed environment: CPython 3.12 on Linux x86_64, no extras;
- each requirement is resolved on its own to the newest known release that
  matches its specifier and whose requires_python admits 3.12; no global
  backtracking, so two requirements on the same package may pick different
  versions;
- final releases first; a pre-release only if no final release matches;
- yanked releases are treated like any other (PyPI does not say when a
  release was yanked);
- unparsable versions, specifiers and requirements are skipped; direct
  URL requirements are skipped.
"""

from __future__ import annotations

from functools import lru_cache

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

WINDOW_START = "2024-12-01T00:00:00Z"
WINDOW_END = "2026-12-01T00:00:00Z"
PYTHON = Version("3.12.0")
ENVIRONMENT = {
    "implementation_name": "cpython",
    "implementation_version": "3.12.0",
    "os_name": "posix",
    "platform_machine": "x86_64",
    "platform_release": "",
    "platform_system": "Linux",
    "platform_version": "",
    "python_full_version": "3.12.0",
    "platform_python_implementation": "CPython",
    "python_version": "3.12",
    "sys_platform": "linux",
    "extra": "",
}


def canonical(name: str) -> str:
    return canonicalize_name(name)


@lru_cache(maxsize=None)
def version(v: str):
    try:
        return Version(v)
    except InvalidVersion:
        return None


@lru_cache(maxsize=4096)
def _specifier(s: str):
    try:
        return SpecifierSet(s)
    except InvalidSpecifier:
        return None


def python_ok(requires_python) -> bool:
    """requires_python admits 3.12; missing or unparsable counts as yes."""
    if not requires_python:
        return True
    spec = _specifier(requires_python.strip().rstrip(","))
    return spec is None or spec.contains(PYTHON, prereleases=True)


def applicable_requirements(requires_dist):
    """requires_dist strings → {name: specifier string} for the fixed environment.

    Several entries for the same package (different markers) that all apply
    are combined into one specifier set.
    """
    out = {}
    for line in requires_dist or []:
        try:
            req = Requirement(line)
        except InvalidRequirement:
            continue
        if req.url:
            continue
        if req.marker is not None:
            try:
                if not req.marker.evaluate(dict(ENVIRONMENT)):
                    continue
            except Exception:  # unknown marker variable: requirement does not apply
                continue
        name = canonical(req.name)
        spec = str(req.specifier)
        out[name] = ",".join(s for s in (out.get(name), spec) if s)
    return out


def matches(spec: str, v: str) -> bool:
    s = _specifier(spec) if spec else SpecifierSet("")
    pv = version(v)
    return s is not None and pv is not None and s.contains(pv, prereleases=True)


def select(spec: str, available):
    """Newest matching version among available {version: requires_python}.

    Final releases first; a pre-release only if no final release matches.
    None if nothing matches.
    """
    best_final = best_pre = None
    for v, rp in available.items():
        pv = version(v)
        if pv is None or not python_ok(rp) or not matches(spec, v):
            continue
        if pv.is_prerelease:
            if best_pre is None or pv > version(best_pre):
                best_pre = v
        elif best_final is None or pv > version(best_final):
            best_final = v
    return best_final or best_pre


def window_baseline_versions(releases):
    """Versions every package needs: final releases uploaded in the window
    plus the newest final release before the window start (installable on
    3.12)."""
    before, inside = None, []
    for v, meta in releases.items():
        pv = version(v)
        if pv is None or pv.is_prerelease or not python_ok(meta.get("requires_python")):
            continue
        if meta["uploaded"] >= WINDOW_END:
            continue
        if meta["uploaded"] >= WINDOW_START:
            inside.append(v)
        elif before is None or pv > version(before):
            before = v
    return inside + ([before] if before else [])


def possible_selections(spec: str, releases):
    """All versions select(spec, ·) returns at the window start or after any
    upload of this package inside the window (selection changes only then).

    Incremental: the known set only grows, so the best final and best
    pre-release only move up.
    """
    order = sorted((meta["uploaded"], v) for v, meta in releases.items()
                   if meta["uploaded"] < WINDOW_END)
    best_final = best_pre = None
    out, started = set(), False

    def current():
        return best_final or best_pre

    for uploaded, v in order:
        if uploaded >= WINDOW_START and not started:
            started = True
            if current():
                out.add(current())
        pv = version(v)
        if pv is None or not python_ok(releases[v].get("requires_python")) or not matches(spec, v):
            continue
        if pv.is_prerelease:
            if best_pre is None or pv > version(best_pre):
                best_pre = v
        elif best_final is None or pv > version(best_final):
            best_final = v
        if started and current():
            out.add(current())
    if not started and current():
        out.add(current())
    return out
