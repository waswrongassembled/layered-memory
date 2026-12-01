# ADR-0014: Abbruch der Welle bei unverändertem Wert („early cutoff“)

Status: angenommen (01.12.2026)

## Kontext
`record_claim_version` schreibt bei jeder Neuberechnung eine neue Version
und invalidiert danach alle Abhängigen der alten, auch wenn Wert und Status
gleich geblieben sind (Review 01.12.2026, Befund A4). Eine Änderung, die
oben nichts ändert, schickt trotzdem eine Welle durch den ganzen Graphen
darüber. Das vergrößert Kaskadenstürme (Schwachstelle 8) und verfälscht
die Kaskaden-Ablation (open-questions #13). Inkrementelle Build-Systeme
lösen dasselbe Problem mit „early cutoff“: Ist das Ergebnis eines Knotens
gleich geblieben, werden Abhängige nicht neu berechnet.

## Entscheidung
1. Markierung bleibt wie in ADR-0003: Bei einer Änderung unten werden alle
   transitiv Abhängigen sofort `stale`.
2. Ergibt eine Neuberechnung denselben Wert und Status wie die vorige
   Version, wird trotzdem eine neue Version mit den neuen Eingaben
   geschrieben (Herkunft bleibt korrekt). Sie wird als „gleichwertig“
   vermerkt (`claim_versions.equivalent_to` = vorige Version).
3. Ein Abhängiger, dessen sämtliche ersetzten Eingaben gleichwertig ersetzt
   wurden und der keine anderen `stale`-Eingaben hat, wird nicht neu
   berechnet. Er bekommt eine neue Version mit gleichem Wert, gleichem
   Status und auf die Nachfolger umgehängten Kanten, ohne Aufruf des
   Ableiters (`carry_forward_claim_version`). Diese Version ist selbst
   gleichwertig; darüber liegende Abhängige werden ebenso fortgeschrieben.
   Jobs entstehen weiterhin (Folge der sofortigen Markierung nach
   ADR-0003), eingespart wird der Aufruf des Ableiters. Gemessen werden
   deshalb Jobs und Ableiter-Aufrufe getrennt
   (`derivation_runs.carried_forward`).
4. Nur zulässig für Ableiter, die ausschließlich Werte ihrer Eingaben
   lesen. Ableiter, die Herkunft lesen (Herkunftslinien, Anzahl Belege,
   z. B. `current_value` mit `contested`, `supported_finding`), setzen
   `derivers.reads_provenance = true` und werden immer neu berechnet.
5. „Gleich“ heißt zunächst: `value` als `jsonb` identisch und gleicher
   Status. Später ersetzt der Wertvertrag je Begriff (Schwachstelle 5) den
   exakten Vergleich.
6. Abschaltbar je Ableiter (`derivers.early_cutoff`, Standard `true`), damit
   die Kaskaden-Ablation (M6) mit und ohne messen kann.

## Folgen
+ Neuberechnung endet dort, wo sich nichts mehr ändert. Die Zahl der
  Ableiter-Aufrufe sinkt bei Rauten und breiten Aggregaten; die Zahl der
  Jobs nicht. Wird das zum Engpass, ist Bündelung (Schwachstelle 8) der
  nächste Schritt, nicht eine verzögerte Markierung.
+ `provenance()` zeigt immer auf die aktuellen Wurzeln, weil Kanten
  umgehängt statt wiederverwendet werden.
− Je Abhängigem eine neue Zeile, auch ohne Rechnung. Speicher wächst mit
  der Zahl der Wellen, nicht nur der Änderungen.
− Die Entscheidung „gleichwertig“ liegt beim Worker; ein Fehler dort
  verschleiert echte Änderungen. Gegenprobe: Verlustfreiheitstest gegen
  vollständige Neuberechnung (Testbed Phase 5).

## Verworfen
- Alte Version des Abhängigen weiterverwenden: Ihre Herkunft zeigte auf
  überholte oder zurückgezogene Wurzeln; die Herkunftsprüfung würde falsch.
- Abhängige gar nicht erst markieren und erst bei Wertänderung
  invalidieren: Leser sähen während der Welle veraltete Aussagen als
  aktuell (in ADR-0003 verworfen).
- Gleichheit über den Fingerabdruck der Eingaben: Der ändert sich bei jeder
  neuen Eingabe, auch wenn der Wert gleich bleibt; er erkennt den Fall
  nicht.
