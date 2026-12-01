# CLAUDE.md – layered-memory

Kurzfassung für jede Sitzung. Details stehen in `docs/`, hier nur Verweise.

## Ziel

Nachvollziehbarer Wissenspool für KI-Agenten: Jede Angabe ist bis zu ihrer
Quelle rückverfolgbar und wird automatisch neu berechnet, wenn sich ihre
Grundlage ändert. Gegen drei Schwächen heutiger Modelle: Verluste beim Abruf
über Text, Schlussfolgerungen ohne Grundlage, Echokammer durch reine
Selbstprüfung. → `README.md`

## Positionierung

Der Gedächtnis-Mechanismus (Historie, Herkunft, Kaskade, Prüfung) ist 2026
gut erforscht (PACMI, MemTX, StateFuse, MemoRepair, MAP-Graph, MemClaw …):
übernehmen, nicht neu erfinden. Eigener Beitrag: Rohbeobachtungen als
Fundament, Zählung unabhängiger Herkunftslinien, Ontologie-Abonnements für
neue Daten, Agentengedächtnis und Weltwissen in einem Modell.
→ `docs/prior-art.md`, `docs/research/`

## Architektur in Kürze

- **L0** `observations`: nur anhängen; Fehler werden durch neue Beobachtung
  überholt (`supersedes_observation_id`).
- **L1…Ln** `claims`/`claim_versions`: abgeleitete Aussagen mit Evidenz,
  versioniert; Kanten `claim_inputs` mit Rolle
  `derived_from|supports|contradicts|condition`. Widerspruch → `contested`.
- **Live**: zur Anfragezeit, nicht gespeichert, Antwort mit Ableitungspfad +
  Release-ID.
- Outbox → Router (`route_outbox`, Ontologie-Abonnements) → Jobs nach Tiefe;
  Rückzug → `invalidate_dependents` (transitiv). Gärtner + Stichproben für
  fehlende Kanten.
- Modelle: Lesen über MCP (typisiert), Schreiben nur als `proposals` mit
  Pflicht-Evidenz.
- Scopes als Baum `public → org → project/user`; Kanten nur zum eigenen Scope
  oder zu Vorfahren.

→ `docs/architecture.md`, `docs/adr/`, `docs/mcp-interface.md`,
`docs/validation.md`

## Getroffene Entscheidungen (nicht ohne Rückfrage umwerfen)

- Postgres zuerst, eine Instanz, Outbox + Worker. Keine Graphdatenbank, kein
  Differential Dataflow, keine Message-Queue, solange Messungen das nicht
  begründen. Apache AGE höchstens als Zwischenschritt, falls rekursive Suche
  klemmt.
- Aussagen mit Evidenz statt Wahrheiten. Keine Aussage ohne Evidenz. Keine
  Kante über Scope-Grenzen.
- Testdomänen in dieser Reihenfolge: Wikidata → Software-Sicherheit (OSV) →
  Wissenschaft mit Rückzügen (OpenAlex + Retraction Watch, einziger
  Modell-Ableiter). MemDerive als externer Benchmark.
- Wichtigste Messung: Nutzen der Kaskade (Ablation, `docs/open-questions.md`
  #13). Bestätigt sich PACMIs Nullbefund, wackelt ein Kernargument.

Plan und Gegenmaßnahmen zu den 8 bekannten Schwachstellen:
`docs/testbed-plan.md`. Fahrplan: `docs/roadmap.md`.

## Arbeitsweise

- Widersprechen, wenn ein Ansatz Schwächen hat. Falsche Prämissen zuerst
  klarstellen.
- Nicht raten: Versionen, APIs, Datenformate, Zahlen prüfen. Annahmen als
  **Annahme** kennzeichnen. Keine Quellen, URLs, Funktionsnamen erfinden.
- Jede Architekturentscheidung als neues ADR in `docs/adr/` (fortlaufend
  nummeriert; Status, Kontext, Entscheidung, Folgen, Verworfenes).
- Schema nur über neue Dateien `schema/004_…` ff. ändern; bestehende nie
  umschreiben.
- Abweichungen vom Plan und offene Fragen in `docs/open-questions.md`, nicht
  stillschweigend entscheiden.
- Kleine Commits mit lauffähigem Stand, Messages auf Deutsch.
  `scripts/test.sh` (Kerntest, ohne Netz) muss nach jedem Commit grün
  sein; ab M2 zusätzlich `make test` (Python-Tests, Testbed-Testfälle).
- Dokumente auf Deutsch, Code und Bezeichner auf Englisch.
- Datenschutz: keine personenbezogenen Daten in `public`-Scope, Logs oder
  Embeddings; beim Abruf externer Daten nur holen, was gebraucht wird.
- Externe APIs höflich: User-Agent mit Kontakt, Rate-Limit, Cache.

## Befehle

```bash
# Postgres 16 lokal starten (Homebrew, ohne Autostart beim Login)
brew services run postgresql@16
pg_isready

# Schema + Beispiele in frische DB einspielen; Abbruch bei jedem Fehler/assert
./scripts/test.sh lm_test        # löscht und erzeugt die DB lm_test neu

# Interaktiv
psql -d lm_test

# Testbed (Python-Umgebung liegt außerhalb von iCloud)
python3 -m venv ~/.venvs/layered-memory
~/.venvs/layered-memory/bin/pip install -r testbed/requirements.txt
export LM_CONTACT=<Kontakt für User-Agent>   # Pflicht, nicht ins Repo
export LM_DATA_DIR=~/layered-memory-data     # Daten nicht im iCloud-Ordner
~/.venvs/layered-memory/bin/python testbed/fetch.py all       # Phase 1
LM_OFFLINE=1 ~/.venvs/layered-memory/bin/python testbed/fetch.py stream  # nur Cache

make test          # Kerntest (scripts/test.sh) + Python-Unittests
make testbed-l0    # DB lm_testbed neu: Schema, testbed/ontology.sql, Strom → L0
make testbed-worker # Ableiter rechnen lassen, bis nichts mehr offen ist
make testbed-crash # Absturztest (M2-Abnahme)
make testbed-replay # Phase 5: monatsweise abspielen + Prüfungen → testbed/results/
make testbed-mcp   # M4-Abnahme: 10 Fragen, Schwachstelle 6, MCP-Rauchtest
make testbed-faults # Phase 6: fünf Störfälle
make testbed-m5    # M5-Abnahme: Wertvertrag, Entscheidungsregeln, Gating
make testbed-rollout # Rollout neuer Ableiter über den Bestand (#22)
make viz           # Ansicht erzeugen und im Browser öffnen

# MCP-Server (stdio) in Claude Code einbinden; Scope/Akteur per LM_SCOPE/LM_ACTOR
claude mcp add layered-memory -- ~/.venvs/layered-memory/bin/python testbed/mcp_server.py
```

`scripts/test.sh` spielt `schema/*.sql` und `examples/*.sql` in
Dateinamen-Reihenfolge ein. Neue Schemadateien und Beispiele werden damit
automatisch mitgetestet.

## Dateien

| Pfad | Inhalt |
|---|---|
| `schema/001_core.sql` | Tabellen |
| `schema/002_functions.sql` | Trigger, Router, Invalidierung, Prüfpipeline, Herkunft |
| `schema/003_rls.sql` | Row-Level-Security je Scope |
| `schema/004_…` ff. | Änderungen, je Thema eine Datei |
| `examples/` | Durchgespielte Szenarien mit `assert` (= Tests) |
| `docs/testbed-plan.md` | Testbed, Schwachstellen, Engpassmessung |
| `docs/open-questions.md` | Offene Entscheidungen |
