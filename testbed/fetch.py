"""Testbed Phase 1: Revisionsgeschichte der Hauptstädte Europas von Wikidata holen.

Schritte (je als Unterbefehl, idempotent, alles gecacht):

  entities  Liste der Hauptstädte per SPARQL bestimmen und als
            testbed/entities.json einfrieren (nur beim ersten Lauf).
  survey    Revisionen im Zeitfenster zählen und Größe ohne Inhalt summieren
            (Hochrechnung vor dem eigentlichen Abruf).
  fetch     Revisionen mit Inhalt holen, nur die Aussagen der relevanten
            Eigenschaften behalten.
  stream    Aussagen je Revision gegen die vorige diffen, chronologischer
            Strom data/stream.jsonl.
  manifest  testbed/manifest.json schreiben (Zahlen, Hash des Stroms).
  all       alles nacheinander.

Datenschutz (ADR-0013): Es werden weder Benutzernamen noch
Bearbeitungskommentare abgerufen.

Umgebung:
  LM_CONTACT   Pflicht. Kontakt für den User-Agent (Wikimedia-Richtlinie).
  LM_DATA_DIR  Datenverzeichnis, Standard testbed/data. Liegt das Repo in
               einem synchronisierten Ordner, besser außerhalb ablegen.
  LM_OFFLINE   =1: nur Cache verwenden, keine Netzanfragen.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterator

import requests

HERE = Path(__file__).resolve().parent
ENTITIES_FILE = HERE / "entities.json"
MANIFEST_FILE = HERE / "manifest.json"

API = "https://www.wikidata.org/w/api.php"
SPARQL = "https://query.wikidata.org/sparql"

# P1082 Einwohnerzahl, P2046 Fläche, P17 Staat, P6 Regierungschef/Bürgermeister
# laut Testbed-Plan; P2044 Höhe zusätzlich für Störfall 4 (neue Eigenschaft).
PROPERTIES = ("P1082", "P2046", "P17", "P6", "P2044")
WINDOW_YEARS = 10
MIN_INTERVAL_S = 1.0  # höchstens eine Anfrage pro Sekunde
MAXLAG = 5

# Auswahlregel, im Manifest festgehalten: souveräne Staaten (P31 Q3624078)
# mit Kontinent Europa (P30 Q46) und ihre Hauptstadt (P36). Nur Hauptstadt-
# Aussagen ohne Endzeitpunkt (P582) und nicht mit Rang "deprecated".
# Aufgelöste Staaten (P576) sind ausgeschlossen.
ENTITY_QUERY = """
SELECT DISTINCT ?state ?capital WHERE {
  ?state wdt:P31 wd:Q3624078 ; wdt:P30 wd:Q46 ; p:P36 ?st .
  ?st ps:P36 ?capital ; wikibase:rank ?rank .
  FILTER(?rank != wikibase:DeprecatedRank)
  FILTER NOT EXISTS { ?state wdt:P576 ?dissolved }
  FILTER NOT EXISTS { ?st pq:P582 ?end }
}
ORDER BY ?state ?capital
"""
ENTITY_RULE = (
    "Souveräne Staaten (P31=Q3624078) mit Kontinent Europa (P30=Q46), "
    "ohne Auflösungsdatum (P576); "
    "deren Hauptstadt (P36) ohne Endzeitpunkt (P582), Rang nicht deprecated. "
    "Stand der Abfrage siehe frozen_at."
)


def data_dir() -> Path:
    return Path(os.environ.get("LM_DATA_DIR", HERE / "data")).expanduser()


def offline() -> bool:
    return os.environ.get("LM_OFFLINE") == "1"


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# HTTP mit Cache und Rate-Limit
# ---------------------------------------------------------------------------


class Client:
    def __init__(self) -> None:
        contact = os.environ.get("LM_CONTACT")
        if not contact and not offline():
            sys.exit("LM_CONTACT ist nicht gesetzt (Kontakt für den User-Agent).")
        self.session = requests.Session()
        self.session.headers["User-Agent"] = (
            f"layered-memory-testbed/0.1 (research prototype; {contact}) "
            f"python-requests/{requests.__version__}"
        )
        self.session.headers["Accept-Encoding"] = "gzip"
        self.cache = data_dir() / "cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self._last = 0.0
        self.requests = 0
        self.cache_hits = 0

    def _key(self, url: str, params: dict[str, Any]) -> Path:
        raw = url + "?" + json.dumps(params, sort_keys=True)
        h = hashlib.sha256(raw.encode()).hexdigest()
        return self.cache / h[:2] / f"{h}.json.gz"

    def get_json(self, url: str, params: dict[str, Any], *, reduce=None) -> dict:
        """GET mit Cache. reduce() verkleinert die Antwort vor dem Speichern."""
        path = self._key(url, params)
        if path.exists():
            self.cache_hits += 1
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        if offline():
            raise RuntimeError(f"LM_OFFLINE=1, aber nicht im Cache: {params}")
        data = self._fetch(url, params)
        if reduce is not None:
            data = reduce(data)
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        tmp.replace(path)
        return data

    def _fetch(self, url: str, params: dict[str, Any]) -> dict:
        backoff = 5.0
        for attempt in range(8):
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            try:
                r = self.session.get(url, params=params, timeout=120)
            except requests.RequestException as e:
                log(f"Netzfehler {e!r}, warte {backoff:.0f} s")
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                retry = float(r.headers.get("Retry-After", backoff))
                log(f"HTTP {r.status_code}, warte {retry:.0f} s")
                time.sleep(retry)
                backoff *= 2
                continue
            r.raise_for_status()
            data = r.json()
            err = data.get("error") if isinstance(data, dict) else None
            if err and err.get("code") == "maxlag":
                retry = float(r.headers.get("Retry-After", backoff))
                log(f"maxlag, warte {retry:.0f} s")
                time.sleep(retry)
                continue
            if err:
                raise RuntimeError(f"API-Fehler: {err}")
            return data
        raise RuntimeError(f"aufgegeben nach mehreren Versuchen: {params}")


# ---------------------------------------------------------------------------
# entities
# ---------------------------------------------------------------------------


def cmd_entities(client: Client) -> dict:
    if ENTITIES_FILE.exists():
        log(f"{ENTITIES_FILE.name} existiert, bleibt eingefroren")
        return json.loads(ENTITIES_FILE.read_text(encoding="utf-8"))
    if offline():
        sys.exit("entities.json fehlt und LM_OFFLINE=1")
    data = client._fetch(SPARQL, {"query": ENTITY_QUERY, "format": "json"})
    rows = []
    for b in data["results"]["bindings"]:
        rows.append(
            {
                "state": b["state"]["value"].rsplit("/", 1)[1],
                "capital": b["capital"]["value"].rsplit("/", 1)[1],
            }
        )
    frozen_at = dt.datetime.now(dt.UTC).replace(microsecond=0)
    window_end = frozen_at.replace(hour=0, minute=0, second=0)
    window_start = window_end.replace(year=window_end.year - WINDOW_YEARS)
    doc = {
        "rule": ENTITY_RULE,
        "sparql": ENTITY_QUERY.strip(),
        "frozen_at": frozen_at.isoformat().replace("+00:00", "Z"),
        "window": {
            "start": window_start.isoformat().replace("+00:00", "Z"),
            "end": window_end.isoformat().replace("+00:00", "Z"),
        },
        "properties": list(PROPERTIES),
        "pairs": rows,
        "capitals": sorted({r["capital"] for r in rows}, key=lambda q: int(q[1:])),
    }
    ENTITIES_FILE.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log(f"{len(rows)} Paare Staat/Hauptstadt, {len(doc['capitals'])} Hauptstädte eingefroren")
    return doc


def load_entities() -> dict:
    if not ENTITIES_FILE.exists():
        sys.exit("entities.json fehlt, zuerst 'entities' ausführen")
    return json.loads(ENTITIES_FILE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Revisionslisten
# ---------------------------------------------------------------------------


def iter_revision_pages(client: Client, qid: str, start: str, end: str, props: str,
                        limit: int, reduce=None) -> Iterator[dict]:
    """Revisionen eines Items im Fenster [start, end], älteste zuerst."""
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "maxlag": MAXLAG,
        "prop": "revisions",
        "titles": qid,
        "rvprop": props,
        "rvlimit": limit,
        "rvdir": "newer",
        "rvstart": start,
        "rvend": end,
    }
    if "content" in props:
        params["rvslots"] = "main"
    cont: dict[str, str] = {}
    while True:
        data = client.get_json(API, {**params, **cont}, reduce=reduce)
        pages = data.get("query", {}).get("pages", [])
        for page in pages:
            yield from page.get("revisions", [])
        if "continue" not in data:
            return
        cont = {k: v for k, v in data["continue"].items()}


def baseline_revision(client: Client, qid: str, before: str, props: str, reduce=None) -> dict | None:
    """Letzte Revision vor Fensterbeginn: Ausgangszustand für den Diff."""
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "maxlag": MAXLAG,
        "prop": "revisions",
        "titles": qid,
        "rvprop": props,
        "rvlimit": 1,
        "rvdir": "older",
        "rvstart": before,
    }
    if "content" in props:
        params["rvslots"] = "main"
    data = client.get_json(API, params, reduce=reduce)
    for page in data.get("query", {}).get("pages", []):
        revs = page.get("revisions", [])
        if revs:
            return revs[0]
    return None


def cmd_survey(client: Client) -> dict:
    ent = load_entities()
    start, end = ent["window"]["start"], ent["window"]["end"]
    out = {}
    for i, qid in enumerate(ent["capitals"], 1):
        revs = list(iter_revision_pages(client, qid, start, end, "ids|timestamp|size", 500))
        base = baseline_revision(client, qid, start, "ids|timestamp|size")
        sizes = [r.get("size", 0) for r in revs]
        out[qid] = {
            "revisions": len(revs),
            "bytes": sum(sizes) + (base or {}).get("size", 0),
            "max_size": max(sizes, default=0),
            "baseline": bool(base),
        }
        log(f"survey {i}/{len(ent['capitals'])} {qid}: {len(revs)} Revisionen, "
            f"{out[qid]['bytes'] / 1e6:.1f} MB Inhalt")
    total_revs = sum(v["revisions"] for v in out.values())
    total_bytes = sum(v["bytes"] for v in out.values())
    content_requests = sum(-(-v["revisions"] // 50) + 1 for v in out.values())
    summary = {
        "capitals": len(out),
        "revisions": total_revs,
        "content_bytes": total_bytes,
        "content_requests_min": content_requests,
        "per_entity": out,
    }
    path = data_dir() / "survey.json"
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(f"Summe: {total_revs} Revisionen, {total_bytes / 1e9:.2f} GB Rohinhalt, "
        f"mind. {content_requests} Anfragen mit Inhalt")
    return summary


# ---------------------------------------------------------------------------
# fetch: Inhalt holen, auf relevante Aussagen reduzieren
# ---------------------------------------------------------------------------


def extract_statements(content: str | None) -> dict[str, Any] | None:
    """Aussagen der relevanten Eigenschaften aus dem Item-JSON einer Revision.

    Gibt None zurück, wenn der Inhalt fehlt oder versteckt ist (z. B. gelöschte
    Revision). Behalten wird der Rohinhalt der Aussagen, unverändert.
    """
    if not content:
        return None
    try:
        item = json.loads(content)
    except json.JSONDecodeError:
        return None
    claims = item.get("claims") or item.get("statements") or {}
    if isinstance(claims, list):  # leeres Item wird als [] serialisiert
        claims = {}
    return {p: claims[p] for p in PROPERTIES if p in claims}


def reduce_content_page(data: dict) -> dict:
    """Antwort vor dem Cachen verkleinern: nur Revisions-IDs, Zeit, Aussagen."""
    for page in data.get("query", {}).get("pages", []):
        for rev in page.get("revisions", []):
            main = rev.pop("slots", {}).get("main", {})
            hidden = main.get("texthidden") or main.get("textmissing")
            rev["statements"] = None if hidden else extract_statements(main.get("content"))
            if hidden:
                rev["content_unavailable"] = True
    return data


def iter_content_revisions(client: Client, qid: str, ent: dict) -> Iterator[dict]:
    start, end = ent["window"]["start"], ent["window"]["end"]
    base = baseline_revision(client, qid, start, "ids|timestamp|content", reduce=reduce_content_page)
    if base:
        base["baseline"] = True
        yield base
    yield from iter_revision_pages(client, qid, start, end, "ids|timestamp|content", 50,
                                   reduce=reduce_content_page)


def cmd_fetch(client: Client) -> None:
    ent = load_entities()
    t0 = time.monotonic()
    for i, qid in enumerate(ent["capitals"], 1):
        n = sum(1 for _ in iter_content_revisions(client, qid, ent))
        log(f"fetch {i}/{len(ent['capitals'])} {qid}: {n} Revisionen "
            f"(Anfragen {client.requests}, Cache {client.cache_hits}, "
            f"{(time.monotonic() - t0) / 60:.1f} min)")


# ---------------------------------------------------------------------------
# stream: Diff je Aussage
# ---------------------------------------------------------------------------


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def statement_record(st: dict) -> dict:
    snak = st.get("mainsnak", {})
    return {
        "statement_id": st.get("id"),
        "property": snak.get("property"),
        "snaktype": snak.get("snaktype"),
        "value": snak.get("datavalue"),
        "rank": st.get("rank"),
        "qualifiers": st.get("qualifiers", {}),
        "references": st.get("references", []),
    }


def diff_revisions(entity: str, prev: dict[str, dict], rev: dict) -> tuple[list[dict], dict[str, dict]]:
    """Änderungen zwischen dem vorigen Stand und einer Revision.

    prev/next: statement_id -> statement_record. Revisionen ohne lesbaren
    Inhalt werden übersprungen (Stand bleibt).
    """
    if rev.get("statements") is None:
        return [], prev
    current: dict[str, dict] = {}
    for prop_statements in rev["statements"].values():
        for st in prop_statements:
            rec = statement_record(st)
            current[rec["statement_id"]] = rec
    changes = []
    meta = {
        "entity": entity,
        "rev_id": rev["revid"],
        "parent_rev_id": rev.get("parentid"),
        "timestamp": rev["timestamp"],
        "baseline": bool(rev.get("baseline")),
    }
    for sid, rec in current.items():
        old = prev.get(sid)
        if old is None:
            changes.append({**meta, "change": "added", **rec})
        elif canonical(old) != canonical(rec):
            changes.append({**meta, "change": "changed", **rec})
    for sid, old in prev.items():
        if sid not in current:
            changes.append({**meta, "change": "removed", **old})
    return changes, current


def cmd_stream(client: Client) -> dict:
    ent = load_entities()
    rows: list[dict] = []
    stats: dict[str, dict] = {}
    for qid in ent["capitals"]:
        prev: dict[str, dict] = {}
        n_rev = n_unavailable = 0
        for rev in iter_content_revisions(client, qid, ent):
            n_rev += 1
            if rev.get("statements") is None:
                n_unavailable += 1
            changes, prev = diff_revisions(qid, prev, rev)
            rows.extend(changes)
        stats[qid] = {"revisions": n_rev, "unavailable": n_unavailable}
    rows.sort(key=lambda r: (r["timestamp"], r["rev_id"], r["property"] or "", r["statement_id"] or ""))
    path = data_dir() / "stream.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(canonical(r) + "\n")
    log(f"{len(rows)} Änderungen in {path}")
    return {"rows": len(rows), "per_entity": stats}


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------


def dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def cmd_manifest(stream_stats: dict | None = None) -> dict:
    ent = load_entities()
    path = data_dir() / "stream.jsonl"
    h = hashlib.sha256()
    counts = {"added": 0, "changed": 0, "removed": 0}
    by_prop: dict[str, int] = {}
    baseline_rows = 0
    with path.open("rb") as f:
        for line in f:
            h.update(line)
            r = json.loads(line)
            counts[r["change"]] += 1
            by_prop[r["property"]] = by_prop.get(r["property"], 0) + 1
            baseline_rows += r["baseline"]
    survey = json.loads((data_dir() / "survey.json").read_text(encoding="utf-8"))
    manifest = {
        "entities_file": ENTITIES_FILE.name,
        "rule": ent["rule"],
        "frozen_at": ent["frozen_at"],
        "window": ent["window"],
        "properties": ent["properties"],
        "capitals": len(ent["capitals"]),
        "revisions_in_window": survey["revisions"],
        "raw_content_bytes_in_window": survey["content_bytes"],
        "stream": {
            "rows": sum(counts.values()),
            "baseline_rows": baseline_rows,
            "by_change": counts,
            "by_property": dict(sorted(by_prop.items())),
            "sha256": h.hexdigest(),
        },
        "disk_bytes": {
            "cache": dir_size(data_dir() / "cache"),
            "stream": path.stat().st_size,
        },
    }
    if stream_stats:
        manifest["unavailable_revisions"] = sum(v["unavailable"] for v in stream_stats["per_entity"].values())
    MANIFEST_FILE.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log(f"Manifest geschrieben: {manifest['stream']['rows']} Zeilen, sha256 {h.hexdigest()[:12]}…")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["entities", "survey", "fetch", "stream", "manifest", "all"])
    ap.add_argument("--only", help="nur diese Hauptstädte (QIDs, kommagetrennt), für Probeläufe")
    args = ap.parse_args()
    data_dir().mkdir(parents=True, exist_ok=True)
    client = Client()
    if args.only and args.command not in ("entities",):
        ent = load_entities()
        wanted = set(args.only.split(","))
        ent["capitals"] = [q for q in ent["capitals"] if q in wanted]
        globals()["load_entities"] = lambda: ent  # Probelauf: Auswahl einschränken
    if args.command in ("entities", "all"):
        cmd_entities(client)
    if args.command in ("survey", "all"):
        cmd_survey(client)
    if args.command in ("fetch", "all"):
        cmd_fetch(client)
    stats = None
    if args.command in ("stream", "all"):
        stats = cmd_stream(client)
    if args.command in ("manifest", "all"):
        cmd_manifest(stats)
    log(f"Netzanfragen {client.requests}, Cache-Treffer {client.cache_hits}")


if __name__ == "__main__":
    main()
