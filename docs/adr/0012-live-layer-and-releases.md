# ADR-0012: Live-Schicht und Releases

Status: vorgeschlagen

## Entscheidung
- Die oberste Schicht wird nicht gespeichert, sondern zur Anfragezeit
  abgeleitet (wie die hyperlokale Live-Berechnung der Wetterplattform).
- Damit Antworten trotzdem reproduzierbar sind, verweisen sie auf ein
  Release: einen eingefrorenen Satz von Versionen (`releases`,
  `release_members`) oder auf `claims_as_of(Zeitpunkt)`.
- Releases werden auch bewusst erstellt, wenn ein Stand zitiert oder
  weitergegeben wird.
