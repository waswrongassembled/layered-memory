#!/usr/bin/env python3
"""Testbed phase 4: worker. Route the outbox, claim jobs, run derivers.

One job = one transaction (claim_jobs with limit 1, compute, write,
complete_job). If the process dies mid-job, Postgres rolls everything back
and the job is free again; the lease only protects against hung workers in
other processes.

Per job:
  - Target job (invalidated): if the deriver may carry forward (ADR-0014)
    and can_carry_forward is true -> carry_forward_claim_version without
    computing. Otherwise recompute.
  - Input job (new event): the deriver determines the affected targets. If
    the trigger is an equivalent version (equivalent_to) there is nothing
    to do: whoever had the previous version as input is carried forward
    through invalidation; everyone else sees the same value as before.
  - Result equal to the current, non-stale version (value and input
    fingerprint) -> do not write.
  - No result -> retract the claim (retract_claim), if there is one.

Domains: --domain wikidata (testbed/derivers.py, default) or security
(testbed/security/derive.py, ADR-0023).

Usage:
  python testbed/worker.py [--db lm_testbed] [--domain wikidata] [--until-idle] [--max-jobs N]
"""

import argparse
import importlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as dv  # noqa: E402

DOMAINS = {"wikidata": "derivers", "security": "derive", "deps": "derive", "docs": "derive", "pool": "pool"}


def domain_module(name):
    """Deriver module of a test domain (same interface, see derivers.py);
    "pool" combines all domains for the shared database (ADR-0030)."""
    if name in ("security", "deps", "docs"):
        sys.path.insert(0, str(Path(__file__).resolve().parent / name))
    return importlib.import_module(DOMAINS[name])

POLL_SECONDS = 5
WORKER_ACTOR = "00000000-0000-0000-0001-000000000003"


def jsonb(v):
    from psycopg.types.json import Jsonb
    return Jsonb(v)


