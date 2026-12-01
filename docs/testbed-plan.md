# Testbed-Plan: layered-memory mit Wikidata

Auftrag an Claude Code. Ablage im Repo als `docs/testbed-plan.md`. Baut auf dem bestehenden Schema (`schema/001–003`) auf und ändert es nur, wo hier ausdrücklich genannt.

## Vorarbeit: Stand der Forschung

Der Gedächtnis-Mechanismus wird 2026 intensiv erforscht (Übersicht in `docs/prior-art.md`). Vor Phase 1 lesen und Übernahmen in `docs/open-questions.md` festhalten:

- PACMI (arXiv 2610.05732): Truth Maintenance über Agentengedächtnis.
- MemTX (arXiv 2607.23929): Transaktionen, Prüf-Pipeline, typisierte Reparatur.
- StateFuse (arXiv 2607.05844): unveränderliche Historie, sichtbare Konflikte.
- MemDerive (arXiv 2610.25373): Benchmark mit Referenzableitung je Abfrage.

Der Testbed prüft deshalb nicht nur, ob die Mechanik funktioniert, sondern vor allem das, was dort fehlt: Rohbeobachtungen als Fundament und Unabhängigkeit der Belege.

## Ziel

Nachweisen, dass das Schichtgedächtnis bei schrittweise eingespieltem Wissen

1. **korrekt** ableitet: Jede Aussage folgt nachvollziehbar aus L0,
2. **verlustfrei** bleibt: Der inkrementell aktualisierte Stand ist nach jedem Schritt identisch mit einer kompletten Neuberechnung aus L0,
3. **schnell** genug ist: Laufzeit je Schritt wird gemessen und protokolliert,
4. **nutzbar** ist: Fragen werden über die MCP-Werkzeuge beantwortet, mit Herkunft.

Geprüft wird das System, nicht die Wahrheit der Inhalte. L0 hält fest, was Wikidata wann mit welcher Quelle behauptet hat.

## Datenausschnitt

- Entitäten: Hauptstädte der Staaten Europas (über Wikidata-Abfrage: Instanz von Hauptstadt bzw. Hauptstadt-Eigenschaft P36 der europäischen Staaten). Liste beim ersten Lauf einfrieren und als `testbed/entities.json` committen.
- Eigenschaften:
  - P1082 Einwohnerzahl (mit Qualifikator Zeitpunkt P585 und Quellen)
  - P2046 Fläche
  - P17 Staat
  - P6 Regierungschef/Bürgermeister (mit Start- und Endzeit)
- Zeitraum: Revisionen der letzten zehn Jahre.

## Phase 1: Daten holen

Skript `testbed/fetch.py` (Python 3.12, `requests`).

1. Für jede Entität die Revisionsgeschichte über die MediaWiki-API von wikidata.org holen (`action=query&prop=revisions`, mit `rvprop=ids|timestamp|user|comment|content`, `rvslots=main`, paginiert über `rvcontinue`).
2. Je Revision die Claims der vier Eigenschaften extrahieren und gegen die vorherige Revision diffen. Ergebnis je Änderung: Statement-ID, Eigenschaft, Wert, Qualifikatoren, Referenzen, Rang, Art der Änderung (hinzugefügt, geändert, entfernt).
3. Ausgabe als chronologischer Strom `testbed/data/stream.jsonl`, eine Zeile je Änderung.
4. Höflich abrufen: aussagekräftiger `User-Agent` mit Kontakt, höchstens eine Anfrage pro Sekunde, Ergebnisse cachen (`testbed/data/cache/`), damit erneute Läufe nichts neu laden.
5. `testbed/data/` nicht committen, nur `entities.json` und ein Manifest mit Anzahl Revisionen und Hash des Stroms.

## Phase 2: Abbildung auf L0

Jede Zeile des Stroms wird eine Beobachtung:

| Feld | Inhalt |
| --- | --- |
| `kind` | `source` (hinzugefügt/geändert) bzw. `retraction` (entfernt, mit `supersedes_observation_id` auf die vorige Beobachtung desselben Statements) |
| `term_id` | Ontologie-Begriff je Eigenschaft, z. B. `place.population` |
| `payload` | Entität, Wert, Einheit, Qualifikatoren, Rang, Revisions-ID |
| `conditions` | Zeitpunkt aus Qualifikator P585, sonst leer |
| `lineage_key` | erste Referenz (z. B. Statistikamt-URL bzw. `stated in`), sonst `wikidata-user:<name>` |
| `observed_at` | Zeitstempel der Revision |

