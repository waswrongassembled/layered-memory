"""Version order for Composer (Packagist) and npm, and OSV range evaluation
(roadmap M11, ADR-0031).

Lockfiles pin exact versions and OSV describes affected versions as events
(introduced / fixed / last_affected / limit), so only an order of versions
is needed, no range syntax such as ^1.2.

  composer  Composer\\Semver\\VersionParser::normalize, then PHP's
            version_compare on the normalised string (what Composer's
            Comparator does). dev-<branch> versions have no order (None).
  npm       SemVer 2.0 precedence as node-semver's compare (build metadata
            ignored, one leading 'v' allowed, strict as semver.valid).

Both are checked against the reference implementations (PHP + Composer,
node + npm's semver) on every version in the OSV exports:
testbed/deps/version_check.py.
"""

from __future__ import annotations

import re
from functools import lru_cache

# -- Composer ---------------------------------------------------------------------

_MODIFIER = r"[._-]?(?:(stable|beta|b|RC|alpha|a|patch|pl|p)((?:[.-]?\d+)*+)?)?([.-]?dev)?"
_CLASSIC = re.compile(r"^v?(\d{1,5}+)(\.\d++)?(\.\d++)?(\.\d++)?" + _MODIFIER + r"$", re.I)
_DATE = re.compile(r"^v?(\d{4}(?:[.:-]?\d{2}){1,6}(?:[.:-]?\d{1,3}){0,2})" + _MODIFIER + r"$", re.I)
_CONSTRAINT_SUFFIX = re.compile(r"-" + _MODIFIER + r"$")  # VersionParser::parseConstraint, no /i
_STABILITY = {"a": "alpha", "alpha": "alpha", "b": "beta", "beta": "beta", "p": "patch", "pl": "patch",
              "patch": "patch", "rc": "RC"}


def composer_normalize(version: str) -> str | None:
    """VersionParser::normalize for release versions; None for branches and
    anything Composer would reject."""
    v = version.strip()
    v = re.sub(r"^([^,\s]+) +as +[^,\s]+$", r"\1", v)  # alias "1.0 as 2.0"
    v = re.sub(r"@(?:stable|RC|beta|alpha|dev)$", "", v, flags=re.I)  # stability flag
    if re.match(r"^(?:dev-)?(?:master|trunk|default)$", v, re.I) or v.lower().startswith("dev-"):
        return None
    m = re.match(r"^([^,\s+]+)\+[^\s]+$", v)  # build metadata
    if m:
        v = m.group(1)
    m = _CLASSIC.match(v)
    if m:
        out = m.group(1) + "".join(m.group(i) or ".0" for i in (2, 3, 4))
        index = 5
    else:
        m = _DATE.match(v)
        if not m:
            # branch alias such as 8.x-dev (VersionParser::normalizeBranch)
            b = re.match(r"^(.*?)[.-]?dev$", v, re.I)
            br = b and re.match(r"^v?(\d+)(\.(?:\d+|[xX*]))?(\.(?:\d+|[xX*]))?(\.(?:\d+|[xX*]))?$", b.group(1))
            if not br:
                return None
            return "".join((br.group(i) or ".x").replace("*", "x").replace("X", "x")
                           for i in (1, 2, 3, 4)).replace("x", "9999999") + "-dev"
        out = re.sub(r"\D", ".", m.group(1))
        index = 2
    if m.group(index):
        if m.group(index) == "stable":
            return out
        out += "-" + _STABILITY.get(m.group(index).lower(), m.group(index)) + (
            m.group(index + 1).lstrip(".-") if m.group(index + 1) else "")
    if m.group(index + 2):
        out += "-dev"
    return out


_SPECIAL = {"dev": 0, "alpha": 1, "a": 1, "beta": 2, "b": 2, "RC": 3, "rc": 3, "#": 4, "pl": 5, "p": 5}


def _php_canon(v: str) -> list[str]:
    """php_canonicalize_version: separators to '.', '.' between digit/non-digit."""
    out, prev = [], None
    for ch in v:
        if ch in "-_+":
            kind = "sep"
        elif ch.isdigit():
            kind = "d"
        else:
            kind = "a"
        if kind == "sep":
            if out and out[-1] != ".":
                out.append(".")
        else:
            if prev is not None and prev != kind and out and out[-1] != ".":
                out.append(".")
            out.append(ch)
        prev = kind if kind != "sep" else None
    return [p for p in "".join(out).split(".") if p != ""] if out else []


def _special(a: str, b: str) -> int:
    def form(s):
        for name, rank in _SPECIAL.items():  # PHP matches by prefix, in this order
            if s.startswith(name):
                return rank
        return -6
    fa, fb = form(a), form(b)
    return (fa > fb) - (fa < fb)


def php_version_compare(a: str, b: str) -> int:
    """PHP's version_compare(a, b) without operator: -1, 0, 1."""
    pa, pb = _php_canon(a), _php_canon(b)
    for x, y in zip(pa, pb):
        dx, dy = x.isdigit(), y.isdigit()
        if dx and dy:
            c = (int(x) > int(y)) - (int(x) < int(y))
        elif not dx and not dy:
            c = _special(x, y)
        elif dx:
            c = _special("#", y)
        else:
            c = _special(x, "#")
        if c:
            return c
    if len(pa) > len(pb):
        rest = pa[len(pb)]
        return 1 if rest.isdigit() else php_version_compare(".".join(pa[len(pb):]), "#")
    if len(pb) > len(pa):
        rest = pb[len(pa)]
        return -1 if rest.isdigit() else php_version_compare("#", ".".join(pb[len(pa):]))
    return 0


