# ADR-0008: Scopes mit Hierarchie, Kanten nur nach oben

Status: angenommen (01.12.2026)

## Kontext
Ein gemeinsames, wachsendes Gedächtnis darf Wissen aus Projekt A nicht bei
Projekt B sichtbar machen. Gleichzeitig sollen alle auf gemeinsames,
öffentliches Wissen aufbauen.

## Entscheidung
- `scopes` als Baum, z. B. `public` → `org:x` → `project:y` / `user:z`.
- Jede Zeile hat `scope_id`. Lesen per Row-Level-Security nur im eigenen Scope
  und in Vorfahren.
- Kanten dürfen nur auf denselben Scope oder Vorfahren zeigen (Trigger). Ein
  Projekt darf öffentliches Wissen nutzen, nie umgekehrt, nie seitlich.
- Invalidierung läuft trotzdem nach unten: Ändert sich öffentliches Wissen,
  werden abhängige Projektaussagen `stale`. Die Funktion läuft mit erhöhten
  Rechten, gibt aber keine Inhalte zwischen Scopes weiter.
- Weitergabe von Projektwissen nach oben nur als neuer Vorschlag mit eigener
  Prüfung, nie durch Verschieben.

## Folgen
+ Kein Leck über Graph, Suche oder Cache.
+ Öffentliches Wissen ist ein gemeinsames Fundament.
