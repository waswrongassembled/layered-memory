#!/usr/bin/env python3
"""Domain 3 acceptance on a replayed database (roadmap M8, ADR-0026/0027).

Works on a copy (createdb -T) of the replayed database and drops it.

  wave         after each retraction: new claim versions per term (= per
               depth) from the replay CSV
  rerun        the replay made no model call; a rerun of the extraction
               makes none either (cache)
  gate         every `evidence_needed` item belongs to a finding that fell
               below two lineages (previous version had at least two)
  weakness1    proposals on finding.target with locators from real
               abstracts: two suitable works from two labs are accepted,
               one suitable and one real but unsuitable work are rejected
               (checker: rule over the cited work's paper.claim)
  weakness2    a new paper_claim version (other extractor) for one work:
               L0 unchanged, every new claim version depends on it
  weakness3    findings: lineage keys vs. author groups vs. independent
               evidence groups (schema/026)

Usage: python testbed/science/acceptance.py --source lm_science --csv testbed/results/science-run-...csv
       [--out testbed/results/science-acceptance.json]
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive as sd  # noqa: E402
import extract  # noqa: E402
from worker import Worker  # noqa: E402

COPY = "lm_sci_accept"
CHECKER = ("evidence_checker", "1")


def wave(csv_path):
    rows = list(csv.DictReader(open(csv_path)))
    ret = [r for r in rows if int(r["retractions"])]
    terms = ["paper.claim", "paper.cites", "finding.target", "paper.basis"]
    return {"steps_with_retractions": len(ret), "retractions": sum(int(r["retractions"]) for r in ret),
            "new_versions_per_term": {t: sum(int(r[f"v_{t}"]) for r in ret) for t in terms},
            "evidence_needed": sum(int(r["evidence_needed"]) for r in rows),
            "all_loss_free": all(r["loss_free"] == "True" for r in rows if r["checked"] == "True"),
            "all_grounded": all(r["provenance"] == "True" for r in rows),
            "model_calls_in_replay": sum(int(r["model_calls"]) for r in rows)}


def rerun():
    works = [json.loads(line) for line in open(extract.data() / "works.jsonl")]
    cache = extract.load_cache(sd.EXTRACTOR)
    missing = [w["id"] for w in works if w.get("abstract") and extract.cache_key(sd.EXTRACTOR, w) not in cache]
    return {"works_with_abstract": sum(1 for w in works if w.get("abstract")), "would_call": len(missing)}


def gate(cur):
    cur.execute("""select c.subject, (r.details->>'supporting_lineages')::int, (r.details->>'previous_lineages')::int
                     from review_items r join claims c on c.id = r.claim_id
                    where r.kind = 'evidence_needed' and c.term_id = 'finding.target'""")
    items = cur.fetchall()
    bad = [i for i in items if not (i[1] < 2 <= i[2])]
    return {"items": len(items), "not_a_drop": len(bad), "ok": not bad and bool(items)}


def _work_with_symbol(cur, symbol, role, exclude_labs=(), other=False):
    """A current work whose claim names (or, other=True, does not name) the symbol with the role."""
    cur.execute(f"""select c.subject, cv.id::text, o.id::text, o.lineage_key, o.payload->>'abstract'
                      from claims c join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested')
                      join observations o on o.term_id = 'paper.work' and o.kind = 'source'
                                         and o.payload->>'entity' = c.subject
                     where c.term_id = 'paper.claim' and {'not' if other else ''} (cv.value->'targets' @> %s::jsonb)
                       and observation_is_current(o.id) and not (o.lineage_key = any(%s))
                     order by c.subject limit 1""",
                (json.dumps([{"symbol": symbol, "role": role}]), list(exclude_labs)))
    return cur.fetchone()


def check_evidence(cur, symbol, role, ev):
    """Checker rule: the cited work's current paper.claim names the symbol with the role."""
    cur.execute("""select cv.value from observations o
                     join claims c on c.term_id = 'paper.claim' and c.subject = o.payload->>'entity'
                     join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested')
                    where o.id = %s""", (ev["id"],))
    row = cur.fetchone()
    ok = row is not None and {"symbol": symbol, "role": role} in row[0]["targets"]
    return "supports" if ok else "not_supports"


