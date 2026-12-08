"""Core of the MCP server (roadmap M4, completed in M10), testable without a
transport.

Two connections per session:
  reader  SET ROLE lm_reader + app.scope of the session → row-level security
          applies, models only see their scope and its ancestors (ADR-0008).
  writer  owner connection, only for authentication, the read-set log,
          episodes and proposals (weakness 6). No tool writes a claim
          directly; proposals go through the review pipeline (review.py).

Scope and actor come from an access token (Session.from_token, schema/027,
ADR-0030), never from a tool parameter. The plain constructor is for trusted
in-process callers (acceptance scripts).

Tools per docs/mcp-interface.md: query_claims, get_provenance, get_history,
get_observations, list_terms, recall, answer, list_rules, wave_status,
propose_claim, report_contradiction, get_proposal, record_episode,
record_observation, list_affected_episodes.
"""

import datetime as _dt
import decimal
import json
import math
import re
import sys
import uuid
from collections import Counter

CURRENT = ("active", "contested")
FTS = "jsonb_to_tsvector('english'::regconfig, {col}, '[\"string\",\"numeric\"]')"
MAX_GROUP_OBSERVATIONS = 200
RECALL_CANDIDATES = 200  # within='visible': best full-text candidates (ts_rank_cd), reranked with BM25
_TOKEN = re.compile(r"[a-z0-9]+")
_RENDERERS = None


def bm25_scores(documents, query, k1=1.5, b=0.75):
    """BM25 as the E5 baseline (testbed/memderive/harness.py, DerivEval retrieval)."""
    docs = [_TOKEN.findall(d.lower()) for d in documents]
    if not docs:
        return []
    avg = sum(map(len, docs)) / len(docs)
    df = Counter(t for d in docs for t in set(d))
    idf = {t: math.log(1 + (len(docs) - f + 0.5) / (f + 0.5)) for t, f in df.items()}
    q = _TOKEN.findall(query.lower())
    out = []
    for d in docs:
        freq = Counter(d)
        out.append(sum(idf.get(t, 0.0) * freq[t] * (k1 + 1) / (freq[t] + k1 * (1 - b + b * len(d) / max(avg, 1)))
                       for t in q if freq.get(t)))
    return out


def recall_renderers():
    """term -> text function from the domain modules (RECALL_TEXT), loaded once
    through pool.py; the caller's modules of the same names stay in place."""
    global _RENDERERS
    if _RENDERERS is None:
        saved = {n: sys.modules.get(n) for n in ("derive", "extract", "resolve", "harness", "derivers")}
        try:
            import pool
        finally:
            for n, m in saved.items():
                if m is not None:
                    sys.modules[n] = m
        _RENDERERS = {}
        for m in pool.MODULES.values():
            _RENDERERS.update(getattr(m, "RECALL_TEXT", {}))
    return _RENDERERS


_INGEST = None


def ingest_functions():
    """term -> ingest function from the domain modules (INGEST), via pool.py."""
    global _INGEST
    if _INGEST is None:
        recall_renderers()  # loads pool once, keeping the caller's modules
        import pool
        _INGEST = {}
        for m in pool.MODULES.values():
            _INGEST.update(getattr(m, "INGEST", {}))
    return _INGEST


def _flat_text(values):
    """Default document text: all string and number leaves of JSON values."""
    out = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
            out.append(str(v))
    walk(values)
    return " ".join(out)


def _instant(ts):
    if ts is None:
        return None
    d = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)
# domain 1 testbed project scope and agent (testbed/ontology.sql), used by acceptance scripts
PROJECT_SCOPE = "00000000-0000-0000-0000-0000000000c3"
AGENT_ACTOR = "00000000-0000-0000-0001-000000000002"


