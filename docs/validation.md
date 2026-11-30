# Validierung

Grundsatz: Menschen prüfen nur, was Maschinen nicht entscheiden können.

## Mechanisch prüfbar (Pipeline in `evaluate_proposal`, erweiterbar)

| Prüfung | Ergebnis bei Fehler | Status im Schema |
|---|---|---|
| Evidenz vorhanden | ablehnen | umgesetzt |
| Begriff in der Ontologie | ablehnen | umgesetzt |
| Evidenz existiert und ist im Scope sichtbar | ablehnen | umgesetzt |
| Unabhängige Herkunftslinien ≥ 2 | Prüfwarteschlange | umgesetzt |
| Einheit passt zum Begriff | ablehnen | offen |
| Wert liegt im physikalisch/fachlich möglichen Bereich | ablehnen | offen |
| Nachrechnen: Ableiter erzeugt aus der Evidenz denselben Wert | Prüfwarteschlange | offen |
| Widerspruch zu bestehenden Aussagen gleicher Bedingungen | `contested` | im Ableiter |
| Evidenz nicht zurückgezogen | ablehnen | offen |
| Kein personenbezogener Inhalt im `public`-Scope | ablehnen | offen |

In formalen Domänen (Mathematik, Code) kommt die stärkste Prüfung dazu:
Beweis bzw. Tests. Dort ist kein Mensch nötig.

## Nicht mechanisch prüfbar

- Ob eine empirische Aussage stimmt. Das entscheidet eine neue Beobachtung.
  Das System schlägt sie vor (`evidence_needed`), entscheidet aber nicht.
- Ob eine Aussage "neutral" ist. Neutralität ist ein Werturteil. Das System
  macht stattdessen sichtbar, worauf eine Aussage beruht und wer widerspricht.
- Ob die Ontologie die Welt sinnvoll schneidet.

## Gegen Vergiftung

- Keine Aussage ohne Evidenz.
- Unabhängigkeit wird gezählt, nicht die Zahl der Zitate.
- Vorschläge eines Modells tragen den Ableiter `proposal:<modell>` und
  `confidence_kind = raw`, bis sie durch unabhängige Beobachtungen gestützt sind.
- Ein Modell kann nur in den Scope der eigenen Sitzung schreiben.