Ontologie in `testbed/ontology.sql`: `place`, `place.population`, `place.area`, `place.country`, `place.head_of_government`, dazu die abgeleiteten Begriffe aus Phase 3.

## Phase 3: Ableiter

Als registrierte `derivers`, jeweils deterministisch (`kind = computation` bzw. `rule`):

**L1**

- `current_value`: je Entität, Eigenschaft und Zeitpunkt der aktuell gültige Wert. Bevorzugter Rang vor normalem. Gibt es mehrere Werte mit verschiedenen Herkunftslinien und Abweichung über 1 %, wird die Aussage `contested`.
- `population_series`: Zeitreihe der Einwohnerzahl je Stadt.

**L2**

- `population_density`: Einwohner / Fläche, hängt von beiden L1-Aussagen ab.
- `growth_rate`: Wachstum je Stadt über verfügbare Zeitpunkte.
- `ranking_by_population`: Rangliste der Hauptstädte je Jahr. Hängt von allen Städten ab und ist damit der Stresstest für breite Invalidierung.

**Live (nicht gespeichert)**

- Beantwortet Abfragen wie: Welche Hauptstadt ist seit 2018 am stärksten gewachsen? Wer war am Stichtag X Bürgermeister von Y? Antwort immer mit Ableitungspfad und Release-ID.

## Phase 4: Worker

`testbed/worker.py`: echter Worker statt Simulation.

1. Schleife: `route_outbox()`, dann Jobs mit `FOR UPDATE SKIP LOCKED` holen, kleinste Tiefe zuerst.
2. Ein Job wartet, solange eine seiner Eingaben selbst `stale` ist.
3. Ableiter als Python-Funktionen je `derivers.name`, Ergebnis über `record_claim_version()`.
4. `NOTIFY outbox` als Weckruf, zusätzlich Polling alle 5 s als Rückfallebene.

## Phase 5: Abspielen und prüfen

`testbed/replay.py` spielt `stream.jsonl` in Schritten ein (Standard: ein Kalendermonat je Schritt, per Parameter wählbar) und wartet, bis keine Jobs mehr offen sind. Nach jedem Schritt laufen vier Prüfungen:

| Prüfung | Verfahren | Bestanden, wenn |
| --- | --- | --- |
| Verlustfreiheit | Zweite Datenbank `lm_ref` wird aus dem bisherigen L0 komplett neu berechnet; aktive Aussagen beider Datenbanken vergleichen (Begriff, Subjekt, Bedingungen, Wert, Status) | identisch |
| Herkunft | Für jede aktive Aussage `provenance()` bis L0 | jede Aussage hat mindestens eine nicht zurückgezogene L0-Wurzel |
| Gegenprobe | Stichprobe von 20 aktuellen Werten gegen die Wikidata-API zum Revisionszeitpunkt | übereinstimmend |
| Laufzeit | Zeit vom Einspielen bis keine offenen Jobs, Anzahl Jobs, maximale Tiefe | protokolliert, Grenzwert siehe Abnahme |

Ergebnis je Schritt als Zeile in `testbed/results/run-<datum>.csv`: Schritt, Zeitraum, neue Beobachtungen, Rückzüge, Jobs, maximale Tiefe, Laufzeit in ms, Ergebnis jeder Prüfung.

## Phase 6: Störungen

Nach dem regulären Durchlauf eigene Fälle als zusätzliche Ströme in `testbed/faults/`, je mit erwartetem Ergebnis:

1. **Vandalismus:** Einwohnerzahl einer Stadt auf das Zehnfache, eine Revision später zurückgesetzt. Erwartet: Dichte und Rangliste kurz falsch, danach wieder identisch mit dem Stand davor.
2. **Rückzug einer Quelle:** alle Beobachtungen einer Herkunftslinie zurückziehen. Erwartet: nur davon abhängige Aussagen werden neu berechnet, Rest unberührt (Jobanzahl prüfen).
3. **Widerspruch:** zweiter Wert mit anderer Herkunftslinie, 5 % abweichend. Erwartet: `contested` und ein Prüfeintrag.
4. **Neue Eigenschaft:** Abonnement für einen neuen Begriff, z. B. Höhe über dem Meer (P2044), während des Laufs registrieren. Erwartet: neue Beobachtungen erreichen den Ableiter ohne bestehende Kante.
5. **Modellwechsel-Simulation:** neue Version eines Ableiters im Schattenmodus. Erwartet: Abweichungen als `shadow_diff`, aktive Aussagen unverändert.

## Phase 7: Nutzung über MCP

