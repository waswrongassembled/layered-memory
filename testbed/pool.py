"""Deriver module for the shared pool database (roadmap M10, ADR-0030).

Combines the deriver modules of all test domains behind the interface of
`derivers.py` (ALL, BY_NAME, BY_KEY, target, register, SCOPE_PUBLIC), so
one worker serves Wikidata, security, science and MemDerive in one
database. Deriver names are unique across the domains (checked on load).

The domain modules share file names (`derive.py`, `extract.py`), so each
is loaded under its own module name with its own directory first on the
import path; helper modules imported by name are dropped from
`sys.modules` between domains.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import derivers as _wikidata  # noqa: E402

SCOPE_PUBLIC = _wikidata.SCOPE_PUBLIC
target = _wikidata.target
_SHARED_NAMES = ("derive", "extract", "resolve", "harness", "versions", "osv")
DOMAIN_DIRS = {"security": HERE / "security", "science": HERE / "science", "memderive": HERE / "memderive",
               "deps": HERE / "deps"}


def _load(name: str, directory: Path):
    for n in _SHARED_NAMES:
        sys.modules.pop(n, None)
    sys.path.insert(0, str(directory))
    try:
        spec = importlib.util.spec_from_file_location(f"lm_{name}_derive", directory / "derive.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(directory))
        for n in _SHARED_NAMES:
            sys.modules.pop(n, None)
    return mod


MODULES = {"wikidata": _wikidata, **{n: _load(n, d) for n, d in DOMAIN_DIRS.items()}}

ALL = [d for m in MODULES.values() for d in m.ALL]
BY_NAME: dict = {}
BY_KEY: dict = {}
for _m in MODULES.values():
    for _name, _d in _m.BY_NAME.items():
        if _name in BY_NAME:
            raise ValueError(f"deriver name {_name} used by two domains")
        BY_NAME[_name] = _d
    BY_KEY.update(_m.BY_KEY)


def register(conn):
    for m in MODULES.values():
        m.register(conn)
