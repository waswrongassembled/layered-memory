#!/usr/bin/env python3
"""Domain 3 fetch: works from OpenAlex, retractions from Retraction Watch
(roadmap M8, ADR-0026).

Subcommands (idempotent, API responses cached reduced under $LM_DATA_DIR/cache):

  labs      lab-dense supplement for E4 (all works of the topic of the
            seeds' labs and of as many control labs), added to selection.json
  select    freeze the selection into testbed/science/selection.json
            (first run only): retracted works of the topic with a Retraction
            Watch record, the works of the topic that cite them, and a seeded
            random sample of other works of the topic as controls
  works     fetch the selected works (metadata, abstract, references,
            hashed author lineage) -> $LM_DATA_DIR/science/works.jsonl
  retractions  Retraction Watch records of the selected works
            -> $LM_DATA_DIR/science/retractions.jsonl
  all       select + labs + works + retractions

Privacy (ADR-0026): no author names are kept. Author ids are replaced by a
salted hash before anything is written to disk (cache included); the salt
comes from LM_LINEAGE_SALT and never enters the repository. From Retraction
Watch only record id, DOIs, dates, nature and reason are kept.

Environment: LM_CONTACT (User-Agent), LM_OPENALEX_KEY (API key, required
online), LM_LINEAGE_SALT (required), LM_DATA_DIR, LM_OFFLINE=1.
Data: OpenAlex, CC0. Retraction Watch database via Crossref.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import hmac
import json
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fetch  # noqa: E402  (Client with cache and User-Agent)

import requests  # noqa: E402

API = "https://api.openalex.org/works"
SELECTION_FILE = HERE / "selection.json"
TOPIC = "T11057"  # Cardiac Ischemia and Reperfusion (decided 2026-12-07)
SEED_YEARS = "2010-2023"
WORK_YEARS = "2010-2025"
N_CONTROLS = 480
SAMPLE_SEED = 42
# research output only: no retraction notices, errata, editorials, paratext
TYPES = "article|review|preprint|letter|conference-paper|conference-abstract|book-chapter|dissertation"
MIN_INTERVAL_S = 0.2  # at most five requests per second (limit with key: 30)
RW_CSV = "retraction-watch-data/retraction_watch.csv"
SELECT_FIELDS = ("id,doi,title,publication_date,type,language,is_retracted,primary_topic,"
                 "abstract_inverted_index,referenced_works,authorships")


def out_dir() -> Path:
    d = fetch.data_dir() / "science"
    d.mkdir(parents=True, exist_ok=True)
    return d


def short(openalex_id: str) -> str:
    return openalex_id.rsplit("/", 1)[-1]


def norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = doi.strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(p):
            d = d[len(p):]
    return d or None


class Client(fetch.Client):
    """fetch.Client for OpenAlex: API key added per request, never part of
    the cache key or of any log line."""

    def __init__(self):
        super().__init__()
        self.key = os.environ.get("LM_OPENALEX_KEY", "").strip()
        if not self.key and not fetch.offline():
            sys.exit("LM_OPENALEX_KEY is not set (free key from openalex.org/settings/api).")
        self.cost = 0.0

    def _fetch(self, url, params):
        backoff = 5.0
        for _ in range(8):
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            try:
                r = self.session.get(url, params={**params, "api_key": self.key}, timeout=120)
            except requests.RequestException as e:
                fetch.log(f"network error {type(e).__name__}, waiting {backoff:.0f} s")
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                retry = float(r.headers.get("Retry-After", backoff))
                fetch.log(f"HTTP {r.status_code}, waiting {retry:.0f} s")
                time.sleep(retry)
                backoff *= 2
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code} for {url} {sorted(params)}")
            data = r.json()
            self.cost += float((data.get("meta") or {}).get("cost_usd") or 0)
            return data
        raise RuntimeError(f"gave up: {url}")

    def pages(self, filt: str, select: str, reduce=None, **extra):
        """All results of a filter, cursor paging, 100 per page."""
        cursor = "*"
        while cursor:
            params = {"filter": filt, "select": select, "per_page": 100, "cursor": cursor, **extra}
            data = self.get_json(API, params, reduce=reduce)
            yield from data["results"]
            cursor = data["meta"].get("next_cursor")


# ---------------------------------------------------------------------------
# reduction (before caching): no names, author ids hashed
# ---------------------------------------------------------------------------

def salt() -> bytes:
    s = os.environ.get("LM_LINEAGE_SALT", "").strip()
    if not s:
        sys.exit("LM_LINEAGE_SALT is not set (secret, outside the repository).")
    return s.encode()


def pseudonym(author_id: str, key: bytes) -> str:
    return "a_" + hmac.new(key, short(author_id).encode(), hashlib.sha256).hexdigest()[:16]


def abstract(inverted: dict | None) -> str | None:
    if not inverted:
        return None
    pos = {}
    for word, idx in inverted.items():
        for i in idx:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def reduce_work(w: dict, key: bytes) -> dict:
    authors = [a for a in (w.get("authorships") or []) if (a.get("author") or {}).get("id")]
    first = next((a for a in authors if a.get("author_position") == "first"), authors[0] if authors else None)
    last = next((a for a in reversed(authors) if a.get("author_position") == "last"), authors[-1] if authors else None)
    topic = w.get("primary_topic") or {}
    return {
        "id": short(w["id"]),
        "doi": norm_doi(w.get("doi")),
        "title": w.get("title"),
        "publication_date": w.get("publication_date"),
        "type": w.get("type"),
        "language": w.get("language"),
        "is_retracted": bool(w.get("is_retracted")),
        "topic": short(topic["id"]) if topic.get("id") else None,
        "abstract": abstract(w.get("abstract_inverted_index")),
        "references": [short(r) for r in (w.get("referenced_works") or [])],
        "first_author": pseudonym(first["author"]["id"], key) if first else None,
        "last_author": pseudonym(last["author"]["id"], key) if last else None,
        "authors": sorted({pseudonym(a["author"]["id"], key) for a in authors}),
    }


def reduce_page(key: bytes):
    def red(data):
        return {"meta": {"next_cursor": data["meta"].get("next_cursor"), "count": data["meta"].get("count")},
                "results": [reduce_work(w, key) if "authorships" in w else
                            {"id": short(w["id"]), "doi": norm_doi(w.get("doi")),
                             "publication_date": w.get("publication_date")} for w in data["results"]]}
    return red


# ---------------------------------------------------------------------------
# Retraction Watch
# ---------------------------------------------------------------------------

def rw_date(s: str) -> str | None:
    """'6/2/2026 0:00' -> '2026-06-02'"""
    s = (s or "").split(" ")[0]
    try:
        return dt.datetime.strptime(s, "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def rw_records() -> dict[str, list[dict]]:
    """Retraction Watch rows by original DOI, reduced (no author, no
    institution, no title)."""
    path = out_dir() / RW_CSV
    if not path.exists():
        sys.exit(f"{path} missing: git clone https://gitlab.com/crossref/retraction-watch-data "
                 f"into {out_dir()}")
    out: dict[str, list[dict]] = {}
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh):
            doi = norm_doi(r.get("OriginalPaperDOI"))
            if not doi or doi == "unavailable":
                continue
            out.setdefault(doi, []).append({
                "record_id": r["Record ID"],
                "doi": doi,
                "nature": r["RetractionNature"],
                "date": rw_date(r["RetractionDate"]),
                "original_date": rw_date(r["OriginalPaperDate"]),
                "notice_doi": norm_doi(r.get("RetractionDOI")),
                "reasons": [x for x in (r.get("Reason") or "").split(";") if x],
            })
    return out


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_select(client) -> dict:
    if SELECTION_FILE.exists():
        fetch.log(f"{SELECTION_FILE.name} exists, stays frozen")
        return json.loads(SELECTION_FILE.read_text())
    rw = rw_records()
    light = "id,doi,publication_date"
    red = reduce_page(b"")
    retracted = list(client.pages(f"primary_topic.id:{TOPIC},is_retracted:true,publication_year:{SEED_YEARS},type:{TYPES}",
                                  light, reduce=red))
    seeds = sorted(w["id"] for w in retracted
                   if any(r["nature"] == "Retraction" and r["date"] for r in rw.get(w["doi"] or "", [])))
    citers: set[str] = set()
    for i in range(0, len(seeds), 50):
        chunk = "|".join(seeds[i:i + 50])
        for w in client.pages(f"cites:{chunk},primary_topic.id:{TOPIC},publication_year:{WORK_YEARS},"
                              f"has_abstract:true,type:{TYPES}", light, reduce=red):
            citers.add(w["id"])
    citers -= set(seeds)
    pool = client.get_json(API, {"filter": f"primary_topic.id:{TOPIC},is_retracted:false,"
                                           f"publication_year:{WORK_YEARS},has_abstract:true,type:{TYPES}",
                                 "select": light, "sample": 2 * N_CONTROLS, "seed": SAMPLE_SEED,
                                 "per_page": 2 * N_CONTROLS if 2 * N_CONTROLS <= 100 else 100},
                           reduce=red)
    pool_ids = [w["id"] for w in pool["results"] if w["id"] not in citers and w["id"] not in seeds]
    # sample above returns one page; draw more pages of the same seeded sample
    page = 2
    while len(pool_ids) < N_CONTROLS and page <= 10:
        more = client.get_json(API, {"filter": f"primary_topic.id:{TOPIC},is_retracted:false,"
                                               f"publication_year:{WORK_YEARS},has_abstract:true,type:{TYPES}",
                                     "select": light, "sample": 2 * N_CONTROLS, "seed": SAMPLE_SEED,
                                     "per_page": 100, "page": page}, reduce=red)
        pool_ids += [w["id"] for w in more["results"]
                     if w["id"] not in citers and w["id"] not in seeds and w["id"] not in pool_ids]
        page += 1
    controls = sorted(random.Random(SAMPLE_SEED).sample(sorted(pool_ids), min(N_CONTROLS, len(pool_ids))))
    doc = {
        "rule": (f"OpenAlex primary topic {TOPIC}, types {TYPES}. Seeds: retracted works published {SEED_YEARS} "
                 f"with a Retraction Watch record of nature 'Retraction' (matched by DOI). Citers: "
                 f"works of the topic published {WORK_YEARS} with an abstract that cite a seed. "
                 f"Controls: OpenAlex seeded sample (seed {SAMPLE_SEED}) of non-retracted works of "
                 f"the topic {WORK_YEARS} with an abstract, not seeds or citers, {N_CONTROLS} drawn."),
        "frozen_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "topic": TOPIC,
        "retracted_in_topic": len(retracted),
        "seeds": seeds,
        "citers": sorted(citers),
        "controls": controls,
    }
    SELECTION_FILE.write_text(json.dumps(doc, indent=1) + "\n")
    fetch.log(f"selection: {len(seeds)} seeds, {len(citers)} citers, {len(controls)} controls")
    return doc


def last_authors(client, ids) -> list[str]:
    """Raw OpenAlex ids of the last authors of the works. Not cached and
    never written anywhere: used only in memory to query the labs' works."""
    out = set()
    for i in range(0, len(ids), 100):
        data = client._fetch(API, {"filter": "openalex:" + "|".join(ids[i:i + 100]),
                                   "select": "id,authorships", "per_page": 100})
        for w in data["results"]:
            authors = [a for a in w.get("authorships") or [] if (a.get("author") or {}).get("id")]
            last = next((a for a in reversed(authors) if a.get("author_position") == "last"),
                        authors[-1] if authors else None)
            if last:
                out.add(short(last["author"]["id"]))
    return sorted(out)


