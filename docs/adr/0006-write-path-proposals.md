# ADR-0006: Schreibpfad – Vorschlag, Prüfung, Übernahme

Status: angenommen (01.12.2026)

## Entscheidung
- Modelle schreiben nie direkt Aussagen, sondern `proposals` mit zitierter
  Evidenz (IDs von Beobachtungen oder Versionen).
- Prüfpipeline (`validation.md`): Pflicht-Evidenz, Formalprüfung gegen
  Ontologie und Einheiten, Nachrechnen wo möglich, Widerspruchssuche,
  Unabhängigkeit der Belege, Scope-Prüfung.
- Ergebnis: übernommen (als Aussage mit Ableiter `proposal:<modell>`),
  abgelehnt mit Grund, oder Prüfwarteschlange.
- Kein Mensch muss jeden Eintrag sehen. Menschen sehen nur, was die
  mechanischen Prüfungen nicht entscheiden können.

## Folgen
+ Das Gedächtnis kann nicht mit freihändigen Behauptungen gefüllt werden.
− Wissen, das nur "im Modell" steckt und keine Quelle hat, kommt nicht hinein.
  Das ist gewollt.
