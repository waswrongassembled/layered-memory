# MCP-Schnittstelle

Der MCP-Server ist die einzige Zugriffsstelle für Modelle. Der Scope kommt aus
der Sitzung (Authentifizierung), nie aus einem Werkzeugparameter. Jede Antwort
enthält IDs und Versionen, damit Zitate prüfbar sind.

## Lesen

### `query_claims`
Typisierte Abfrage, kein Freitext.

| Parameter | Typ | Bedeutung |
|---|---|---|
| `term` | string | Begriff der Ontologie, Unterbegriffe optional |
| `subject` | string? | z. B. `material:X` |
| `conditions` | object? | Filter auf Bedingungen, z. B. `{"temperature_K": 300}` |
| `as_of` | datetime? | Wissensstand zu einem Zeitpunkt |
| `release` | uuid? | statt `as_of`: eingefrorener Stand |
| `include_contested` | bool | Standard `true` |

Antwort je Treffer: `claim_id`, `version_id`, `value`, `conditions`,
`status`, `confidence`, `confidence_kind`, `supporting_lineages`,
`contradicting_lineages`, `deriver`, `recorded_at`.

### `get_provenance`
`version_id` → Ableitungspfad bis zu den Beobachtungen (Ableiter, Rolle,
Herkunftslinie). Inhalte von Beobachtungen nur, wenn im Scope sichtbar.

### `get_observations`
Gezielter Zugriff auf Rohdaten (`term`, `subject`, Zeitraum, `lineage`).
Gedacht für die Live-Schicht und zum Nachrechnen.

### `get_history`
`claim_id` → alle Versionen mit Status und Zeitpunkten.

### `list_terms`
Ausschnitt der Ontologie, damit das Modell gültige Begriffe kennt.

## Schreiben (nur Vorschläge)

### `propose_claim`
`term`, `subject`, `conditions`, `value`, `evidence`
(`[{kind, id, role}]`, Pflicht). Antwort: `proposal_id` und Ergebnis der
Prüfungen (`accepted`/`rejected`/`needs_review`) mit Begründung.

### `record_episode`
Nach Abschluss einer Aufgabe: Aufgabe, Vorgehen, Ergebnis, Erfolgsmaß.
Landet als Beobachtung `episode` im Scope der Sitzung, Inhalt verschlüsselt,
falls personenbezogen.

### `report_contradiction`
`version_id` + widersprechende Evidenz. Erzeugt einen Vorschlag, keine
direkte Änderung.

## Nicht vorgesehen

Kein Werkzeug zum direkten Schreiben, Ändern oder Löschen von Aussagen. Kein
Freitext-Suchwerkzeug als Standard; eine Ähnlichkeitssuche (`find_similar`)
liefert nur IDs, die anschließend typisiert abgefragt werden.