def lab_works(client, labs) -> set[str]:
    light, red, out = "id,doi,publication_date", reduce_page(b""), set()
    for i in range(0, len(labs), 50):
        chunk = "|".join(labs[i:i + 50])
        for w in client.pages(f"authorships.author.id:{chunk},primary_topic.id:{TOPIC},"
                              f"publication_year:{WORK_YEARS},has_abstract:true,type:{TYPES}", light, reduce=red):
            out.add(w["id"])
    return out


def cmd_labs(client, sel) -> dict:
    """Lab-dense supplement for E4 (decided 2026-12-07): all works of the
    topic by the last authors of the seeds, and the same for as many
    control labs (last authors of controls, seeded sample)."""
    if "lab_works" in sel:
        fetch.log("lab supplement exists, stays frozen")
        return sel
    retracted_labs = last_authors(client, sel["seeds"])
    control_pool = sorted(set(last_authors(client, sel["controls"])) - set(retracted_labs))
    control_labs = sorted(random.Random(SAMPLE_SEED).sample(control_pool, min(len(retracted_labs), len(control_pool))))
    known = set(sel["seeds"]) | set(sel["citers"]) | set(sel["controls"])
    lw, cw = lab_works(client, retracted_labs), lab_works(client, control_labs)
    sel["labs_rule"] = (f"Lab-dense supplement for E4: works of topic {TOPIC}, {WORK_YEARS}, types {TYPES}, "
                        f"with an abstract, with any authorship by the last author of a seed "
                        f"({len(retracted_labs)} labs) or of a control lab ({len(control_labs)} labs, seeded "
                        f"sample of the controls' last authors without retracted labs). Author ids are not stored.")
    sel["labs_frozen_at"] = dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    sel["lab_works"] = sorted(lw - known)
    sel["control_lab_works"] = sorted(cw - known - lw)
    SELECTION_FILE.write_text(json.dumps(sel, indent=1) + "\n")
    fetch.log(f"labs: {len(lw)} works of retracted labs ({len(sel['lab_works'])} new), "
              f"{len(cw)} of control labs ({len(sel['control_lab_works'])} new)")
    return sel


