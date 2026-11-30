# Bestehende Ansätze

Stand einer Recherche vom 27.11.2026, nicht vollständig. Das Ergebnis: Die
Bausteine gibt es, die Kombination aus Rohbeobachtungen, abgeleiteten
Aussagen und ereignisgesteuerter Invalidierung für KI-Gedächtnis nicht als
fertiges System.

| Ansatz | Was er löst | Was wir übernehmen |
|---|---|---|
| Nanopublikationen (nanopub.net, Knowledge Pixels) | Einzelne Aussage + Herkunft + Metadaten als zitierbare Einheit, dezentrales Netz | Exportformat für öffentliche Aussagen; Begriffsmodell Assertion/Provenance |
| AskChem (arXiv 2607.28618) | Aussagen statt Papers als Abrufeinheit, mit DOI und Beleg, MCP-Zugriff | Bestätigung des Zugriffsmodells; aber: Aussagen aus Papern, nicht aus Rohdaten |
| TogoMCP / mcp-proto-okn | LLM erzeugt SPARQL gegen kuratierte Wissensgraphen | Typisierte Abfragen statt Freitext |
| Truth Maintenance (Doyle 1979, de Kleer 1986) | Abhängigkeiten zwischen Basis- und abgeleiteten Fakten, Konsistenz | Kernmechanismus der Invalidierung |
| Inkrementelle Datalog-Materialisierung (RDFox, Backward/Forward-Algorithmus) | Effiziente Pflege abgeleiteter Fakten bei Änderungen | Ausstiegspunkt bei großen Graphen |
| HUKA (arXiv 2007.14864) | Provenance-Polynome für Abfrageergebnisse in dynamischen Graphen | Idee für Herkunft von Live-Antworten |
| Zep/Graphiti | Zeitlicher Wissensgraph für Agenten, invalidiert widersprüchliche Fakten | Bitemporalität; aber: revidiert keine abgeleiteten Aussagen |
| "Shared Organizational Cortex" (arXiv 2611.05753) | Truth Maintenance über abgeleitete Aussagen mit Evidenz, PROV-Abbildung | Am nächsten an diesem Entwurf, im Detail vergleichen |
| "Keep Your Receipts" (arXiv 2610.17719) | Zeigt: Löschen nur direkter Fakten behebt etwa ein Achtel der Kontamination | Begründung für transitive Invalidierung |
| Lean / mathlib | Maschinell geprüftes, eindeutiges Wissen ohne menschlichen Validator | Vorbild für formale Domänen |
| AlphaFold / Protein Data Bank | Ableitung neuen Wissens aus jahrzehntelang gesammelten Rohbeobachtungen | Beleg, dass das Prinzip in einer Domäne trägt |
| W3C PROV | Standardvokabular für Herkunft (Entity, Activity, Agent) | Abbildung beim Export |

Was hier neu ist: Ableitungen durch Modelle (nicht deterministisch) mit
Fingerabdruck-Cache, Abonnements über eine Ontologie als Ersatz für
geometrische Zuständigkeit, Zählung unabhängiger Herkunftslinien gegen
Echokammern und ein Schreibpfad für Modelle mit Pflicht-Evidenz.
