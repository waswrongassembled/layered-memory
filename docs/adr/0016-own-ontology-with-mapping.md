# ADR-0016: Eigene Ontologie mit Abbildung auf externe Bezeichner

Status: angenommen (01.12.2026, open-questions #2). Ergänzt ADR-0004.

## Kontext
Drei Testdomänen (Wikidata, OSV, OpenAlex) haben je eigene Bezeichner.
Wikidata-Eigenschaften direkt zu verwenden, passt nicht zu OSV und
OpenAlex; je Domäne eine Fachontologie verhindert übergreifende Abfragen.
Abonnements hängen an Begriffen (ADR-0004); eine Umbenennung darf den
Graphen nicht zerreißen.

## Entscheidung
- Eigene, schlanke Begriffe (`place.population`), Hierarchie über
  `terms.parent_id` wie bisher.
- Abbildung auf externe Bezeichner in einer eigenen Tabelle (Begriff,
  System, externe ID), z. B. `place.population` ↔ `wikidata:P1082`.
  Mehrere Abbildungen je Begriff erlaubt.
- Begriffe werden nie umbenannt oder gelöscht. Änderung = neuer Begriff
  + Alias vom alten (`replaced_by`). Router und Abonnements lösen Aliase
  auf; bestehende Aussagen bleiben am alten Begriff, bis sie neu berechnet
  werden.
- Wertvertrag je Begriff: ADR-0015.

## Folgen
+ Übergreifende Abfragen über Domänen, stabile Abonnements.
+ Externe IDs machen Abbildung prüfbar (Gegenprobe gegen die Quelle).
− Pflegeaufwand für Begriffe und Abbildungen; die Ontologie bleibt der
  kritischste Teil (ADR-0004).

## Verworfen
- Externe Bezeichner als Begriffe: domänengebunden.
- Umbenennen in place: bricht Abonnements und Herkunft.
