# ADR-0015: Wertvertrag je Begriff

Status: angenommen (01.12.2026, open-questions #5, #14, #20)

## Kontext
Zwei Stellen vergleichen bisher exakt: die Identität einer Aussage
(`claims` = Begriff, Subjekt, Bedingungen als exaktes JSON) und die
Gleichwertigkeit beim Early Cutoff (ADR-0014, `value` exakt gleich). Das
ist zu streng: Wikidata führt „2016“ und „2016-01-01“ als zwei Stichtage
(open-questions #20), und 1.840.573 gegen 1.840.574 Einwohner ist fachlich
derselbe Wert. StateFuse schlägt dafür einen Vertrag je Prädikat vor
(`docs/research/statefuse.md`).

## Entscheidung
Jeder Begriff kann einen Wertvertrag haben. Er legt fest:
1. **Normalisierung der Bedingungen:** Funktion von Beobachtungs- auf
   Aussagebedingungen (z. B. Stichtag → Jahr; gröbere Genauigkeit bleibt).
   Bestimmt, welche Beobachtungen dieselbe Aussage betreffen.
2. **Gleichheit von Werten:** `exact` (Standard), `relative` mit
   Toleranz, oder `set` (Reihenfolge egal). Gilt für Early Cutoff und für
   die Einordnung `supports`/`contradicts`.
3. **Semantischer Rückzug:** wann eine Beobachtung eine Aussage
   zurückzieht, auch ohne Statement-Entfernung (z. B. Endzeitpunkt
   gesetzt). Ausarbeitung mit Domäne 2.

Der Vertrag ist Daten in der Ontologie (eigene Tabelle, neue
Schemadatei), nicht Code im Ableiter, damit `record_claim_version` ihn in
SQL anwenden kann. Erster Fall bis dahin: `derivers.claim_conditions`
(Stichtag → Jahr) im Testbed.

## Folgen
+ Weniger Scheinänderungen, mehr Fortschreibungen (ADR-0014), weniger
  Scheinwidersprüche.
+ Eine Stelle für „gleich“, statt verstreuter Regeln je Ableiter.
− Ein zu großzügiger Vertrag verschluckt echte Änderungen. Gegenprobe:
  Verlustfreiheit und Stichproben vergleichen mit und ohne Vertrag.
− Vertragsänderung ändert Aussage-Identitäten; braucht Neuberechnung des
  Begriffs (wie Ableiter-Rollout im Schattenmodus).

## Verworfen
- Globale Toleranzregeln für alle Begriffe: passt nicht zu Versionen (OSV)
  oder Identifikatoren.
- Vertrag im Ableiter-Code: SQL-Seite (Early Cutoff) sähe ihn nicht.
