# layered-memory

Arbeitstitel. Entwurf, Stand 30.11.2026.

Eine Gedächtnisarchitektur für KI-Systeme, in der Wissen nicht als Text in
ein Kontextfenster gestopft wird, sondern in **Schichten** liegt: unten
unveränderliche Beobachtungen, darüber abgeleitete Aussagen mit Evidenz, oben
eine Live-Ableitung zur Anfragezeit. Jede Aussage kennt ihre Grundlage und
wird **automatisch neu berechnet, wenn sich diese ändert**. Modelle greifen
über typisierte Werkzeuge zu und schreiben nur Vorschläge, die vor der
Übernahme geprüft werden.

## Warum

Heutige Modelle haben drei strukturelle Schwächen, die größere Kontextfenster
nicht lösen:

1. **Abruf über Text:** Das Modell übersetzt sein Informationsbedürfnis in
   eine Suchanfrage, bekommt Textschnipsel zurück und muss sie neu
   interpretieren. Bei jeder Übersetzung geht etwas verloren.
2. **Gespeicherte Schlussfolgerungen lösen sich von ihrer Grundlage:** Man
   erinnert sich an das Fazit, nicht daran, worauf es beruhte. Ändern sich die
   Daten, bleibt das Fazit stehen.
3. **Innere Stimmigkeit statt äußerer Prüfung:** Ein System, das neues Wissen
   nur gegen eigenes Wissen prüft, kann sich in ein geschlossenes, falsches
   Weltbild hineinlernen (Echokammer).

## Positionierung

Der Gedächtnis-Mechanismus allein ist nicht neu: Unveränderliche Historie,
Herkunft, kaskadierende Invalidierung und Prüfung vor Übernahme werden 2026
intensiv erforscht (siehe `docs/prior-art.md`). Dieses Projekt zielt auf das,
was dort fehlt: einen nachvollziehbaren **Wissenspool aus Rohbeobachtungen**
mit Prüfung der **Unabhängigkeit von Belegen**. Agentengedächtnis ist eine
Anwendung darauf, nicht der Kern.

## Kernidee

```
  L3  Live       Ableitung zur Anfragezeit, nicht gespeichert
  L2  Aussagen   abgeleitet, versioniert, mit Evidenz und Bedingungen   ┐ beliebig
  L1  Aussagen   abgeleitet aus L0 (und L1)                             ┘ viele Schichten
  L0  Log        Beobachtungen: Messungen, Quellen, Experimente,
                 Episoden, menschliche Urteile – nur anhängen
```

- Kanten zwischen den Schichten bilden einen **Abhängigkeitsgraphen**.
- Neue oder zurückgezogene Beobachtungen lösen **Ereignisse** aus; nur
  abhängige Aussagen werden neu berechnet (Event Sourcing + Truth Maintenance).
- Neue Daten ohne bestehende Kante erreichen die zuständigen Ableiter über
  **Abonnements auf eine Ontologie**; ein **Gärtner** findet fehlende Kanten.
- Gespeichert werden **Aussagen mit Evidenz**, keine Wahrheiten:
  "X gilt unter Bedingung Z, gestützt durch Y, widersprochen von W".
  Widersprüche bleiben sichtbar (`contested`).
- Modelle lesen über **MCP mit typisierten Abfragen**; ein latenter Index je
  Modell ist ein wegwerfbarer Cache.
- Modelle schreiben nur **Vorschläge**, die automatische Prüfungen durchlaufen.

Das Muster stammt aus der Praxis einer Wetterdatenplattform (Rohdaten im
Object Store, Schichten darüber, Listener rechnen bei neuen Daten nach oben
durch, oberste Schicht live je Anfrage) und überträgt es auf Wissen.

## Inhalt

| Pfad | Inhalt |
|---|---|
| `docs/architecture.md` | Schichten, Gedächtnisarten, Abläufe, Komponenten |
| `docs/adr/` | Architekturentscheidungen |
| `docs/mcp-interface.md` | Werkzeugschnittstelle für Modelle |
| `docs/validation.md` | Was sich automatisch prüfen lässt und was nicht |
| `docs/prior-art.md` | Bestehende Ansätze, was übernommen wird, Positionierung |
| `docs/use-cases.md` | Mögliche Pilotdomänen |
| `docs/open-questions.md` | Offene Entscheidungen |
| `schema/` | Postgres-DDL und Funktionen (getestet mit Postgres 16) |
| `examples/` | Durchgespielte Szenarien als SQL |

## Schnelltest

```bash
./scripts/test.sh lm_test
```

## Status

Konzeptentwurf. Pilotdomäne noch nicht gewählt. Annahmen sind im Text als
**Annahme** markiert.
