# ADR-0003: Abhängigkeitsgraph und ereignisgesteuerte Neuberechnung

Status: angenommen (01.12.2026)

## Kontext
Gespeicherte Schlussfolgerungen veralten unbemerkt, wenn sich ihre Grundlage
ändert. Agenten-Wissensgraphen nutzen Herkunft heute meist nur zum Löschen
direkt extrahierter Fakten, nicht der daraus abgeleiteten.

## Entscheidung
- Jede Version speichert ihre Eingaben als Kanten (`claim_inputs`).
- Neue Versionen und Rückzüge erzeugen Outbox-Ereignisse.
- `invalidate_dependents` markiert transitiv alle abhängigen Versionen als
  `stale` und legt Jobs mit Tiefe an. Worker arbeiten kleinere Tiefe zuerst ab,
  ein Job wartet, solange eine seiner Eingaben selbst `stale` ist.
- Das entspricht Schicht-für-Schicht-Listenern einer Datenplattform und
  fachlich Truth Maintenance bzw. inkrementeller View-Pflege.

## Verworfen
- Alles periodisch neu berechnen: zu teuer, und dazwischen sind Aussagen
  unbemerkt veraltet.
- Nur direkte Abhängige markieren: Nutzer sähen veraltete Aussagen weiter oben
  als aktuell, bis die Welle ankommt.
