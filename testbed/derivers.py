"""Testbed Phase 3: Ableiter für Domäne 1 (Wikidata-Hauptstädte).

Jeder Ableiter hat drei Teile:
  targets(conn, event)  welche Aussagen ein neues Ereignis betrifft
  gather(conn, target)  Eingaben aus der Datenbank lesen
  compute(target, data) reine Funktion → Result oder None (= zurückziehen)

compute ist ohne Datenbank testbar (test_derivers.py). Der Worker
(Phase 4) ruft die drei Teile auf und schreibt über record_claim_version
bzw. retract_claim.

Annahmen und Regeln: docs/open-questions.md #18.
"""

from dataclasses import dataclass, field

SCOPE_PUBLIC = "00000000-0000-0000-0000-000000000001"
RANKING_SUBJECT = "capitals:europe"
RANKING_FROM_YEAR = 2010
GROWTH_SPAN_YEARS = 10
CONTEST_THRESHOLD = 0.01  # default agreement tolerance: > 1 % apart → contradiction (testbed plan, phase 3)
# Agreement tolerance per term from term_contracts (ADR-0022), loaded by register()
AGREEMENT = {}


def agreement_tolerance(term):
    return AGREEMENT.get(term, CONTEST_THRESHOLD)

# Einheiten auf Wikidata-Items; nur geprüfte Einträge (wbgetentities, 01.12.2026).
# Unbekannte Einheiten werden nicht umgerechnet, sondern verworfen.
WD = "http://www.wikidata.org/entity/"
UNITS = {
    "place.population": {"1": 1.0, WD + "Q22947": 1.0, WD + "Q5": 1.0},  # Einwohner, Mensch
    "place.area": {WD + "Q712226": 1.0, WD + "Q25343": 1e-6, WD + "Q35852": 0.01},  # km², m², ha
    "place.elevation": {WD + "Q11573": 1.0, WD + "Q3710": 0.3048},  # Meter, Fuß
}
CANONICAL_UNIT = {"place.population": "1", "place.area": "km2", "place.elevation": "m"}
QUANTITY_TERMS = set(UNITS)
# Qualifikatoren, die einen Wert auf einen Teil beschränken: "applies to part"
# (P518), "male population" (P1540), "female population" (P1539). Solche
# Werte sind keine Gesamtzahl der Stadt (Befund Bern, 01.12.2026).
PARTIAL_QUALIFIERS = {"P518", "P1539", "P1540"}
ITEM_TERMS = {"place.country", "place.head_of_government"}


@dataclass(frozen=True)
class Target:
    term: str
    subject: str
    conditions: tuple = ()  # sortierte (key, value)-Paare, hashbar

    @property
    def conditions_dict(self):
        return dict(self.conditions)


def target(term, subject, conditions=None):
    return Target(term, subject, tuple(sorted((conditions or {}).items())))


@dataclass
class Result:
    value: dict
    inputs: list = field(default_factory=list)  # [{"kind","id","role"}]


def obs_input(oid, role="derived_from"):
    return {"kind": "observation", "id": str(oid), "role": role}


def claim_input(cvid, role="derived_from"):
    return {"kind": "claim_version", "id": str(cvid), "role": role}


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------

def normalize_quantity(term, value):
    """Wikidata-Mengenwert → float in kanonischer Einheit, sonst None."""
    if not value or value.get("type") != "quantity":
        return None
    v = value["value"]
    factor = UNITS[term].get(v.get("unit"))
    if factor is None:
        return None
    return float(v["amount"]) * factor


def has_end_time(qualifiers):
    return any(s.get("snaktype") == "value" for s in (qualifiers or {}).get("P582") or [])


def time_qualifier(qualifiers, prop):
    for s in (qualifiers or {}).get(prop) or []:
        dv = s.get("datavalue") or {}
        if dv.get("value"):
            return dv["value"]["time"].lstrip("+")[:10]
    return None


def claim_conditions(obs_conditions):
    """Bedingung der Aussage aus der Bedingung der Beobachtung.

    Entscheidung zu open-questions #20: Stichtage werden auf das Jahr
    gekürzt (``2016-01-01`` und ``2016`` sind dieselbe Aussage). Gröbere
    Genauigkeit als Jahr (``precision`` gesetzt, z. B. Jahrzehnt) bleibt
    unverändert, damit kein Jahrzehnt als Einzeljahr erscheint.
    """
    c = dict(obs_conditions or {})
    pit = c.get("point_in_time")
    if pit and "precision" not in c:
        return {"point_in_time": str(pit)[:4]}
    return c