# -- npm (SemVer 2.0) -------------------------------------------------------------

_SEMVER = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                     r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][a-zA-Z0-9-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][a-zA-Z0-9-]*))*))?"
                     r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")


@lru_cache(maxsize=65536)
def semver_parse(version: str):
    m = _SEMVER.match(version.strip())
    if not m:
        return None
    pre = tuple(int(p) if p.isdigit() else p for p in m.group(4).split(".")) if m.group(4) else ()
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), pre


def _cmp_pre(a: tuple, b: tuple) -> int:
    if not a and not b:
        return 0
    if not a:
        return 1
    if not b:
        return -1
    for x, y in zip(a, b):
        if x == y:
            continue
        xi, yi = isinstance(x, int), isinstance(y, int)
        if xi and yi:
            return -1 if x < y else 1
        if xi:
            return -1
        if yi:
            return 1
        return -1 if x < y else 1
    return (len(a) > len(b)) - (len(a) < len(b))


def semver_compare(a: str, b: str) -> int | None:
    pa, pb = semver_parse(a), semver_parse(b)
    if pa is None or pb is None:
        return None
    c = (pa[:3] > pb[:3]) - (pa[:3] < pb[:3])
    return c or _cmp_pre(pa[3], pb[3])


# -- common -----------------------------------------------------------------------

def compare(ecosystem: str, a: str, b: str) -> int | None:
    """-1, 0, 1, or None if one side has no order in the ecosystem."""
    if ecosystem == "Packagist":
        na, nb = composer_normalize(a), composer_normalize(b)
        return None if na is None or nb is None else php_version_compare(na, nb)
    if ecosystem == "npm":
        return semver_compare(a, b)
    raise ValueError(f"unsupported ecosystem {ecosystem}")


def _bound(ecosystem: str, raw: str) -> str:
    """Packagist bounds as Composer reads the GHSA constraints they come
    from: '>= 4.0' and '< 4.0.2' are '>= 4.0.0.0-dev' and '< 4.0.2.0-dev'
    (VersionParser::parseConstraint), so pre-releases of the lower bound are
    affected and pre-releases of the fix are not. Bounds with a stability
    suffix stay as they are."""
    if ecosystem != "Packagist":
        return raw
    n = composer_normalize(raw)
    if n is None:
        return raw
    # Composer tests the lower-cased bound case-sensitively, so '-rc1' does not count as a suffix
    if not _CONSTRAINT_SUFFIX.search(raw.lower()) and not raw.startswith("dev-"):
        return n + "-dev"
    return n


def in_ranges(ecosystem: str, version: str, ranges: list) -> bool | None:
    """OSV range evaluation (ECOSYSTEM and SEMVER ranges; GIT ranges are
    skipped), plus COMPOSER ranges (a conjunction of Composer constraints,
    from FriendsOfPHP; one range per branch, the ranges are ORed). None if the version or a bound of a range that could match has
    no order in the ecosystem (cannot be evaluated).
    Packagist: bounds read as Composer does (_bound); last_affected is an
    inclusive upper bound and keeps its pre-releases."""
    if compare(ecosystem, version, version) is None:
        return None
    unknown = False
    for r in ranges:
        if r.get("type") == "COMPOSER" and ecosystem == "Packagist":
            hit = _composer_conjunction(version, r.get("constraints", []))
            if hit is None:
                unknown = True
            elif hit:
                return True
            continue
        if r.get("type") not in ("ECOSYSTEM", "SEMVER"):
            continue
        events = r.get("events", [])
        if any(compare(ecosystem, raw, raw) is None for e in events for raw in e.values() if raw != "0"):
            unknown = True  # a bound without order: this range cannot be evaluated
            continue
        affected = False
        for e in _sorted_events(ecosystem, events):
            (kind, raw), = e.items()
            if kind == "introduced":
                if raw == "0" or (_c := compare(ecosystem, version, _bound(ecosystem, raw))) is not None and _c >= 0:
                    affected = True
            elif kind == "fixed":
                if (c := compare(ecosystem, version, _bound(ecosystem, raw))) is not None and c >= 0:
                    affected = False
            elif kind == "last_affected":
                if (c := compare(ecosystem, version, raw)) is not None and c > 0:
                    affected = False
            elif kind == "limit":
                if (c := compare(ecosystem, version, _bound(ecosystem, raw))) is not None and c >= 0:
                    affected = False
        if affected:
            return True
    return None if unknown else False


_OPS = {"<": lambda c: c < 0, "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
        "==": lambda c: c == 0, "=": lambda c: c == 0, "!=": lambda c: c != 0}


def _composer_conjunction(version, constraints):
    """All of [[op, bound], ...] hold, as Composer's parseConstraint reads
    them ('<' and '>=' bounds without a stability suffix take '-dev').
    None if a bound has no order."""
    for op, raw in constraints:
        if op not in _OPS:
            return None
        n = composer_normalize(raw)
        if n is None:
            return None
        if op in ("<", ">=") and not _CONSTRAINT_SUFFIX.search(raw.lower()) and not raw.startswith("dev-"):
            n += "-dev"
        c = compare("Packagist", version, n)
        if c is None:
            return None
        if not _OPS[op](c):
            return False
    return True


def _sorted_events(ecosystem, events):
    import functools

    def key_cmp(x, y):
        (kx, vx), = x.items()
        (ky, vy), = y.items()
        if vx == "0" and kx == "introduced":
            return -1
        if vy == "0" and ky == "introduced":
            return 1
        return compare(ecosystem, vx, vy) or 0
    return sorted(events, key=functools.cmp_to_key(key_cmp))
