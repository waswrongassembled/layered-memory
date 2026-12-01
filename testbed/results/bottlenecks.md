# Engpassbericht Domäne 1 (Wikidata), 01.12.2026

Grundlage: `run-2026-12-01-e1.csv` (120 Monatsschritte, 7.292
Beobachtungen, Stichtage auf Jahr gekürzt, `claim_jobs` aus
`schema/009`). Laptop, Postgres 16.15 lokal, ein Worker-Prozess.
Messplan: `docs/testbed-plan.md`, Abschnitt Engpassmessung.

## Ergebnis in einem Satz

Postgres allein trägt Domäne 1 ohne Mühe: Median 127 ms je Monatsschritt,
Maximum 2,2 s (Grenze 5 s, E1), Tiefe höchstens 3. Kein Befund begründet
einen Wechsel zu Graphdatenbank, Differential Dataflow oder Queue.

## Laufzeit je Schritt

| Lauf | Median | p95 | Max | Schritt mit Max |
|---|---|---|---|---|
| `run-2026-12-01` (vor E1-Korrektur) | 134 ms | 1,0 s | 7,9 s | Juni 2018, 2.014 Jobs |
| `run-2026-12-01-jahr` (Stichtag → Jahr) | 145 ms | – | 7,8 s | Juni 2018 |
| `run-2026-12-01-e1` (claim_jobs korrigiert) | 127 ms | 0,5 s | 2,2 s | Juni 2018, 2.002 Jobs |

Erster Schritt (Ausgangszustand, 837 Beobachtungen, ~1.800 Jobs): 4,3 s →
1,2 s.

## Engpässe laut Plan

| Engpass | Messung | Befund | Handlungsbedarf |
|---|---|---|---|
| Breite Abhängigkeiten | Rangliste: 645 Versionen für 17 Jahres-Ranglisten über 120 Schritte (37,9 je Aussage, ~5,4 je Schritt insgesamt). Mehrfachberechnung derselben Rangliste innerhalb eines Schritts nicht getrennt erfasst (Messlücke, s. u.). | Breiteste Aussage, aber billig (≤ 49 Eingaben). | nein; Messlücke schließen |
| Rauten | Max. Tiefe 3. Raute Einwohnerzahl → Zeitreihe → Wachstum und Einwohnerzahl → Dichte; Wachstum hängt nur über die Zeitreihe ab. Kein halb aktualisierter Stand nach Leerlauf (Verlustfreiheit in allen Schritten). | Längster Pfad für Jobtiefe (A5) wirkt. | nein |
| Konsistenz beim Lesen | Nicht gemessen: Abfragen während laufender Welle gibt es erst mit MCP (M4). | – | in M4 messen |
| Rekursive Suche | `provenance()` der breitesten Rangliste 4,4 ms; `invalidate_dependents` für eine Einwohnerzahl 7,2 ms; 27.265 Kanten gesamt. Synthetische Vervielfachung (10×, 100×) steht aus. | Weit unter jeder Grenze. | Vervielfachung nachholen (open-questions #6) |
| Worker-Durchsatz | Ganzer Strom in einem Stück vor E1: 10.524 Jobs in 126 s (12 ms/Job); Ursache `job_ready` über die ganze Warteschlange je `claim_jobs`. Nach E1 im Monatslauf: 2.002 Jobs in 2,2 s (~1 ms/Job). | Behoben in `schema/009`. Warteschlange wächst über Schritte nicht (jeder Schritt endet leer). | nein |

## Early Cutoff (ADR-0014)

| | Laden in einem Stück | Monatsschritte |
|---|---|---|
| Gleichwertige Versionen | 273 | 1.866 |
| Fortschreibungen ohne Ableiter-Aufruf | 0 | 552 |
| Ableiter-Aufrufe | 9.275 | 14.736 |

Fortschreibung greift nur, wenn ein Abhängiger ausschließlich über
Invalidierung erreicht wird. Kommt im selben Schritt eine neue Eingabe
über ein Abonnement, rechnet der Eingangs-Job ihn ohnehin neu. Je größer
der Schritt, desto seltener die Fortschreibung. Für die Kaskaden-Ablation
(E2) muss die Schrittgröße deshalb mit angegeben werden.

Fortschreibungen nach Begriff (Monatslauf): Dichte 96, Wachstum 166,
Rangliste 151, Zeitreihe 139. `current_value` liest Herkunft und wird nie
fortgeschrieben.

## Messlücken

- Mehrfachberechnung derselben Aussage innerhalb eines Schritts:
  `replay.py` schreibt keine Schrittnummer an Versionen. Nachrüsten über
  Zeitstempel je Schritt im CSV.
- Lesen während laufender Welle: ab M4.
- Synthetische Vervielfachung des Graphen: offen (open-questions #6).

## Gegenmaßnahmen

- Umgesetzt: `claim_jobs` prüft Bereitschaft erst nach dem Sortieren
  (`schema/009_claim_jobs_scaling.sql`).
- Nicht nötig in Domäne 1: Bündelung (Schwachstelle 8), Apache AGE,
  feinere Invalidierung (#12). Neu bewerten bei OSV (breitere Wellen
  durch Paketversionen).
