# MemTX

„MemTX: Transactional Belief Commit for Stateful Agent Memory“, arXiv
2607.23929, v1 27.07.2026, v2 28.07.2026, cs.AI, CC BY 4.0. Laut Fußnote
„Preprint. Under review.“

## Kernmechanismus

- **Transaktionen** mit Snapshot-Isolation (Abschnitt 3.1–3.2).
  Benannte Stufen u. a. raw-read, committed-read, causally-stable-read,
  action-safe-read. Gestaffelte Einträge sind ab committed-read für andere
  Agenten unsichtbar. Risikostufen low, medium, high, external-action.
  Commit, Teil-Commit oder Abbruch. Konflikte auf dem Slot
  Entität + Attribut.
- **Prüfpipeline** (Abschnitt 3.2), in dieser Reihenfolge:
  1. Evidenz: Konfidenz ≥ 0,6, außer Quellenautorität ≥ 0,9.
  2. Gültigkeitsintervall enthält die aktuelle logische Zeit.
  3. Semantischer Konflikt: Ein nach dem Snapshot übernommener Rivale macht
     den Kandidaten zu einem verspäteten Schreibvorgang (Abbruch); sonst
     ersetzt höhere Autorität, niedrigere bricht ab, gleiche Autorität aus
     verschiedenen Quellen geht in Quarantäne. Blockiert auch Kandidaten
     mit widerrufenen Eltern und Weitergabe von privat in einen weiteren
     Scope.
  4. Abhängigkeitsstabilität: Abbruch, wenn ein transitiver Vorfahr einen
     anstehenden Widerruf hat.
  Evidenz wird nur über Schwellwerte und Metadaten geprüft, **nicht auf
  Relevanz** für die Aussage.
- **Typisierte Reparatur** (Abschnitt 3.4) entlang des Ableitungsgraphen:
  Überzeugungen werden widerrufen; Zusammenfassungen, Profile,
  Indexeinträge und geteilte Kopien in Quarantäne zum Neubau; Werkzeug-
  aktionen kompensiert, falls umkehrbar, sonst als „durchgesickerte
  irreversible Wirkung“ protokolliert. Jede Reparatur schreibt einen
  Rollback-Eintrag. Nicht deklarierte Ableitungen werden nie repariert.
- **Gating** (Abschnitt 3.3) nur für irreversible Werkzeuge: blockiert,
  solange vorläufige Einträge außerhalb des Snapshots unterwegs sind
  (auch eigene), oder wenn bei external-action kein action-safe-Eintrag
  im Snapshot liegt. Antwort ist eine strukturierte Ablehnung.
- **Read-Sets:** nicht gefunden. Abhängigkeiten entstehen nur aus
  deklarierten `derived-from`-Kanten beim Schreiben.

## Evaluation und Ergebnisse

- Von den Autoren erstellte Fälle: 90 (60 Fallen, 30 Kontrollen), sechs
  Fehlerfamilien, zehn Domänen; dazu 56 verschärfte Fälle und 24
  Erstattungs-Episoden.
- Fünf Modelle, acht Vergleichssysteme. Aufgabenerfolg MemTX 0,756–0,956,
  bestes Vergleichssystem 0,678–0,833; auf einem Modell gleichauf
  (Tabelle 2).
- Ablation (nur Zusammenfassung gelesen): Entfernen von semantischer
  Konfliktprüfung, Rechtevererbung oder kaskadierendem Rollback kostet
  je etwa 11 Punkte Aufgabenerfolg. Das wäre ein **positiver** Befund zur
  Kaskade, allerdings in einem Aufbau, in dem Fallen gezielt auf
  veraltete Ableitungen zielen. Vor Zitat am Original prüfen.
- Blinde Flecken laut Autoren (nur Zusammenfassung gelesen): Scope der
  Quelle wird von allen Systemen in allen Fällen verfehlt; zeitlicher
  Scope bei drei von fünf Modellen nie erkannt.

