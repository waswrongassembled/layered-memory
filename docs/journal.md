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

## 01.12.2026 – ADR-0014, M0, Testbed Phase 1

**Freigabe:** ADR-0014 nach Empfehlung, danach M0 und Phase 1.

**Sicherheitshinweis zu `004`** (automatische Prüfung): `alter default
privileges in schema public revoke … from public` ist wirkungslos, weil
schema-bezogene Standardrechte das globale Recht von PUBLIC nicht
entziehen können. Bestätigt: `examples/99_privilege_allowlist.sql` ist
ohne die Korrektur rot. Behoben mit `schema/005_default_privileges.sql`
(globaler Eintrag für die Migrationsrolle). Die Allowlist-Prüfung läuft
als letztes Beispiel und schlägt an, sobald `lm_reader` eine nicht
freigegebene Funktion ausführen darf.

**M0** (`5bb0cd4`): `006` (A5 Tiefe, A7 `observation_is_current`, A10),
`007` (Jobs mit Lease, Bereitschaft, verlorenes Update aus C10), `008`
(ADR-0014, Schattenpfad A8, `retract_claim` A9). Neuer Befund A10 beim
Arbeiten an A7: `claim_evidence` lief als View mit Eigentümerrechten,
`lm_reader` aus Projekt B sah 8 statt 6 Versionen. Regressionstests in
`examples/04_core_fixes.sql`. Ein Testfehler war ein Artefakt: `now()` ist
in einer Transaktion konstant, eine Lease von 0 s läuft im selben
`DO`-Block nie ab; Test nutzt jetzt eine negative Lease. Gegenprobe „rot
ohne Korrektur“ nur für A1, A10 (an der DB) und die Allowlist gemacht;
für A4/A5/A7/A8/A9 prüfen die Tests neue Funktionen, die es vorher nicht
gab.
Offen aus M0: A3 (Löschung abgeleiteter Inhalte) braucht ein ADR und eine
Entscheidung; A6 (Statushistorie) ist nicht Teil von M0.

**Phase 1:**
- Umgebung: Python 3.12 fehlt, 3.15 verwendet; venv unter
  `~/.venvs/layered-memory`; Daten unter `~/layered-memory-data`, weil das
  Repo in iCloud Drive liegt.
- API-Grenzen vorab geprüft (`action=paraminfo`): `rvlimit` bis 500,
  mit Inhalt 50 je Anfrage.
- Entitäten: erste Regel lieferte 50 Paare, darunter das historische
  Königreich Großbritannien (Q161885) mit London. Regel um P576 ergänzt,
  neu eingefroren: 49 Staaten, 49 Hauptstädte.
- Survey ohne Inhalt (172 Anfragen): 50.209 Revisionen im Fenster
  01.12.2016–01.12.2026, 13,17 GB Rohinhalt. Größte Items: Q1085
  (0,97 GB), Q649 (0,88 GB), Q90 (0,79 GB). Laufzeit 50 min statt etwa
  3 min wegen lokalem Netzausfall (DNS-Fehler um 07:37); Wiederholung
  hat gegriffen.
- Probelauf mit Inhalt (Q1844, Q1848): 762 Revisionen, 18 Anfragen,
  47 s, 104 KB Cache, 44 Änderungen im Strom. Daraufhin Volllauf
  gestartet (mit `caffeinate`).
- Volllauf beendet (bis 09:48, 97,7 min, Exit 0): 49 Hauptstädte, 1.171
  Netzanfragen, 50.209 Revisionen im Fenster, davon 3 nicht lesbar
  (versteckt). Strom: 7.292 Zeilen (733 Ausgangszustand; added 2.826,
  changed 3.643, removed 823). Nach Eigenschaft: P1082 4.962, P17 961,
  P6 914, P2046 304, P2044 151. Platte: Cache 203 MB, Strom 7,6 MB (statt
  13,17 GB Rohinhalt). sha256 des Stroms im Manifest. Strom enthält keine
  Benutzer- oder Kommentarfelder (grep geprüft).
