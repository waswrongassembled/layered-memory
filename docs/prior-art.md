# Bestehende Ansätze und Positionierung

Stand: Recherche vom 30.11.2026, vier Suchdurchgänge, kein vollständiger
Marktüberblick. Fast alle genannten Arbeiten zu Agentengedächtnis sind
Preprints aus 2026 und nicht begutachtet.

Am 01.12.2026 gelesen und geprüft: PACMI, MemTX, StateFuse, MemDerive
(Details in `docs/research/`); in den Tabellen mit ✓ markiert). Die übrigen Einträge beruhen auf
Abstracts bzw. Suchergebnissen und sind nicht gegen den Volltext geprüft.

## Ergebnis in einem Satz

Der Gedächtnis-Mechanismus (unveränderliche Historie, Herkunft,
kaskadierende Invalidierung, Prüfung vor Übernahme, Scopes) ist 2026 ein
dichtes Forschungsfeld mit ersten Produktivsystemen. Nicht gefunden wurde ein
nachvollziehbarer Wissenspool, der auf Rohbeobachtungen aufbaut und
Unabhängigkeit der Belege prüft. Dort liegt die Positionierung dieses Projekts.

## Agentengedächtnis: übernehmen statt neu erfinden

| Arbeit | Kern | Bezug zu uns | Übernehmen |
|---|---|---|---|
| PACMI (arXiv 2610.05732) ✓ | Herkunftsgraph mit gestuften Gültigkeitszuständen, Breitensuche-Weitergabe, nichts wird gelöscht; Kanten annotiert | ADR-0001, ADR-0003, open-questions #13 | Gestufte Zustände, getrennte Zustands- und Antwortmetriken. Befund: Kaskade 3 vs. 11 Fehler, p = 0,057, bei 6 Einträgen je Fall; neue Evidenz stand in 98,7 % der Kontexte. Kein Code veröffentlicht. → `research/pacmi.md` |
| MemTX (arXiv 2607.23929) ✓ | Snapshot-isolierte Transaktionen, Prüfpipeline über Schwellwerte und Autorität, typisierte Reparatur, Gating irreversibler Werkzeuge | ADR-0006, Schwachstellen 6 und 8 | Reparatur nach Art des Abhängigen, Gating im MCP-Server, „verspäteter Schreibvorgang“ als Prüfregel. **Keine Read-Sets**, keine Relevanzprüfung der Evidenz. Code öffentlich, ohne Lizenz. → `research/memtx.md` |
| MemoRepair (arXiv 2605.07242) | Betroffene Einträge erst zurückziehen, dann nur validierte Nachfolger veröffentlichen | Kaskadenstürme, Konsistenz beim Lesen | Barrier-First-Strategie für die Welle |
| Dependency-Guided Rollback Repair (arXiv 2608.10502) | Nicht alles Erreichbare ist kontaminiert, wenn eine unabhängige Stütze bleibt | Invalidierung zu grob | Prüfung „noch anderweitig gestützt?“ vor `stale` |
| StateFuse (arXiv 2607.05844) ✓ | Unveränderliches Operationslog, Konfliktmengen bei Projektion, Resolver dürfen sich enthalten und nie schreiben, Wertvertrag je Prädikat | ADR-0002, Schwachstellen 5 und 7 | Wertvertrag je Begriff (`normalize`/`equal`), semantischer Rückzug, falsche Gewissheit als Metrik. Eigener Befund: kein Genauigkeitsgewinn gegenüber Mehrwert-Register. Code öffentlich, ohne Lizenz. → `research/statefuse.md` |
| MAP-Graph (arXiv 2608.10509) | Abgeleiteter Eintrag erbt Schnittmenge der Scopes seiner Quellen | ADR-0008 | Als Alternative zur starren Regel „nur nach oben“ prüfen |
| MemClaw (Caura.ai, Margalit et al. 2026) | Produktiver Gedächtnisdienst mit Scopes, Ablösung, Herkunft, Weitergaberegeln | ADR-0008 | Referenz für Produktion; dort gefundener Fehler: Scope-Umgehung bei Direktzugriff per ID |
| Governed Memory (Personize.ai, arXiv 2603.17787) | Governance-Schicht über beliebigem Gedächtnis, in Produktion | Querschnitt | Referenz |
| MemStrata (arXiv 2606.26511), SuperLocalMemory 4.0 | Bitemporale Ablösung von Fakten | Zeitmodell | Bestätigt Ansatz |
| MemShift (arXiv 2611.02338) | Read-Sets, Erkennung getrennt von Reparatur | Schwachstelle 6 | Lesen |
| Keep Your Receipts (arXiv 2610.17719) | Löschen nur direkt extrahierter Fakten behebt etwa ein Achtel der Kontamination | ADR-0003 | Begründung transitiver Invalidierung |
| MemDerive (arXiv 2610.25373) ✓ | Synthetischer Benchmark, Datalog-Referenz je Messpunkt, Eingabe als natürlichsprachliche Ereignisse, festes Antwortmodell | Testbed, Verlustfreiheit, open-questions #13 | **Als Benchmark übernehmen**, Refresh bei impliziten Änderungen (41,1 % bei bisherigen Systemen) als Zielgröße der Kaskade. Erfordert Extraktion aus Text. Daten nur auf anonymem Host. → `research/memderive.md` |