def year_of(point_in_time):
    try:
        return int(str(point_in_time)[:4])
    except (TypeError, ValueError):
        return None


def latest_by_pit(claims):
    """Aus Aussagen mit point_in_time die mit dem spätesten Stichtag."""
    with_pit = [c for c in claims if c["conditions"].get("point_in_time")]
    return max(with_pit, key=lambda c: c["conditions"]["point_in_time"], default=None)


# ---------------------------------------------------------------------------
# L1: current_value
# ---------------------------------------------------------------------------

def compute_current_value(tgt, observations):
    """observations: aktuelle source-Beobachtungen zu (Begriff, Entität, Bedingungen).

    Jede: {"id","lineage_key","observed_at","payload"}. Regel:
    deprecated und Werte ohne Wert (novalue) fallen weg; bevorzugter Rang vor
    normalem; bei Personen/Staaten zählen nur Statements ohne Endzeitpunkt,
    sofern es solche gibt. Hauptwert: belegte Linie vor unbelegter, dann
    jüngste Beobachtung. Andere Werte: innerhalb 1 % → supports; darüber und
    andere Linie → contradicts (→ contested); gleiche Linie, anderer Wert →
    keine Kante (die Linie widerspricht sich selbst, das zählt nicht doppelt).
    """
    cands = []
    for o in observations:
        p = o["payload"]
        if p.get("rank") == "deprecated" or p.get("snaktype") != "value":
            continue
        if PARTIAL_QUALIFIERS & set(p.get("qualifiers") or {}):
            continue
        if tgt.term in QUANTITY_TERMS:
            v = normalize_quantity(tgt.term, p.get("value"))
            if v is None:
                continue
        elif tgt.term in ITEM_TERMS:
            v = ((p.get("value") or {}).get("value") or {}).get("id")
            if v is None:
                continue
        else:
            raise ValueError(f"unbekannter Begriff {tgt.term}")
        cands.append((o, v))
    if not cands:
        return None

    best_rank = "preferred" if any(o["payload"]["rank"] == "preferred" for o, _ in cands) else "normal"
    cands = [(o, v) for o, v in cands if o["payload"]["rank"] == best_rank]
    if tgt.term in ITEM_TERMS:
        open_ended = [(o, v) for o, v in cands if not has_end_time(o["payload"].get("qualifiers"))]
        cands = open_ended or cands

    def key(ov):
        o, _ = ov
        return (o["lineage_key"] != "wikidata:unreferenced", o["observed_at"], o["id"])

    primary, pv = max(cands, key=key)
    inputs = [obs_input(primary["id"])]
    for o, v in cands:
        if o is primary:
            continue
        if tgt.term in QUANTITY_TERMS:
            same = pv == v or (pv != 0 and abs(v - pv) / abs(pv) <= agreement_tolerance(tgt.term))
        else:
            same = v == pv
        if same:
            inputs.append(obs_input(o["id"], "supports"))
        elif o["lineage_key"] != primary["lineage_key"]:
            inputs.append(obs_input(o["id"], "contradicts"))

    if tgt.term in QUANTITY_TERMS:
        amount = round(pv) if tgt.term == "place.population" else round(pv, 4)
        value = {"amount": amount, "unit": CANONICAL_UNIT[tgt.term]}
    else:
        q = primary["payload"].get("qualifiers")
        value = {"item": pv}
        start, end = time_qualifier(q, "P580"), time_qualifier(q, "P582")
        if start:
            value["start"] = start
        if end:
            value["end"] = end
    value["rank"] = best_rank
    return Result(value, inputs)


# ---------------------------------------------------------------------------
# L1/L2 auf Aussagen
# ---------------------------------------------------------------------------

def compute_population_series(tgt, claims):
    """claims: aktuelle place.population-Aussagen einer Stadt mit Stichtag."""
    pts = sorted((c for c in claims if c["conditions"].get("point_in_time")),
                 key=lambda c: c["conditions"]["point_in_time"])
    if not pts:
        return None
    value = {"points": [[c["conditions"]["point_in_time"], c["value"]["amount"]] for c in pts]}
    return Result(value, [claim_input(c["id"]) for c in pts])


