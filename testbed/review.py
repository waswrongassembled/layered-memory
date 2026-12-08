"""Review pipeline for proposals from models (roadmap M10, ADR-0030).

propose_claim / report_contradiction (mcp_core) store a proposal, then
`review(conn, proposal_id)`:
  1. if the term's contract sets `evidence_check` (schema/025), every
     registered checker for the term rates every evidence entry and writes
     its verdict to `evidence_verdicts`; the checker is a deriver of its
     own, never the proposing actor;
  2. evaluate_proposal (schema/027) decides: rejected, needs_review or
     accepted (contradictions always end in review).

Checkers only rate evidence the proposer can see and only read claims of
the proposal's scope and its ancestors (schema/029): a proposal must not
work as an oracle on other scopes. Checkers are rules over data already in
the pool. A term with
`evidence_check` but no registered checker gets no verdict, so its
proposals go to review ("evidence_unchecked") – never accepted unchecked.
"""

from __future__ import annotations

import uuid

ACCEPTOR = ("proposal_accept", "1")


def _deriver_id(cur, name, version, kind):
    cur.execute("""insert into derivers (name, version, kind) values (%s, %s, %s)
                   on conflict (name, version) do nothing""", (name, version, kind))
    cur.execute("select id from derivers where name = %s and version = %s", (name, version))
    return cur.fetchone()[0]


def _visible(cur, evidence, scope):
    """Is the cited observation or claim version in the scope or an ancestor?"""
    table = {"observation": "observations", "claim_version": "claim_versions"}.get(evidence.get("kind"))
    if table is None:
        return False
    try:
        ident = uuid.UUID(str(evidence.get("id")))
    except ValueError:
        return False
    cur.execute(f"""select exists (select 1 from {table} where id = %s
                                     and scope_id in (select scope_ancestors(%s)))""", (ident, scope))
    return cur.fetchone()[0]


def finding_target_checker(cur, proposal, evidence):
    """finding.target (domain 3): the cited work's current paper.claim names
    the proposal's target symbol with the proposed role. For a contradiction
    the role is the proposed alternative (value.value.role); without one, the
    work must name the symbol with a role other than the contradicted one."""
    if evidence.get("kind") != "observation":
        return "not_supports"
    value = proposal["value"] or {}
    role, other_than = value.get("role"), None
    if proposal["kind"] == "contradiction":
        role = (value.get("value") or {}).get("role")
        if role is None:
            cur.execute("select value->>'role' from claim_versions where id = %s", (proposal["target"],))
            other_than = (cur.fetchone() or [None])[0]
    cur.execute("""select cv.value from observations o
                     join claims c on c.term_id = 'paper.claim' and c.subject = o.payload->>'entity'
                     join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested')
                    where o.id = %s and o.term_id = 'paper.work'
                      and o.scope_id in (select scope_ancestors(%s))
                      and c.scope_id in (select scope_ancestors(%s))""",
                (evidence.get("id"), proposal["scope"], proposal["scope"]))
    row = cur.fetchone()
    targets = (row[0].get("targets") or []) if row else []
    if role is not None:
        ok = {"symbol": proposal["subject"], "role": role} in targets
    else:
        ok = other_than is not None and any(t.get("symbol") == proposal["subject"] and t.get("role") != other_than
                                            for t in targets)
    return "supports" if ok else "not_supports"


# term -> [(checker name, version, function)]
CHECKERS = {"finding.target": [("finding_target_check", "1", finding_target_checker)]}


def review(conn, proposal_id) -> dict:
    with conn.cursor() as cur:
        cur.execute("""select p.id, p.term_id, p.subject, p.value, p.evidence, p.kind, p.scope_id,
                              p.target_version_id, coalesce(tc.evidence_check, false)
                         from proposals p left join term_contracts tc on tc.term_id = p.term_id
                        where p.id = %s""", (proposal_id,))
        pid, term, subject, value, evidence, kind, scope, target, check = cur.fetchone()
        proposal = {"id": pid, "term": term, "subject": subject, "value": value, "kind": kind, "scope": scope,
                    "target": target}
        if check and all(_visible(cur, e, scope) for e in evidence or []):
            for name, version, fn in CHECKERS.get(term, []):
                checker = _deriver_id(cur, name, version, "rule")
                for i, e in enumerate(evidence or []):
                    cur.execute("""insert into evidence_verdicts (proposal_id, evidence_index, checker_id, verdict)
                                   values (%s, %s, %s, %s) on conflict do nothing""",
                                (pid, i, checker, fn(cur, proposal, e)))
        acceptor = _deriver_id(cur, *ACCEPTOR, "proposal")
        cur.execute("select evaluate_proposal(%s, %s)", (pid, acceptor))
        status = cur.fetchone()[0]
        cur.execute("""select check_results, resulting_claim_version_id from proposals where id = %s""", (pid,))
        checks, result = cur.fetchone()
    return {"proposal_id": str(pid), "status": status, "checks": checks,
            "claim_version_id": str(result) if result else None}