## Wissen und Wissenschaft

| Ansatz | Kern | Bezug |
|---|---|---|
| Nanopublikationen | Einzelaussage mit Herkunft als zitierbare Einheit | Exportformat |
| AskChem (arXiv 2607.28618) | Aussagen aus Papern mit Beleg, MCP-Zugriff | Zugriffsmodell; aber Aussagen aus Papern, nicht aus Rohdaten |
| Retraction without Traction (SciK 2026) | Rückzüge in wissenschaftlichen Wissensgraphen explizit machen, Schwächung zitierender Arbeiten per PageTrust | Testdomäne 2; Konzept, kein laufendes System |
| Truth Maintenance (Doyle 1979, de Kleer 1986), inkrementelle Datalog-Materialisierung (RDFox) | Klassische Grundlage | Kernmechanismus, Ausstiegspunkt |
| Lean / mathlib, AlphaFold / PDB | Geprüftes Wissen ohne menschlichen Validator; Ableitung aus Rohbeobachtungen | Vorbilder |

## Was die gelesenen Arbeiten für die Positionierung bedeuten

- Keine der vier Arbeiten trennt Rohbeobachtungen von extrahierten
  Aussagen konsequent, zählt unabhängige Quellen oder routet neue Daten
  über eine Ontologie. Die Positionierung unten hält.
- Keine prüft Evidenz auf Relevanz (unsere Schwachstelle 1). Das ist eine
  gemeinsame Lücke, kein Vorsprung.
- Der Nutzen der Kaskade für Antworten ist offen: PACMI kein signifikanter
  Effekt, MemTX rund 11 Punkte in der Ablation (nur Zusammenfassung
  gelesen). Erklärung in `research/pacmi.md`: Die Kaskade wirkt dort, wo
  die geänderte Grundlage nicht im Antwortkontext steht.
- `contested` bringt laut StateFuse keine Genauigkeit, sondern weniger
  falsche Gewissheit. So begründen, nicht anders.

## Was nicht gefunden wurde (Positionierung)

1. **Rohbeobachtungen als Fundament** eines allgemeinen Wissenspools. Die
   gefundenen Systeme bauen auf Gesprächen, Werkzeugausgaben und Dokumenten auf.
2. **Unabhängigkeit der Belege** über Herkunftslinien als Schutz gegen
   Echokammern und koordinierte Manipulation.
3. **Ontologie-Abonnements**, die neue Daten ohne bestehende Kante zu den
   zuständigen Ableitern bringen, plus Gärtner und Stichproben-Neuableitung.
4. **Agentengedächtnis und Weltwissen in einem Modell**, mit Scopes von
   öffentlich bis privat.

Konsequenz: Agentengedächtnis ist eine Anwendung obendrauf, nicht der Kern.
Der Kern ist der nachvollziehbare Wissenspool.
