# ADR-0020: Rollout neuer Ableiter über den Bestand, Schatten davor

Status: angenommen (01.12.2026, open-questions #22)

## Kontext
Abonnements wirken nur auf neue Ereignisse (Störfall 4): Ein neuer
Ableiter erreicht nur Entitäten, für die zufällig eine neue Beobachtung
kommt. Der Jobgrund `rollout` existierte im Schema, wurde aber nicht
genutzt. Neue Versionen bestehender Ableiter konnten im Schatten laufen
(ADR-0005), aber nur für neue Ereignisse, und es gab keinen Weg,
sie freizuschalten.

## Entscheidung
1. `enqueue_rollout(Ableiter, Scope)` (schema/014) legt je aktueller
   abonnierter Eingabe (aktuelle Beobachtung bzw. aktive/umstrittene
   Version) einen Job `rollout` mit Tiefe 1000 an. Laufende Wellen
   (Tiefe 0–n) gehen vor.
2. Der Worker behandelt `rollout` wie ein Eingangsereignis, ohne die
   Gleichwertigkeitsprüfung des Auslösers, und rechnet jedes Ziel je
   Prozess einmal (Duplikate übersprungen).
3. Neue Versionen: als `shadow` registrieren → Rollout → `shadow_diff`
   prüfen → `promote_deriver` (alte Version `retired`) → zweiter Rollout
   schreibt Versionen. Befehle in `testbed/rollout.py`.
4. Geschrieben wird auch bei gleichem Wert und gleichen Eingaben, wenn die
   aktuelle Version von einem anderen Ableiter stammt; sonst nennte die
   Herkunft den stillgelegten Ableiter.
5. Versionen stillgelegter Ableiter werden nicht fortgeschrieben
   (`can_carry_forward` = false), sondern neu gerechnet.

## Folgen
+ Neuer Ableiter erreicht den ganzen Bestand (Testbed: Höhenstufe für 45
  von 45 Städten statt 1).
+ Versionswechsel ohne Lücke: Abnahme Dichte v2 – 46 `shadow_diff`, danach
  alle 46 Dichten von v2, spätere Änderungen ohne Fehler.
− Dedup nur je Prozess: Mehrere Worker oder ein Neustart rechnen Ziele
  doppelt (Ergebnis gleich, nur Arbeit). Feiner wäre Dedup in der
  Jobtabelle; erst bei großen Beständen (Domäne 3) nötig.
− Ein Rollout ist ein großer Job-Schwall. Mit Tiefe 1000 blockiert er
  keine Wellen, verlängert aber `wave_open` (ADR-0019): Leser lesen
  währenddessen aus dem letzten Release. Für lange Rollouts eigenes
  Kriterium nötig (Rollout-Jobs aus `wave_open` ausnehmen?) – offen.

## Verworfen
- Backfill beim Registrieren automatisch: Ein falscher Ableiter würde
  ohne Prüfung den Bestand überschreiben.
- Rollout in einem großen Batch außerhalb der Jobs: umgeht Lease,
  Absturzsicherheit und Reihenfolge nach Tiefe.
