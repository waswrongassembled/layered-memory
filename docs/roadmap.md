# Roadmap

Stand 01.12.2026. Vom heutigen Konzeptstand bis zu einem nutzbaren
MCP-Server über die drei Testdomänen. Grundlage: `docs/testbed-plan.md`,
`docs/review-2026-12-01.md`, `docs/research/`. Zeitangaben fehlen bewusst;
sie lassen sich erst nach M1 (Umfang Wikidata) und M3 (Laufzeit je
Schritt) seriös schätzen.

**Status 01.12.2026:** M0–M5 abgeschlossen (Belege in `docs/journal.md`,
Messdaten in `testbed/results/`). Nächster Schritt M6; braucht
Modellaufrufe, also Budget und Freigabe.

Jeder Meilenstein endet mit grünem `scripts/test.sh`, einem Eintrag in
`docs/journal.md` und, wo eine Entscheidung fiel, einem ADR.

## Überblick

```
M0 Kernkorrekturen ─┐
M1 Wikidata holen ──┴─▶ M2 L0 + Ableiter + Worker ─▶ M3 Abspielen + Prüfen ─▶ E1
                                                       │
                          M4 MCP minimal + Read-Sets ◀─┘
                                   │
                          M5 Störfälle + Schwachstellen 5/6/7
                                   │
                          M6 Kaskaden-Ablation Domäne 1 ─▶ E2 (wichtigste)
                                   │
                          M7 Domäne Sicherheit (OSV) ─▶ E3 Engpassbericht
                                   │
                          M8 Domäne Wissenschaft ─▶ E4 Unabhängigkeit
                                   │
                          M9 MemDerive-Anbindung ─▶ E5
                                   │
                          M10 Nutzbarer MCP-Server
```

## Meilensteine

### M0 – Kernkorrekturen vor dem Testbed

Warum zuerst: Mehrere Befunde aus dem Review würden die Messungen des
Testbeds verfälschen. Ohne A5 ist die Rautenmessung ein Artefakt, ohne A7
ist die Herkunftsprüfung trivial grün, ohne A4 misst die Kaskaden-Ablation
fehlende Abbruchregeln statt der Kaskade, ohne A8 ist Störfall 5 nicht
durchführbar.

Inhalt (`schema/004_…` ff.): A1 Rechte von `lm_reader`, A5 Jobtiefe
`max`, A7 einheitliche Regel „überholt“, A9 `retract_claim`, A8
Schattenpfad, Job-Lease (C10). A4 (Abbruch bei unverändertem Wert) und A3
(Löschung abgeleiteter Inhalte) jeweils erst als ADR, dann umsetzen.

Abnahme:
- Regressionstest je Befund in `examples/03_…` ff., zuerst rot, dann grün.
- A1: `lm_reader` kann keine schreibende Funktion ausführen.
- A5: Raute A → B → C, A → C: C wird nach B berechnet.
- A7: Korrektur ohne `retraction` nimmt die alte Beobachtung aus
  `claim_evidence`.

Abhängigkeiten: keine. Läuft parallel zu M1.

### M1 – Wikidata holen (Testbed Phase 1)

Inhalt: `testbed/fetch.py`, `entities.json`, Manifest. Vorab Probelauf an
2–3 Items, Größe je Revision messen, hochrechnen (Review B8).
Datenschutz nach Review A2: `user` und `comment` nicht abrufen.

Abnahme:
- Auswahlregel „europäische Staaten“ im Manifest festgeschrieben.
- Erneuter Lauf lädt nichts nach (Cache).
- Höchstens 1 Anfrage/s, User-Agent mit Kontakt.
- **Halt und Bericht:** Entitäten, Revisionen, Änderungen im Strom, Größe
  auf Platte.

Abhängigkeiten: Freigabe durch Auftraggeber; Entscheidung zu A2.

### M2 – L0-Abbildung, Ableiter, echter Worker (Phasen 2–4)

Inhalt: `testbed/ontology.sql`, Abbildung Strom → `observations`, L1/L2-
Ableiter, `testbed/worker.py` mit `FOR UPDATE SKIP LOCKED`, Warteregel
„Eingabe `stale`“, `NOTIFY` + Polling.

Abnahme:
- Ein Monat eingespielt, keine offenen Jobs, keine `stale`-Aussagen.
- Worker-Absturz mitten in der Welle: nach Neustart gleicher Endstand.
- Python-Unittests je Ableiter laufen ohne Netz.