def to_json(v):
    """Database values to JSON-compatible values."""
    if isinstance(v, dict):
        return {k: to_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [to_json(x) for x in v]
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    return v


def authenticate(dsn, token):
    """(actor_id, scope_id) for a valid token, else PermissionError."""
    return authenticate_full(dsn, token)[:2]


def authenticate_full(dsn, token):
    """(actor_id, scope_id, capabilities) for a valid token (schema/031)."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("select actor_id, scope_id, capabilities from authenticate_token(%s)", (token,))
        row = cur.fetchone()
    if row is None:
        raise PermissionError("invalid, expired or revoked token")
    return str(row[0]), str(row[1]), list(row[2] or [])


class Session:
    def __init__(self, dsn, scope_id, actor_id, capabilities=()):
        import psycopg

        self.capabilities = set(capabilities)
        self.scope_id = str(scope_id)
        self.actor_id = str(actor_id)
        self.reader = psycopg.connect(dsn, autocommit=True)
        with self.reader.cursor() as cur:
            cur.execute("set role lm_reader")
            cur.execute("select set_config('app.scope', %s, false)", (self.scope_id,))
        self.writer = psycopg.connect(dsn, autocommit=True)
        with self.writer.cursor() as cur:
            cur.execute("select kind, name from scopes where id = %s", (self.scope_id,))
            row = cur.fetchone()
            if row is None:
                raise ValueError(f"unknown scope {scope_id}")
            self.scope_kind, self.scope_name = row
            cur.execute("insert into mcp_sessions (scope_id, actor_id) values (%s, %s) returning id",
                        (self.scope_id, self.actor_id))
            self.id = str(cur.fetchone()[0])

    @classmethod
    def from_token(cls, dsn, token):
        actor, scope, capabilities = authenticate_full(dsn, token)
        return cls(dsn, scope, actor, capabilities)

    def close(self):
        self.reader.close()
        self.writer.close()

    # -- helpers ---------------------------------------------------------------
    def _read(self, sql, args=()):
        with self.reader.cursor() as cur:
            cur.execute(sql, args)
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def _log_reads(self, version_ids):
        ids = sorted({str(v) for v in version_ids if v})
        if not ids:
            return
        with self.writer.cursor() as cur:
            cur.executemany("""insert into session_reads (session_id, claim_version_id) values (%s, %s)
                               on conflict do nothing""", [(self.id, v) for v in ids])

    def whoami(self):
        return self._read("select current_user as role, current_setting('app.scope') as scope")[0]

    # -- reading -----------------------------------------------------------------
    def list_terms(self, prefix=None):
        sql = "select id, parent_id, label, unit from terms"
        args = ()
        if prefix:
            sql += " where id = %s or id like %s"
            args = (prefix, prefix + ".%")
        return to_json(self._read(sql + " order by id", args))

    def wave_status(self):
        return self._read("select wave_status() as ws")[0]["ws"]

    def _release_for(self, consistency):
        """Release to read from, or None (= current state). ADR-0019: auto
        reads from the last automatic release while a wave is running."""
        if consistency not in ("auto", "live", "release"):
            raise ValueError(f"consistency must be auto|live|release, not {consistency}")
        if consistency == "live":
            return None
        if consistency == "auto" and not self.wave_status()["wave_open"]:
            return None
        rows = self._read("""select id, label, created_at from releases where label like %s
                              order by created_at desc limit 1""", ("auto:%",))
        return rows[0] if rows else None

    def query_claims(self, term, subject=None, conditions=None, include_subterms=False,
                     include_contested=True, as_of=None, limit=200, consistency="auto"):
        statuses = list(CURRENT if include_contested else ("active",))
        where = ["c.term_id = any(%(terms)s)"]
        args = {"limit": limit}
        release = None if as_of is not None else self._release_for(consistency)
        status_sql = "cv.status"
        if include_subterms:
            args["terms"] = [r["id"] for r in self._read(
                """with recursive down(id) as (select id from terms where id = %s
                     union select t.id from terms t join down on t.parent_id = down.id)
                   select id from down""", (term,))]
        else:
            args["terms"] = [term]
        if subject is not None:
            where.append("c.subject = %(subject)s")
            args["subject"] = subject
        if conditions:
            where.append("c.conditions @> %(conditions)s::jsonb")
            args["conditions"] = json.dumps(conditions)
        if as_of is not None:
            # knowledge time of the database (recorded_at), not validity time (review A6)
            where.append("""cv.recorded_at <= %(as_of)s and (cv.superseded_at is null or cv.superseded_at > %(as_of)s)
                            and cv.status <> 'retracted'""")
            args["as_of"] = as_of
        elif release is not None:
            # state at the release: members were active/contested; status from the edges
            where.append("""cv.id in (select claim_version_id from release_members
                                       where release_id = %(release)s)""")
            args["release"] = release["id"]
            status_sql = """case when exists (select 1 from claim_inputs x where x.claim_version_id = cv.id
                                                 and x.role = 'contradicts') then 'contested' else 'active' end"""
            if not include_contested:
                where.append(f"({status_sql}) = 'active'")
        else:
            where.append("cv.status = any(%(statuses)s)")
            args["statuses"] = statuses
        rows = self._read(f"""
            select c.id as claim_id, cv.id as version_id, c.term_id as term, c.subject, c.conditions,
                   cv.value, {status_sql} as status, cv.confidence, cv.confidence_kind, cv.version,
                   d.name || '@' || d.version as deriver, cv.recorded_at
              from claims c
              join claim_versions cv on cv.claim_id = c.id
              join derivation_runs dr on dr.id = cv.derivation_run_id
              join derivers d on d.id = dr.deriver_id
             where {' and '.join(where)}
             order by c.term_id, c.subject, c.conditions::text
             limit %(limit)s""", args)
        self._add_lineages(rows)
        read_from = "as_of" if as_of is not None else (
            f"release:{release['id']}" if release is not None else "live")
        for r in rows:
            r["read_from"] = read_from
        self._log_reads(r["version_id"] for r in rows)
        return to_json(rows)

    def _add_lineages(self, rows):
        if not rows:
            return
        ev = {r["claim_version_id"]: r for r in self._read(
            """select claim_version_id, supporting_lineages, contradicting_lineages
                 from claim_evidence_for(%s::uuid[])""",
            ([r["version_id"] for r in rows],))}
        for r in rows:
            e = ev.get(r["version_id"], {})
            r["supporting_lineages"] = e.get("supporting_lineages", 0)
            r["contradicting_lineages"] = e.get("contradicting_lineages", 0)

    def get_provenance(self, version_id):
        rows = self._read("""
            select p.depth, p.claim_version_id, p.deriver, p.role, p.observation_id, p.observation_kind,
                   p.lineage_key, o.observed_at, o.payload->>'rev_id' as rev_id,
                   o.payload->>'statement_id' as statement_id, o.payload->'value' as observed_value,
                   o.term_id as observed_term, o.payload->>'entity' as observed_entity,
                   observation_is_current(o.id) as observation_current
              from provenance(%s) p left join observations o on o.id = p.observation_id
             order by p.depth, p.claim_version_id, p.observation_id""", (version_id,))
        if not rows:
            return {"version_id": str(version_id), "nodes": [], "note": "not visible or unknown"}
        self._log_reads(r["claim_version_id"] for r in rows)
        lineages = sorted({r["lineage_key"] for r in rows
                           if r["lineage_key"] and r["role"] != "contradicts"})
        return to_json({"version_id": str(version_id), "lineages": lineages, "nodes": rows})

    def get_history(self, claim_id):
        return to_json(self._read("""
            select cv.id as version_id, cv.version, cv.value, cv.status, cv.recorded_at, cv.superseded_at,
                   cv.equivalent_to, dr.carried_forward, d.name || '@' || d.version as deriver
              from claim_versions cv
              join derivation_runs dr on dr.id = cv.derivation_run_id
              join derivers d on d.id = dr.deriver_id
             where cv.claim_id = %s order by cv.version""", (claim_id,)))

    def get_observations(self, term, subject=None, lineage=None, since=None, until=None,
                         only_current=True, limit=200):
        where, args = ["term_id = %(term)s"], {"term": term, "limit": limit}
        if subject is not None:
            where.append("payload->>'entity' = %(subject)s")
            args["subject"] = subject
        if lineage is not None:
            where.append("lineage_key = %(lineage)s")
            args["lineage"] = lineage
        if since is not None:
            where.append("observed_at >= %(since)s")
            args["since"] = since
        if until is not None:
            where.append("observed_at < %(until)s")
            args["until"] = until
        if only_current:
            where.append("kind <> 'retraction' and observation_is_current(id)")
        return to_json(self._read(f"""
            select id, kind, term_id, conditions, lineage_key, observed_at, payload
              from observations where {' and '.join(where)}
             order by observed_at desc limit %(limit)s""", args))

    # -- recall: state cards + raw observations (E5, ADR-0029/0030) -------------
    def _scope_filter(self, within, alias):
        if within == "visible":
            return "true"
        if within == "own":
            return f"{alias}.scope_id = %(own)s"
        raise ValueError(f"within must be visible|own, not {within}")

    def recall(self, question, as_of=None, observed_until=None, k_cards=5, k_observations=10,
               group_by=None, within="visible", terms=None):
        """Free-text recall for agent memory: the k_cards best state cards (all
        current claims of one subject, subject = text before the first '|')
        and the k_observations best raw observations (or groups of them by a
        payload key, e.g. "session"), ranked by BM25 (k1 1.5, b 0.75, tokens
        [a-z0-9]+, as the E5 hybrid context). Document text per term from the
        domain modules (RECALL_TEXT), else the flattened values. within='own'
        ranks over the whole own scope (exact); within='visible' reranks the
        RECALL_CANDIDATES best Postgres full-text candidates (ts_rank_cd), with
        IDF over the candidates only.
        Everything carries its ids, so citations are checked as with the typed
        tools. terms limits the cards to these term ids ('%' for a prefix)."""
        args = {"q": question, "own": self.scope_id, "as_of": as_of, "until": observed_until,
                "g": group_by, "n_cand": RECALL_CANDIDATES, "terms": list(terms) if terms else ["%"],
                "words": re.findall(r"[^\s,;:!?()\"']+", question)}  # subjects named in the question
        render = recall_renderers()
        tsq = """(select coalesce(string_agg(quote_literal(lexeme), ' | '), '')::tsquery
                    from unnest(to_tsvector('english', %(q)s)))"""
        own = within == "own"
        self._scope_filter(within, "c")  # validates within
        cards = []
        if k_cards > 0:
            knowledge = ("""cv.recorded_at <= %(as_of)s and (cv.superseded_at is null or cv.superseded_at > %(as_of)s)
                            and cv.status <> 'retracted'""" if as_of is not None
                         else "cv.status in ('active','contested')")
            candidates = "" if own else f"""
                and split_part(c.subject, '|', 1) in (
                    select split_part(c.subject, '|', 1) from claims c join claim_versions cv on cv.claim_id = c.id,
                           (select {tsq} as q) q
                     where ({FTS.format(col='cv.value')} @@ q.q or split_part(c.subject, '|', 1) = any(%(words)s))
                       and {knowledge} and c.term_id like any(%(terms)s)
                     group by 1
                     order by bool_or(split_part(c.subject, '|', 1) = any(%(words)s)) desc,
                              max(ts_rank_cd({FTS.format(col='cv.value')}, q.q, 1)) desc, 1
                     limit %(n_cand)s)"""
            rows = self._read(f"""
                select split_part(c.subject, '|', 1) as card, c.term_id as term, cv.value
                  from claims c join claim_versions cv on cv.claim_id = c.id
                 where {knowledge} and {self._scope_filter(within, 'c')} and c.term_id like any(%(terms)s)
                       {candidates}
                 order by 1, c.term_id, c.subject""", args)
            by_card: dict = {}
            for r in rows:
                by_card.setdefault(r["card"], {}).setdefault(r["term"], []).append(r["value"])
            keys = list(by_card)
            texts = [" | ".join(render[t](k, vs) if t in render else f"{k}: {_flat_text(vs)}"
                                for t, vs in by_card[k].items()) for k in keys]
            scores = bm25_scores(texts, question)
            for i in sorted((i for i in range(len(keys)) if scores[i] > 0), key=lambda i: (-scores[i], keys[i]))[:k_cards]:
                detail = self._read(f"""
                    select c.id as claim_id, cv.id as version_id, c.term_id as term, c.subject, c.conditions,
                           cv.value, cv.status, cv.version, cv.recorded_at, cv.confidence_kind,
                           d.name || '@' || d.version as deriver
                      from claims c join claim_versions cv on cv.claim_id = c.id
                      join derivation_runs dr on dr.id = cv.derivation_run_id
                      join derivers d on d.id = dr.deriver_id
                     where split_part(c.subject, '|', 1) = %(card)s and {knowledge}
                       and {self._scope_filter(within, 'c')} and c.term_id like any(%(terms)s)
                     order by c.term_id, c.subject""", {**args, "card": keys[i]})
                self._add_lineages(detail)
                cards.append({"card": keys[i], "rank": round(scores[i], 4), "claims": detail})
        observations = []
        if k_observations > 0:
            base = f"""o.kind <> 'retraction' and observation_is_current(o.id)
                       and {self._scope_filter(within, 'o')}"""
            cols = "o.id, o.term_id as term, o.observed_at, o.lineage_key as lineage, o.payload, o.scope_id"
            if group_by:
                candidates = "" if own else f"""
                    and (o.scope_id, o.payload->>%(g)s) in (
                        select o.scope_id, o.payload->>%(g)s from observations o, (select {tsq} as q) q
                         where {FTS.format(col='o.payload')} @@ q.q and o.payload ? %(g)s and {base}
                         group by 1, 2 order by max(ts_rank_cd({FTS.format(col='o.payload')}, q.q, 1)) desc, 2
                         limit %(n_cand)s)"""
                rows = self._read(f"""select {cols} from observations o
                                       where o.payload ? %(g)s and {base} {candidates}
                                       order by o.observed_at, o.id""", args)
                groups: dict = {}
                for r in rows:  # in order of each group's first observation
                    groups.setdefault((str(r["scope_id"]), r["payload"].get(group_by)), []).append(r)
                until = _instant(observed_until)
                docs = [(k, g) for k, g in groups.items() if until is None or g[-1]["observed_at"] <= until]
                texts = []
                for (_, name), g in docs:
                    term = g[0]["term"]
                    texts.append(render[term](name, [r["payload"] for r in g])
                                 if term in render and all(r["term"] == term for r in g)
                                 else _flat_text([r["payload"] for r in g]))
                scores = bm25_scores(texts, question)
                for i in sorted((i for i in range(len(docs)) if scores[i] > 0),
                                key=lambda i: (-scores[i], i))[:k_observations]:
                    (_, name), g = docs[i]
                    observations.append({
                        "group": name, "last_observed": g[-1]["observed_at"], "rank": round(scores[i], 4),
                        "observations": [{"id": r["id"], "term": r["term"], "observed_at": r["observed_at"],
                                          "lineage": r["lineage"], "payload": r["payload"]}
                                         for r in g[:MAX_GROUP_OBSERVATIONS]]})
            else:
                obs_time = "(%(until)s::timestamptz is null or o.observed_at <= %(until)s::timestamptz)"
                candidates = "" if own else f"""
                    and o.id in (select o.id from observations o, (select {tsq} as q) q
                                  where {FTS.format(col='o.payload')} @@ q.q and {base}
                                  order by ts_rank_cd({FTS.format(col='o.payload')}, q.q, 1) desc, o.id
                                  limit %(n_cand)s)"""
                rows = self._read(f"""select {cols} from observations o
                                       where {base} and {obs_time} {candidates}
                                       order by o.observed_at, o.id""", args)
                texts = [render[r["term"]](str(r["id"]), [r["payload"]]) if r["term"] in render
                         else _flat_text([r["payload"]]) for r in rows]
                scores = bm25_scores(texts, question)
                for i in sorted((i for i in range(len(rows)) if scores[i] > 0),
                                key=lambda i: (-scores[i], i))[:k_observations]:
                    r = rows[i]
                    observations.append({"id": r["id"], "term": r["term"], "observed_at": r["observed_at"],
                                         "lineage": r["lineage"], "payload": r["payload"],
                                         "rank": round(scores[i], 4)})
        self._log_reads(r["version_id"] for c in cards for r in c["claims"])
        return to_json({"question": question, "cards": cards, "observations": observations,
                        "ranking": "bm25_k1_1.5_b_0.75" + ("" if own else f"_over_top_{RECALL_CANDIDATES}_fts_candidates")})

    # -- live layer (weakness 7) ---------------------------------------------------
    def list_rules(self):
        import live
        return live.list_rules()

    def answer(self, term, subject, conditions=None, rule=None, strict=False, consistency="auto"):
        """Decision at query time by a named rule, with alternatives."""
        import live
        live.parse_rule(rule)  # reject an unknown rule before reading
        claims = self.query_claims(term, subject, conditions, consistency=consistency)
        out = []
        for c in claims:
            inputs = self._read("""
                select ci.role, ci.input_observation_id as observation_id, o.lineage_key as lineage,
                       o.observed_at, o.payload
                  from claim_inputs ci left join observations o on o.id = ci.input_observation_id
                 where ci.claim_version_id = %s order by ci.id""", (c["version_id"],))
            alts = live.build_alternatives(term, c["value"], inputs)
            d = live.decide(alts, rule, strict)
            if any(i["observation_id"] is None for i in inputs):
                # claim from claims (L2+): inputs are decided by the deriver's
                # main value, not by the requested rule (#24)
                d["inputs_decided_by"] = "{}@{}".format(*live.DEFAULT_RULE)
            d.update(claim_id=c["claim_id"], version_id=c["version_id"], term=c["term"],
                     subject=c["subject"], conditions=c["conditions"], status=c["status"],
                     deriver=c["deriver"], read_from=c["read_from"])
            out.append(d)
        return to_json(out)

    # -- writing: proposals and episodes only ---------------------------------------
    def _propose(self, kind, term, subject, conditions, value, evidence, target_version=None):
        import review

        if not isinstance(evidence, list) or not all(isinstance(e, dict) for e in evidence):
            raise ValueError("evidence must be a list of {kind, id, role, locator?}")
        with self.writer.cursor() as cur:
            cur.execute("""insert into proposals (scope_id, proposed_by, term_id, subject, conditions, value,
                                                  evidence, kind, target_version_id)
                           values (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s) returning id""",
                        (self.scope_id, self.actor_id, term, subject, json.dumps(conditions or {}),
                         json.dumps(value), json.dumps(evidence), kind, target_version))
            pid = cur.fetchone()[0]
        return to_json(review.review(self.writer, pid))

    def propose_claim(self, term, subject, value, evidence, conditions=None):
        """Proposal in the session's scope; accepted, rejected or sent to review
        by the checks (evidence present, term known, evidence visible, located
        and rated by an independent checker where the term requires it)."""
        return self._propose("claim", term, subject, conditions, value, evidence)

    def report_contradiction(self, version_id, evidence, value=None, reason=None):
        """Contradicting evidence against one claim version visible to the
        session. Same checks as a proposal; never changes the claim itself,
        always ends in review."""
        rows = self._read("""select c.term_id, c.subject, c.conditions from claim_versions cv
                               join claims c on c.id = cv.claim_id where cv.id = %s""", (version_id,))
        if not rows:
            raise LookupError("claim version not visible or unknown")
        r = rows[0]
        return self._propose("contradiction", r["term_id"], r["subject"], r["conditions"],
                             {"contradicts": str(version_id), "value": value, "reason": reason},
                             evidence, version_id)

    def get_proposal(self, proposal_id):
        rows = self._read("""select id as proposal_id, kind, term_id as term, subject, value, status,
                                    check_results as checks, created_at, decided_at,
                                    resulting_claim_version_id as claim_version_id
                               from proposals where id = %s""", (proposal_id,))
        if not rows:
            return {"proposal_id": str(proposal_id), "note": "not visible or unknown"}
        return to_json(rows[0])

    def record_episode(self, task, approach, result, success=None):
        if self.scope_kind == "public":
            # episodes can contain personal data; the public scope is off limits (CLAUDE.md, ADR-0009)
            raise PermissionError("episodes are not stored in the public scope")
        payload = {"task": task, "approach": approach, "result": result, "success": success}
        with self.writer.cursor() as cur:
            cur.execute("select record_episode(%s, %s::jsonb)", (self.id, json.dumps(payload)))
            ep = str(cur.fetchone()[0])
            cur.execute("select count(*) from episode_reads where episode_observation_id = %s", (ep,))
            n = cur.fetchone()[0]
        return {"episode_id": ep, "read_set_edges": n}

    def record_observation(self, term, source, content, ref=None, observed_at=None):
        """Raw data (L0) into the session's own project scope (token capability
        'ingest', schema/031), never public or an org: the term's
        ingest function from the domain modules (INGEST) parses and checks the
        content, so a client cannot store a malformed payload. Supersedes the
        current observation of the same entity in this scope; the same content
        under the same ref is stored once (deterministic id)."""
        if self.scope_kind != "project":
            raise PermissionError("raw data is recorded only into a project scope")
        if "ingest" not in self.capabilities:
            raise PermissionError("this token may not record raw data (capability 'ingest')")
        if observed_at is not None and _instant(observed_at) > _dt.datetime.now(_dt.timezone.utc) + \
                _dt.timedelta(minutes=5):
            raise ValueError("observed_at lies in the future")
        ingest = ingest_functions().get(term)
        if ingest is None:
            raise ValueError(f"term {term} takes no raw data over MCP (ingest terms: {sorted(ingest_functions())})")
        key = self.scope_name.split(":", 1)[-1]
        payload, lineage = ingest(key, source, content, ref)
        oid = str(uuid.uuid5(uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0006"),
                             f"{self.scope_id}|{term}|{payload['entity']}|{ref or ''}|{json.dumps(payload, sort_keys=True)}"))
        with self.writer.cursor() as cur:
            cur.execute("""select id from observations o
                            where scope_id = %s and term_id = %s and payload->>'entity' = %s
                              and observation_is_current(o.id) order by observed_at desc limit 1""",
                        (self.scope_id, term, payload["entity"]))
            prev = cur.fetchone()
            if prev and str(prev[0]) == oid:
                return {"observation_id": oid, "status": "unchanged", "entity": payload["entity"]}
            cur.execute("""insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                                                     observed_at, recorded_by, supersedes_observation_id)
                           values (%s, %s, 'source', %s, %s::jsonb, '{}'::jsonb, %s, coalesce(%s::timestamptz, now()),
                                   %s, %s)
                           on conflict (id) do nothing""",
                        (oid, self.scope_id, term, json.dumps(payload), lineage, observed_at, self.actor_id,
                         prev[0] if prev else None))
            status = "recorded" if cur.rowcount else "unchanged"
        return {"observation_id": oid, "status": status, "entity": payload["entity"],
                "supersedes": str(prev[0]) if prev and status == "recorded" else None}

    def list_affected_episodes(self, include_acknowledged=False):
        with self.writer.cursor() as cur:
            cur.execute(f"""
                select ei.episode_observation_id as episode_id, ei.kind, ei.read_claim_version_id,
                       ei.new_claim_version_id, ei.detected_at, ei.acknowledged_at
                  from episode_impacts ei join observations o on o.id = ei.episode_observation_id
                 where o.scope_id = %s {'' if include_acknowledged else 'and ei.acknowledged_at is null'}
                 order by ei.detected_at""", (self.scope_id,))
            cols = [d.name for d in cur.description]
            return to_json([dict(zip(cols, r)) for r in cur.fetchall()])
