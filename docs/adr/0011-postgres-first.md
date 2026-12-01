# ADR-0011: Postgres zuerst

Status: angenommen (01.12.2026)

## Entscheidung
Log, Graph, Outbox, Prüfwarteschlange, Volltext und Vektoren (pgvector) in
Postgres. Keine Graphdatenbank, kein RDF-Store, keine Message-Queue im
ersten Schritt.

## Begründung
Transaktionale Konsistenz zwischen Beobachtung und Ereignis ohne verteiltes
System. Truth Maintenance ist auf großen Datenmengen teuer, für einen Piloten
aber unkritisch.

## Ausstiegspunkte
- Outbox → Queue über Logical Replication.
- Großer Graph → Datalog-Engine mit inkrementeller Materialisierung.
- Austauschformat nach außen → Nanopublikationen (Export, kein Speicher).