## Was wir übernehmen

- **Reparatur nach Art des Abhängigen.** Bei uns gibt es bisher nur
  `stale` + Neuberechnung. MemTX unterscheidet Aussage (widerrufen),
  Cache/Index (Neubau), Weitergabe (Quarantäne), Handlung (kompensieren
  oder protokollieren). Für uns: Episoden und Agenten-Handlungen, die auf
  ungültigem Wissen beruhten, bekommen bei Schwachstelle 6 nicht
  Neuberechnung, sondern Benachrichtigung bzw. Protokolleintrag.
- **Gating irreversibler Werkzeuge** im MCP-Server: Liest ein Agent eine
  Aussage, die gerade `stale` ist oder in einer laufenden Welle liegt,
  bekommt er eine strukturierte Warnung statt eines Werts. Passt zu
  „Lesen aus Release während einer Welle“ (Schwachstelle 8).
- **Verspäteter Schreibvorgang als Prüfregel** für Vorschläge: Ein
  Vorschlag, dessen zitierte Evidenz seit dem Lesen eine neue Version
  bekommen hat, wird nicht übernommen, sondern neu bewertet. Setzt voraus,
  dass der MCP-Server Read-Sets protokolliert (Schwachstelle 6).
- Prüfstufe 4 „Vorfahr mit anstehendem Widerruf“ als zusätzliche Prüfung in
  `evaluate_proposal`.

## Was wir anders machen und warum

- Keine Autoritätswerte als Konfliktentscheider. MemTX entscheidet Konflikte
  nach Quellenautorität; das ist genau die Glättung, die ADR-0002
  ausschließt. Bei uns bleibt der Konflikt sichtbar, entschieden wird erst
  in der Live-Schicht nach benannter Regel (Schwachstelle 7).
- Evidenzprüfung über Schwellwerte reicht nicht. MemTX löst unsere
  kritische Schwachstelle 1 (Relevanz) nicht; niemand der vier gelesenen
  Arbeiten tut das.
- Read-Sets: MemTX hat keine. Unsere Schwachstelle 6 bleibt eigener Beitrag
  (MemShift, arXiv 2611.02338, laut `prior-art.md` mit Read-Sets, ist
  noch nicht gelesen).
- Transaktionen über die Datenbank statt eigener Isolationsstufen:
  Postgres liefert Snapshot-Isolation bereits; wir brauchen keine eigene
  Implementierung, nur die Regel, wann ein Agent aus welchem Stand liest.

## Was das für unsere Annahmen bedeutet

- „Prüfung vor Übernahme“ ist kein Alleinstellungsmerkmal; die Relevanz-
  prüfung der Evidenz wäre es, ist aber auch bei uns nicht gelöst.
- „Nicht deklarierte Ableitungen werden nie repariert“ ist bei MemTX eine
  ausdrücklich genannte Grenze und bei uns Schwachstelle 6. Das bestätigt,
  dass Read-Sets der richtige Hebel sind.
- Die rund 11 Punkte durch kaskadierenden Rollback stehen im Gegensatz zu
  PACMIs Nullbefund. Unterschied laut gelesenem Text: MemTX baut Fallen,
  in denen veraltete Ableitungen zu falschen Handlungen führen; PACMI
  misst Antworten auf Fragen, bei denen die neue Evidenz meist im Kontext
  steht. Das stützt die These in `pacmi.md`.

## Code und Daten

`https://github.com/lxy1134/MEMTX_`: öffentlich, ein Commit, Verzeichnisse
`data/`, `results/`, `scripts/`, `src/`, `tests/`, vendiertes MemState.
Daten laut README: 90 + 56 + 172 + 24 Fälle. **Keine Lizenz gefunden**:
lesen ja, übernehmen nein. Die Fälle könnten als zusätzliche Prüffälle für
den Schreibpfad dienen, wenn die Autoren eine Lizenz nachreichen.
