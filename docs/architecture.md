# Architektur

## 1. Zwei Achsen

Das System hat zwei Achsen, die man nicht verwechseln sollte.

**Ableitungsschichten (vertikal):** Wie weit ist eine Angabe von der
Beobachtung entfernt? L0 Log → L1…Ln abgeleitete Aussagen → Live-Schicht.

**Gedächtnisarten (horizontal):** Wofür nutzt ein Agent das Gedächtnis?

| Art | Inhalt | Wo es liegt |
|---|---|---|
| Arbeitsgedächtnis | aktueller Kontext einer Aufgabe | Kontextfenster, nicht persistiert |
| Episodisch | was in einer Interaktion passiert ist, mit Ergebnis | L0, Beobachtungsart `episode` |
| Semantisch | Aussagen über die Welt | L1…Ln, Aussagetypen der Ontologie |
| Prozedural | Vorgehen, das nachweislich funktioniert hat | L1…Ln, Aussagetyp `procedure`, Evidenz = Episoden mit Erfolg |
| Gewichte | ins Modell konsolidiertes Wissen | außerhalb dieses Systems (siehe §8) |

Konsolidierung heißt hier: Ein Ableiter verdichtet Episoden zu semantischen
oder prozeduralen Aussagen, mit Kanten auf die Episoden. Damit bleibt
nachvollziehbar, aus welchen Erfahrungen eine Regel gelernt wurde, und sie
wird ungültig, wenn diese Erfahrungen zurückgezogen werden.

## 2. Schichten

```
            ┌──────────────────────────────────────────────┐
  L3 Live   │ Ableitung zur Anfragezeit aus L1…Ln (+ L0)   │  nicht gespeichert,
            │ Ergebnis mit Ableitungspfad + Release-ID     │  reproduzierbar über Release
            └───────────────▲──────────────────────────────┘
            ┌───────────────┴──────────────────────────────┐
  Caches    │ latenter Index je Modell · Volltext · Views  │  wegwerfbar
            └───────────────▲──────────────────────────────┘
            ┌───────────────┴──────────────────────────────┐
  L1…Ln     │ claims / claim_versions                      │  versioniert,
            │ claim_inputs (supports/contradicts/derived)  │  invalidierbar
            │ derivation_runs (Ableiter, Version, Eingaben)│
            └───────────────▲──────────────────────────────┘
                            │ Outbox-Ereignisse → Router → Jobs
            ┌───────────────┴──────────────────────────────┐
  L0 Log    │ observations: Messung, Quelle, Experiment,   │  append-only,
            │ Episode, menschliches Urteil, Rückzug        │  Wahrheit des Systems
            └──────────────────────────────────────────────┘
  Querschnitt: Scopes · Ontologie · Prüfwarteschlange · Releases · Schlüssel
```

Die Zahl der Schichten ist nicht festgelegt. Eine Schicht ist einfach die
Tiefe im Abhängigkeitsgraphen. Beispiel Materialforschung:
L0 Messreihe → L1 kalibrierter Messwert → L2 Materialeigenschaft unter
Bedingung → L3 Live: "Welches Material erfüllt Anforderung A?"

## 3. Begriffe

**Beobachtung:** Was das System nicht exakt selbst reproduzieren kann.
Unveränderlich. Fehler werden durch neue Beobachtungen überholt
(`supersedes_observation_id`), z. B. "Instrument X war falsch kalibriert".
Jede Beobachtung hat eine `lineage_key` (Herkunftslinie: Labor, Studie,
Instrument), damit unabhängige von abhängigen Belegen unterschieden werden.

**Aussage:** Abgeleitet. Logische Identität = (Typ, Subjekt, Bedingungen).
Versionen hängen darunter. Status: `active`, `stale`, `contested`,
`superseded`, `retracted`.

**Kante:** Version → Eingabe (Beobachtung oder andere Version) mit Rolle
`derived_from`, `supports`, `contradicts`, `condition`.

**Ableiter:** Registrierte Funktion mit Version und Art (`rule`, `model`,
`human`, `computation`). Jede Aussage nennt ihren Ableiter.

**Ontologie:** Begriffe mit Hierarchie und Einheiten. Aussagen und
Beobachtungen sind mit Begriffen verschlagwortet. Sie ersetzt beim Wissen das
Gitter der Wetterwelt: Darüber findet der Router, wer zuständig ist.

**Scope:** Sichtbarkeitsbereich mit Hierarchie (z. B. `public` → `org` →
`project`). Kanten dürfen nur auf den eigenen Scope oder Vorfahren zeigen.

**Release:** Eingefrorener Stand einer Menge von Versionen. Antworten
verweisen auf ein Release, damit sie reproduzierbar und zitierbar sind.

## 4. Abläufe

### 4.1 Neue Beobachtung

1. Insert in `observations` (Begriffe, Bedingungen, Unsicherheit, Herkunftslinie).
2. Trigger schreibt Outbox-Ereignis in derselben Transaktion.
3. Router: `match_subscriptions` findet Ableiter, deren Abonnement auf den
   Begriff oder einen Oberbegriff passt → Jobs.
