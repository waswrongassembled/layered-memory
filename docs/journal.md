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
