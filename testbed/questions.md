# Abnahmefragen M4 (Testbed Phase 7)

Zehn feste Fragen, beantwortet nur über die MCP-Werkzeuge (Leserolle,
Projekt-Scope `project:testbed-agent`). Jede Antwort nennt Werte und
Revisions-IDs; `testbed/mcp_acceptance.py` prüft, dass diese mit
`provenance()` (Eigentümersicht) übereinstimmen.

| # | Frage | Werkzeugaufrufe |
|---|---|---|
| 1 | Wie viele Einwohner hatte Wien im Jahr 2025, und woher stammt der Wert? | `query_claims(place.population, Q1741, {point_in_time: 2025})`, `get_provenance` |
| 2 | Wie hoch ist die Bevölkerungsdichte von Paris, und worauf beruht sie? | `query_claims(place.population_density, Q90)`, `get_provenance` |
| 3 | Welche Hauptstadt war 2020 laut Rangliste die größte? | `query_claims(place.population_ranking, conditions {year: 2020})`, `get_provenance` |
| 4 | Wie stark wächst Berlin jährlich, und über welchen Zeitraum? | `query_claims(place.population_growth, Q64)`, `get_provenance` |
| 5 | Wie groß ist die Fläche von Prag? | `query_claims(place.area, Q1085)`, `get_provenance` |
| 6 | Wie hoch liegt Madrid? | `query_claims(place.elevation, Q2807)`, `get_provenance` |
| 7 | Zu welchem Staat gehört Pristina laut Wikidata? | `query_claims(place.country, Q25270)`, `get_provenance` |
| 8 | Wer ist Regierungschef von Lissabon (Wikidata-ID)? | `query_claims(place.head_of_government, Q597)`, `get_provenance` |
| 9 | Welche Einwohnerzahlen sind umstritten, und warum? | `query_claims(place.population)`, Filter `status = contested`, `get_provenance` der ersten |
| 10 | Wie oft hat sich Berlins Einwohnerzahl 2022 geändert? | `query_claims(place.population, Q64, {point_in_time: 2022})`, `get_history` |

Hinweis: Fragen nach dem Wissensstand zu einem Zeitpunkt (`as_of`) sind im
Testbed nicht aussagekräftig, weil `recorded_at` die Abspielzeit ist, nicht
die Wikidata-Zeit (Review A6, keine bitemporale Abfrage).