Minimaler MCP-Server `testbed/mcp_server.py` mit `query_claims`, `get_provenance` und `get_history` gemäß `docs/mcp-interface.md`. Abnahme mit zehn festen Fragen in `testbed/questions.md`, z. B. „Welche Hauptstadt hatte am 1.1.2020 die höchste Bevölkerungsdichte, und worauf beruht das?“ Jede Antwort muss Werte und Revisions-IDs nennen, die mit `provenance()` übereinstimmen.

## Abnahme

- Alle Schritte des regulären Durchlaufs: Verlustfreiheit und Herkunft grün.
- Alle fünf Störungsfälle: erwartetes Ergebnis erreicht.
- Laufzeit: Annahme ≤ 5 s je Monatsschritt auf einem Laptop; Wert nach dem ersten Lauf festlegen.
- `make testbed` führt alles von Phase 1 bis 6 reproduzierbar aus, `make testbed-offline` nutzt nur den Cache.

## Testdomäne 2: Wissenschaft mit Rückzügen

Ziel: zeigen, wie ein zurückgezogenes Paper eine Welle durch abgeleitetes Wissen schickt. Gleiche Phasen und Prüfungen wie oben, eigenes Verzeichnis `testbed/science/`.

**Daten**

- OpenAlex (Works mit Referenzen, Konzepte/Topics, Veröffentlichungsdatum), API ohne Schlüssel, höflich abrufen.
- Retraction-Watch-Datenbank über Crossref (offene CSV), mit Rückzugsdatum und Grund.
- Ausschnitt: ein abgegrenztes Thema mit bekannten Rückzügen (Vorschlag: ein OpenAlex-Topic mit mindestens 30 zurückgezogenen Arbeiten im Zeitraum 2010–2025). Auswahl begründen und als `entities.json` einfrieren.

**L0**

- `source`: je Paper Metadaten, Abstract, Referenzliste; `lineage_key` = Autorengruppe bzw. Labor (erste und letzte Autorenschaft), damit Selbstzitate als eine Linie zählen.
- `retraction`: je Rückzug, `supersedes_observation_id` auf das Paper, `observed_at` = Rückzugsdatum.

**Ableiter**

- L1 `paper_claim`: Kernaussage je Paper aus dem Abstract. Einziger Modell-Ableiter im Testbed (`kind = model`, Prompt-Hash, `confidence_kind = raw`); Ergebnis über den Fingerabdruck wiederverwenden.
- L1 `cites`: Zitationskante als Aussage, deterministisch.
- L2 `supported_finding`: Aussage, die von mindestens zwei Papern mit verschiedener Linie gestützt wird; Gruppierung über Topic und Ähnlichkeit der L1-Aussagen.
- L3 `research_basis`: je Paper, auf wie viele noch gültige Befunde es sich stützt.

**Abspielen:** chronologisch nach Veröffentlichung, Rückzüge zu ihrem Datum. Zusätzlich zu den allgemeinen Prüfungen:

- Nach jedem Rückzug: Anzahl betroffener Aussagen je Tiefe protokollieren.
- `supported_finding` mit nur noch einer Linie muss in die Prüfwarteschlange fallen.
- Modellaufrufe zählen; ein erneuter Lauf mit unveränderten Daten darf keinen neuen Aufruf erzeugen.

**Grenze:** Die Kernaussagen sind modellgeneriert und können falsch sein. Geprüft wird die Mechanik der Rückzugswelle, nicht die inhaltliche Richtigkeit.

## Testdomäne 3: Software-Sicherheitswissen

Ziel: täglich echte Änderungen, tiefe Abhängigkeitsketten und direkter Nutzen für Agenten, die Code schreiben. Gleiche Phasen und Prüfungen, eigenes Verzeichnis `testbed/security/`.

**Daten**

- OSV (osv.dev): Schwachstellen mit betroffenen Versionsbereichen, Änderungshistorie über `modified`, Rückzüge über `withdrawn`. Vollständige Exporte je Ökosystem als ZIP.
- deps.dev bzw. Paketregister (Vorschlag: npm oder PyPI) für Paketversionen und Abhängigkeiten.
- Ausschnitt: die 200 meistgenutzten Pakete eines Ökosystems mit transitiven Abhängigkeiten, Zeitraum zwei Jahre.

**L0**

- `source`: je Paketversion Metadaten und deklarierte Abhängigkeiten; je Schwachstelle jede Fassung des OSV-Eintrags (neue Fassung bei geändertem `modified`). `lineage_key` = meldende Quelle (z. B. GitHub Advisory, PyPA, NVD).
- `retraction`: bei `withdrawn` sowie bei Fassungen, die einen Versionsbereich verkleinern.

**Ableiter**