def selected_ids(sel) -> list[str]:
    keys = ("seeds", "citers", "controls", "lab_works", "control_lab_works")
    return sorted(set().union(*(sel.get(k, []) for k in keys)))


def cmd_works(client, sel) -> list[dict]:
    key = salt()
    ids = selected_ids(sel)
    works = []
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        data = client.get_json(API, {"filter": "openalex:" + "|".join(chunk), "select": SELECT_FIELDS,
                                     "per_page": 100}, reduce=reduce_page(key))
        works += data["results"]
    missing = set(ids) - {w["id"] for w in works}
    if missing:
        fetch.log(f"{len(missing)} selected works not returned: {sorted(missing)[:5]}")
    works.sort(key=lambda w: (w["publication_date"] or "", w["id"]))
    with open(out_dir() / "works.jsonl", "w") as fh:
        for w in works:
            fh.write(json.dumps(w, ensure_ascii=False) + "\n")
    fetch.log(f"works: {len(works)}, with abstract {sum(1 for w in works if w['abstract'])}")
    return works


def cmd_retractions(sel, works) -> list[dict]:
    rw = rw_records()
    selected = {w["doi"]: w["id"] for w in works if w["doi"]}
    rows = []
    for doi, wid in selected.items():
        for r in rw.get(doi, []):
            rows.append({**r, "work": wid})
    rows.sort(key=lambda r: (r["date"] or "", r["record_id"]))
    with open(out_dir() / "retractions.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    seeds = set(sel["seeds"])
    fetch.log(f"retraction watch records: {len(rows)} "
              f"(seeds with retraction: {len({r['work'] for r in rows if r['nature'] == 'Retraction'} & seeds)}, "
              f"other selected works with a record: {len({r['work'] for r in rows} - seeds)})")
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["select", "labs", "works", "retractions", "all"])
    args = ap.parse_args(argv)
    client = Client()
    sel = cmd_select(client)
    if args.cmd in ("labs", "all"):
        sel = cmd_labs(client, sel)
    if args.cmd in ("works", "all"):
        works = cmd_works(client, sel)
    if args.cmd in ("retractions", "all"):
        if args.cmd == "retractions":
            works = [json.loads(line) for line in open(out_dir() / "works.jsonl")]
        cmd_retractions(sel, works)
    fetch.log(f"requests {client.requests}, cache hits {client.cache_hits}, cost ${client.cost:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