def compute_population_density(tgt, population_claims, area_claims):
    pop = latest_by_pit(population_claims)
    area = latest_by_pit(area_claims) or next((c for c in area_claims if not c["conditions"]), None)
    if pop is None or area is None or not area["value"]["amount"]:
        return None
    density = pop["value"]["amount"] / area["value"]["amount"]
    value = {"per_km2": round(density, 3),
             "population_point_in_time": pop["conditions"]["point_in_time"]}
    return Result(value, [claim_input(pop["id"]), claim_input(area["id"])])


def compute_growth_rate(tgt, series_claim):
    """Jährliche Wachstumsrate (CAGR) vom jüngsten Stichtag zurück zum
    jüngsten Stichtag, der mindestens 10 Jahre davor liegt; fehlt der, zum
    frühesten. Nur jahresgenaue Vergleiche (Jahr aus dem Stichtag)."""
    if series_claim is None:
        return None
    pts = [(year_of(p), a, p) for p, a in series_claim["value"]["points"] if year_of(p) and a]
    if len(pts) < 2:
        return None
    y1, a1, p1 = pts[-1]
    earlier = [p for p in pts if p[0] <= y1 - GROWTH_SPAN_YEARS]
    y0, a0, p0 = earlier[-1] if earlier else pts[0]
    if y1 == y0:
        return None
    cagr = (a1 / a0) ** (1 / (y1 - y0)) - 1
    value = {"cagr": round(cagr, 6), "from": p0, "to": p1}
    return Result(value, [claim_input(series_claim["id"])])


def compute_ranking(tgt, population_claims):
    """Rangliste je Jahr: je Stadt die Aussage mit dem genauesten Stichtag in
    diesem Jahr (lexikografisch größter point_in_time mit Präfix Jahr)."""
    year = tgt.conditions_dict["year"]
    best = {}
    for c in population_claims:
        pit = c["conditions"].get("point_in_time") or ""
        if not pit.startswith(str(year)):
            continue
        cur = best.get(c["subject"])
        if cur is None or pit > cur["conditions"]["point_in_time"]:
            best[c["subject"]] = c
    if not best:
        return None
    ranked = sorted(best.values(), key=lambda c: (-c["value"]["amount"], c["subject"]))
    value = {"ranking": [[c["subject"], c["value"]["amount"]] for c in ranked]}
    return Result(value, [claim_input(c["id"]) for c in ranked])


# ---------------------------------------------------------------------------
# Datenbankzugriff (psycopg-Verbindung, dict_row nicht vorausgesetzt)
# ---------------------------------------------------------------------------

CURRENT = "('active','stale','contested')"


def _claims(conn, term, subject=None, pit_prefix=None):
    sql = f"""select cv.id, c.subject, c.conditions, cv.value
                from claims c join claim_versions cv on cv.claim_id = c.id
               where c.term_id = %s and cv.status in {CURRENT}"""
    args = [term]
    if subject is not None:
        sql += " and c.subject = %s"
        args.append(subject)
    if pit_prefix is not None:
        sql += " and c.conditions->>'point_in_time' like %s"
        args.append(f"{pit_prefix}%")
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return [{"id": str(r[0]), "subject": r[1], "conditions": r[2], "value": r[3]}
                for r in cur.fetchall()]


def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("select term_id, payload->>'entity', conditions from observations where id = %s",
                    (oid,))
        return cur.fetchone()


def _claim_of_version(conn, cvid):
    with conn.cursor() as cur:
        cur.execute("""select c.term_id, c.subject, c.conditions from claim_versions cv
                         join claims c on c.id = cv.claim_id where cv.id = %s""", (cvid,))
        return cur.fetchone()


class Deriver:
    name = version = None
    kind = "computation"
    reads_provenance = False
    subscriptions = []  # [(on_event, term)]

    def targets(self, conn, event_kind, ref_id):
        raise NotImplementedError

    def gather(self, conn, tgt):
        raise NotImplementedError

    def compute(self, tgt, data):
        raise NotImplementedError

    def derive(self, conn, tgt):
        return self.compute(tgt, self.gather(conn, tgt))


