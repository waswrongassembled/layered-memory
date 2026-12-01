# Arbeitsprotokoll

Chronologisch. Je Sitzung: was getan wurde, wie, mit welchen Quellen,
welche Befunde, was offen ist. Entscheidungen stehen in `docs/adr/`,
offene Fragen in `docs/open-questions.md`; hier nur der Weg dorthin.

## 01.12.2026 – Übernahme, Aufgaben 1–4

**Ausgangslage.** Repo mit Konzept (README, Architektur, 12 ADRs), Schema
`001–003`, zwei SQL-Beispielen. `docs/testbed-plan.md` fehlte zunächst;
Arbeit angehalten und nachgefragt. Auftraggeber hat die Datei nachgereicht,
unverändert committet (`c6c6bf1`).

**Umgebung.** Postgres 16.15 (Homebrew) lag vor, lief aber nicht. Gestartet
mit `brew services run postgresql@16` (kein Autostart beim Login).
`./scripts/test.sh lm_test` danach grün.

**Aufgabe 1 – CLAUDE.md** (`137f749`). Kurzfassung mit Verweisen auf
`docs/`. Dazu `.gitignore` für `.DS_Store` und `testbed/data/` (laut
Testbed-Plan nicht zu committen).

**Aufgabe 2 – Konsistenzprüfung** (`94656bc`, `docs/review-2026-12-01.md`).
Vorgehen: alle Dokumente, Schema und Beispiele vollständig gelesen und
gegeneinander abgeglichen; Verdachtsfälle im Schema am Code begründet, einen
an der Datenbank nachgewiesen. Ergebnis: 9 Befunde Schwere A, 11 Schwere B,
14 Schwere C. Wichtigste:

- A1 nachgewiesen: Die Rolle `lm_reader` kann mit Scope „Projekt B“ über
  `invalidate_dependents` (security definer, für alle Funktionen
  freigegeben) Versionen in Projekt A auf `stale` setzen und Jobs anlegen.
  Test: `set role lm_reader; set app.scope = <Projekt B>; select
  invalidate_dependents(p_observation_id => <öffentliche Beobachtung>)` →
  4 betroffene Versionen, 2 davon in Projekt A. Die Test-DB `lm_test` ist
  danach verändert; `scripts/test.sh` baut sie neu.
- A2: Testbed-Plan schreibt Wikidata-Benutzernamen in `lineage_key` im
  `public`-Scope (Datenschutz).
- A4/A5: keine Abbruchregel bei unverändertem Wert; Jobtiefe = kürzester
  statt längster Pfad. Beides verfälscht Kaskaden- und Rautenmessung.
- A7: Korrekturen ohne `kind = retraction` zählen weiter als Evidenz, die
  Herkunftsprüfung in Phase 5 wäre trivial grün.
- A8: Schattenmodus überschreibt aktive Aussagen.
Nichts davon ist umgesetzt; Entscheidung beim Auftraggeber.

**Aufgabe 3 – Forschungsstand** (`docs/research/`). Vorgehen: vier
Leser parallel auf arXiv-Abstract + HTML-Fassung, Auftrag: nur belegte
Angaben mit Abschnitt/Tabelle, Unbelegtes als „nicht gefunden“. Code-
und Datenlinks aus den Papern aufgerufen. Grenzen: Die HTML-Fassungen waren
teils abgeschnitten; Angaben aus Anhängen und späten Abschnitten stammen
aus einer Zusammenfassung und sind in den Dateien so markiert. PDFs nicht
gelesen.

Geprüft: Alle vier arXiv-IDs existieren und passen zur Beschreibung in
`prior-art.md`. Befunde:

- PACMI: Kaskaden-Ablation 3 vs. 11 Fehler, p = 0,057, bei 6 Einträgen je
  Fall; neue Evidenz in 98,7 % der Kontexte. Kein Code veröffentlicht.
- MemTX: keine Read-Sets (anders als in `prior-art.md` unter
  „Schwachstelle 6“ angedeutet); Evidenzprüfung nur über Schwellwerte.
  Ablation kaskadierender Rollback rund −11 Punkte (nur Zusammenfassung).
  Code öffentlich, ohne Lizenz.
- StateFuse: Konflikte bei Projektion, Resolver enthalten sich; kein
  Genauigkeitsgewinn gegenüber Mehrwert-Register (eigene Aussage der
  Autoren). Code öffentlich, ohne Lizenz.
- MemDerive: synthetisch, Eingabe natürlichsprachlich, Datalog-Referenz,
  festes externes Antwortmodell; Refresh bei impliziten Änderungen 41,1 %.
  Daten nur auf anonymem Host, Inhalt nicht lesbar.