- L1 `resolved_dependencies`: aufgelöster Abhängigkeitsbaum je Paketversion, deterministisch nach den Regeln des Ökosystems (Annahme: neueste passende Version zum Stichtag).
- L1 `affected`: ob eine Paketversion von einer Schwachstelle direkt betroffen ist.
- L2 `transitively_affected`: betroffen über irgendeine Abhängigkeit, mit Pfad.
- L3 `safe_upgrade`: kleinste Version ohne bekannte Schwachstelle mit Schweregrad ab „hoch“.

**Abspielen:** tageweise. Zusätzlich zu den allgemeinen Prüfungen:

- Gegenprobe gegen die OSV-Abfrage-API für eine Stichprobe von Paketversionen zum jeweiligen Stand.
- Rückzug einer Schwachstelle muss alle `transitively_affected` darüber auflösen, sonst nichts.
- Dies ist der Hauptfall für breite Abhängigkeiten: Eine Schwachstelle in einem Basispaket betrifft tausende Aussagen. Bündelung hier zuerst messen.

**Grenze:** Die Auflösung von Abhängigkeiten ist vereinfacht und entspricht nicht exakt dem Paketmanager. Abweichungen dokumentieren, nicht nachbauen.

## Reihenfolge der Testdomänen

Erst Domäne 1 (Wikidata) vollständig, weil sie die Mechanik am einfachsten prüfbar macht. Dann Domäne 3 (Sicherheit) für Breite und Tiefe des Graphen, zuletzt Domäne 2 (Wissenschaft) mit dem Modell-Ableiter. Die Engpassmessung läuft für alle drei, der Bericht vergleicht sie.

## Schwachstellen und Gegenmaßnahmen

Acht bekannte Schwachstellen des Entwurfs. Jede Gegenmaßnahme wird als eigene Schemadatei (`schema/005_…` ff.) und mit eigenem Testfall in `testbed/weaknesses/` umgesetzt. Kritisch sind 1 und 6, sie zuerst.

| # | Schwachstelle | Gegenmaßnahme | Testfall |
| --- | --- | --- | --- |
| 1 | Zitierte Evidenz wird nur auf Existenz geprüft, nicht auf Relevanz | Evidenz muss auf eine konkrete Stelle zeigen (Feld, Wert oder Textspanne). Ein unabhängiger Prüf-Ableiter (anderes Modell oder Regel) bewertet je Beleg „stützt / stützt nicht“; berechenbare Aussagen werden aus der Evidenz nachgerechnet. Trefferquote je vorschlagendem Modell wird geführt; Modelle mit hoher Fehlerquote landen immer in der Prüfwarteschlange | Vorschlag mit echten, aber unpassenden Belegen muss abgelehnt werden |
| 2 | Aufnahme ist schon Interpretation | Nur der Rohinhalt ist L0 (Abstract, Datensatz). Jede Extraktion ist L1 und damit versioniert und invalidierbar. Zwei unabhängige Extraktoren je Aussage; Abweichung = `contested` | Extraktor-Version wechseln: nur abhängige Aussagen ändern sich, L0 bleibt |
| 3 | Unabhängigkeit zu naiv gezählt | Herkunft als Graph statt Schlüssel: Datensatz, Methode, Instrument und Autorengruppe sind eigene Beobachtungen. Unabhängig sind Belege mit disjunkten Vorfahren. Plötzliche Häufungen gleichlautender Belege werden markiert | Zehn „Labore“ auf demselben Datensatz zählen als eine Linie |
| 4 | Ontologie als Single Point of Failure | Ontologieänderungen sind selbst Beobachtungen. Begriffe werden nie gelöscht, nur abgekündigt mit Abbildung auf Nachfolger; der Router nutzt alte und neue Begriffe. Der Gärtner schlägt neue Begriffe vor, wenn viele Beobachtungen keinen passenden finden | Begriff aufteilen: kein Abonnement verliert Ereignisse |
| 5 | Identität von Aussagen zu streng | Bedingungen werden kanonisiert (Einheiten auf SI, Zahlen normalisiert, Toleranzklassen je Begriff). Gleichwertigkeit zweier Aussagen ist selbst eine abgeleitete, widerrufbare Aussage (`same_as`) | 300 K und 300,0 K ergeben eine Aussage, 300 K und 310 K zwei |
| 6 | Unsichtbare Abhängigkeiten durch Agenten | Der MCP-Server protokolliert je Sitzung, welche Versionen gelesen wurden (Read-Set). `record_episode` übernimmt das Read-Set automatisch als Kanten. Wird gelesenes Wissen ungültig, erhält die Episode bzw. der Agent eine Benachrichtigung | Agent liest Aussage, schreibt Episode; Rückzug der Aussage markiert die Episode als betroffen |
| 7 | `contested` verschiebt die Entscheidung nur | Die Live-Schicht entscheidet nach einer benannten, versionierten Entscheidungsregel (z. B. „neueste Messung“, „meiste unabhängige Linien“). Die Regel steht im Ableitungspfad der Antwort, Alternativen werden mitgeliefert, ein Agent kann „streng“ anfordern und bekommt dann keine Entscheidung | Gleiche Frage mit zwei Regeln liefert nachvollziehbar verschiedene Antworten |
| 8 | Kaskadenstürme | Bündelung je Aussage und Schritt; inkrementelle Aggregate (nur Delta einrechnen statt neu summieren); Priorität nach Nutzung; während einer Welle wird aus dem letzten konsistenten Release gelesen; Schutzschalter ab einer Schwelle betroffener Aussagen mit Meldung | Schwachstelle in einem Basispaket (Domäne 3): Lesezugriffe bleiben konsistent, Laufzeit und Jobzahl werden mit und ohne Bündelung verglichen |

