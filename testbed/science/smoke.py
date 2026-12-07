#!/usr/bin/env python3
"""Domain 3 end-to-end smoke test on synthetic data (no network, no model).

Works (lab = last author pseudonym; extractions pre-filled in the cache):
  W1 lab A 2011  SIRT1 protective
  W2 lab B 2012  SIRT1 protective, cites W1
  W3 lab A 2013  SIRT1 protective, shares an author with W1
  W4 lab C 2014  NLRP3 harmful
  W5 lab D 2014  NLRP3 harmful, cites W4 and W1
  W6 lab E 2014  SIRT1 harmful (contradicts from another lineage)
  W7 lab F 2014  no abstract (no claim)
Retractions: W2 in 2015, W4 in 2016.

Checks: every step loss-free with provenance; no model call; SIRT1 starts
with 3 papers, 2 lineages, 2 author groups and is contested by W6; after
the W2 retraction SIRT1 has one lineage and an `evidence_needed` item;
after W4 NLRP3 too; W5's basis counts W4 as a retracted citation.

Creates and drops the database lm_sci_smoke and a temporary data dir.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
DB = "lm_sci_smoke"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))


def work(wid, day, last, authors, refs=(), abstract=True):
    return {"id": wid, "doi": f"10.0/{wid.lower()}", "title": f"Title {wid}", "publication_date": day,
            "type": "article", "language": "en", "is_retracted": False, "topic": "T0",
            "abstract": f"Abstract of {wid}." if abstract else None, "references": list(refs),
            "first_author": authors[0], "last_author": last, "authors": sorted(set(authors) | {last})}


WORKS = [
    work("W1", "2011-03-01", "a_lab_a", ["a_x1"]),
    work("W2", "2012-05-01", "a_lab_b", ["a_x2"], ["W1"]),
    work("W3", "2013-02-01", "a_lab_a", ["a_x1", "a_x3"]),
    work("W4", "2014-01-10", "a_lab_c", ["a_x4"]),
    work("W5", "2014-06-01", "a_lab_d", ["a_x5"], ["W4", "W1"]),
    work("W6", "2014-07-01", "a_lab_e", ["a_x6"]),
    work("W7", "2014-08-01", "a_lab_f", ["a_x7"], ["W1"], abstract=False),
]
TARGETS = {"W1": [("SIRT1", "protective")], "W2": [("SIRT1", "protective")], "W3": [("SIRT1", "protective")],
           "W4": [("NLRP3", "harmful")], "W5": [("NLRP3", "harmful")], "W6": [("SIRT1", "harmful")]}
RETRACTIONS = [
    {"record_id": "1", "doi": "10.0/w2", "nature": "Retraction", "date": "2015-04-01",
     "original_date": "2012-05-01", "notice_doi": None, "reasons": ["Duplication of Image"], "work": "W2"},
    {"record_id": "2", "doi": "10.0/w4", "nature": "Retraction", "date": "2016-09-01",
     "original_date": "2014-01-10", "notice_doi": None, "reasons": ["Paper Mill"], "work": "W4"},
    {"record_id": "3", "doi": "10.0/w5", "nature": "Expression of concern", "date": "2016-10-01",
     "original_date": "2014-06-01", "notice_doi": None, "reasons": [], "work": "W5"},
]


def psql(*args):
    subprocess.run(["psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, *args], check=True, cwd=REPO,
                   stdout=subprocess.DEVNULL)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="lm-sci-smoke-"))
    os.environ["LM_DATA_DIR"] = str(tmp)
    import extract
    d = tmp / "science"
    d.mkdir(parents=True)
    with open(d / "works.jsonl", "w") as fh:
        for w in WORKS:
            fh.write(json.dumps(w) + "\n")
    with open(d / "retractions.jsonl", "w") as fh:
        for r in RETRACTIONS:
            fh.write(json.dumps(r) + "\n")
    for w in WORKS:
        if not w["abstract"]:
            continue
        ext = {"finding": f"Finding of {w['id']}", "study_type": "experimental", "system": "animal",
               "targets": [{"symbol": s, "role": r} for s, r in TARGETS[w["id"]]]}
        extract.append("haiku", {"key": extract.cache_key("haiku", w), "id": w["id"], "extractor": "haiku",
                                 "extraction": ext, "raw": None, "error": None})

    subprocess.run(["dropdb", "--if-exists", DB], check=True)
    subprocess.run(["createdb", DB], check=True)
    try:
        for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql"]:
            psql("-f", str(f))
        out = tmp / "run.csv"
        subprocess.run([sys.executable, str(HERE / "replay.py"), "--db", f"dbname={DB}", "--out", str(out)],
                       check=True, cwd=REPO, stdout=subprocess.DEVNULL, env={**os.environ})
        rows = list(csv.DictReader(out.open()))
        bad = [r for r in rows if r["loss_free"] != "True" or r["provenance"] != "True" or r["failed"] != "0"]
        assert not bad, f"steps not loss-free/grounded: {[(r['step'], r['to'], r['diffs']) for r in bad]}"
        assert sum(int(r["model_calls"]) for r in rows) == 0, "model was called"

        import psycopg
        with psycopg.connect(f"dbname={DB}") as conn, conn.cursor() as cur:
            def history(subject):
                cur.execute("""select cv.value, cv.status from claims c join claim_versions cv on cv.claim_id = c.id
                                where c.term_id = 'finding.target' and c.subject = %s order by cv.version""",
                            (subject,))
                return cur.fetchall()

            sirt1 = history("SIRT1")
            first_full = next(v for v, _ in sirt1 if v["papers"] == 3)
            assert first_full["lineages"] == 2 and first_full["author_groups"] == 2, first_full
            assert any(st == "contested" for _, st in sirt1), "W6 should contest SIRT1"
            final, status = sirt1[-1]
            assert (final["lineages"], final["papers"], final["works"]) == (1, 2, ["W1", "W3"]), final
            nlrp3_final = history("NLRP3")[-1][0]
            assert nlrp3_final["lineages"] == 1 and nlrp3_final["works"] == ["W5"], nlrp3_final
            cur.execute("""select c.subject from review_items r join claims c on c.id = r.claim_id
                            where r.kind = 'evidence_needed' and r.status = 'open' order by 1""")
            assert [r[0] for r in cur.fetchall()] == ["NLRP3", "SIRT1"], "evidence_needed items"
            cur.execute("""select cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.term_id = 'paper.basis' and c.subject = 'W5'
                              and cv.status in ('active','contested')""")
            basis = cur.fetchone()[0]
            assert basis["cited_retracted"] == 1 and basis["cited"] == 1, basis
            cur.execute("""select count(*) from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.term_id = 'paper.claim' and c.subject in ('W2','W4','W7')
                              and cv.status in ('active','contested')""")
            assert cur.fetchone()[0] == 0, "claims of retracted works or works without abstract"
            cur.execute("select distinct confidence_kind from claim_versions cv join claims c on c.id = cv.claim_id"
                        " where c.term_id = 'paper.claim'")
            assert [r[0] for r in cur.fetchall()] == ["raw"]
        print(json.dumps({"steps": len(rows), "ok": True}))
    finally:
        subprocess.run(["dropdb", "--if-exists", DB], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
