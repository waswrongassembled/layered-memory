# ADR-0018: Benannte, versionierte Entscheidungsregeln in der Live-Schicht

Status: angenommen (01.12.2026, Schwachstelle 7, Roadmap M5)

## Kontext
`contested` verschiebt die Entscheidung nur (Schwachstelle 7): Ein Agent
bekommt eine umstrittene Aussage und entscheidet selbst, unsichtbar und
nicht wiederholbar. Gleichzeitig entscheidet der Ableiter schon beim
Schreiben (Hauptwert: belegte Linie vor unbelegter, dann jüngste
Beobachtung, `docs/open-questions.md` #18). Diese Regel ist eine von
mehreren vertretbaren und steht bisher nur im Code.

## Entscheidung
1. Die Live-Schicht bildet zur Anfragezeit aus einer Aussageversion
   Alternativen: Hauptwert (derived_from + supports) und je
   abweichendem Wert eine Alternative (contradicts, gruppiert mit der
   Toleranz des Ableiters). Jede Alternative nennt Beobachtungen, Linien
   und jüngsten Zeitpunkt.
2. Eine Regel wählt eine Alternative oder keine. Regeln haben Name und
   Version (`most_lineages@2`); eine geänderte Regel ist eine neue
   Version, nie eine stille Änderung. Erste Regeln:
   `deriver_primary@1` (Standard, = gespeicherter Hauptwert),
   `latest_recorded@1`, `most_lineages@1`, `most_lineages@2` (unbelegte
   Werte zählen nicht). Gleichstand → keine Entscheidung.
3. Jede Antwort enthält Regel mit Version, alle Alternativen und
   `read_from` (live oder Release, ADR-0019). `strict=True` liefert bei
   mehr als einer Alternative keine Entscheidung.
4. Antworten werden nicht gespeichert. Gleiche Version + gleiche Regel →
   gleiche Antwort.
5. Umsetzung im Testbed: `testbed/live.py` (reine Funktionen), MCP-Werkzeuge
   `answer` und `list_rules`.

## Folgen
+ Testfall Schwachstelle 7 erfüllt: gleiche Frage, zwei Regeln,
  nachvollziehbar verschiedene Antworten (`test_live.py`, M4/M5-Abnahme).
+ Die Regel des Ableiters wird sichtbar und austauschbar, ohne L1 neu zu
  rechnen.
− Alternativen sieht die Live-Schicht nur, soweit der Ableiter Kanten
  geschrieben hat: Werte derselben Linie bekommen keine Kante (#18) und
  fehlen deshalb.
− Regeln stehen im Code, nicht in der Datenbank. Für die
  Nachvollziehbarkeit reicht Name@Version, solange alte Versionen im Code
  bleiben. **Annahme:** Für Modell-Ableiter (Domäne 2) reicht das nicht;
  dann Regeln als Daten mit Hash.
− Regeln über Aussagen höherer Ebene (Dichte aus umstrittener
  Einwohnerzahl) entscheiden nicht durch: Die Dichte nutzt den
  gespeicherten Hauptwert. Live-Neuberechnung abhängiger Werte je Regel
  ist offen (open-questions #24).

## Verworfen
- Regel im Ableiter fest verdrahten und `contested` nur markieren: genau
  Schwachstelle 7.
- Entscheidung speichern (eigene Schicht je Regel): vervielfacht L1 je
  Regel, ohne neue Information.
- Mehrheit über Beobachtungen statt Linien: zählt Kopien doppelt
  (Schwachstelle 3).