- Auffällig: P1082 macht 68 % des Stroms aus; P6 (Regierungschef) ist
  personenbezogen, aber öffentliches Amt und Wikidata-Item – für ADR-0013
  relevant nur, falls Linien daraus abgeleitet würden.

## 01.12.2026 – Testbed Phase 2 (L0)

- `testbed/load_l0.py`: Strom → `observations`, IDs per uuid5 aus
  Statement, Revision und Änderungsart, damit Läufe und `lm_ref`
  dieselben IDs haben. `testbed/ontology.sql` mit sechs Begriffen unter
  `place`. `Makefile` mit `test` und `testbed-l0`.
- Lauf: 7.292 Beobachtungen in 4 s (6.469 `source`, 823 `retraction`),
  2.003 aktuelle `source`-Beobachtungen, 385 Herkunftslinien, DB 18,6 MB.
  Zweiter Lauf fügt nichts ein (idempotent). Noch keine Jobs, weil noch
  keine Ableiter abonniert sind.
- Befund: 47 % ohne Referenz → eine Linie `wikidata:unreferenced`.
  Häufigste Linien: statistiques.public.lu, grao.bg, zwei Wikidata-Items
  als „stated in“. Details und Annahmen: open-questions #17.

## 01.12.2026 – Ansicht (Stufe 1)

- Wunsch: das Ganze bildlich ansehen können. Entscheidung: lokale,
  eigenständige HTML-Datei aus der Testbed-DB (`testbed/viz.py` +
  `viz_template.html`, `make viz`), ohne Server und ohne externe
  Bibliotheken; Daten bleiben unter `$LM_DATA_DIR/viz/`. Ortsnamen in
  `testbed/labels.json` (eine API-Anfrage, `wbgetentities`, nur Labels
  de/en).
- Stufe 1 zeigt L0: Kennzahlen, Beobachtungen je Monat nach Eigenschaft,
  Stadt × Jahr (Klick öffnet Stadt), Herkunftsstränge je Statement mit
  Überholungskette, Rückzügen, Stichtag und Linie.
- Erste Einsichten aus der Ansicht: Spitzen Anfang 2018 und Ende 2025
  sind Massenbearbeitungen (Wien: alle historischen Einwohnerzahlen 2018
  in einem Schritt geändert); Luxemburg hat mit 766 die meisten
  Beobachtungen. Solche Wellen sind der natürliche Stresstest für die
  Kaskade.
- Geplant: Stufe 2 (nach Phase 3) Schichtgraph L0 → L1 → L2 für eine
  Aussage mit `provenance()`; Stufe 3 (nach Phase 5) Wellen je
  Abspielschritt (welche Aussagen `stale`, Jobs, Ableiter-Aufrufe vs.
  Fortschreibungen nach ADR-0014).

## 01.12.2026 – Testbed Phase 3 (Ableiter)

- `testbed/derivers.py`: fünf Ableiter (current_value, population_series,
  population_density, growth_rate, ranking_by_population), je
  `targets`/`gather`/`compute`; `compute` rein und ohne DB getestet
  (`test_derivers.py`, 17 Tests). Registrierung idempotent aus Python
  (`register`), Abonnements ohne Unterbegriffe. Neue Begriffe und Index
  `observations_term_entity` in `testbed/ontology.sql`.
- Probelauf current_value über alle 1.346 Ziele (ohne Schreiben):
  zunächst Bern 2024 = 4.419 Einwohner, weil Stadtteil-Werte (P518) als
  Gesamtzahl galten. Regel ergänzt (P518/P1539/P1540 ausschließen). Danach
  1.312 Aussagen, 34 ohne gültigen Wert, 12 `contested`. Regeln:
  open-questions #18.
- Einheiten-QIDs per `wbgetentities` geprüft statt aus dem Gedächtnis;
  dabei zwei Eingabefehler in Wikidata gefunden („2021“, „Metra“ als
  Einheit).

## 01.12.2026 – Testbed Phase 4 (Worker)

