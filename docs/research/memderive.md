# MemDerive

„MemDerive: A Diagnostic Benchmark for Agent Memory over Evolving Data“,
arXiv 2610.25373, v1 vom 18.10.2026, cs.DB (primär), cs.AI/cs.CL/cs.IR.
Keine Begutachtung angegeben.

## Aufbau des Benchmarks

- **Synthetisch.** Jedes Szenario ist symbolisch spezifiziert (Ereignisse,
  Datalog-Regeln, Fragen mit Stichtag) und wird mit erfundenen Entitäten
  und Ablenkern in natürliche Sprache übersetzt (Abschnitt 3.1, 3.3).
- Drei Domänen, 10 Szenarien: TripOps (Reisebuchung, Erstattung), ShopOps
  (Bestellungen, Rückgaben), EduOps (Studienprüfung über
  Voraussetzungsketten).
- Umfang (Tabelle 3): 4.692 Ereignisse, 1.503 Fragen (1.176 beantwortbar,
  137 „begründet null“, 190 „unbekannt“). Zeugenmenge Median 3, maximal
  69 Ereignisse.
- Fragefamilien (Tabelle 2): zeitlich, semantisch, Hülle, Regeln,
  Mengen/Quantoren. Mittlere Höhe des Ableitungsgraphen 3,5, mittlere
  Breite 13,1; 47 % der Fragen haben eine Referenzableitung, die eine
  veraltete Version ausschließt.
- Updates: Korrekturen, Stornierungen, Regeländerungen, Ketten mehrfacher
  Revision; veraltete Einträge werden bewusst spät platziert.
- **Referenz:** Datalog-Auswerter mit stratifizierter Negation und
  Aggregation liefert Antwort, Ableitungsgraph und Zeugen; wird an jedem
  Messpunkt neu berechnet (Abschnitt 4.3).

## Schnittstelle für das zu testende System

- Ereignisse werden in Reihenfolge eingespielt; vor jedem Messpunkt muss
  das System die neuen Ereignisse in sein bestehendes Gedächtnis
  aufnehmen, nicht neu aufbauen.
- Je Frage liefert das System **Kontext** (k = 15 Einträge). Ein festes
  Antwortmodell (GPT-5.6 Sol, ohne Reasoning, Temperatur 0) macht daraus
  Antwort, Beantwortbarkeit und zitierte Ereignis-IDs.
- Nicht-LLM-Systeme sind zulässig: BM25 und dichte Embeddings sind
  Vergleichssysteme. Exaktes Ein-/Ausgabeformat: im gelesenen Text nicht
  gefunden.

## Metriken und Ergebnisse

- AnsAcc, Zitat-Precision/Recall/F1 gegen Zeugen, WitAcc (richtige Antwort
  und Zitate ≥ 0,5).
- **Refresh** (richtige Antwort bleibt richtig, wenn sich die Antwort
  ändern muss) und **Preservation** (wenn sie gleich bleiben muss),
  Gleichung 3. Dazu Rate veralteter Antworten, Erholungsverzögerung.
- **Explizite vs. implizite Änderung:** explizit = ein neues Ereignis
  nennt den neuen Wert; implizit = die Antwort ändert sich als Folge
  (z. B. eine Hotelbuchung ändert eine Reisezahl).
- Gedächtnissysteme 30,4–48,3 % AnsAcc, BM25 58,3 %, Volltext-Kontext
  79,8 %, Orakel 96,0 % (Abschnitt 5.2). Mem0 als bestes
  Gedächtnissystem liegt unter BM25.
- Wartung (Abschnitt 5.4, 132 Fragen, 5 Messpunkte): Refresh explizit
  82,4 %, **implizit 41,1 %**; Preservation 91–93 %.
- Kosten (nur Zusammenfassung gelesen): Beantworten je Lauf rund
  9–74 US-Dollar je System, abhängig von Kontextgröße.
- Keine Ablation Kaskade gegen Ablösung ohne Weitergabe. Keine Angabe zur
  Gedächtnisgröße.

## Was wir übernehmen

- **Als externer Benchmark**, wie entschieden, mit den Metriken Refresh
  und Preservation, getrennt nach explizit und implizit.
- **Implizite Änderung als Zielgröße der Kaskaden-Ablation.** Das ist
  genau der Fall, den PACMI nicht gemessen hat: Die Änderung steht nicht
  wörtlich im neuen Ereignis. 41,1 % Refresh bei impliziten Änderungen
  ist der Wert, den eine funktionierende Kaskade schlagen müsste.
- Referenzableitung je Messpunkt neu berechnen: entspricht unserem
  Verlustfreiheitstest; bestätigt den Aufbau von Phase 5.
- Fester Antwortmodell-Aufbau: Das Gedächtnis liefert nur Kontext, die
  Antwort macht ein festes Modell. So wird das Gedächtnis gemessen, nicht
  das Antwortmodell. Gleiches Prinzip für Phase 7 übernehmen.

## Was wir anders machen und warum

- Unsere Testdomänen haben echte Daten mit echten Rückzügen; MemDerive ist
  synthetisch. Beides ergänzt sich, keines ersetzt das andere.
- Wir liefern typisierte Antworten mit Herkunft, nicht Textkontext. Für
  MemDerive brauchen wir einen Adapter, der unsere Aussagen und
  Ableitungspfade als k = 15 Kontexteinträge mit Ereignis-IDs ausgibt.

## Was das für unsere Annahmen bedeutet

- **MemDerive testet Extraktion aus Text, nicht nur Ableitung.** Die
  Eingabe sind natürlichsprachliche Ereignisse; die Datalog-Regeln sind
  die Referenz, nicht Teil der Eingabe. Unser System bräuchte also einen
  Modell-Extraktor (Text → L1-Aussagen) und Ableiter, die die Regeln der
  Szenarien aus Text erschließen oder je Szenario von Hand registriert
  werden. Handregistrierte Ableiter wären gegenüber den
  Vergleichssystemen unfair und müssten offen so berichtet werden.
  Annahme: Das ist der größte Aufwand in der Anbindung und gehört nach
  Domäne 2, wo der erste Modell-Ableiter entsteht.
- BM25 schlägt alle Gedächtnissysteme. Der Vergleichsmaßstab für uns ist
  BM25, nicht Mem0.
- Laufkosten fallen beim Antwortmodell eines externen Anbieters an; je
  Lauf zweistellige Dollarbeträge (nur Zusammenfassung gelesen). Budget
  und Freigabe für externe API-Nutzung nötig; Daten sind synthetisch,
  also datenschutzrechtlich unkritisch.

## Code und Daten

Datensatz und Auswertung liegen laut Paper auf anonymen Hosts
(`anonymous.4open.science/r/DeriveMem-67C6`, `…/r/DerivEval-6799`). Beide
lieferten nur die Startseite; Inhalt, Lizenz und Ausführungsanleitung
konnten nicht gelesen werden. Anonyme Links sind für die Begutachtung
gedacht und können verfallen. Vor dem Einplanen: herunterladen und
Lizenz prüfen, sonst bei den Autoren ein dauerhaftes Repository anfragen.
