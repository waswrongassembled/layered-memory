# StateFuse

„StateFuse: Deterministic Conflict-Preserving Memory for Multi-Agent
Systems“, arXiv 2607.05844, v1 vom 07.07.2026, cs.AI/cs.CL/cs.MA. Keine
Begutachtung angegeben.

## Kernmechanismus

- Unveränderliches Log von Operationen mit vier Objektarten
  (Abschnitt 3.2): Evidence, Claim (Schlüssel Namespace + Subjekt +
  Prädikat; Wert, Konfidenz, Zeitstempel, Evidenzverweise, Herkunft),
  Retraction, Decision. Entscheidungen ändern nie den Wahrheitszustand.
- Merge ist reine Mengenvereinigung (Abschnitt 3.3), damit replikat-
  unabhängig.
- **Materialisierung:** aktive Claims je Schlüssel gruppieren; bei
  funktionalen Prädikaten mit mehr als einem Wert entsteht ein
  `ConflictSet`. Zurückgezogene Claims kommen nie in einen Konflikt.
- **Zwei Arten Rückzug:** exakt (eine Behauptung über `claim_id`) oder
  semantisch (`claim_ref`, alle gleichwertigen Behauptungen, auch später
  eintreffende). „No-resurrection“: Ein Rückzug, der vor seinem Ziel
  eintrifft, unterdrückt es trotzdem.
- **Identität:** `claim_ref` ist ein deterministischer Schlüssel aus
  Claim-Schlüssel und einem je Prädikat registrierten Wertvertrag
  (`normalize`, `equal`, funktional oder mehrwertig). Ein Prüfwerkzeug
  stellt sicher, dass diese Funktionen deterministisch sind. Konkrete
  Normalisierungsregeln: nicht gefunden.
- **Projektion** (Abschnitt 3.4): `build_view(state, constraints,
  resolver)` liefert gewählte Claims, ungelöste Konflikte und Begründungen.
  Resolver dürfen wählen, sich enthalten oder geschlossen scheitern, aber
  das Basisgedächtnis nie ändern. Ein optionaler Modell-Resolver ist auf
  strukturiertes JSON beschränkt; ungültige Ausgaben bleiben ungelöst.
- Kein bitemporales Modell (Ordnung über `op_id`). Keine Zählung
  unabhängiger Quellen.

## Evaluation und Ergebnisse

- Konfliktteilmenge von MemoryAgentBench, 282 Aufgaben (Tabelle 3).
  Konservativer StateFuse 64,9 % Genauigkeit, gleich wie einfaches
  Multi-Value-Register und Roh-Log; aggressive Variante 97,5 % wie
  „latest write“. Konflikt-Recall 100 % gegen 0 % beim Roh-Log.
- Synthetische Agentenschleife (50 Aufgaben, Tabelle 4): konservative
  Varianten nach Prüfung 100 % Erfolg, 0 % falsche Gewissheit;
  „latest write“ 60 % und 40 % falsche Gewissheit.
- Ablation Rückzugshandle (13 Korrekturaufgaben, Tabelle 5):
  `claim_id` 76,9 %, `claim_ref` 100 %.
- Ausdrücklich von den Autoren: Explizite Konfliktobjekte schlagen starke
  flache Mehrwert-Darstellungen bei der Antwortgenauigkeit nicht; der
  Nutzen liegt bei falscher Gewissheit und Nachvollziehbarkeit.

## Was wir übernehmen

- **Wertvertrag je Begriff** für Schwachstelle 5: Je Ontologie-Begriff
  `normalize`, `equal` (mit Toleranzklasse) und funktional/mehrwertig
  registrieren; daraus ein kanonischer Schlüssel. Das ersetzt den
  exakten JSON-Vergleich in `claims (… conditions)` und den 1-%-Schwellwert
  in `current_value` (Testbed Phase 3) durch eine benannte Regel je
  Begriff. Determinismus der Funktionen prüfen wie bei StateFuse.
- **Semantischer Rückzug mit No-resurrection:** Ein Rückzug auf einen
  kanonischen Schlüssel statt auf eine Beobachtungs-ID unterdrückt auch
  später eintreffende gleiche Werte. Relevant für Domäne 1 (Vandalismus,
  der mehrfach wiederkehrt) und Domäne 3 (zurückgezogene Schwachstelle,
  die über einen anderen Melder erneut kommt). Muss bewusst entschieden
  werden, weil es eine Unterdrückung künftiger Beobachtungen ist → ADR.
- **Resolver dürfen sich enthalten und nie schreiben:** Bestätigt
  Schwachstelle 7. Die Live-Schicht bekommt dieselbe Signatur: Regel,
  Ergebnis oder Enthaltung, Begründung, Alternativen.
- **Falsche Gewissheit als Messgröße** neben Genauigkeit, für Phase 7 und
  die Kaskaden-Ablation.

## Was wir anders machen und warum

- Konflikte entstehen bei uns nicht nur bei Projektion, sondern werden als
  Status `contested` gespeichert, weil Abhängige darauf reagieren müssen
  (Invalidierung). StateFuse hat keine abgeleiteten Schichten.
- Unabhängigkeit der Quellen zählt bei uns in den Konflikt hinein; bei
  StateFuse ist jede Evidenz gleich.
- Keine Mengenvereinigung über Replikate: wir haben eine Instanz
  (ADR-0011). Replikation ist kein Ziel.

## Was das für unsere Annahmen bedeutet

- `contested` ist kein Genauigkeitsgewinn. Das sollten wir nirgends
  behaupten. Der Nutzen ist geringere falsche Gewissheit und Prüfbarkeit;
  das muss in Phase 7 gemessen werden, nicht angenommen.
- Ein starker flacher Vergleich (Mehrwert-Register) ist Pflicht in jeder
  eigenen Auswertung. Für uns: „alle Werte mit Quelle zurückgeben, Modell
  entscheidet“ als Vergleichsarm in Phase 7.

## Code und Daten

`https://github.com/nZiben/statefuse`: öffentlich, Python ≥ 3.10,
Speicher InMemory, SQLite, JSONL, Adapter für Mem0, LangGraph, Letta,
Graphiti. **Keine Lizenz gefunden.** Benchmark-Daten im Repo nicht
gefunden (Unterordner nicht geöffnet). Keine Leistungsmessungen.
