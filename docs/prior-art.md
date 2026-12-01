# Bestehende Ansätze und Positionierung

Stand: Recherche vom 30.11.2026, vier Suchdurchgänge, kein vollständiger
Marktüberblick. Fast alle genannten Arbeiten zu Agentengedächtnis sind
Preprints aus 2026 und nicht begutachtet.

## Ergebnis in einem Satz

Der Gedächtnis-Mechanismus (unveränderliche Historie, Herkunft,
kaskadierende Invalidierung, Prüfung vor Übernahme, Scopes) ist 2026 ein
dichtes Forschungsfeld mit ersten Produktivsystemen. Nicht gefunden wurde ein
nachvollziehbarer Wissenspool, der auf Rohbeobachtungen aufbaut und
Unabhängigkeit der Belege prüft. Dort liegt die Positionierung dieses Projekts.

## Agentengedächtnis: übernehmen statt neu erfinden

| Arbeit | Kern | Bezug zu uns | Übernehmen |
|---|---|---|---|
| PACMI (arXiv 2610.05732) | Truth Maintenance über Agentengedächtnis, Rückzug ist nicht Löschen | ADR-0001, ADR-0003 | Lesen. Befund: Kaskade liefert korrekte Zustände und Nachvollziehbarkeit, Effekt auf Endantworten bei getesteter Größe nicht signifikant |
| MemTX (arXiv 2607.23929) | Schreiben in isolierten Transaktionen, Prüf-Pipeline, typisierte Reparatur beim Rückzug, Gating von Werkzeugaufrufen | ADR-0006, Schwachstelle 6 | Transaktions- und Gating-Modell prüfen |
| MemoRepair (arXiv 2605.07242) | Betroffene Einträge erst zurückziehen, dann nur validierte Nachfolger veröffentlichen | Kaskadenstürme, Konsistenz beim Lesen | Barrier-First-Strategie für die Welle |
| Dependency-Guided Rollback Repair (arXiv 2608.10502) | Nicht alles Erreichbare ist kontaminiert, wenn eine unabhängige Stütze bleibt | Invalidierung zu grob | Prüfung „noch anderweitig gestützt?“ vor `stale` |
| StateFuse (arXiv 2607.05844) | Unveränderliche Historie, Konflikte bei Projektion sichtbar statt beim Mergen überschrieben | ADR-0002 (`contested`) | Bestätigt Ansatz |
| MAP-Graph (arXiv 2608.10509) | Abgeleiteter Eintrag erbt Schnittmenge der Scopes seiner Quellen | ADR-0008 | Als Alternative zur starren Regel „nur nach oben“ prüfen |
| MemClaw (Caura.ai, Margalit et al. 2026) | Produktiver Gedächtnisdienst mit Scopes, Ablösung, Herkunft, Weitergaberegeln | ADR-0008 | Referenz für Produktion; dort gefundener Fehler: Scope-Umgehung bei Direktzugriff per ID |
| Governed Memory (Personize.ai, arXiv 2603.17787) | Governance-Schicht über beliebigem Gedächtnis, in Produktion | Querschnitt | Referenz |
| MemStrata (arXiv 2606.26511), SuperLocalMemory 4.0 | Bitemporale Ablösung von Fakten | Zeitmodell | Bestätigt Ansatz |
| MemShift (arXiv 2611.02338) | Read-Sets, Erkennung getrennt von Reparatur | Schwachstelle 6 | Lesen |
| Keep Your Receipts (arXiv 2610.17719) | Löschen nur direkt extrahierter Fakten behebt etwa ein Achtel der Kontamination | ADR-0003 | Begründung transitiver Invalidierung |
| MemDerive (arXiv 2610.25373) | Benchmark mit Referenzableitung je Abfrage, bei jedem Zwischenstand neu berechnet | Testbed, Verlustfreiheit | **Als Benchmark übernehmen** |

## Wissen und Wissenschaft

| Ansatz | Kern | Bezug |
|---|---|---|
| Nanopublikationen | Einzelaussage mit Herkunft als zitierbare Einheit | Exportformat |
| AskChem (arXiv 2607.28618) | Aussagen aus Papern mit Beleg, MCP-Zugriff | Zugriffsmodell; aber Aussagen aus Papern, nicht aus Rohdaten |
| Retraction without Traction (SciK 2026) | Rückzüge in wissenschaftlichen Wissensgraphen explizit machen, Schwächung zitierender Arbeiten per PageTrust | Testdomäne 2; Konzept, kein laufendes System |
| Truth Maintenance (Doyle 1979, de Kleer 1986), inkrementelle Datalog-Materialisierung (RDFox) | Klassische Grundlage | Kernmechanismus, Ausstiegspunkt |
| Lean / mathlib, AlphaFold / PDB | Geprüftes Wissen ohne menschlichen Validator; Ableitung aus Rohbeobachtungen | Vorbilder |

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
