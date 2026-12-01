# ADR-0002: Aussagen mit Evidenz statt Wahrheiten

Status: angenommen (01.12.2026)

## Kontext
Ein Wissensspeicher, der "Fakten" speichert, muss entscheiden, was wahr ist.
Bei empirischem Wissen kann er das nicht.

## Entscheidung
- Gespeichert wird: Aussage + Bedingungen + Kanten mit Rolle
  (`derived_from`, `supports`, `contradicts`, `condition`).
- Gibt es widersprechende Kanten, ist die Version `contested`. Widersprüche
  werden nicht geglättet und nicht per Mehrheit entschieden.
- Logische Identität einer Aussage = (Typ, Subjekt, Bedingungen). Dieselbe
  Eigenschaft unter anderen Bedingungen ist eine andere Aussage.
- Jede Version hat Konfidenz mit Art (`deterministic`/`calibrated`/`raw`).

## Folgen
+ Ehrlich gegenüber Unsicherheit, gut für kalibriertes "weiß ich nicht".
− Antworten werden komplexer; die Live-Schicht muss sie verständlich machen.