class CurrentValue(Deriver):
    name, version = "current_value", "1"
    reads_provenance = True  # Linien entscheiden über Hauptwert und contested (ADR-0014)
    subscriptions = [("observation", t) for t in sorted(QUANTITY_TERMS | ITEM_TERMS)]

    def targets(self, conn, event_kind, ref_id):
        term, entity, conditions = _observation(conn, ref_id)
        return [target(term, entity, claim_conditions(conditions))]

    def gather(self, conn, tgt):
        c = tgt.conditions_dict
        if set(c) == {"point_in_time"}:  # Jahr: alle Stichtage dieses Jahres
            cond_sql = "conditions->>'point_in_time' like %s and not conditions ? 'precision'"
            cond_arg = c["point_in_time"] + "%"
        else:
            cond_sql, cond_arg = "conditions = %s::jsonb", _json(c)
        with conn.cursor() as cur:
            cur.execute(f"""select id, lineage_key, observed_at, payload from observations o
                             where term_id = %s and payload->>'entity' = %s and {cond_sql}
                               and kind = 'source' and observation_is_current(o.id)""",
                        (tgt.term, tgt.subject, cond_arg))
            return [{"id": str(r[0]), "lineage_key": r[1], "observed_at": r[2].isoformat(),
                     "payload": r[3]} for r in cur.fetchall()]

    def compute(self, tgt, data):
        return compute_current_value(tgt, data)


class PopulationSeries(Deriver):
    name, version = "population_series", "1"
    subscriptions = [("claim", "place.population")]

    def targets(self, conn, event_kind, ref_id):
        _, subject, _ = _claim_of_version(conn, ref_id)
        return [target("place.population_series", subject)]

    def gather(self, conn, tgt):
        return _claims(conn, "place.population", tgt.subject)

    def compute(self, tgt, data):
        return compute_population_series(tgt, data)


class PopulationDensity(Deriver):
    name, version = "population_density", "1"
    subscriptions = [("claim", "place.population"), ("claim", "place.area")]

    def targets(self, conn, event_kind, ref_id):
        _, subject, _ = _claim_of_version(conn, ref_id)
        return [target("place.population_density", subject)]

    def gather(self, conn, tgt):
        return (_claims(conn, "place.population", tgt.subject), _claims(conn, "place.area", tgt.subject))

    def compute(self, tgt, data):
        return compute_population_density(tgt, *data)


class GrowthRate(Deriver):
    name, version = "growth_rate", "1"
    subscriptions = [("claim", "place.population_series")]

    def targets(self, conn, event_kind, ref_id):
        _, subject, _ = _claim_of_version(conn, ref_id)
        return [target("place.population_growth", subject)]

    def gather(self, conn, tgt):
        rows = _claims(conn, "place.population_series", tgt.subject)
        return rows[0] if rows else None

    def compute(self, tgt, data):
        return compute_growth_rate(tgt, data)


class Ranking(Deriver):
    name, version = "ranking_by_population", "1"
    subscriptions = [("claim", "place.population")]

    def targets(self, conn, event_kind, ref_id):
        _, _, conditions = _claim_of_version(conn, ref_id)
        y = year_of(conditions.get("point_in_time"))
        if y is None or y < RANKING_FROM_YEAR:
            return []
        return [target("place.population_ranking", RANKING_SUBJECT, {"year": y})]

    def gather(self, conn, tgt):
        return _claims(conn, "place.population", pit_prefix=str(tgt.conditions_dict["year"]))

    def compute(self, tgt, data):
        return compute_ranking(tgt, data)


def _json(d):
    import json
    return json.dumps(d, sort_keys=True)


ALL = [CurrentValue(), PopulationSeries(), PopulationDensity(), GrowthRate(), Ranking()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}  # Schattenversionen tragen sich hier zusätzlich ein


def register(conn):
    """Ableiter und Abonnements eintragen (idempotent). Gibt {name: id} zurück."""
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref)
                           values (%s, %s, %s, %s, %s)
                           on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, d.reads_provenance, f"testbed/derivers.py:{type(d).__name__}"))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms)
                               values (%s, %s, %s, false) on conflict do nothing""",
                            (ids[d.name], on_event, term))
        cur.execute("select term_id, agreement_tolerance from term_contracts where agreement_tolerance is not null")
        AGREEMENT.update({t: float(x) for t, x in cur.fetchall()})
    return ids