4. Ableiter berechnen neue Versionen. Unterstützende und widersprechende
   Eingaben werden als Kanten mit Rolle gespeichert. Gibt es Widerspruch,
   wird die Version `contested`.

### 4.2 Korrektur oder Rückzug unten

1. Neue Beobachtung mit `supersedes_observation_id` (Rückruf, Kalibrierfehler,
   zurückgezogene Studie).
2. `invalidate_dependents` markiert transitiv alle abhängigen Versionen als
   `stale` und legt Jobs nach Tiefe an (kleinere zuerst = Schicht für
   Schicht nach oben, wie die Listener der Wetterplattform).
3. Neue Versionen entstehen, alte bleiben als Historie.

### 4.3 Modell lernt etwas

1. Modell ruft `propose_claim` (MCP) mit Aussage und zitierten Evidenz-IDs auf.
2. Eintrag in `proposals`. Automatische Prüfungen laufen (`validation.md`).
3. Bestanden → Übernahme als Aussage mit Ableiter `proposal:<modell>` und
   Kanten auf die zitierte Evidenz. Nicht bestanden → abgelehnt mit Grund.
   Unklar → Prüfwarteschlange.
4. Eine Aussage ohne Evidenz kann nicht übernommen werden. Das ist die
   wichtigste Regel gegen Halluzination im Gedächtnis.

### 4.4 Episode wird Erfahrung

1. Nach einer Aufgabe schreibt der Agent eine Beobachtung `episode`
   (Aufgabe, Vorgehen, Ergebnis, messbarer Erfolg).
2. Ein Konsolidierungs-Ableiter verdichtet ähnliche Episoden zu einer Aussage
   `procedure` ("Bei Problem P funktioniert Vorgehen V, 7 von 8 Fällen").
3. Wird eine Episode zurückgezogen oder kommen Misserfolge dazu, wird die
   Aussage neu bewertet.

### 4.5 Anfrage

1. Modell fragt über MCP typisiert ab (`query_claims` mit Begriff,
   Bedingungen, Stichtag) und bekommt Datensätze mit IDs, Version,
   Unsicherheit, Evidenzzusammenfassung.
2. Für die Live-Schicht leitet ein Ableiter das Ergebnis zur Anfragezeit ab
   und gibt den Ableitungspfad und die Release-ID zurück.
3. Bei Bedarf: `get_provenance` bis zu den Beobachtungen.

### 4.6 Gärtner

Nachtlauf mit drei Aufgaben:
- **Fehlende Kanten:** Ähnlichkeitssuche zwischen neuen Beobachtungen und
  bestehenden Aussagen ohne Kante → Prüfeintrag `missed_dependency`.
- **Stichproben:** zufällige Aussagen komplett neu ableiten
  (`sample_for_audit`). Weicht das Ergebnis ab, fehlt irgendwo eine Kante.
- **Lücken:** dünn belegte oder umstrittene Aussagen → Eintrag
  `evidence_needed` mit Vorschlag, welche Beobachtung die Frage am besten
  entscheiden würde.

## 5. Komponenten

| Komponente | Aufgabe | Technik |
|---|---|---|
| Log | Beobachtungen | Postgres, Trigger verbietet UPDATE/DELETE |
| Blob-Store | große Rohdaten | S3-kompatibel |
| Outbox | Ereignisse transaktional | Tabelle + `NOTIFY` als Weckruf |
| Router | Ereignis → Abonnement → Job | Worker, `FOR UPDATE SKIP LOCKED` |
| Ableiter | Rechnen | Worker je Ableiter, versioniert |
| Invalidierung | Abhängige finden | rekursive CTE |
| Prüfer | Vorschläge prüfen | Pipeline aus Einzelprüfungen |
| Gärtner | Lücken und fehlende Kanten | Nachtjob |
| MCP-Server | Zugriff für Modelle | `mcp-interface.md` |
| Latenter Index | schneller Zugriff je Modell | pgvector, neu baubar |

## 6. Zeit

Bitemporal: `valid_from`/`valid_to` für fachliche Gültigkeit,
`recorded_at`/`superseded_at` für den Wissensstand des Systems.
`claims_as_of` beantwortet "Was wussten wir am Datum X?".

## 7. Unsicherheit

Aussagen tragen `confidence` und `confidence_kind` (`deterministic`,
`calibrated`, `raw`). Zusätzlich liefert `claim_evidence` je Version die Zahl
unterstützender, unabhängiger (verschiedene `lineage_key`) und
widersprechender Belege. Zehn Belege aus derselben Studie zählen als einer.

## 8. Grenzen

- **Gewichte:** Konsolidierung ins Modell (Fine-Tuning) ist nicht Teil des
  Systems. Das Gedächtnis kann aber Trainingsdaten mit Herkunft liefern.
- **Latenter Direktzugriff:** Zugriff aus den Schichten des Modells heraus
  braucht ein darauf trainiertes Modell. Das Schema lässt das zu, umgesetzt
  wird zunächst Werkzeugzugriff.
- **Empirische Wahrheit:** Das System entscheidet nicht, was wahr ist. Es
  hält fest, was beobachtet wurde, was daraus folgt und wo Widersprüche sind.