Folge für unsere Annahmen: Die Kaskade muss dort gemessen werden, wo die
geänderte Grundlage nicht im Antwortkontext steht. Eingetragen in
`open-questions.md` #13 und #14; `prior-art.md` aktualisiert.

**Aufgabe 4 – Roadmap** (`docs/roadmap.md`). M0 Kernkorrekturen aus dem Review vor das Testbed gestellt, weil A4, A5, A7 und A8 die Messungen verfälschen würden. MCP minimal mit Read-Sets (M4) vor die Störfälle gezogen, weil Schwachstelle 6 ohne Server nicht testbar ist. Fünf Entscheidungspunkte E1–E5; E2 (Kaskaden-Ablation) entscheidet über den weiteren Weg.

**Offen für den Auftraggeber**: siehe Bericht am Ende der Sitzung und
`docs/roadmap.md`, Abschnitt „Entscheidungen“.

## 01.12.2026 – Entscheidungen des Auftraggebers, A1 behoben

**Entschieden:** (1) Datenschutz Wikidata wie empfohlen → ADR-0013.
(2) M0 vor Testbed-Phase 2, Scope-Lücke sofort schließen. (4) ADRs 0001,
0002, 0003, 0006, 0008, 0011 angenommen. (5) `scripts/test.sh` bleibt
Kerntest, `make test` ab M2.

**A1 behoben.** `schema/004_function_privileges.sql`: Ausführungsrecht
auf alle Funktionen für `PUBLIC` und `lm_reader` entzogen, auch für
künftige Funktionen; `lm_reader` bekommt nur lesende Funktionen zurück;
`invalidate_dependents` mit festem `search_path`. Ursache war neben dem
`grant` in `003` das Standardrecht von `PUBLIC` auf Funktionen.
Regressionstest `examples/03_function_privileges.sql`: ohne `004` rot
(„lm_reader durfte ausführen: select invalidate_dependents…“), mit `004`
grün. Der Trigger-Pfad (Rückzug → Welle) läuft weiter. Offen: Eine
eigene Worker-Rolle mit Schreibrechten gibt es noch nicht; bis M2 schreibt
der DB-Eigentümer.

**Offen (3): Empfehlung zu A4 „Abbruch bei unverändertem Wert“.**
Vorbild: „early cutoff“ in inkrementellen Build-Systemen. Vorschlag:
- Markierung bleibt wie in ADR-0003 sofort transitiv `stale` (Leser sehen
  nichts Veraltetes als aktuell).
- Ergibt die Neuberechnung einer Aussage denselben Wert und Status, wird
  trotzdem eine neue Version mit den neuen Kanten geschrieben (Herkunft
  bleibt ehrlich).
- Ein Abhängiger, dessen geänderte Eingaben alle „gleichwertig ersetzt“
  sind, wird nicht neu berechnet, sondern bekommt eine neue Version mit
  gleichem Wert und umgehängten Kanten, ohne Aufruf des Ableiters. Damit
  bricht die Welle dort ab, und `provenance()` zeigt auf die aktuellen
  Wurzeln.
- Nur zulässig für Ableiter, die ausschließlich Werte ihrer Eingaben lesen.
  Ableiter, die Herkunftslinien lesen (`current_value` mit `contested`,
  `supported_finding`), deklarieren das und werden immer neu berechnet.
- „Gleich“ zunächst exakter JSON-Vergleich, später Wertvertrag je Begriff
  (Schwachstelle 5).
- Abschaltbar, damit die Kaskaden-Ablation (M6) mit und ohne messen kann.
Verworfen: alte Version weiterverwenden (Herkunft zeigt dann auf
zurückgezogene Wurzeln); Abhängige gar nicht markieren (widerspricht
ADR-0003).

**Offen (6): Wo Kosten entstehen.** Nur bei Modellaufrufen; Datenquellen
und Postgres kosten außer Rechenzeit und Platte nichts (OpenAlex- und
OSV-Bedingungen noch nicht geprüft):
- M6 Kaskaden-Ablation: festes Antwortmodell über alle Arme und Fragen.
- M8 Wissenschaft: Extraktion je Paper (zwei Extraktoren laut
  Schwachstelle 2), Relevanzprüfung je Beleg (Schwachstelle 1).
- M9 MemDerive: festes externes Antwortmodell des Benchmarks (GPT-5.6
  Sol); laut Paper zweistellige Dollarbeträge je Lauf und System (nur
  Zusammenfassung gelesen).
Beträge erst nach Festlegung von Fragenzahl bzw. Themenausschnitt
schätzbar; keine Preise aus dem Gedächtnis.
