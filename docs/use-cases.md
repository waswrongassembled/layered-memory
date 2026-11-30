# Mögliche Pilotdomänen

Kriterien: gute Rohdaten verfügbar, Prüfschleife gegen die Wirklichkeit
vorhanden, überschaubare Ontologie, eigenes Interesse.

| Domäne | Rohdaten | Prüfschleife | Bemerkung |
|---|---|---|---|
| Agentengedächtnis für Software-Arbeit | Episoden, Tests, Code, Tickets | Tests, Build, Deployment | Sofort nutzbar, eigene Daten, formal gut prüfbar |
| Infrastruktur/Betrieb | Metriken, Logs, Incidents, Konfigurationen | Monitoring zeigt, ob eine Aussage hält | Nahe am Wetter-Muster: Messreihen, Schichten, Live-Abfrage |
| Materialforschung | öffentliche Materialdatenbanken | Experimente, Simulationen | Beispiel in `examples/`; braucht Fachpartner |
| Strukturbiologie | Protein Data Bank | Strukturbestimmung | Daten exzellent, Domäne sehr fachspezifisch |
| Klima/Erdbeobachtung | Copernicus, NOAA | Folgemessungen | Muster bekannt, Fachwissen fehlt |

Empfehlung zur Diskussion: mit Agentengedächtnis oder Infrastruktur/Betrieb
anfangen. Beide haben eigene Rohdaten, eine harte Prüfschleife und
brauchen keinen externen Fachpartner. Wissenschaftliche Domänen danach.
