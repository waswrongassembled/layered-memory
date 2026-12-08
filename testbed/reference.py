"""Full recomputation from L0, without jobs, cascade or intermediate states.

Oracle for loss-freeness (testbed plan, phase 5): reads only the current
observations and computes all claims in layer order with the same pure
compute functions from derivers.py. Differences from the incremental state
point to errors in routing, invalidation, carry-forward or the worker, not
in the derivation rules themselves (the unit tests check those).

Only the domain's own terms are compared (TERMS), so the check also holds
in the shared pool database with other domains (ADR-0030).
"""

import json
from collections import defaultdict

import derivers as dv

TERMS = ("place.%",)  # term patterns of domain 1


def key(term, subject, conditions):
    return (term, subject, json.dumps(conditions or {}, sort_keys=True))


def canonical(value):
    return json.dumps(value, sort_keys=True)


def status_of(result):
    return "contested" if any(i["role"] == "contradicts" for i in result.inputs) else "active"


def compute_all(conn):
    """-> {(term, subject, conditions_json): (value_json, status)}"""
    with conn.cursor() as cur:
        cur.execute("""select id, term_id, payload->>'entity', conditions, lineage_key, observed_at, payload
                         from observations o
                        where kind = 'source' and term_id like any(%s) and observation_is_current(o.id)""",
                    (list(TERMS),))
        rows = cur.fetchall()
    groups = defaultdict(list)
    for oid, term, entity, conditions, lineage, observed_at, payload in rows:
        groups[key(term, entity, dv.claim_conditions(conditions))].append(
            {"id": str(oid), "lineage_key": lineage, "observed_at": observed_at.isoformat(), "payload": payload})

    out = {}
    claims = defaultdict(list)  # term -> [claim dict as in _claims()]
    for (term, subject, cond_json), obs in groups.items():
        conditions = json.loads(cond_json)
        r = dv.compute_current_value(dv.target(term, subject, conditions), obs)
        if r is None:
            continue
        out[(term, subject, cond_json)] = (canonical(r.value), status_of(r))
        claims[term].append({"id": f"{term}|{subject}|{cond_json}", "subject": subject,
                             "conditions": conditions, "value": r.value})

    def put(tgt, r):
        if r is not None:
            out[key(tgt.term, tgt.subject, tgt.conditions_dict)] = (canonical(r.value), status_of(r))
        return r

    by_subject = lambda term: _group(claims[term])  # noqa: E731
    pop, area = by_subject("place.population"), by_subject("place.area")

    for subject, pcs in pop.items():
        t = dv.target("place.population_series", subject)
        series = put(t, dv.compute_population_series(t, pcs))
        if series is not None:
            g = dv.target("place.population_growth", subject)
            put(g, dv.compute_growth_rate(g, {"id": "series", "value": series.value}))
    for subject in set(pop) | set(area):
        t = dv.target("place.population_density", subject)
        put(t, dv.compute_population_density(t, pop.get(subject, []), area.get(subject, [])))

    years = {dv.year_of(c["conditions"].get("point_in_time")) for c in claims["place.population"]}
    for y in sorted(y for y in years if y is not None and y >= dv.RANKING_FROM_YEAR):
        t = dv.target("place.population_ranking", dv.RANKING_SUBJECT, {"year": y})
        put(t, dv.compute_ranking(t, claims["place.population"]))
    return out


def _group(claims):
    g = defaultdict(list)
    for c in claims:
        g[c["subject"]].append(c)
    return g


def incremental_state(conn, terms=TERMS):
    """Current incremental state of the claims whose term matches `terms`."""
    with conn.cursor() as cur:
        cur.execute("""select c.term_id, c.subject, c.conditions, cv.value, cv.status
                         from claims c join claim_versions cv on cv.claim_id = c.id
                        where cv.status in ('active','contested','stale') and c.term_id like any(%s)""",
                    (list(terms),))
        return {key(t, s, c): (canonical(v), st) for t, s, c, v, st in cur.fetchall()}


def compare(conn):
    """-> (ok, up to 20 differences as text, number of differences)"""
    ref, inc = compute_all(conn), incremental_state(conn)
    diffs = []
    for k in sorted(set(ref) | set(inc)):
        if ref.get(k) != inc.get(k):
            diffs.append(f"{k}: incremental={inc.get(k)} recomputed={ref.get(k)}")
    return not diffs, diffs[:20], len(diffs)
