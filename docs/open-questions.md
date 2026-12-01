# Offene Fragen

1. **Pilotdomäne:** siehe `use-cases.md`.
    → **Entschieden 01.12.2026:** Testdomänen Wikidata → OSV → OpenAlex + Retraction Watch (Briefing), MemDerive als Benchmark.
2. **Ontologie:** eigene, bestehende (z. B. Wikidata, Fachontologien) oder
   gemischt? Wer pflegt sie, und wie wird mit Begriffsänderungen umgegangen,
   ohne den Graphen zu zerreißen?
    → **Entschieden 01.12.2026:** eigene schlanke Begriffe mit Verweis auf externe IDs (z. B. `place.population` ↔ P1082); Umbenennung nur über neuen Begriff + Alias, Abonnements folgen Aliasen. → ADR-0016.
3. **Ableitungslogik:** Welche Ableiter sind Regeln, Berechnungen, Modelle?
   Wie entscheidet ein Ableiter bei widersprüchlichen Daten: gar nicht
   (`contested`), gewichtet nach Unsicherheit oder nach Qualität der Linie?
    → **Entschieden 01.12.2026:** markieren, nicht gewichten: Systemregel wählt Hauptwert, Widerspruch wird `contested` + Prüfeintrag. Gewichtung nach Linienqualität frühestens mit Daten aus Domäne 3.
4. **Aufnahme unstrukturierter Quellen:** Nur strukturierte Rohdaten oder auch
   automatische Zerlegung von Texten (Autoformalisierung)? Das zweite ist
   deutlich schwieriger und die größte Verlustquelle.
    → **Entschieden 01.12.2026:** zunächst nur strukturierte Quellen. Texte frühestens nach M10, dann als Modell-Ableiter über `proposals` mit Pflicht-Evidenz, nie direkt nach L0.
