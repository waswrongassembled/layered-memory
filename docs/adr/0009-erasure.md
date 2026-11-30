# ADR-0009: Löschbarkeit im unveränderlichen Log

Status: vorgeschlagen. Rechtliche Details je Anwendung prüfen.

## Entscheidung
- Beobachtungen mit personenbezogenem Inhalt (vor allem Episoden) speichern
  den Inhalt verschlüsselt mit eigenem Datenschlüssel (`data_key_id`).
  Der Schlüssel liegt im Keystore, nicht in der Datenbank.
- Löschen = Schlüssel vernichten (Crypto-Shredding) + abhängige Versionen per
  Graph auf `retracted` setzen + Caches neu bauen.
- Personenbezogenes gehört nie in den `public`-Scope und nie in Gewichte.
- Öffentliche Messdaten und Quellen dürfen unverschlüsselt liegen.