Abhängigkeiten: M0, M1.

### M3 – Abspielen und Prüfen (Phase 5)

Inhalt: `testbed/replay.py`, Vergleichs-DB `lm_ref`, vier Prüfungen,
`testbed/results/run-<datum>.csv`, erster Engpassbericht.

Abnahme:
- Verlustfreiheit und Herkunft in allen Schritten grün.
- Extraktionsprobe (Review B7) grün.
- Laufzeit je Schritt protokolliert.

**Entscheidungspunkt E1 – Laufzeitgrenze und erster Engpass.** Grenzwert
aus dem ersten Lauf festlegen (Plan: Annahme ≤ 5 s je Monat). Wenn schon
Domäne 1 die Grenze reißt: vor M7 Bündelung prototypisch einbauen, nicht
erst dort.

### M4 – MCP minimal mit Read-Sets (Phase 7 + Schwachstelle 6)

Vorgezogen, weil Schwachstelle 6 (kritisch) ohne MCP-Server nicht testbar
ist und M6 eine Antwortschicht braucht.

Inhalt: `query_claims`, `get_provenance`, `get_history`; Scope aus der
Sitzung; Read-Set je Sitzung protokolliert; `record_episode` übernimmt das
Read-Set als Kanten. Vorab: Python-MCP-SDK und Version festlegen und
prüfen (Review C14).

Abnahme:
- Zehn Fragen aus `testbed/questions.md`: Werte und Revisions-IDs stimmen
  mit `provenance()` überein.
- Testfall Schwachstelle 6: Rückzug einer gelesenen Aussage markiert die
  Episode als betroffen.
- Lesen über die Rolle `lm_reader` (nicht als Superuser).

Abhängigkeiten: M3.

### M5 – Störfälle und Schwachstellen 5, 7 (Phase 6)

Inhalt: fünf Störfälle; Wertvertrag je Begriff (Schwachstelle 5, aus
StateFuse); benannte Entscheidungsregel in der Live-Schicht
(Schwachstelle 7); Gating bei Lesen während einer Welle (MemTX).

Abnahme: alle fünf Störfälle mit erwartetem Ergebnis; Testfälle der
Schwachstellen 5 und 7 aus dem Testbed-Plan grün.

Abhängigkeiten: M4.

### M6 – Kaskaden-Ablation Domäne 1

Inhalt: drei Arme (aus, nur direkte Abhängige, vollständig) × zwei
Bedingungen (geänderte Grundlage im Antwortkontext enthalten / nicht
enthalten). Festes Antwortmodell, Fragen nach abgeleiteten Werten
(Dichte, Wachstum, Rangliste) über die Zeit. Zielgrößen: Rate veralteter
Antworten, Refresh/Preservation (wie MemDerive), falsche Gewissheit (wie
StateFuse). Vergleichsarm: alle Rohwerte mit Quelle, Modell entscheidet.
Versuchsplan vor der Messung als ADR festschreiben (Hypothese,
Stichprobengröße, Test, Abbruchkriterium).

