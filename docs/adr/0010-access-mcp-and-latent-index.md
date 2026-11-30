# ADR-0010: Zugriff über MCP, latenter Index als Cache je Modell

Status: vorgeschlagen

## Kontext
Das Ziel war, den Text-Umweg beim Abruf loszuwerden. Ein standardisierter
Vektorraum für alle Modelle existiert nicht; latente Repräsentationen sind
modellspezifisch und schwer prüfbar.

## Entscheidung
- Kanonisch ist die lesbare, strukturierte Schicht (L0…Ln).
- Zugriff in Stufe 1 über MCP mit typisierten Abfragen (Begriff, Bedingungen,
  Stichtag) und strukturierten Antworten. Das ist modellunabhängig und sofort
  nutzbar und beseitigt den größten Teil der Interpretationsfehler.
- Stufe 2: je Modell ein latenter Index (`latent_index`), aus der kanonischen
  Schicht berechnet, mit Fingerabdruck. Bei Modellwechsel neu bauen, nichts
  neu lernen.
- Stufe 3 (Forschung): Zugriff aus den Schichten des Modells heraus. Braucht
  Training des Modells, ändert das Schema nicht.