5. **Granularität von Aussagen:** Wann sind zwei Bedingungen gleich genug, um
   dieselbe Aussage zu sein? Aktuell exakter JSON-Vergleich, das ist zu streng.
    → **Entschieden 01.12.2026:** Normalisierung der Bedingungen je Begriff, Teil des Wertvertrags je Begriff (mit #14). → ADR-0015; erster Fall: Stichtag → Jahr (#20).
6. **Kosten der Invalidierung:** Ab welcher Graphgröße reicht die rekursive CTE
   nicht mehr? Messen, bevor eine Datalog-Engine eingeführt wird.
    → **Stand 01.12.2026:** offen, wird über die Engpassmessung beantwortet (Domäne 1: max. Tiefe 3, kein Engpass bei der CTE; synthetische Vervielfachung steht aus).
7. **Konfidenz-Kalibrierung:** Gegen welche Prüfdaten werden Modell-Ableiter
   kalibriert?
    → **Entschieden 01.12.2026:** Retraction Watch als Prüfmenge für den Modell-Ableiter in Domäne 3; Kalibrierung per Zuverlässigkeitsdiagramm, festlegen vor M8.
8. **Latenter Index:** Welches Embedding-Modell, und lohnt Stufe 2 gegenüber
   typisierten Abfragen überhaupt? Erst nach Messung entscheiden.
    → **Entschieden 01.12.2026:** erst messen, ab M4: MCP zunächst nur typisiert; Embeddings nur, wenn Fragen aus `testbed/questions.md` typisiert nicht beantwortbar sind; lokales Modell bevorzugt (DSGVO).
9. **Konsolidierung in Gewichte:** Bewusst außen vor. Falls später: nur aus
   Aussagen mit ausreichender unabhängiger Evidenz, nie aus `user`-Scopes.
    → **Stand 01.12.2026:** unverändert außen vor.
10. **Löschung:** Granularität der Datenschlüssel bei Episoden mit mehreren
    Personen.
    → **Entschieden 01.12.2026:** ein Datenschlüssel je betroffener Person; Episoden mit mehreren Personen je Person verschlüsselt. Löschung löst die normale Invalidierung aus, abgeleitete Aussagen werden neu berechnet oder zurückgezogen. → ADR-0017 (vorgeschlagen). **Offen:** Zurückziehen allein schließt A3 nicht, weil abgeleitete Werte im Klartext bleiben; ADR-0017 schlägt physisches Entfernen der abgeleiteten Inhalte vor – zu bestätigen.
11. **Scope-Vererbung:** starre Regel „Kanten nur nach oben“ (ADR-0008) oder
    Schnittmenge der Quell-Scopes wie bei MAP-Graph? Letzteres ist flexibler,
    aber schwerer zu prüfen.
    → **Entschieden 01.12.2026:** starre Regel nach ADR-0008 bleibt; Wechsel nur bei konkretem Anwendungsfall.
12. **Feinere Invalidierung:** Vor `stale` prüfen, ob eine Aussage über einen
    anderen, nicht betroffenen Pfad noch gestützt ist (vgl. Dependency-Guided
    Rollback Repair). Spart Neuberechnungen, macht die Invalidierung teurer.
    → **Entschieden 01.12.2026:** zurückgestellt; in Domäne 1 kein Bedarf (max. Tiefe 3, Median 145 ms je Monat). Neu bewerten bei OSV.
13. **Nutzen der Kaskade messen:** PACMI fand bei kleiner Gedächtnisgröße
    keinen signifikanten Effekt auf Endantworten. Im Testbed explizit prüfen,
    ab welcher Größe und Tiefe die Kaskade die Antworten messbar verbessert.
    Präzisiert nach Lektüre (`docs/research/pacmi.md`, `memderive.md`):
    Die Autoren erklären den Nullbefund damit, dass die neue Evidenz fast
    immer im Antwortkontext stand (Erklärung, nicht getestet). Ablation daher zusätzlich danach trennen, ob die
    geänderte Grundlage im Kontext steht; Zielgröße Refresh bei impliziten
    Änderungen (MemDerive).
    → **Entschieden 01.12.2026:** Ablation mit drei Varianten (Kaskade an; nur L0 + Live-Berechnung; veralteter Stand), getrennt danach, ob die geänderte Grundlage im Modellkontext steht. Zielgröße: Refresh bei impliziten Änderungen (MemDerive).
14. **Übernahmen aus der Forschung** (Vorarbeit laut `testbed-plan.md`):
    Wertvertrag je Begriff und semantischer Rückzug (StateFuse →
    Schwachstelle 5), Reparatur nach Art des Abhängigen und Gating
    irreversibler Werkzeuge (MemTX → Schwachstellen 6 und 8), gestufte
    Gültigkeitszustände (PACMI). Details und Begründung in
    `docs/research/`; Entscheidung je Übernahme als ADR.
    → **Entschieden 01.12.2026:** alle vier übernehmen, je als eigenes ADR: Wertvertrag je Begriff zuerst (gebraucht für #5 und Early Cutoff), Reparatur nach Art des Abhängigen mit M5, Gating irreversibler Werkzeuge mit M4, gestufte Gültigkeit danach.
15. **Abweichungen vom Testbed-Plan (entschieden 01.12.2026):** Phase 1
    ohne `user`/`comment`, Phase 2 `lineage_key` für unbelegte Werte
    `wikidata:unreferenced` (ADR-0013). Kernkorrekturen M0 vor Phase 2
    (`docs/roadmap.md`).
16. **Abweichungen in Testbed-Phase 1 (01.12.2026), zur Bestätigung:**
    - Python 3.15 statt 3.12 (3.12 nicht installiert); Code ohne
      3.13+-Merkmale geschrieben.
    - Auswahlregel um „kein Auflösungsdatum (P576)“ ergänzt; sonst war das
      historische Königreich Großbritannien mit London enthalten. Ergebnis:
      49 Staaten, 49 Hauptstädte. Kosovo ist enthalten, weil Wikidata es als
      souveränen Staat führt; transkontinentale Staaten nur, soweit
      Wikidata P30 = Europa setzt. Die Regel ist reproduzierbar, aber
      Wikidatas Sicht, nicht unsere.
    - Zusätzlich P2044 (Höhe) abgerufen, damit Störfall 4 auf echten Daten
      läuft.
    - Cache speichert nicht das vollständige Item-JSON je Revision, sondern
      nur die unveränderten Aussagen der fünf Eigenschaften (13,2 GB
      Rohinhalt im Fenster, nicht sinnvoll lokal vorzuhalten). Für L0 ist
      das Rohinhalt im Sinne von Schwachstelle 2; andere Eigenschaften
      erfordern einen neuen Abruf.
    - Ausgangszustand: Die letzte Revision vor Fensterbeginn wird als
      `baseline` mitgeführt, sonst fehlen unveränderte Werte.
    - Zeitfenster fest: 01.12.2016 bis 01.12.2026 (in `entities.json`).
    - Datenverzeichnis per `LM_DATA_DIR` außerhalb des Repos, weil das Repo
      in iCloud Drive liegt.
    → **Entschieden 01.12.2026:** alle Abweichungen bestätigt.
17. **Abbildung auf L0 in Testbed-Phase 2 (01.12.2026), zur Bestätigung:**
    - Herkunftslinie aus der ersten Referenz nach Vorrang: „stated in“
      (P248) → `wd:<Q>`, „publisher“ (P123) → `wd:<Q>`, URL (P854) → nur
      Host `url:<host>`, „imported from“ (P143/P4656) → `imported:<…>`,
      sonst `ref:<Eigenschaft>`; ohne Referenz `wikidata:unreferenced`
      (ADR-0013). **Annahme:** Dieselbe Quelle kann unter zwei Schlüsseln
      auftauchen (z. B. Statistikamt als `wd:` und als `url:`); die Zählung
      unabhängiger Linien überschätzt dann. Abgleich erst, wenn Phase 3
      `contested` zu häufig auslöst.
    - Ergebnis: 385 Linien; 3.399 von 7.292 Beobachtungen (47 %) ohne
      Referenz, also in einer Linie. Das schwächt den Nachweis
      „unabhängige Herkunftslinien“ in Domäne 1 deutlich.
    - Auch „geändert“ überholt die vorige Beobachtung desselben Statements
      (Plan nennt das nur für „entfernt“); sonst zählten alter und neuer
      Wert gleichzeitig als aktuell. Wird ein entferntes Statement später
      neu angelegt, überholt die neue Beobachtung nichts.
    - `references` selbst nicht im Payload, nur `reference_count` und die
      Linie (Datensparsamkeit; Referenz-URLs sind im Cache).
    - `conditions` nur aus P585, nach Genauigkeit gekürzt (`2011`,
      `2011-03`, `2011-03-01`). Start/Ende bei P6 (P580/P582) bleiben in
      `payload.qualifiers`; Phase 3 entscheidet, ob sie Bedingungen werden.
    - Einheiten nicht normalisiert (Fläche in km², m², ha); das macht
      Phase 3.
    - Treiber `psycopg` 3.3.9.
    → **Entschieden 01.12.2026:** Regel bleibt; Abgleich derselben Quelle unter zwei Schlüsseln erst, wenn Messungen eine Verfälschung zeigen.
18. **Regeln der Ableiter in Testbed-Phase 3 (01.12.2026), zur Bestätigung**
    (`testbed/derivers.py`):
    - `current_value` je (Begriff, Stadt, Stichtag): `deprecated` und
      „kein Wert“ fallen weg; bevorzugter Rang vor normalem; Teilwerte mit
      P518/P1539/P1540 (Stadtteil, nur Männer/Frauen) fallen weg – sonst
      wurde Bern 2024 mit 4.419 statt 146.455 Einwohnern geführt. Bei Staat
      und Regierungschef zählen Statements ohne Endzeitpunkt (P582), falls
      vorhanden. Hauptwert: belegte Linie vor `wikidata:unreferenced`,
      dann jüngste Beobachtung. **Annahme:** Diese Auswahl ist eine
      Systemregel, keine Wahrheitsaussage.
    - Andere Werte: innerhalb 1 % → `supports`; darüber und andere Linie →
      `contradicts` (→ `contested`); gleiche Linie mit anderem Wert → keine
      Kante. Probelauf: 12 von 1.312 Aussagen `contested` (v. a. Prag und
      Paris historisch, Höhe von Wien und Riga).
    - Einheiten nur nach geprüfter Liste (km², m², ha; m, ft; Einwohner,
      Mensch); unbekannte Einheiten (z. B. „2021“, „Metra“ – Eingabefehler
      in Wikidata) und einheitenlose Flächen werden verworfen, nicht
      geraten. 34 Ziele ohne gültigen Wert.
    - `current_value` liest Herkunft (`reads_provenance = true`), wird also
      nie fortgeschrieben (ADR-0014); die vier anderen lesen nur Werte.
    - Plan nennt `population_series` L1; sie hängt hier von den
      `current_value`-Aussagen ab (Tiefe 2), damit Rang- und Widerspruchs-
      regeln nicht doppelt existieren.
    - `population_density`: jüngster Stichtag der Einwohnerzahl durch
      jüngste datierte Fläche, sonst undatierte Fläche.
    - `growth_rate` (Begriff `place.population_growth`): CAGR vom jüngsten
      Stichtag zum jüngsten, der mindestens 10 Jahre früher liegt, sonst zum
      frühesten; jahresgenau.
    - `ranking_by_population`: je Jahr ab 2010 (Subjekt
      `capitals:europe`, Bedingung `year`), je Stadt der genaueste Stichtag
      im Jahr. Städte ohne Wert im Jahr fehlen in der Liste.
    → **Entschieden 01.12.2026:** Regeln bestätigt.
19. **Befunde aus Testbed-Phase 4 (Worker, 01.12.2026):**
    - Ein Job = eine Transaktion (`claim_jobs` mit Limit 1). Absturz
      zwischen und innerhalb von Jobs: gleicher Endstand
      (`make testbed-crash`). Die Lease wirkt nur bei mehreren Prozessen.
    - Worker-Regeln ohne Schemaänderung: Eingangs-Job, dessen Auslöser
      eine gleichwertige Version ist, wird übersprungen; Ergebnis gleich
      aktueller nicht-veralteter Version (Wert + Fingerabdruck) wird nicht
      geschrieben; Eingangs-Jobs rechnen immer neu (Fortschreiben dort wäre
      falsch, weil eine neue Eingabe noch keine Kante hat).
    - **Early Cutoff greift beim Laden in einem Stück fast nie:**
      gesamter Strom auf einmal → 273 gleichwertige Versionen, aber 0
      Fortschreibungen. Eingangs-Jobs (Tiefe 0) rechnen die Abhängigen neu,
      bevor deren Invalidierungs-Job drankommt. Die Ersparnis nach ADR-0014
      hängt also von der Schrittgröße ab; Phase 5 misst je Monat. Für E2
      (Kaskaden-Ablation) relevant.
    - **Engpass `claim_jobs`:** prüft `job_ready` für alle wartenden Jobs,
      bevor sortiert und begrenzt wird → Aufwand je Job wächst mit der
      Warteschlange. Gesamter Strom: 10.524 Jobs in 126 s (12 ms/Job),
      Worker-Prozess 4 % CPU, also Datenbank. Gegenmaßnahme (erst prüfen,
      dann bereit; Bündelung) gehört zu E1, noch nicht umgesetzt.
    → **Entschieden 01.12.2026:** (E1) `claim_jobs` beheben, Laufzeitgrenze 5 s je Monatsschritt.
20. **Doppelte Jahre in Einwohner-Zeitreihen (Befund aus der Ansicht,
    01.12.2026):** Wikidata führt dieselbe Stadt oft mit Stichtag `2016`
    und `2016-01-01` als getrennte Statements, teils mit verschiedenen
    Werten (Wien 2016: 1.863.881 bzw. 1.840.573). `current_value` behandelt
    das als zwei Aussagen (Bedingung verschieden), also kein `contested`;
    `population_series` enthält beide Punkte, `growth_rate` rechnet
    jahresgenau und kann je nach Wahl abweichen. Entscheidung offen:
    Stichtage auf Jahr normalisieren (dann `contested` bei Abweichung)
    oder so lassen. Umfang: 26 Paare (Stadt, Jahr) mit mehr als einer
    Einwohner-Aussage.
    → **Entschieden 01.12.2026:** Stichtage der Aussagen auf das Jahr kürzen (`derivers.claim_conditions`); L0 bleibt unverändert. Ergebnis: 1.445 statt 1.471 Aussagen, 28 statt 12 `contested`, weiterhin verlustfrei.
21. **Befunde und Abweichungen aus M4 (MCP, 01.12.2026):**
    - SDK `mcp` 2.3.0 (`mcp.server.mcpserver.MCPServer`), Transport stdio.
      Scope und Akteur aus der Umgebung als Stellvertreter für die
      Authentifizierung; echte Authentifizierung fehlt.
    - Lesen über `lm_reader` mit RLS; Read-Set und Episoden schreibt der
      Server über eine Eigentümer-Verbindung (kein Werkzeug schreibt
      Aussagen). **Annahme:** genügt für das Testbed; für Betrieb eine
      eigene Schreibrolle nur mit `record_episode`.
    - **Read-Set gilt je Aufgabe:** Erst sammelte die Sitzung alles; nach
      einer breiten Abfrage (alle Einwohnerzahlen) hing die nächste
      Episode an 1.104 Aussagen und wäre bei fast jeder Änderung als
      betroffen gemeldet worden. Jetzt leert `record_episode` das Read-Set.
      Offen: breite Abfragen bleiben grob (wer 1.000 Werte liest, hängt an
      1.000); feinere Erfassung (nur tatsächlich verwendete Werte) braucht
      Mitwirkung des Agenten.
    - `get_history` zählt nicht zum Read-Set (Historie ist kein aktuelles
      Wissen); `get_provenance` schon (alle Versionen auf dem Pfad).
    - Nicht umgesetzt: `propose_claim`, `report_contradiction`,
      `find_similar`, Releases als Lesestand. `as_of` liefert den
      Wissensstand der Datenbank (`recorded_at`), im Testbed also
      Abspielzeit, nicht Wikidata-Zeit (Review A6).
    - Episoden im `public`-Scope werden abgelehnt (Datenschutz);
      Verschlüsselung nach ADR-0017 noch nicht umgesetzt.
22. **Befunde aus Testbed-Phase 6 (Störfälle, 01.12.2026):**
    - Alle fünf Fälle mit erwartetem Ergebnis (`make testbed-faults`).
    - Neues Abonnement erreicht nur neue Beobachtungen; vorhandene Daten
      werden nicht nachträglich abgeleitet (kein Backfill). Das entspricht
      dem Plan, ist für den Betrieb aber zu wenig: Ein neuer Ableiter
      braucht einen Rollout über den Bestand (Jobgrund `rollout` gibt es im
      Schema, genutzt wird er nicht). Vorschlag: Rollout-Befehl, der je
      Abonnement Ziele aus dem Bestand erzeugt, mit Schattenmodus davor.
      → **Entschieden und umgesetzt 01.12.2026:** ADR-0020, schema/014,
      `make testbed-rollout`.
    - Vandalismus-Rücknahme: Werte danach identisch, aber 5 neue
      Versionen und keine Fortschreibung – Eingangs-Jobs rechnen neu (vgl.
      #19). Herkunft zeigt korrekt auf die Rücknahme-Revision.
    - Schattenmodus vergleicht exakt: Rundung auf ganze Einwohner/km² gilt
      als Abweichung. Mit Wertvertrag (ADR-0015) wäre Toleranz je Begriff
      möglich.

23. **Zwei Toleranzen statt einer (Befund M5, Wertvertrag, 01.12.2026):**
    ADR-0015 sieht eine Gleichheit je Begriff für Early Cutoff *und*
    supports/contradicts vor. Im Testbed geht das nicht zusammen: Mit 1 %
    Toleranz beim Cutoff würden Dichte und Wachstum aus der alten
    Einwohnerzahl fortgeschrieben und die Prüfung „verlustfrei gegen
    Neuberechnung“ bräche, obwohl fachlich nichts falsch ist. Umgesetzt:
    Vertrag für Cutoff im Testbed exakt; die 1 % für Stützung bleiben im
    Ableiter. Drift ist abgesichert (Vergleich gegen den Anker der
    Gleichwertigkeitskette, Beispiel 6). Vorschlag: zwei Felder im
    Vertrag (`agreement_tolerance` für Stützung, `cutoff_tolerance` für
    Fortschreibung) und die Verlustfrei-Prüfung nach Vertrag statt
    exakt. Messung dazu in M6: Wie viele Neuberechnungen spart eine
    Cutoff-Toleranz, und ändert sie Antworten?
24. **Entscheidungsregeln wirken nicht auf abgeleitete Werte (M5,
    ADR-0018):** `answer` mit `latest_recorded@1` kann für Wien eine
    andere Einwohnerzahl liefern, die Dichte bleibt aber aus dem
    gespeicherten Hauptwert gerechnet. Optionen: (a) so lassen und in der
    Antwort kennzeichnen, (b) abhängige Werte live mit der gewählten
    Alternative nachrechnen (nur für reine Rechen-Ableiter möglich),
    (c) je Regel eigene L1-Spur. Empfehlung (a) jetzt, (b) wenn Agenten
    das in M6 tatsächlich brauchen.
    → **Entschieden 01.12.2026:** (a) kennzeichnen, (b) erst bei Bedarf
    aus M6.
23. → (Nachtrag zu #23) **Entschieden 01.12.2026:** zwei Toleranzen (`agreement_tolerance`,
    `cutoff_tolerance`), Verlustfrei-Prüfung nach Vertrag, Wirkung in M6
    messen. Neues ADR, ADR-0015 ergänzt.