def weakness1(conn):
    with conn.cursor() as cur:
        cur.execute("insert into term_contracts (term_id, evidence_check) values ('finding.target', true) "
                    "on conflict (term_id) do update set evidence_check = true")
        cur.execute("""insert into derivers (name, version, kind) values (%s, %s, 'rule'), ('proposal_accept', '1', 'proposal')
                       on conflict do nothing""", CHECKER)
        cur.execute("select id from derivers where name = %s and version = %s", CHECKER)
        checker = cur.fetchone()[0]
        cur.execute("select id from derivers where name = 'proposal_accept'")
        acceptor = cur.fetchone()[0]
        cur.execute("insert into actors (id, kind, display_name) values "
                    "('00000000-0000-0000-0013-0000000000a1', 'model', 'acceptance-proposer') on conflict do nothing")
        cur.execute("""select c.subject, cv.value->>'role' from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'finding.target' and cv.status = 'active'
                          and (cv.value->>'lineages')::int >= 3 order by (cv.value->>'lineages')::int desc limit 1""")
        symbol, role = cur.fetchone()
        a = _work_with_symbol(cur, symbol, role)
        b = _work_with_symbol(cur, symbol, role, exclude_labs=[a[3]])
        unsuitable = _work_with_symbol(cur, symbol, role, exclude_labs=[a[3]], other=True)

        def ev(work):
            quote = " ".join((work[4] or "").split()[:8])
            return {"kind": "observation", "id": work[2], "role": "supports",
                    "locator": {"path": ["abstract"], "quote": quote}}

        results = {}
        for name, evidence in [("suitable", [ev(a), ev(b)]), ("unsuitable", [ev(a), ev(unsuitable)])]:
            cur.execute("""insert into proposals (scope_id, proposed_by, term_id, subject, value, evidence)
                           values (%s, '00000000-0000-0000-0013-0000000000a1', 'finding.target', %s, %s, %s)
                           returning id""", (sd.SCOPE_PUBLIC, symbol, json.dumps({"role": role}), json.dumps(evidence)))
            pid = cur.fetchone()[0]
            for i, e in enumerate(evidence):
                cur.execute("insert into evidence_verdicts values (%s, %s, %s, %s, '{}', now())",
                            (pid, i, checker, check_evidence(cur, symbol, role, e)))
            cur.execute("select evaluate_proposal(%s, %s)", (pid, acceptor))
            results[name] = cur.fetchone()[0]
        conn.rollback()  # proposals would replace the derived finding: measurement only
    return {"symbol": symbol, "role": role, **results,
            "ok": results == {"suitable": "accepted", "unsuitable": "rejected"}}