**Entscheidungspunkt E2 – trägt das Kernargument?** Das ist die
wichtigste Messung des Projekts (open-questions #13).
- Kaskade verbessert Antworten deutlich, wenn die Grundlage nicht im
  Kontext steht → Argument hält, weiter mit M7.
- Kein Effekt, auch nicht ohne Grundlage im Kontext → Kernargument
  wackelt. Anhalten, Positionierung überarbeiten (Nutzen dann nur
  Nachvollziehbarkeit und korrekter Zustand), Aufwand für M7–M9 neu
  bewerten.
- Effekt nur bei großer Tiefe → in M7 gezielt prüfen, dort sind die Ketten
  tiefer.

Abhängigkeiten: M5. Externe Modellaufrufe → Budget und Freigabe nötig.

### M7 – Domäne Software-Sicherheit (OSV)

Inhalt: `testbed/security/` nach Plan; Bündelung (Schwachstelle 8) mit und
ohne messen; Engpassbericht auf 10- und 100-fach vervielfältigtem Graphen.
Vorab: Formate der OSV-Exporte und Ökosystem (npm oder PyPI) festlegen und
prüfen.

Abnahme: allgemeine Prüfungen grün; Rückzug einer Schwachstelle löst genau
die `transitively_affected` darüber auf; Gegenprobe gegen OSV-API.

**Entscheidungspunkt E3 – trägt Postgres?** Engpassbericht entscheidet:
weiter mit Postgres, Bündelung als Standard, AGE als Lese-Index für
rekursive Suche oder (erst danach) Datalog/inkrementelle Materialisierung.
Reihenfolge nach Review B1 als ADR.

Abhängigkeiten: M6 (E2 nicht negativ), M0.

### M8 – Domäne Wissenschaft (OpenAlex + Retraction Watch)

Inhalt: `testbed/science/` nach Plan; einziger Modell-Ableiter
(`paper_claim`); Schwachstelle 1 (Relevanzprüfung der Evidenz),
2 (Extraktion als L1, zwei Extraktoren), 3 (Herkunft als Graph).
Vorab: Zugang und Lizenz der Retraction-Watch-Daten und OpenAlex-
Bedingungen prüfen (Review C13); Datenschutzfrage Autorenbezug (Review A2).

Abnahme: allgemeine Prüfungen grün; zweiter Lauf ohne neue Modellaufrufe;
Testfälle der Schwachstellen 1–3 grün.

**Entscheidungspunkt E4 – bringt die Zählung unabhängiger Linien etwas?**
Messung 3 des Plans: Werden zurückgezogene Befunde früher erkannt, wenn
Linien statt Belege gezählt werden? Das ist der zweite Kern der
Positionierung. Kein Effekt → Positionierung um diesen Punkt kürzen.

Abhängigkeiten: M7.

### M9 – MemDerive-Anbindung

Inhalt: Adapter, der Aussagen und Ableitungspfade als k = 15
Kontexteinträge mit Ereignis-IDs liefert; Extraktion der
natürlichsprachlichen Ereignisse über den Modell-Ableiter aus M8.
Vergleich mit BM25 als Maßstab.

**Entscheidungspunkt E5 – Anbindung lohnt?** Vorab klären: Daten
dauerhaft verfügbar und lizenziert (bisher nur anonymer Host); Kosten des
festen externen Antwortmodells. Ohne beides: zurückstellen, nicht
improvisieren.

Abhängigkeiten: M8 (Extraktor).

### M10 – Nutzbarer MCP-Server über drei Domänen

Inhalt: vollständige Schnittstelle nach `docs/mcp-interface.md`
(`get_observations`, `list_terms`, `propose_claim`, `report_contradiction`,
`record_episode`), Prüfpipeline mit Relevanzprüfung, Scope aus der
Authentifizierung, Lesen aus Release während einer Welle, Gating.

Abnahme:
- Je Domäne zehn feste Fragen mit korrekter Herkunft.
- Vorschlag mit echten, aber unpassenden Belegen wird abgelehnt
  (Schwachstelle 1).
- Scope-Tests: kein Zugriff auf fremde Scopes, auch nicht per Direkt-ID
  (MemClaw-Fehlerklasse).
- Lastprobe mit den Größen aus E3.

## Entscheidungen, die vor oder während M0/M1 fallen müssen

Stand 01.12.2026: 1, 2, 4, 5 entschieden (siehe Spalte), 3 und 6 offen.

| # | Frage | Entscheidung |
|---|---|---|
| 1 | Datenschutz Wikidata | `user`/`comment` weglassen, `wikidata:unreferenced` (ADR-0013) |
| 2 | M0 vor Testbed-Phase 2 | ja; A1 sofort umgesetzt (`schema/004`) |
| 3 | Abbruch bei unverändertem Wert | offen, Empfehlung siehe `docs/journal.md` 01.12.2026 |
| 4 | ADR-Status | 0001, 0002, 0003, 0006, 0008, 0011 angenommen |
| 5 | Testregel | `scripts/test.sh` Kerntest ohne Netz, zusätzlich `make test` ab M2 |
| 6 | Budget Modellaufrufe | offen |

Ursprüngliche Fragen:

1. Datenschutz Wikidata (Review A2): `user`/`comment` weglassen und
   `wikidata:unreferenced` als eine Linie, oder gesalzener Hash?
2. M0 vor Testbed-Phase 2 (Empfehlung) oder Befunde erst messen lassen?
3. Abbruch bei unverändertem Wert (A4): ADR mit welcher Variante?
4. Status der ADRs 0001, 0002, 0003, 0006, 0008, 0011 auf „angenommen“?
5. Testregel: `scripts/test.sh` als schneller Kerntest plus `make test`
   (Review B5)?
6. Budget für externe Modellaufrufe in M6, M8, M9.