- `testbed/worker.py`: `route_outbox` → `claim_jobs` (Limit 1) → Ableiter
  → `record_claim_version`/`retract_claim`/`carry_forward_claim_version`
  → `complete_job`, je Job eine Transaktion; Fehler über `fail_job`
  (Versuch wird nach Rollback neu gezählt). `--until-idle` für Abspielen,
  sonst `LISTEN outbox` + Polling alle 5 s.
- Ausgangszustand + Dez. 2016 (837 Beobachtungen): 1.825 Jobs, 576
  Aussagen, 4,8 s, nichts `stale`, keine offenen oder fehlgeschlagenen
  Jobs.
- Gesamter Strom danach in einem Stück (6.455 Beobachtungen): 10.524
  Jobs in 126 s; Endstand 1.522 Aussagen (1.156 Einwohnerzahlen, je 49
  Zeitreihen/Dichten/Staaten/Regierungschefs, 47 Wachstumsraten, 17
  Ranglisten), 12 `contested`, 51 zurückgezogen, 0 ohne L0-Wurzel.
- Absturztest (M2-Abnahme): Abbruch nach 700 Jobs bzw. im 900. Job vor
  dem Commit → Neustart → gleicher Endstand (md5 über alle aktuellen
  Aussagen). `make testbed-crash`.
- Befunde (Early Cutoff greift beim Laden in einem Stück nicht;
  `claim_jobs` skaliert mit der Warteschlange): open-questions #19.

## 01.12.2026 – Ansicht Stufe 2 (Herkunftsbaum)

- `viz.py` exportiert zusätzlich aktuelle Aussagen und ihre Kanten
  (1.471 Aussagen, 2.945 Kanten). Neuer Abschnitt „Herkunftsbaum“: eine
  Aussage rechts, Schichten nach links bis L0, Kanten nach Rolle
  eingefärbt, Klick macht eine Aussage zur Wurzel.
- Beispiel Wien: Dichte 4.890 /km² beruht auf 2 Beobachtungen einer Linie
  (statistik.at); Wachstum 1,23 %/Jahr auf 30 Aussagen und 29
  Beobachtungen aus 3 Linien, die meisten aus einer Massenbearbeitung
  (Rev. 681482569, 19.05.2018) ohne Referenz.
- Befund: doppelte Jahre in Zeitreihen (26 Paare), open-questions #20.

## 01.12.2026 – Testbed Phase 5 (Abspielen und Prüfen)

- `testbed/replay.py`: Strom monatsweise (120 Schritte, erster Schritt =
  Ausgangszustand + Dez. 2016), je Schritt Laden, Worker bis Leerlauf,
  vier Prüfungen, Zeile in `testbed/results/run-<datum>.csv`.
- Abweichung vom Plan: Verlustfreiheit nicht gegen eine zweite DB
  `lm_ref`, sondern gegen eine vollständige Neuberechnung im Speicher
  (`testbed/reference.py`) mit denselben reinen compute-Funktionen, ohne
  Jobs/Kaskade. Prüft genau das Inkrementelle (Routing, Invalidierung,
  Fortschreibung, Worker) und dauert 0,2 s statt ~1 min je Schritt.
- Abweichung vom Plan: Gegenprobe offline gegen die gecachten
  Wikidata-Revisionen am Schrittende (20 je Schritt, 2.400 gesamt) statt
  2.400 API-Anfragen. Prüft Diff → L0 → aktueller Wert gegen den
  Wikidata-Stand (= Extraktionsprobe Review B7).
- Lauf 1 (Stichtage wie in Wikidata): alle 120 Schritte verlustfrei, mit
  L0-Wurzel, Probe 2.400/2.400. 19.397 Jobs, 15.078 Ableiter-Aufrufe,
  548 Fortschreibungen ohne Aufruf (ADR-0014 greift bei Monatsschritten,
  anders als beim Laden in einem Stück), 0 Fehler. Median 134 ms/Monat,
  p95 1,0 s, max 7,9 s (Juni 2018, Wiener Massenbearbeitung, 2.014 Jobs).
