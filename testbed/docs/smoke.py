#!/usr/bin/env python3
"""Document prototype end to end (ADR-0032): synthetic scan batch in a
project scope, worker, human corrections, undo, a late page and the
two-phase deletion of a page. No network.

Steps, each followed by the worker until idle:
  1. 17 pages (scenario.py): six edge cases grouped, uncertain documents in
     review, the blank page hidden, never deleted
  2. reviewer: join the attachment and the contract pages, move the
     reversed letter page -> those documents auto
  3. reviewer: split the contract, merge the two receipts; then undo both
     -> grouping identical to step 2 (no data lost)
  4. the missing page of letter B arrives late at the end of the batch;
     reviewer moves it into place -> letter B complete
  5. delete page 1 in two phases: request_erasure (retraction, regrouping:
     letter A now misses page 1, keeps its ID by the overlap rule), purge
     refused before the regrouping, allowed after it; older groupings that
     read page 1 lose their content
  6. a second batch cut into two windows (ADR-0033): the missing page of a
     letter in the first window arrives late and lands in the last window;
     the intake moves it into the first window (superseding page
     observation, same data key), the reviewer moves it into place -> the
     letter is complete, the last window no longer holds the page, the
     lineage retires the late page's document there
Every step: the claim equals a recomputation from current L0 (loss-free),
every region is in exactly one document or hidden, every input is current.
After every worker run the lineage table (ADR-0033) is brought up to date:
each document has one stable ID; the undo in step 3 restores the IDs of
step 2; letter A keeps its stable ID when its first page is deleted in step
5; another scope sees no lineage rows.

Creates and drops the database lm_docs_smoke.
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import lineage  # noqa: E402
import scenario as sc  # noqa: E402
from derivers import SCOPE_PUBLIC  # noqa: E402

DB = "lm_docs_smoke"
PY = sys.executable
NS = uuid.UUID("6f2c1c7e-0d5b-4f53-9a43-2f6f0f3d8a10")
ORG = str(uuid.uuid5(NS, "scope|org:demo"))
PROJECT = str(uuid.uuid5(NS, "scope|project:demo/archive"))
INTAKE = "00000000-0000-0000-0001-000000000031"
REVIEWER = "00000000-0000-0000-0001-000000000032"
WORKER = "00000000-0000-0000-0001-000000000003"


def run(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{cmd[1] if len(cmd) > 1 else cmd[0]} failed: {r.stderr[-2000:]}")
    return r


class Batch:
    def __init__(self, conn):
        self.conn = conn
        self.page_obs, self.page_key, self.n = {}, {}, 0

    def _insert(self, kind, term, payload, actor, lineage, key=None, supersedes=None):
        self.n += 1  # observed_at gives the order of corrections
        with self.conn.cursor() as cur:
            cur.execute("""insert into observations (scope_id, kind, term_id, payload, lineage_key, recorded_by,
                                                     observed_at, data_key_id, supersedes_observation_id)
                           values (%s, %s, %s, %s::jsonb, %s, %s,
                                   timestamptz '2026-01-01' + make_interval(secs => %s), %s, %s)
                           returning id::text""",
                        (PROJECT, kind, term, json.dumps(payload) if payload else None, lineage, actor, self.n,
                         key, supersedes))
            return cur.fetchone()[0]

    def add_page(self, p):
        with self.conn.cursor() as cur:  # one data key per page: deletion per page (ADR-0017)
            cur.execute("insert into data_keys (scope_id, key_ref) values (%s, %s) returning id::text",
                        (PROJECT, f"keystore:page:{p['entity']}"))
            key = cur.fetchone()[0]
        k = p["position"] if p["batch"] == sc.BATCH else p["entity"]
        self.page_key[k] = key
        self.page_obs[k] = self._insert("source", "doc.page", p, INTAKE, "scanner", key)

    def move_to_window(self, p, window):
        """Intake: the same page in another window (supersedes, same data key)."""
        k = p["entity"]
        self.page_obs[k] = self._insert("source", "doc.page", {**p, "window": window}, INTAKE, "scanner",
                                        self.page_key[k], supersedes=self.page_obs[k])

    def correct(self, op, region, after=None, batch=sc.BATCH, window=None):
        payload = {"entity": f"{batch}/c{self.n + 1}", "batch": batch, "op": op, "region": region}
        if after:
            payload["after"] = after
        if window:
            payload["window"] = window
        return self._insert("human_judgement", "doc.correction", payload, REVIEWER, "reviewer")

    def undo(self, correction_id):
        return self._insert("retraction", "doc.correction", None, REVIEWER, "reviewer", supersedes=correction_id)


def work(conn):
    run(PY, str(HERE.parent / "worker.py"), "--db", f"dbname={DB}", "--domain", "docs", "--until-idle")
    lineage.catch_up(conn)


def stable(conn, value):
    """{anchor id: stable id}; every document has exactly one live stable ID."""
    ids = lineage.ids_for(conn, PROJECT, sc.BATCH, value["documents"])
    assert None not in ids.values() and len(set(ids.values())) == len(ids), ids
    assert len(lineage.live(conn, PROJECT, sc.BATCH)) == len(ids)
    return ids


def grouping(conn):
    with conn.cursor() as cur:
        cur.execute("""select cv.value, cv.id::text from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'doc.grouping' and c.subject = %s and c.scope_id = %s
                          and cv.status = 'active'""", (sc.BATCH, PROJECT))
        rows = cur.fetchall()
    assert len(rows) == 1, rows
    return rows[0]


def windows(conn, batch):
    """{subject: {anchor id: document}} of the active groupings of a batch."""
    with conn.cursor() as cur:
        cur.execute("""select c.subject, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'doc.grouping' and c.subject like %s and cv.status = 'active'""",
                    (f"{batch}@%",))
        return {subj: {d["id"]: d for d in v["documents"]} for subj, v in cur.fetchall()}


def check(conn, step):
    value, version = grouping(conn)
    with conn.cursor() as cur:
        cur.execute("select set_config('app.scope', %s, false)", (PROJECT,))
        ref = derive.Grouping().derive(conn, derive.target("doc.grouping", sc.BATCH))
        cur.execute("select set_config('app.scope', '', false)")
        assert ref.value == value, f"step {step}: not loss-free"
        cur.execute("""select count(*) from claim_inputs where claim_version_id = %s
                        and not observation_is_current(input_observation_id)""", (version,))
        assert cur.fetchone()[0] == 0, f"step {step}: input not current"
        cur.execute("""select payload from observations o where term_id = 'doc.page' and kind = 'source'
                        and observation_is_current(o.id)""")
        want = sorted(derive.region_id(p["entity"], r["region"]) for (p,) in cur.fetchall() for r in p["regions"])
    seen = [x for d in value["documents"] for x in d["regions"]] + value["hidden"]
    assert sorted(seen) == want and len(seen) == len(set(seen)), f"step {step}: regions lost or doubled"
    return {d["id"]: d for d in value["documents"]}, value


def main():
    run("dropdb", "--if-exists", DB)
    run("createdb", DB)
    import psycopg
    conn = None
    try:
        for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql", HERE / "lineage.sql"]:
            run("psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, "-f", str(f))
        conn = psycopg.connect(f"dbname={DB}", autocommit=True)
        with conn.cursor() as cur:
            cur.execute("""insert into scopes (id, parent_id, kind, name) values
                           (%s, %s, 'org', 'org:demo'), (%s, %s, 'project', 'project:demo/archive')""",
                        (ORG, SCOPE_PUBLIC, PROJECT, ORG))
        b = Batch(conn)
        rid, doc_id = sc.rid, sc.doc_id

        # 1. intake
        for p in sc.pages():
            b.add_page(p)
        work(conn)
        docs, value = check(conn, 1)
        assert len(docs) == 9, sorted(docs)
        assert docs[doc_id(1)]["status"] == "review" and docs[doc_id(1)]["recurring"] == [rid(2), rid(4)]
        assert docs[doc_id(6)]["issues"] == ["missing page 2 of 3"] and docs[doc_id(6)]["status"] == "review"
        assert docs[doc_id(10)]["status"] == "review"
        assert {docs[doc_id(13)]["status"], docs[doc_id(14)]["status"]} == {"auto"}
        assert value["hidden"] == [rid(15)]
        step1 = value
        ids1 = stable(conn, value)

        # 2. reviewer fixes the uncertain documents
        b.correct("join", rid(5))
        b.correct("join", rid(11))
        b.correct("join", rid(12))
        b.correct("move", rid(16), rid(17))
        work(conn)
        docs, value = check(conn, 2)
        for d in (doc_id(1), doc_id(10), doc_id(16)):
            assert docs[d]["status"] == "auto", docs[d]
        assert docs[doc_id(16)]["regions"] == [rid(17), rid(16)]
        assert docs[doc_id(6)]["status"] == "review", "missing page must never become auto"
        step2 = value
        ids2 = stable(conn, value)
        assert ids2[doc_id(1)] == ids1[doc_id(1)] and ids2[doc_id(10)] == ids1[doc_id(10)]

        # 3. split and merge, then undo both
        split = b.correct("split_before", rid(12))
        merge = b.correct("join", rid(9, "r2"))
        work(conn)
        docs, _ = check(conn, 3)
        assert docs[doc_id(10)]["regions"] == [rid(10), rid(11)] and docs[doc_id(12)]["regions"] == [rid(12)]
        assert docs[doc_id(9, "r1")]["regions"] == [rid(9, "r1"), rid(9, "r2")]
        b.undo(split)
        b.undo(merge)
        work(conn)
        _, value = check(conn, 3)
        assert value == step2, "undo did not restore the grouping"
        assert value != step1
        assert stable(conn, value) == ids2, "undo did not restore the stable IDs"

        # 4. the missing page arrives late
        b.add_page(sc.late_page())
        work(conn)
        docs, _ = check(conn, 4)
        assert docs[doc_id(18)]["status"] == "review", docs[doc_id(18)]
        b.correct("move", rid(18), rid(6))
        work(conn)
        docs, value = check(conn, 4)
        assert docs[doc_id(6)]["regions"] == [rid(6), rid(18), rid(7), rid(8)], docs[doc_id(6)]
        assert docs[doc_id(6)]["issues"] == [] and docs[doc_id(6)]["status"] == "auto"
        before_delete = value
        ids4 = stable(conn, value)

        # 5. delete page 1: retract, regroup, then purge
        with conn.cursor() as cur:
            cur.execute("select request_erasure(%s, %s)", (b.page_key[1], REVIEWER))
            request = cur.fetchone()[0]
            try:
                cur.execute("select purge_erasure(%s)", (request,))
                raise AssertionError("purge before the regrouping")
            except psycopg.errors.RaiseException:
                pass
        work(conn)
        docs, value = check(conn, 5)
        a = docs[doc_id(3)]
        assert a["issues"] == ["missing page 1 of 2"] and a["status"] == "review", a
        assert rid(1) not in json.dumps(value)
        ids = derive.stable_ids(before_delete["documents"], value["documents"])
        assert ids[doc_id(3)]["id"] == doc_id(1), ids[doc_id(3)]
        ids5 = stable(conn, value)
        assert ids5[doc_id(3)] == ids4[doc_id(1)], "letter A lost its stable ID"
        with conn.cursor() as cur:
            cur.execute("select purge_erasure(%s)", (request,))
            purged = cur.fetchone()[0]
            cur.execute("""select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
                            where c.term_id = 'doc.grouping' and cv.value::text like %s""", (f"%{rid(1)}%",))
            left = cur.fetchone()[0]
        assert purged > 0 and left == 0, (purged, left)
        assert grouping(conn)[0] == value, "purge touched the current grouping"
        assert stable(conn, value) == ids5, "purge touched the lineage"
        with conn.cursor() as cur:
            cur.execute("select count(*) from doc_lineage")
            total = cur.fetchone()[0]
            cur.execute("set role lm_reader")
            cur.execute("select set_config('app.scope', %s, false)", (ORG,))
            cur.execute("select count(*) from doc_lineage")
            other = cur.fetchone()[0]
            cur.execute("select set_config('app.scope', %s, false)", (PROJECT,))
            cur.execute("select count(*) from doc_lineage_current")
            own = cur.fetchone()[0]
            cur.execute("reset role")
            try:
                cur.execute("update doc_lineage set event = 'retired'")
                raise AssertionError("lineage is not append-only")
            except psycopg.errors.RaiseException:
                pass
        assert total > 0 and other == 0 and own == len(ids5), (total, other, own)
        # 6. a late page moved into an earlier window
        b2 = "batch-2"
        pages2 = derive.assign_windows(sc.big_batch(34, batch=b2), 17)
        assert sorted({p["window"] for p in pages2}) == ["w0000", "w0001"]
        first, last = pages2[0]["window"], pages2[-1]["window"]
        for p in pages2:
            b.add_page(p)
        late = {**sc.page(35, sc.region("letter-b", page_no=2, page_total=3), batch=b2), "window": last}
        b.add_page(late)
        work(conn)
        r35, r6, r7, r8 = (sc.rid(n, batch=b2) for n in (35, 6, 7, 8))
        w = windows(conn, b2)
        assert w[f"{b2}@{last}"][f"doc:{r35}"]["status"] == "review"
        assert w[f"{b2}@{first}"][f"doc:{r6}"]["issues"] == ["missing page 2 of 3"]
        b.move_to_window(late, first)
        b.correct("move", r35, r6, batch=b2, window=first)
        work(conn)
        w = windows(conn, b2)
        letter = w[f"{b2}@{first}"][f"doc:{r6}"]
        assert letter["regions"] == [r6, r35, r7, r8] and letter["status"] == "auto", letter
        assert r35 not in json.dumps(w[f"{b2}@{last}"]), "page still in the last window"
        with conn.cursor() as cur:
            cur.execute("""select event from doc_lineage where subject = %s and %s = any(regions)""",
                        (f"{b2}@{last}", r35))
            assert [e for (e,) in cur.fetchall()] == ["new"]
            cur.execute("select count(*) from doc_lineage_current where subject = %s and %s = any(regions)",
                        (f"{b2}@{last}", r35))
            assert cur.fetchone()[0] == 0, "late page document not retired in the last window"

        print(json.dumps({"documents": len(docs), "review": sorted(d for d, x in docs.items() if x["status"] == "review"),
                          "purged_versions": purged, "lineage_rows": total}))
    finally:
        if conn is not None:
            conn.close()
        run("dropdb", "--if-exists", DB)
    print("docs smoke test passed")


if __name__ == "__main__":
    main()
