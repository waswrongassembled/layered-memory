# ADR-0013: Keine personenbezogenen Daten in Herkunftslinien öffentlicher Quellen

Status: angenommen (01.12.2026)

## Kontext
`testbed-plan.md` sah für Wikidata vor, `user` und `comment` je Revision
abzurufen und unbelegte Aussagen mit `lineage_key = wikidata-user:<name>`
zu führen. Benutzernamen sind teils Klarnamen, Kommentare enthalten oft
Namen. Beides landete im `public`-Scope, entgegen ADR-0009 und
`validation.md` (Review 01.12.2026, Befund A2).

## Entscheidung
- Wikidata: `user` und `comment` werden nicht abgerufen
  (`rvprop=ids|timestamp|content`). Datensparsamkeit vor Bequemlichkeit.
- Unbelegte Aussagen bekommen `lineage_key = wikidata:unreferenced`: eine
  gemeinsame Linie. Ohne Quelle lässt sich keine Unabhängigkeit behaupten.
- Allgemein: `lineage_key` im `public`-Scope enthält keine Personennamen
  oder personenbezogenen Kennungen. Für Domäne 2 (Autorengruppen) wird vor
  Beginn gesondert entschieden.

## Folgen
+ Kein Personenbezug in L0 der Testdomäne 1.
− Störfall 1 (Vandalismus) kann nicht über den Bearbeiter erkannt werden,
  nur über den Wert. Das ist für den Testbed ausreichend, weil der Fall
  synthetisch eingespielt wird.

## Verworfen
- Gesalzener Hash des Benutzernamens: weiterhin pseudonymisierte
  personenbezogene Daten im Sinne der DSGVO; Nutzen für den Testbed gering.