def weakness2(conn):
    other = extract.load_cache("sonnet")
    base = extract.load_cache(sd.EXTRACTOR)
    by_id_base = {r["id"]: r["extraction"] for r in base.values()}
    pick = next(r for r in sorted(other.values(), key=lambda r: r["id"])
                if r["extraction"] and by_id_base.get(r["id"])
                and set(t["symbol"] for t in sd.expand_targets(r["extraction"]["targets"]))
                != set(t["symbol"] for t in sd.expand_targets(by_id_base[r["id"]]["targets"])))
    wid = pick["id"]
    with conn.cursor() as cur:
        cur.execute("select count(*), max(recorded_at) from observations")
        n_obs, _ = cur.fetchone()
        cur.execute("select coalesce(max(recorded_at), now()) from claim_versions")
        floor = cur.fetchone()[0]
        cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref)
                       values ('paper_claim', '2', 'model', false, 'acceptance: extractor sonnet') returning id""")
        dv2 = cur.fetchone()[0]
        cur.execute("update derivers set status = 'retired' where name = 'paper_claim' and version = '1'")
        cur.execute("""select cv.id from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'paper.claim' and c.subject = %s and cv.status in ('active','contested')""",
                    (wid,))
        old_claim = cur.fetchone()[0]
        w = sd.work_obs(conn, wid)
        r = sd.compute_claim(sd.target("paper.claim", wid), w, pick["extraction"])
        cur.execute("select record_claim_version(%s, 'paper.claim', %s, '{}', %s, %s, 1, 'raw', %s)",
                    (sd.SCOPE_PUBLIC, wid, dv2, json.dumps(r.value), json.dumps(r.inputs)))
        new_claim = cur.fetchone()[0]
    conn.commit()
    Worker(conn, "accept-w2", derivers=sd).run_until_idle()
    with conn.cursor() as cur:
        cur.execute("select count(*) from observations")
        n_obs_after = cur.fetchone()[0]
        cur.execute("""select cv.id, c.term_id, c.subject from claim_versions cv join claims c on c.id = cv.claim_id
                        where cv.recorded_at > %s""", (floor,))
        new = cur.fetchall()
        cur.execute("""
            with recursive up(cv_id) as (
                select %s::uuid
              union
                select ci.claim_version_id from claim_inputs ci join up on ci.input_claim_version_id = up.cv_id)
            select cv_id from up""", (new_claim,))
        downstream = {row[0] for row in cur.fetchall()}
        # dependents of the old version: claims that lose the work (no edge to the new version)
        cur.execute("""
            with recursive up(cv_id) as (
                select %s::uuid
              union
                select ci.claim_version_id from claim_inputs ci join up on ci.input_claim_version_id = up.cv_id)
            select distinct cv.claim_id from up join claim_versions cv on cv.id = up.cv_id""", (old_claim,))
        old_claims = {row[0] for row in cur.fetchall()}
        cur.execute("select id, claim_id from claim_versions where recorded_at > %s", (floor,))
        claim_of = dict(cur.fetchall())
        cur.execute("""select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
                        where c.term_id = 'paper.claim' and cv.recorded_at > %s""", (floor,))
        claims_changed = cur.fetchone()[0]
    unrelated = [x for x in new if x[0] not in downstream and claim_of[x[0]] not in old_claims]
    return {"work": wid, "observations_before": n_obs, "observations_after": n_obs_after,
            "new_versions": len(new), "paper_claims_changed": claims_changed,
            "by_term": {t: sum(1 for x in new if x[1] == t) for t in sorted({x[1] for x in new})},
            "not_downstream": len(unrelated),
            "ok": n_obs == n_obs_after and claims_changed == 1 and not unrelated}


def weakness3(conn):
    with conn.cursor() as cur:
        cur.execute("""select c.subject, (cv.value->>'lineages')::int, (cv.value->>'author_groups')::int,
                              supporting_lineages(cv.id), independent_evidence_groups(cv.id)
                         from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'finding.target' and cv.status in ('active','contested')
                          and (cv.value->>'papers')::int >= 2""")
        rows = cur.fetchall()
    return {"findings_papers>=2": len(rows),
            "lineages_value_eq_core": sum(1 for r in rows if r[1] == r[3]),
            "author_groups_below_lineages": sum(1 for r in rows if r[2] < r[1]),
            "independent_groups_below_lineages": sum(1 for r in rows if r[4] < r[1]),
            "examples": [r for r in rows if r[2] < r[1]][:5]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", default="lm_science")
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    import psycopg
    subprocess.run(["dropdb", "--if-exists", COPY], check=True)
    subprocess.run(["createdb", "-T", args.source, COPY], check=True)
    out = {"wave": wave(args.csv), "rerun": rerun()}
    try:
        with psycopg.connect(f"dbname={COPY}") as conn:
            with conn.cursor() as cur:
                out["gate"] = gate(cur)
            out["weakness3"] = weakness3(conn)
            out["weakness1"] = weakness1(conn)
            out["weakness2"] = weakness2(conn)
    finally:
        subprocess.run(["dropdb", "--if-exists", COPY], check=True)
    out["ok"] = (out["wave"]["all_loss_free"] and out["wave"]["all_grounded"]
                 and out["wave"]["model_calls_in_replay"] == 0 and out["rerun"]["would_call"] == 0
                 and out["gate"]["ok"] and out["weakness1"]["ok"] and out["weakness2"]["ok"])
    text = json.dumps(out, indent=1, default=str)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
