# ADR-0005: Ableitungsläufe mit Eingabe-Fingerabdruck

Status: vorgeschlagen

## Kontext
Modell-Ableitungen sind nicht deterministisch. Ein Lauf ohne Datenänderung
kann anders ausfallen. Das würde Werte flattern lassen und unnötige
Invalidierungswellen auslösen.

## Entscheidung
- `derivers`: Name, Version, Art, Modell-ID, Prompt-Hash, Regelquelle.
- `derivation_runs` eindeutig je (Scope, Ableiter, Fingerabdruck der Eingaben).
  Gleiche Eingaben → Ergebnis wird wiederverwendet.
- Neue Ableiterversionen laufen zuerst im Schattenmodus. Abweichungen gehen in
  die Prüfwarteschlange (`shadow_diff`), erst danach wird umgeschaltet.

## Folgen
+ Reproduzierbar und messbar beim Modellwechsel.
