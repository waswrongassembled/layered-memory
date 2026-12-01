"""Kern des MCP-Servers (Roadmap M4), unabhängig vom Transport testbar.

Zwei Verbindungen je Sitzung:
  reader  SET ROLE lm_reader + app.scope aus der Sitzung → RLS greift,
          Modelle sehen nur ihren Scope und dessen Vorfahren (ADR-0008).
  writer  Eigentümer-Verbindung, nur für Read-Set-Protokoll und Episoden
          (Schwachstelle 6). Kein Werkzeug schreibt Aussagen direkt.

Werkzeuge nach docs/mcp-interface.md: query_claims, get_provenance,
get_history, get_observations, list_terms, record_episode,
list_affected_episodes. Vorschläge (propose_claim, report_contradiction)
folgen später (open-questions #21).
"""

import datetime as _dt
import decimal
import json
import uuid

CURRENT = ("active", "contested")


def to_json(v):
    """Datenbankwerte in JSON-taugliche Werte."""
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


class Session:
    def __init__(self, dsn, scope_id, actor_id):
        import psycopg

        self.scope_id = str(scope_id)
        self.reader = psycopg.connect(dsn, autocommit=True)
        with self.reader.cursor() as cur:
            cur.execute("set role lm_reader")
            cur.execute("select set_config('app.scope', %s, false)", (self.scope_id,))
        self.writer = psycopg.connect(dsn, autocommit=True)
        with self.writer.cursor() as cur:
            cur.execute("select kind from scopes where id = %s", (self.scope_id,))
            row = cur.fetchone()
            if row is None:
                raise ValueError(f"unbekannter Scope {scope_id}")
            self.scope_kind = row[0]
            cur.execute("insert into mcp_sessions (scope_id, actor_id) values (%s, %s) returning id",
                        (self.scope_id, str(actor_id)))
            self.id = str(cur.fetchone()[0])

    def close(self):
        self.reader.close()
        self.writer.close()

    # -- Hilfen --------------------------------------------------------------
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

    # -- Lesen ---------------------------------------------------------------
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
        """Release, aus dem gelesen wird, oder None (= aktueller Stand). ADR-0019:
        auto liest während einer Welle aus dem letzten automatischen Release."""
        if consistency not in ("auto", "live", "release"):
            raise ValueError(f"consistency muss auto|live|release sein, nicht {consistency}")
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
            # Wissensstand der Datenbank (recorded_at), nicht Gültigkeitszeit (Review A6)
            where.append("""cv.recorded_at <= %(as_of)s and (cv.superseded_at is null or cv.superseded_at > %(as_of)s)
                            and cv.status <> 'retracted'""")
            args["as_of"] = as_of
        elif release is not None:
            # Stand zum Release: Mitglieder waren active/contested; Status aus den Kanten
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
        if rows:
            ev = {r["claim_version_id"]: r for r in self._read(
                """select claim_version_id, supporting_lineages, contradicting_lineages
                     from claim_evidence where claim_version_id = any(%s)""",
                ([r["version_id"] for r in rows],))}
            for r in rows:
                e = ev.get(r["version_id"], {})
                r["supporting_lineages"] = e.get("supporting_lineages", 0)
                r["contradicting_lineages"] = e.get("contradicting_lineages", 0)
        read_from = "as_of" if as_of is not None else (
            f"release:{release['id']}" if release is not None else "live")
        for r in rows:
            r["read_from"] = read_from
        self._log_reads(r["version_id"] for r in rows)
        return to_json(rows)

    def get_provenance(self, version_id):
        rows = self._read("""
            select p.depth, p.claim_version_id, p.deriver, p.role, p.observation_id, p.observation_kind,
                   p.lineage_key, o.observed_at, o.payload->>'rev_id' as rev_id,
                   o.payload->>'statement_id' as statement_id, o.payload->'value' as observed_value,
                   observation_is_current(o.id) as observation_current
              from provenance(%s) p left join observations o on o.id = p.observation_id
             order by p.depth, p.claim_version_id, p.observation_id""", (version_id,))
        if not rows:
            return {"version_id": str(version_id), "nodes": [], "note": "nicht sichtbar oder unbekannt"}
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

    # -- Live-Schicht (Schwachstelle 7) --------------------------------------
    def list_rules(self):
        import live
        return live.list_rules()

    def answer(self, term, subject, conditions=None, rule=None, strict=False, consistency="auto"):
        """Entscheidung zur Anfragezeit nach benannter Regel, mit Alternativen."""
        import live
        live.parse_rule(rule)  # unbekannte Regel vor dem Lesen ablehnen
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
                # Aussage aus Aussagen (L2+): Eingaben sind nach dem Hauptwert
                # des Ableiters entschieden, nicht nach der angefragten Regel (#24)
                d["inputs_decided_by"] = "{}@{}".format(*live.DEFAULT_RULE)
            d.update(claim_id=c["claim_id"], version_id=c["version_id"], term=c["term"],
                     subject=c["subject"], conditions=c["conditions"], status=c["status"],
                     deriver=c["deriver"], read_from=c["read_from"])
            out.append(d)
        return to_json(out)

    # -- Schreiben (nur Episoden) -------------------------------------------
    def record_episode(self, task, approach, result, success=None):
        if self.scope_kind == "public":
            # Episoden können personenbezogen sein; public-Scope ist tabu (CLAUDE.md, ADR-0009)
            raise PermissionError("Episoden werden nicht im public-Scope gespeichert")
        payload = {"task": task, "approach": approach, "result": result, "success": success}
        with self.writer.cursor() as cur:
            cur.execute("select record_episode(%s, %s::jsonb)", (self.id, json.dumps(payload)))
            ep = str(cur.fetchone()[0])
            cur.execute("select count(*) from episode_reads where episode_observation_id = %s", (ep,))
            n = cur.fetchone()[0]
        return {"episode_id": ep, "read_set_edges": n}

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
