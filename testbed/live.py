"""Live-Schicht: Entscheidung zur Anfragezeit nach benannter, versionierter
Regel (Schwachstelle 7, Roadmap M5, ADR-0018).

Eine gespeicherte Aussage (L1) hat einen Hauptwert und Kanten zu stützenden
und widersprechenden Beobachtungen. Daraus bildet die Live-Schicht
Alternativen (je Wert eine) und entscheidet nach einer Regel. Die Antwort
nennt die Regel mit Version, alle Alternativen mit ihren Linien und die
Beobachtungen. Mit strict=True gibt es bei mehr als einer Alternative keine
Entscheidung.

Nicht gespeichert: Antworten sind abgeleitet und jederzeit wiederholbar.
Reine Funktionen hier, Datenbankzugriff in mcp_core.Session.answer.
"""

from dataclasses import dataclass, field

import derivers as dv

UNREFERENCED = "wikidata:unreferenced"


@dataclass
class Alternative:
    value: dict
    primary: bool = False
    observations: list = field(default_factory=list)  # [{"id","lineage","observed_at"}]

    @property
    def lineages(self):
        return sorted({o["lineage"] for o in self.observations})

    @property
    def latest(self):
        return max((o["observed_at"] for o in self.observations), default=None)

    def as_dict(self):
        return {"value": self.value, "primary": self.primary, "lineages": self.lineages,
                "latest_observed_at": self.latest, "observations": self.observations}


# ---------------------------------------------------------------------------
# Werte aus Beobachtungen (wie die Ableiter, damit Alternativen vergleichbar sind)
# ---------------------------------------------------------------------------

def observation_value(term, payload):
    """Beobachtung → (Vergleichswert, Wert-Dict) oder None."""
    if term in dv.QUANTITY_TERMS:
        v = dv.normalize_quantity(term, payload.get("value"))
        if v is None:
            return None
        amount = round(v) if term == "place.population" else round(v, 4)
        return amount, {"amount": amount, "unit": dv.CANONICAL_UNIT[term]}
    if term in dv.ITEM_TERMS:
        item = ((payload.get("value") or {}).get("value") or {}).get("id")
        return (item, {"item": item}) if item else None
    return None


def _same(term, a, b):
    if term in dv.QUANTITY_TERMS and isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or (a != 0 and abs(b - a) / abs(a) <= dv.agreement_tolerance(term))
    return a == b


def build_alternatives(term, claim_value, inputs):
    """inputs: [{"role","observation_id","lineage","observed_at","payload"}] einer Version.

    Hauptwert = gespeicherter Wert mit derived_from- und supports-Beobachtungen.
    Jede widersprechende Beobachtung landet bei der Alternative mit gleichem
    Wert (Toleranz wie im Ableiter), sonst in einer neuen.
    """
    primary = Alternative(value={k: v for k, v in claim_value.items() if k != "rank"}, primary=True)
    others = []  # [(Vergleichswert, Alternative)]
    for i in inputs:
        if not i.get("observation_id"):
            continue  # Eingaben aus Aussagen (L2+) tragen keine Alternativen
        ref = {"id": str(i["observation_id"]), "lineage": i["lineage"],
               "observed_at": str(i["observed_at"]) if i["observed_at"] is not None else None}
        if i["role"] in ("derived_from", "supports"):
            primary.observations.append(ref)
        elif i["role"] == "contradicts":
            ov = observation_value(term, i["payload"] or {})
            if ov is None:
                continue
            key, value = ov
            for k, alt in others:
                if _same(term, k, key):
                    alt.observations.append(ref)
                    break
            else:
                others.append((key, Alternative(value=value, observations=[ref])))
    return [primary] + [a for _, a in others]


# ---------------------------------------------------------------------------
# Regeln: (Name, Version) → Funktion(Alternativen) → Index oder None
# ---------------------------------------------------------------------------

RULES = {}
LATEST = {}


def rule(name, version, doc):
    def reg(fn):
        fn.doc = doc
        RULES[(name, version)] = fn
        LATEST[name] = max(version, LATEST.get(name, 0))
        return fn
    return reg


def _unique_max(alts, score):
    scores = [score(a) for a in alts]
    best = max(scores)
    hits = [i for i, s in enumerate(scores) if s == best]
    return hits[0] if len(hits) == 1 else None


@rule("deriver_primary", 1, "Hauptwert des Ableiters: belegte Linie vor unbelegter, dann jüngste Beobachtung")
def _deriver_primary(alts):
    return next(i for i, a in enumerate(alts) if a.primary)


@rule("latest_recorded", 1, "Alternative mit der jüngsten Beobachtung (Bearbeitungszeit, nicht Stichtag)")
def _latest_recorded(alts):
    return _unique_max(alts, lambda a: a.latest or "")


@rule("most_lineages", 1, "Alternative mit den meisten unabhängigen Linien; Gleichstand → keine Entscheidung")
def _most_lineages_v1(alts):
    return _unique_max(alts, lambda a: len(a.lineages))


@rule("most_lineages", 2, "wie v1, unbelegte Werte zählen nicht als Linie")
def _most_lineages_v2(alts):
    return _unique_max(alts, lambda a: len([l for l in a.lineages if l != UNREFERENCED]))


DEFAULT_RULE = ("deriver_primary", 1)


def list_rules():
    return [{"rule": f"{n}@{v}", "description": fn.doc, "latest": LATEST[n] == v}
            for (n, v), fn in sorted(RULES.items())]


def parse_rule(spec):
    """'most_lineages@2' | 'most_lineages' (neueste Version) | None (Standard)."""
    if not spec:
        return DEFAULT_RULE
    name, _, ver = spec.partition("@")
    key = (name, int(ver) if ver else LATEST.get(name))
    if key not in RULES:
        raise ValueError(f"unbekannte Entscheidungsregel {spec}; vorhanden: "
                         + ", ".join(r["rule"] for r in list_rules()))
    return key


def decide(alts, rule_spec=None, strict=False):
    name, ver = parse_rule(rule_spec)
    out = {"rule": f"{name}@{ver}", "strict": strict,
           "alternatives": [a.as_dict() for a in alts]}
    if len(alts) == 1:
        idx, reason = 0, "keine Alternative"
    elif strict:
        idx, reason = None, "streng angefordert, Aussage ist umstritten"
    else:
        idx = RULES[(name, ver)](alts)
        reason = "Regel entscheidet" if idx is not None else "Gleichstand, Regel entscheidet nicht"
    out.update(decided=idx is not None, reason=reason,
               value=alts[idx].value if idx is not None else None, chosen=idx)
    if idx is not None and not alts[idx].primary:
        # open-questions #24 (a): abgeleitete Aussagen folgen dieser Wahl nicht
        out["note"] = (f"Abgeleitete Aussagen rechnen mit dem Hauptwert des Ableiters "
                       f"({DEFAULT_RULE[0]}@{DEFAULT_RULE[1]}), nicht mit dieser Wahl")
    return out