class Worker:
    def __init__(self, conn, worker_id="w1", lease="5 minutes", crash_in_job=None, derivers=None,
                 batch=None):
        self.conn = conn
        # Derivers read through a second connection as lm_reader with the job's
        # scope (row-level security, schema/029, ADR-0030): a derivation only
        # sees its scope and the scope's ancestors, never another tenant's data.
        import psycopg
        self.read_conn = psycopg.connect(conn.info.dsn, autocommit=True)
        with self.read_conn.cursor() as cur:
            cur.execute("set role lm_reader")
        self._read_scope = None
        self.dv = derivers or dv
        self.batch = batch  # weakness 8: up to N jobs of one depth per transaction, each target once
        self._single = 0  # after a failed batch: process this many jobs one by one
        self.crash_in_job = crash_in_job  # crash test: exit in the N-th job before commit
        self.worker_id = worker_id
        self.lease = lease
        self.stats = Counter()
        self.rolled_out = set()  # (deriver, target) per process: rollout computes each target once
        with conn.cursor() as cur:
            cur.execute("select id, name, version, early_cutoff, reads_provenance from derivers")
            self.derivers = {str(r[0]): {"name": r[1], "version": r[2], "early_cutoff": r[3],
                                         "reads_provenance": r[4]}
                             for r in cur.fetchall()}
        conn.commit()

    def close(self):
        if not self.read_conn.closed:
            self.read_conn.close()

    def __del__(self):
        try:
            self.close()
        except Exception:  # interpreter shutdown
            pass

    def use_scope(self, job_id=None, scope=None):
        """Point the deriver connection at the scope of a job."""
        if scope is None:
            with self.conn.cursor() as cur:
                cur.execute("select scope_id from jobs where id = %s", (job_id,))
                scope = str(cur.fetchone()[0])
        if scope != self._read_scope:
            with self.read_conn.cursor() as cur:
                cur.execute("select set_config('app.scope', %s, false)", (scope,))
            self._read_scope = scope
        return scope

    # -- loop ------------------------------------------------------------
    def route(self, limit=1000):
        with self.conn.cursor() as cur:
            cur.execute("select route_outbox(%s)", (limit,))
            n = cur.fetchone()[0]
        self.conn.commit()
        self.stats["routed"] += n
        return n

    def step(self):
        """Process one job. False if none was ready."""
        with self.conn.cursor() as cur:
            cur.execute("""select id, deriver_id, target_claim_id, trigger_ref, reason, depth
                             from claim_jobs(%s, 1, %s::interval)""", (self.worker_id, self.lease))
            row = cur.fetchone()
        if row is None:
            self.conn.rollback()
            return False
        job_id = row[0]
        try:
            self.process(*row)
            if self.crash_in_job is not None and self.stats["jobs"] + 1 >= self.crash_in_job:
                os._exit(4)  # written, not committed
            with self.conn.cursor() as cur:
                cur.execute("select complete_job(%s, %s)", (job_id, self.worker_id))
            self.conn.commit()
            self.stats["jobs"] += 1
        except Exception as exc:  # book the job as failed, keep working
            # The rollback also undoes the claim including attempts; claim it
            # again so the attempt counts and fail_job applies.
            self.conn.rollback()
            with self.conn.cursor() as cur:
                cur.execute("""update jobs set status = 'running', locked_by = %s,
                                      locked_until = now() + %s::interval, attempts = attempts + 1
                                where id = %s and status in ('queued','running')""",
                            (self.worker_id, self.lease, job_id))
                cur.execute("select fail_job(%s, %s, %s)", (job_id, self.worker_id, repr(exc)[:500]))
            self.conn.commit()
            self.stats["failed"] += 1
        return True

    def run_until_idle(self, max_jobs=None):
        while True:
            routed = self.route()
            worked = 0
            step = self.step_batch if self.batch else self.step
            while step():
                worked += 1
                if max_jobs is not None and self.stats["jobs"] >= max_jobs:
                    return self.stats
                if worked % 200 == 0:
                    self.route()
            if routed == 0 and worked == 0 and self.idle():
                self.release_if_settled()
                return self.stats

    def step_batch(self):
        """Batching (weakness 8): claim up to `batch` jobs of the lowest ready
        depth, collect their targets, compute each target once, write, and
        complete all jobs in one transaction. A failing batch is rolled back
        and its jobs are processed one by one (so fail_job applies per job)."""
        if self._single > 0:
            self._single -= 1
            return self.step()
        with self.conn.cursor() as cur:
            cur.execute("""select id, deriver_id, target_claim_id, trigger_ref, reason, depth
                             from claim_jobs(%s, %s, %s::interval)""", (self.worker_id, self.batch, self.lease))
            rows = cur.fetchall()
            if not rows:
                self.conn.rollback()
                return False
            depth = rows[0][5]
            keep = [r for r in rows if r[5] == depth]
            back = [r[0] for r in rows if r[5] != depth]
            if back:
                cur.execute("""update jobs set status = 'queued', locked_by = null, locked_until = null,
                                      attempts = attempts - 1 where id = any(%s)""", (back,))
        try:
            todo = {}  # (deriver id, target) -> (deriver, trigger)
            for job_id, deriver_id, target_claim, trigger_ref, reason, _ in keep:
                self.use_scope(job_id)
                if reason == "rollout":
                    self.process(job_id, deriver_id, target_claim, trigger_ref, reason, depth)
                    continue
                for tgt, deriver in self.job_targets(deriver_id, target_claim, trigger_ref):
                    key = (str(deriver_id), tgt, self._read_scope)
                    if key in todo:
                        self.stats["batched_duplicate"] += 1
                    else:
                        todo[key] = (deriver, trigger_ref)
            for (deriver_id, tgt, scope), (deriver, trigger_ref) in todo.items():
                self.use_scope(scope=scope)
                self.derive_and_write(deriver, deriver_id, tgt, trigger_ref)
            with self.conn.cursor() as cur:
                for r in keep:
                    cur.execute("select complete_job(%s, %s)", (r[0], self.worker_id))
            self.conn.commit()
            self.stats["jobs"] += len(keep)
            self.stats["batches"] += 1
        except Exception:
            self.conn.rollback()
            self.stats["batch_fallback"] += 1
            self._single = len(keep)
        return True

    def job_targets(self, deriver_id, target_claim, trigger_ref):
        """Targets of a non-rollout job, as process() would compute them;
        target jobs that can be carried forward are carried forward here."""
        meta = self.derivers[str(deriver_id)]
        deriver = self.dv.BY_KEY.get((meta["name"], meta["version"])) or self.dv.BY_NAME[meta["name"]]
        cur = self.conn.cursor()
        if target_claim is not None:
            cur.execute("select term_id, subject, conditions from claims where id = %s", (target_claim,))
            term, subject, conditions = cur.fetchone()
            if meta["early_cutoff"] and not meta["reads_provenance"]:
                cur.execute("select can_carry_forward(%s)", (target_claim,))
                if cur.fetchone()[0]:
                    cur.execute("select carry_forward_claim_version(%s)", (target_claim,))
                    self.stats["carried_forward"] += 1
                    return []
            return [(self.dv.target(term, subject, conditions), deriver)]
        kind = self.ref_kind(trigger_ref)
        if kind == "claim_version":
            cur.execute("select equivalent_to from claim_versions where id = %s", (trigger_ref,))
            if cur.fetchone()[0] is not None:
                self.stats["skipped_equivalent_trigger"] += 1
                return []
        return [(t, deriver) for t in deriver.targets(self.read_conn, kind, trigger_ref)]

    def run_forever(self):
        """LISTEN outbox as wake-up call, polling every 5 s as fallback."""
        with self.conn.cursor() as cur:
            cur.execute("listen outbox")
        self.conn.commit()
        while True:
            self.run_until_idle()
            for _ in self.conn.notifies(timeout=POLL_SECONDS, stop_after=1):
                pass

    def release_if_settled(self):
        """Idle: release as the last consistent state for readers (ADR-0019)."""
        with self.conn.cursor() as cur:
            cur.execute("select release_if_settled(%s, %s)", (self.dv.SCOPE_PUBLIC, WORKER_ACTOR))
            rel = cur.fetchone()[0]
        self.conn.commit()
        if rel is not None:
            self.stats["releases"] += 1
        return rel

    def idle(self):
        with self.conn.cursor() as cur:
            cur.execute("""select (select count(*) from outbox_events where processed_at is null)
                                + (select count(*) from jobs where status in ('queued','running'))""")
            n = cur.fetchone()[0]
        self.conn.commit()
        return n == 0

    # -- one job ---------------------------------------------------------
    def process(self, job_id, deriver_id, target_claim, trigger_ref, reason, depth):
        self.use_scope(job_id)
        if reason == "rollout":
            # Existing data: the trigger can be a carried-forward version,
            # the equivalence check does not apply here (#22)
            meta = self.derivers[str(deriver_id)]
            deriver = self.dv.BY_KEY.get((meta["name"], meta["version"])) or self.dv.BY_NAME[meta["name"]]
            for tgt in deriver.targets(self.read_conn, self.ref_kind(trigger_ref), trigger_ref):
                key = (str(deriver_id), tgt)
                if key in self.rolled_out:
                    self.stats["rollout_duplicate"] += 1
                    continue
                self.rolled_out.add(key)
                self.derive_and_write(deriver, deriver_id, tgt, trigger_ref)
            return
        for tgt, deriver in self.job_targets(deriver_id, target_claim, trigger_ref):
            self.derive_and_write(deriver, deriver_id, tgt, trigger_ref)

    def ref_kind(self, ref):
        with self.conn.cursor() as cur:
            cur.execute("select exists (select 1 from observations where id = %s)", (ref,))
            return "observation" if cur.fetchone()[0] else "claim_version"

    def current_version(self, tgt, scope):
        """Current version of the target in the given scope."""
        with self.conn.cursor() as cur:
            cur.execute("""select c.id, cv.id, cv.status, cv.value, dr.input_fingerprint, dr.deriver_id
                             from claims c
                             join claim_versions cv on cv.claim_id = c.id
                                  and cv.status in ('active','stale','contested')
                             join derivation_runs dr on dr.id = cv.derivation_run_id
                            where c.scope_id = %s and c.term_id = %s and c.subject = %s
                              and c.conditions = %s::jsonb""",
                        (scope, tgt.term, tgt.subject, json.dumps(tgt.conditions_dict)))
            return cur.fetchone()

    def claim_scope(self, inputs):
        """A derived claim lives in the deepest scope of its inputs (schema/027):
        public inputs give a public claim, agent memory stays in its project.
        Inputs are read under the job's scope, so this scope lies on the job
        scope's path to the root; without inputs: the job's scope."""
        with self.conn.cursor() as cur:
            cur.execute("select input_scope(%s)", (jsonb(inputs),))
            return str(cur.fetchone()[0] or self._read_scope)

    def derive_and_write(self, deriver, deriver_id, tgt, trigger_ref):
        result = deriver.derive(self.read_conn, tgt)
        self.stats["computed"] += 1
        # no result: retract only in the job's own scope, never across scopes
        scope = self.claim_scope(result.inputs) if result is not None else self._read_scope
        current = self.current_version(tgt, scope)
        cur = self.conn.cursor()

        if result is None:
            if current is None:
                self.stats["nothing"] += 1
                return
            cur.execute("select retract_claim(%s, %s, %s)",
                        (current[0], deriver_id, jsonb(self.retraction_reasons(current[1], trigger_ref))))
            self.stats["retracted"] += 1
            return

        if current is not None and current[2] != "stale" and str(current[5]) == str(deriver_id):
            # same deriver, same inputs, same value -> write nothing. A different
            # deriver (after promote_deriver) writes anew so that provenance
            # names the right deriver.
            cur.execute("select input_fingerprint(%s)", (jsonb(result.inputs),))
            if cur.fetchone()[0] == current[4] and current[3] == result.value:
                self.stats["unchanged"] += 1
                return

        # model derivers report raw confidence (ADR-0026); all others are deterministic
        cur.execute("select record_claim_version(%s, %s, %s, %s, %s, %s, 1, %s, %s)",
                    (scope, tgt.term, tgt.subject, jsonb(tgt.conditions_dict), deriver_id,
                     jsonb(result.value), getattr(deriver, "confidence_kind", "deterministic"),
                     jsonb(result.inputs)))
        self.stats["written"] += 1

    def retraction_reasons(self, old_version, trigger_ref):
        """Reasons for a retraction: successors of the previous inputs
        (superseding observations, no longer current claim versions),
        otherwise the job's trigger."""
        with self.conn.cursor() as cur:
            cur.execute("""
                select 'observation', x.id from claim_inputs ci
                  join observations x on x.supersedes_observation_id = ci.input_observation_id
                 where ci.claim_version_id = %(v)s
                union
                select 'claim_version', nxt.id from claim_inputs ci
                  join claim_versions old on old.id = ci.input_claim_version_id
                  join lateral (select id from claim_versions n where n.claim_id = old.claim_id
                                 order by version desc limit 1) nxt on nxt.id <> old.id
                 where ci.claim_version_id = %(v)s""", {"v": old_version})
            reasons = [{"kind": k, "id": str(i), "role": "derived_from"} for k, i in cur.fetchall()]
        if not reasons and trigger_ref is not None:
            reasons = [{"kind": self.ref_kind(trigger_ref), "id": str(trigger_ref), "role": "derived_from"}]
        return reasons


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    ap.add_argument("--worker-id", default=f"w-{os.getpid()}")
    ap.add_argument("--lease", default="5 minutes")
    ap.add_argument("--domain", choices=sorted(DOMAINS), default="wikidata")
    ap.add_argument("--batch", type=int, default=None, help="batching: up to N jobs of one depth at once")
    ap.add_argument("--until-idle", action="store_true", help="stop as soon as nothing is open")
    ap.add_argument("--max-jobs", type=int, default=None, help="exit hard after N jobs (crash test)")
    ap.add_argument("--crash-in-job", type=int, default=None,
                    help="exit in the N-th job after writing, before commit (crash test)")
    args = ap.parse_args(argv)

    import psycopg

    with psycopg.connect(args.db) as conn:
        mod = domain_module(args.domain)
        mod.register(conn)
        conn.commit()
        w = Worker(conn, args.worker_id, args.lease, args.crash_in_job, mod, args.batch)
        t0 = time.monotonic()
        if args.until_idle or args.max_jobs or args.crash_in_job:
            w.run_until_idle(args.max_jobs)
        else:
            w.run_forever()
        dt = time.monotonic() - t0
        print(json.dumps({"seconds": round(dt, 2), **w.stats}, sort_keys=True))
        if args.max_jobs is not None and w.stats["jobs"] >= args.max_jobs:
            os._exit(3)  # simulate a crash: no clean close
    return 0


if __name__ == "__main__":
    sys.exit(main())
