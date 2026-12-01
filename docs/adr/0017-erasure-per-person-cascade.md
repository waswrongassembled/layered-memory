# ADR-0017: Löschung mit Schlüssel je Person und Kaskade

Status: angenommen (01.12.2026, open-questions #10; Punkt 3 bestätigt 01.12.2026). Präzisiert
ADR-0009, schließt Review A3 erst mit Punkt 3.

## Kontext
ADR-0009: Löschen = Schlüssel vernichten + abhängige Versionen auf
`retracted`. Zwei Lücken: (a) Episoden mit mehreren Personen haben einen
Schlüssel, die Löschung einer Person trifft alle; (b) Review A3:
abgeleitete Werte liegen im Klartext in `claim_versions.value` und
`derivation_runs.output`; `retracted` blendet aus, löscht nicht.

## Entscheidung
1. **Schlüssel je betroffener Person** (nicht je Episode). Eine Episode
   mit mehreren Personen speichert den personenbezogenen Inhalt je Person
   getrennt verschlüsselt; nicht personenbezogener Teil bleibt lesbar.
2. **Kaskade wie jede Korrektur:** Löschung schreibt eine
   `retraction`-Beobachtung, die die betroffene Beobachtung überholt. Damit
   läuft die normale Invalidierung; Abhängige werden neu berechnet (ohne
   die gelöschte Eingabe) oder zurückgezogen.
3. **Abgeleitete Inhalte physisch entfernen (bestätigt 01.12.2026):**
   Versionen und Ableitungsläufe, die transitiv von der gelöschten
   Beobachtung abhängen, werden nach der Neuberechnung physisch gelöscht
   (`value`, `output`; Zeilen bleiben als Hülle mit Antrags-ID für die
   Nachvollziehbarkeit). Begründung: L1…Ln sind aus L0 neu berechenbar
   (ADR-0001), Append-only gilt nur für L0.

## Umsetzung (01.12.2026)
`schema/015_erasure.sql`, Test `examples/09_erasure.sql`:
`request_erasure` (Schlüssel vernichtet, Rückzugs-Beobachtungen mit
demselben Schlüssel, damit auch zurückgezogene Versionen mit kopiertem
Wert erfasst werden) und `purge_erasure` (nach der Neuberechnung; lehnt
ab, solange eine aktuelle Version abhängt). Entfernt werden Wert,
Ableitungsergebnis, Subjekt/Bedingungen vollständig betroffener
Aussagen, Prüfeinträge (auch `shadow_diff` von Schattenversionen und
deren Läufe), Cache-Vektoren. Nachvollziehbar bleibt: dass gelöscht wurde,
wann, mit welchem Antrag (`erasure_request_id`). Kein Inhaltshash:
Hashes kleiner Werte sind durch Durchprobieren umkehrbar
(Sicherheitsbefund, schema/016). Läufe werden über ihre Eingaben
(`derivation_run_inputs`, schema/017) gefunden, auch Schattenläufe ohne
Abweichung; geleert nur, wenn keine nicht betroffene Version darauf
zeigt. Nach dem Entfernen wird `subject_ref` geleert, damit Antrag und
Person nicht mehr verknüpft sind.
`data_keys.subject_ref` hält eine pseudonyme Personenreferenz.

## Folgen
+ Löschung einer Person trifft nur sie; A3 geschlossen.
+ Kein Sonderweg: Löschung nutzt Invalidierung und Prüfungen.
− Ausnahme vom Append-only für abgeleitete Schichten; Herkunft dieser
  Versionen ist danach nur noch als Hülle sichtbar.
− Releases (ADR-0012), die gelöschte Versionen enthalten, sind danach
  nicht mehr vollständig reproduzierbar; sie werden als geändert
  markiert.

## Verworfen
- Schlüssel je Episode: löscht Fremde mit.
- Abgeleitete Werte mit dem Schlüssel der Eingabe verschlüsseln
  (Alternative aus A3): bei Eingaben mehrerer Personen braucht ein Wert
  mehrere Schlüssel; Rechnen auf verschlüsselten Werten ist nicht
  vorgesehen. Bleibt Option, falls Punkt 3 rechtlich nicht genügt.
