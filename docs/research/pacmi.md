# PACMI

„PACMI: Provenance-Aware Cascading Memory Invalidation for Long-Term LLM
Agents“, arXiv 2610.05732, v1 vom 05.10.2026, cs.LG/cs.IR, CC BY 4.0.
Keine Begutachtung angegeben.

## Kernmechanismus

- Gedächtniseinträge sind Textdatensätze (Inhalt, Zeitstempel, Quelle,
  Metadaten). Rohbeobachtung und extrahierte Aussage werden nicht getrennt.
- Herkunftsgraph mit typisierten Kanten `supports` und `used-by`; neue
  Evidenz erzeugt nach Klassifikation (duplicate, refine, update, contradict,
  temporally-compatible, unrelated) eine Kante `updates` oder `contradicts`
  auf ein direktes Ziel (Abschnitt 3–4).
- Gültigkeitsverband: active < needs-verification < historical-only <
  superseded. Nichts wird gelöscht.
- Weitergabe: Breitensuche über ausgehende Kanten (Algorithmus 1);
  `supports` → needs-verification, `used-by` → historical-only; bei mehreren
  Pfaden gewinnt der stärkere Zustand. Keine Ordnung nach Tiefe, kein
  ausdrücklicher Abbruch bei unverändertem Wert, Zyklen nicht behandelt.
- Zur Anfragezeit Bonus/Malus je Zustand beim Retrieval (Anhang A) plus
  Prämissenprüfung durch ein Modell.
- Kanten werden annotiert, nicht induziert. Die Autoren nennen das
  Induzieren aus Rohtext „ein ungelöstes Problem für sich“ (Abschnitt 6).

## Evaluation und Ergebnisse

- Eigener synthetischer Benchmark: 100 Fälle, 300 Fragen, fünf Domänen,
  je Fall sechs Einträge, feste Kette M1 →supports M2 →used-by M3
  (Abschnitt 5.1, Tabelle 4). Ein Lauf, Temperatur 0, Antwort- und
  Richtermodell aus derselben Modellfamilie.
- PACMI 0,99 Gesamtgenauigkeit; bester Vergleich (A-MEM-artig) 0,90; der
  Unterschied liegt vollständig in Fragen mit veralteter Prämisse (Tabelle 1).
- **Ablation Kaskade:** 3 gegen 11 Fehler bei 300 Fragen, exakter McNemar
  p = 0,057, nicht signifikant (Abschnitt 5.5, Tabelle 10). Ohne Kaskade
  fällt aber die zustandsbezogene Metrik AR auf 0,00 und UI auf 1,00:
  Die Zustände sind falsch, die Antworten trotzdem meist richtig.
- Erklärung der Autoren: Das neue Beweisstück steht in 98,7 % der Kontexte,
  das Antwortmodell sieht alte und neue Information und entscheidet selbst.
  Ob ein Effekt bei größerem Gedächtnis oder tieferen Ketten entsteht, sei
  „eine offene empirische Frage“.
- Die Prämissenprüfung trägt den Großteil: ohne sie Fragen mit veralteter
  Prämisse 3 gegen 50 Fehler, p ≈ 1,8·10⁻¹³.
- Eigene Anmerkungen (nicht von den Autoren): McNemar behandelt 300 Fragen
  als unabhängig, obwohl je drei an einem Fall hängen; der Bootstrap ist
  fallbasiert, die beiden Tests passen nicht zusammen. Ein Lauf, ein Richter.

## Was wir übernehmen

- Gestufte Zustände statt binär `stale`: „muss geprüft werden“ ist etwas
  anderes als „Grundlage ist weg“. Bei uns Rolle `supports` vs.
  `derived_from` als Kandidat für unterschiedliche Folgezustände.
- Die Messgrößen trennen: Zustandskorrektheit (bei PACMI AR/UI) und
  Antwortkorrektheit getrennt berichten. Das passt zu unserem
  Verlustfreiheitstest (Zustand) und Phase 7 (Antwort).
- Die von den Autoren selbst als entscheidend bezeichneten Folgeversuche
  (größere Speicher, tiefere und verzweigte Ketten, Kantenqualität) sind
  genau unser Testbed.

## Was wir anders machen und warum

- Kanten entstehen bei uns nicht durch Annotation oder Klassifikation,
  sondern weil ein Ableiter seine Eingaben deklariert. Damit entfällt das
  Problem „Kanten induzieren“ für deterministische Ableiter; es bleibt für
  Agenten (Schwachstelle 6, Read-Sets) und für den Modell-Ableiter in
  Domäne 2.
- Weitergabe nach Tiefe mit Neuberechnung statt reiner Zustandsmarkierung.
  PACMI berechnet nichts neu; bei uns entsteht ein neuer Wert.
- Grundlage sind Beobachtungen, nicht Textdatensätze.

## Was das für unsere Annahmen bedeutet

Der Nullbefund ist **kein** Gegenargument gegen die Kaskade bei uns, aber
ein ernstes gegen eine bestimmte Begründung. PACMIs Erklärung zeigt den
Mechanismus: Die Kaskade bringt für Antworten nichts, solange die
geänderte Grundlage selbst im Kontext steht und das Modell sie sieht. Das
ist bei sechs Einträgen je Fall immer so.

Unser Argument muss deshalb auf Fälle zielen, in denen die Grundlage
**nicht** im Kontext steht: abgeleitete Aggregate (Dichte, Rangliste,
`transitively_affected`), deren Eingaben zu viele oder zu weit unten sind,
um sie mitzuliefern. Dort ersetzt die Kaskade, was das Antwortmodell nicht
selbst nachrechnen kann. Die Kaskaden-Ablation (open-questions #13) muss
das gezielt messen:

- Arme: aus, nur direkte Abhängige, vollständig (wie im Testbed-Plan).
- Zusätzliche Achse: Ist die geänderte Beobachtung im Antwortkontext
  enthalten oder nicht? PACMI hat nur den Fall „enthalten“ gemessen.
- Zielgröße: Rate veralteter Antworten auf Fragen nach abgeleiteten
  Werten, getrennt nach Tiefe der Änderung unter der gefragten Aussage.

Wenn die Kaskade auch dann nichts bringt, wenn die Grundlage nicht im
Kontext steht, wackelt das Kernargument tatsächlich. Dann bliebe
„Nachvollziehbarkeit und korrekter Zustand“ als Nutzen, wie bei PACMI.

## Code und Daten

Abstract: „Code and data will be made publicly available.“ Keine URL im
gelesenen Text. Modelle laufen über gehostete Aliase; Reproduktion laut
Autoren durch serverseitige Modellwechsel gefährdet. Für uns derzeit nicht
nutzbar.
