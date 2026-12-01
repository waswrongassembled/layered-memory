# ADR-0001: Unveränderliches Beobachtungslog als Wahrheit

Status: angenommen (01.12.2026)

## Entscheidung
Alles, was das System nicht exakt selbst reproduzieren kann, ist eine
Beobachtung: Messdaten, Quellen, Experimente, Episoden, menschliche Urteile.
`observations` erlaubt nur INSERT. Fehler werden durch eine neue Beobachtung
mit `supersedes_observation_id` überholt. Alles darüber ist abgeleitet und
jederzeit neu berechenbar.

## Prüffrage
"Wenn ich das wegwerfe, kann ich es exakt wiederherstellen?"
Nein → Beobachtung. Ja → Aussage.

## Folgen
+ Jeder frühere Wissensstand ist rekonstruierbar (Event Sourcing).
+ Ableitungen können verworfen und neu gebaut werden.
− Löschpflichten brauchen eigenen Mechanismus (ADR-0009).
