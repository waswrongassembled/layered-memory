# layered-memory – entry points. The core test stays scripts/test.sh.
PY      ?= $(HOME)/.venvs/layered-memory/bin/python
TESTBED_DB ?= lm_testbed
SECURITY_DB ?= lm_security
export LM_DATA_DIR ?= $(HOME)/layered-memory-data

.PHONY: test test-sql test-py testbed-db testbed-l0 testbed-worker testbed-crash testbed-replay testbed-mcp testbed-faults testbed-m5 testbed-rollout viz test-security security-fetch security-db security-replay security-accept

test: test-sql test-py test-security

test-sql:
	./scripts/test.sh lm_test > /dev/null

test-py:
	$(PY) -m unittest discover -s testbed -p 'test_*.py'

# Domain 2 end to end on synthetic data (DB lm_sec_smoke, no network)
test-security:
	$(PY) testbed/security/smoke.py > /dev/null

# Frische Testbed-Datenbank: Schema + Ontologie, ohne Beispiele
testbed-db:
	dropdb --if-exists $(TESTBED_DB)
	createdb $(TESTBED_DB)
	for f in schema/*.sql testbed/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(TESTBED_DB) -f $$f || exit 1; done

# Phase 2: ganzen Strom nach L0 (offline, aus $(LM_DATA_DIR)/stream.jsonl)
testbed-l0: testbed-db
	$(PY) testbed/load_l0.py --db dbname=$(TESTBED_DB)

# Phase 4: Worker rechnet, bis nichts mehr offen ist
testbed-worker:
	$(PY) testbed/worker.py --db dbname=$(TESTBED_DB) --until-idle

# M2-Abnahme: Absturz mitten in der Welle (legt lm_testbed neu an)
testbed-crash:
	PY=$(PY) ./testbed/crash_test.sh

# Phase 5: monatsweise abspielen mit Prüfungen (legt lm_testbed neu an)
testbed-replay: testbed-db
	$(PY) testbed/replay.py --db dbname=$(TESTBED_DB)

# M4: zehn Abnahmefragen + Schwachstelle 6 (Kopie von lm_testbed), dann MCP über stdio
testbed-mcp:
	$(PY) testbed/mcp_acceptance.py
	$(PY) testbed/mcp_smoke.py

# M5: Wertvertrag, Entscheidungsregeln, Gating (Kopie von lm_testbed)
testbed-m5:
	$(PY) testbed/m5_acceptance.py

# Rollout neuer Ableiter über den Bestand (#22, ADR-0020)
testbed-rollout:
	$(PY) testbed/rollout_acceptance.py

# Phase 6 / M5: fünf Störfälle (je auf Kopie von lm_testbed)
testbed-faults:
	$(PY) testbed/faults.py

# Lokale Ansicht als eine HTML-Datei: $(LM_DATA_DIR)/viz/index.html
viz:
	$(PY) testbed/viz.py --db dbname=$(TESTBED_DB)
	open $(LM_DATA_DIR)/viz/index.html

# Domain 2 (ADR-0023): fetch PyPI releases and advisory history (needs LM_CONTACT)
security-fetch:
	$(PY) testbed/security/pypi.py all
	$(PY) testbed/security/advisories.py

# Fresh security database: schema + domain-2 ontology
security-db:
	dropdb --if-exists $(SECURITY_DB)
	createdb $(SECURITY_DB)
	for f in schema/*.sql testbed/security/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(SECURITY_DB) -f $$f || exit 1; done

# Domain 2 replay day by day with checks
security-replay: security-db
	$(PY) testbed/security/replay.py --db dbname=$(SECURITY_DB)

# M7 acceptance on the replayed DB: retraction changes exactly the claims above it; OSV API cross-check
security-accept:
	$(PY) testbed/security/acceptance.py --source $(SECURITY_DB)
	$(PY) testbed/security/crosscheck.py --db dbname=$(SECURITY_DB)