**Grenze:** Gegen gezielte, koordinierte Manipulation mit vielen echten, unabhängig wirkenden Quellen gibt es keine vollständige technische Lösung. Die Maßnahmen 1 und 3 erhöhen den Aufwand und machen Auffälligkeiten sichtbar.

## Vergleich mit dem Stand der Forschung

Zusätzlich zu den drei Testdomänen:

1. **MemDerive als Benchmark:** Daten und Prüfskripte übernehmen, layered-memory als zu testendes System anbinden. Ergebnis neben den veröffentlichten Werten berichten. Eigener Verlustfreiheitstest bleibt für die Testdomänen.
2. **Nutzen der Kaskade:** PACMI fand bei kleiner Gedächtnisgröße keinen signifikanten Effekt der Kaskade auf Endantworten. Für jede Testdomäne messen, ab welcher Größe und Tiefe die Kaskade Antworten gegenüber reiner Ablösung ohne Weitergabe messbar verbessert (Ablation: Kaskade aus, nur direkte Abhängige, vollständig).
3. **Unabhängigkeit der Belege:** in Domäne 2 messen, wie viele `supported_finding` nach Zählung unabhängiger Linien statt einfacher Belegzahl herabgestuft werden, und ob das zurückgezogene Befunde früher erkennt.

## Engpassmessung

Der Testbed soll schon im ersten Lauf zeigen, ob Postgres allein trägt. Zu messen und in `testbed/results/bottlenecks.md` zu berichten:

| Engpass | Messung | Hinweis auf Handlungsbedarf |
| --- | --- | --- |
| Breite Abhängigkeiten | Wie oft wird `ranking_by_population` je Schritt neu berechnet; Anteil der Jobs, deren Ergebnis im selben Schritt wieder überholt wird | mehr als eine Neuberechnung je Aussage und Schritt |
| Rauten im Graphen | Aussagen, die in einer Welle mehrfach neu berechnet werden; Abfragen, die einen halb aktualisierten Stand sehen | jeder Fall |
| Konsistenz beim Lesen | Abfragen während laufender Welle gegen Release-Stand vergleichen | jede Abweichung ohne Release-Bezug |
| Rekursive Suche | Laufzeit von `invalidate_dependents` und `provenance` gegen Kantenzahl; zusätzlich mit synthetisch auf das 10- und 100-Fache vervielfältigtem Graphen | überproportionaler Anstieg |
| Worker-Durchsatz | Jobs pro Sekunde, Wartezeit in der Warteschlange | Warteschlange wächst über Schritte hinweg |

Gegenmaßnahmen nur prototypisch und getrennt messbar: Bündelung (Jobs je Aussage und Schritt zusammenfassen, erst nach Abschluss der kleineren Tiefe rechnen) und, falls die rekursive Suche klemmt, ein Vergleich mit Apache AGE. Keine Graphdatenbank und kein Differential Dataflow einbauen; der Bericht soll nur sagen, welcher Engpass einen Wechsel begründen würde und ab welcher Größe.

## Arbeitsweise für Claude Code

- Phasen in dieser Reihenfolge, je Phase ein Commit mit lauffähigem Stand.
- Schemaänderungen nur als neue Datei `schema/004_….sql`, bestehende Dateien nicht umschreiben.
- Abweichungen vom Plan und offene Fragen in `docs/open-questions.md` eintragen, nicht stillschweigend entscheiden.
- Nach Phase 1 kurz stoppen und Umfang melden: Anzahl Entitäten, Revisionen und Änderungen im Strom.
