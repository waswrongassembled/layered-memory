# ADR-0019: Während einer Welle aus dem letzten konsistenten Release lesen

Status: angenommen (01.12.2026, Roadmap M5, Schwachstelle 8 Teil 4, MemTX)

## Kontext
Eine Welle (neue Beobachtung → Router → Jobs nach Tiefe) braucht im
Testbed bis zu 2,2 s je Monatsschritt. In dieser Zeit sieht ein Leser
einen Mischstand: Die Einwohnerzahl ist neu, die Dichte noch alt, oder
eine Aussage fehlt ganz, weil ihre Version `stale` ist und
`query_claims` nur `active`/`contested` liefert. Einen solchen Stand gab
es nie. MemTX nennt das Gating von Lesezugriffen während der Prüfung;
der Testbed-Plan (Schwachstelle 8) sieht das Lesen aus dem letzten
konsistenten Release vor. Releases gibt es seit ADR-0012.

## Entscheidung
1. `wave_status(scope)` (schema/012) zählt unverarbeitete Outbox-Ereignisse,
   offene und fehlgeschlagene Jobs und `stale`-Versionen im Scope und
   seinen Vorfahren. Welle offen = Outbox oder Jobs offen. lm_reader ruft
   `wave_status()` ohne Parameter auf; der Scope kommt aus `app.scope`
   (schema/013, nach Sicherheitsbefund: mit Parameter ließ sich die
   Aktivität fremder Scopes abfragen). Jobs selbst sieht lm_reader nicht.
2. Der Worker legt bei Leerlauf mit `release_if_settled` ein Release
   `auto:<Zeit>` an, nur wenn sich seit dem letzten Release eine Version
   geändert hat.
3. `query_claims` und `answer` haben `consistency`:
   `auto` (Standard; Welle offen → letztes `auto:`-Release, sonst live),
   `live` (aktueller Stand, auch halbfertig), `release` (immer Release).
   Jede Zeile trägt `read_from` (`live` | `release:<id>` | `as_of`).
4. Status im Release-Modus: aus den Kanten (contradicts → contested), nicht
   der heutige Status der Version (die kann inzwischen `stale` sein).
5. Fehlgeschlagene Jobs halten die Welle nicht offen; ihre `stale`-Versionen
   fehlen im nächsten Release und werden in `wave_status` gemeldet.

## Folgen
+ Leser bekommen während einer Welle einen Stand, den es wirklich gab, und
  sehen, woher er stammt.
+ Read-Sets (ADR zu Schwachstelle 6) protokollieren die Release-Versionen.
  Ändern die sich, meldet der Trigger die Episode wie bisher.
− Release hält alle aktuellen Versionen als Zeilen. Im Testbed ~1.100 je
  Release, je Monatsschritt eins: 119 Releases, 131.619 Zeilen nach dem
  Abspielen; Laufzeit +3 % gegenüber E1. Im Großen zu teuer; dann Wasserzeichen
  (`claims_as_of` mit Zeitpunkt) statt Mitgliederliste. Messen, bevor
  umgebaut wird.
− Bei globaler Welle liest jeder Leser alt, auch für Aussagen, die die
  Welle gar nicht berührt. Feiner (nur betroffene Aussagen aus dem
  Release) ist möglich, aber erst nötig, wenn Wellen lang werden.
− Dauerhaft offene Welle (Worker steht) → Leser bekommen ein immer älteres
  Release. `wave_status` macht das sichtbar; ein Schutzschalter fehlt noch.

## Verworfen
- Lesen sperren, bis die Welle fertig ist: blockiert Agenten, bei Domäne 3
  (breite Abhängigkeiten) potenziell lange.
- `stale`-Versionen mitliefern und markieren: Mischstand bleibt, nur
  sichtbar; reicht als Option `live`, nicht als Standard.
- Eine Snapshot-Transaktion (REPEATABLE READ) je Leser: Welle besteht aus
  vielen Transaktionen, ein Snapshot mitten in der Welle ist trotzdem
  Mischstand.