- Gemeinsame Durchsicht von open-questions mit dem Nutzer (Multiple
  Choice mit Empfehlungen): alle Empfehlungen angenommen, bei #14 alle
  vier Übernahmen. Entscheidungen direkt in open-questions vermerkt.
- #20 umgesetzt (Stichtag → Jahr in `derivers.claim_conditions`). Lauf 2:
  weiterhin alles grün, 1.445 Aussagen, 28 `contested` (vorher 12),
  552 Fortschreibungen, Median 145 ms, max 7,8 s.

## 01.12.2026 – E1: claim_jobs, Engpassbericht

- `schema/009_claim_jobs_scaling.sql`: Kandidaten in Reihenfolge (Tiefe,
  ID), `job_ready` nur bis zum Limit. Lauf `run-2026-12-01-e1`: Max 7,8 s
  → 2,2 s, erster Schritt 4,3 s → 1,2 s, Median 127 ms, gleiches
  Ergebnis, alle Prüfungen grün. Grenze 5 s je Monat eingehalten (E1).
- `testbed/results/bottlenecks.md`: Postgres trägt Domäne 1; kein Grund
  für Graphdatenbank/Queue. Early Cutoff greift nur in Schritten (552
  Fortschreibungen monatsweise, 0 in einem Stück). Messlücken: Mehrfach-
  berechnung je Schritt, Lesen während Welle (M4), synthetische
  Vervielfachung (#6).
- Panne beim Messen: `EXPLAIN ANALYZE select invalidate_dependents(…)`
  führt die Funktion aus und hat in `lm_testbed` Aussagen auf `stale`
  gesetzt. Nur Testdaten; Worker bis Leerlauf, danach verlustfrei.
  Lehre: schreibende Funktionen nur in einer Transaktion mit Rollback
  messen. Nebenbei Beispiel für ADR-0014: 9 Jobs, 1 Ableiter-Aufruf,
  4 Fortschreibungen, 50 ms.

## 01.12.2026 – M4: MCP minimal mit Read-Sets

- SDK geprüft statt angenommen: `mcp` 2.3.0, API `MCPServer`/`@tool`/
  `run("stdio")`; Client-Attribut heißt `structured_content`.
- `schema/010_read_sets.sql`: Sitzungen, Read-Sets, Kanten Episode →
  gelesene Version (mit Scope-Regel), `record_episode`, Trigger meldet
  betroffene Episoden bei nicht gleichwertiger neuer Version oder
  Rückzug, auch über gleichwertige Ketten (v1 ≡ v2 → v3). Test
  `examples/05_read_sets.sql`.
- `testbed/mcp_core.py` (Logik), `mcp_server.py` (7 Werkzeuge),
  `questions.md` (10 Fragen), `mcp_acceptance.py` (auf DB-Kopie),
  `mcp_smoke.py` (echtes stdio). Abnahme: 10/10 Fragen, Revisions-IDs
  über MCP = `provenance()` als Eigentümer; Lesen als `lm_reader`;
  Schwachstelle 6: geänderte Wiener Einwohnerzahl → beide gelesenen
  Aussagen der Episode als `changed` gemeldet.
- Befund und Korrektur: Read-Set über die ganze Sitzung zu grob (1.104
  Kanten nach einer breiten Abfrage) → gilt jetzt je Aufgabe.
  open-questions #21.

## 01.12.2026 – M5 (Teil): Störfälle

- Worker löst Ableiter nach (Name, Version) auf, damit Schattenversionen
  eigenen Code haben (`derivers.BY_KEY`).
- `testbed/faults.py`, je Fall eine Kopie von `lm_testbed`:
  1. Vandalismus (Wien 2025 ×10, dann zurück): Dichte 4.890 → 48.900,
     Wien kurz Platz 1 der Rangliste 2025; danach alle Werte identisch.
  2. Rückzug der Linie `url:pop-stat.mashke.org` (26 Beobachtungen):
     38 abhängige Aussagen geändert, 0 außerhalb, 144 Jobs.
  3. Widerspruch (+5 %, andere Linie): `contested` + 1 Prüfeintrag.
  4. Neues Abonnement (Höhenstufe) während des Laufs: nur die Stadt mit
     neuer Beobachtung erhält eine Aussage (kein Backfill, #22).
  5. Dichte v2 im Schatten: `shadow_diff` 4.892 vs. 4.892,447, aktive
     Aussage bleibt von v1.
- Offen in M5: Wertvertrag umsetzen (Schwachstelle 5, ADR-0015),
  benannte Entscheidungsregel der Live-Schicht (Schwachstelle 7),
  Gating beim Lesen während einer Welle.

## 01.12.2026 – M5 abgeschlossen: Wertvertrag, Entscheidungsregeln, Gating

- **Wertvertrag (ADR-0015, Schwachstelle 5):** `schema/011_value_contracts.sql`
  mit `term_contracts`, `unit_conversions`, `canonical_conditions`
  (Regeln `year`, `number`, `quantity`), `values_equivalent` (`exact`,
  `relative`, `set`). `record_claim_version` und Schattenvergleich nutzen
  beides. Relative Toleranz vergleicht gegen den Anker der
  Gleichwertigkeitskette, nicht gegen die Vorgängerin, sonst Drift (1.000 →
  1.005 → 1.009 → 1.012 wäre jeweils < 1 %). Test `examples/06`: 300 K,
  300.0 K und 26,85 °C eine Aussage, 310 K eine zweite.
- Testbed: Vertrag für `place.population` (Stichtag → Jahr) ersetzt die
  Regel aus `derivers.claim_conditions` nicht, macht sie aber in SQL
  verbindlich. Werte bleiben exakt (#23).
- **Entscheidungsregeln (ADR-0018, Schwachstelle 7):** `testbed/live.py`,
  MCP-Werkzeuge `answer`, `list_rules`. Regeln `deriver_primary@1`,
  `latest_recorded@1`, `most_lineages@1`, `most_lineages@2`.
- **Gating (ADR-0019):** `schema/012_wave_gating.sql` mit `wave_status`
  (für lm_reader, Allowlist erweitert) und `release_if_settled`; Worker legt
  bei Leerlauf ein Release an; `query_claims`/`answer` mit `consistency`
  (auto|live|release) und `read_from` je Zeile. Test `examples/07`.
- **Messung** (`results/run-2026-12-01-m5.csv`, Lauf ohne Fremdlast):
  Ergebnisse aller 120 Schritte identisch mit E1, Laufzeit +3 % (Summe
  22,7 s statt 21,9 s, max 2,2 s). 119 Releases, 131.619
  Mitgliedszeilen. Ein erster Lauf parallel zu den Kerntests zeigte bis
  13 s je Schritt: Fremdlast auf derselben Instanz, nicht der Vertrag.
  Lehre: Laufzeiten nur ohne parallele Tests messen.
- **Abnahme M5** (`make testbed-m5`, auf Kopie):
  - Schwachstelle 5: 1.506 Aussagen, alle Bedingungen kanonisch.
  - Schwachstelle 7: 26 umstrittene Einwohnerzahlen. Befund: Die Regeln
    unterscheiden sich auf diesen Daten kaum. `latest_recorded@1` stimmt
    immer mit dem Ableiter überein (der wählt schon „belegt, dann
    jüngste“); `most_lineages@1` entscheidet 25-mal nicht (1:1 Linien),
    einmal anders (Prag 1880: 162.323 laut Ableiter, 350.000 aus zwei
    Linien, davon eine unbelegt); `most_lineages@2` entscheidet dort
    nicht. Umstrittene Werte sind hier fast immer Patt zweier Linien.
  - Gating: mitten in der Welle (Wien ×10, ein Job gerechnet) liefert
    `live` Einwohner 20.282.890 und keine Dichte (stale), `auto` aus dem
    Release Einwohner 2.028.289 und Dichte 4.890 – zusammenpassend. Nach
    der Welle neues Release, `auto` liest live.
- Regression: M4-Abnahme, Rauchtest (10 Werkzeuge), fünf Störfälle grün.
