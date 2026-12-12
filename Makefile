# layered-memory – entry points. The core test stays scripts/test.sh.
PY      ?= $(HOME)/.venvs/layered-memory/bin/python
TESTBED_DB ?= lm_testbed
SECURITY_DB ?= lm_security
SCIENCE_DB ?= lm_science
MEMDERIVE_DB ?= lm_memderive
POOL_DB ?= lm_pool
export LM_DATA_DIR ?= $(HOME)/layered-memory-data

.PHONY: test test-sql test-py testbed-db testbed-l0 testbed-worker testbed-crash testbed-replay testbed-mcp testbed-faults testbed-m5 testbed-rollout viz test-security test-science security-fetch security-db security-replay security-accept science-fetch science-db science-extract science-replay test-memderive memderive-db memderive-extract memderive-replay memderive-answer memderive-score pool-db pool-replay deps-fetch deps-version-check deps-db test-deps test-docs docs-bench hooks

test: test-sql test-py test-security test-science test-memderive test-deps test-docs

# pre-push secret scan for this public repository (needs gitleaks)
hooks:
	ln -sf ../../scripts/pre-push.sh .git/hooks/pre-push
	@echo "pre-push hook installed"

test-sql:
	./scripts/test.sh lm_test > /dev/null

test-py:
	$(PY) -m unittest discover -s testbed -p 'test_*.py'

# Domain 2 end to end on synthetic data (DB lm_sec_smoke, no network)
test-security:
	$(PY) testbed/security/smoke.py > /dev/null

test-science:
	$(PY) testbed/science/smoke.py > /dev/null

test-memderive:
	$(PY) testbed/memderive/smoke.py > /dev/null

# Prototype (ADR-0032): documents from scanned pages, synthetic batch (DB lm_docs_smoke)
test-docs:
	$(PY) testbed/docs/smoke.py > /dev/null

# ADR-0033: regrouping cost per change, whole batch vs windows (DB lm_docs_bench, ~2 min, no other load)
docs-bench:
	$(PY) testbed/docs/bench.py --pages 10000 --window 200 --changes 10 --out testbed/results/docs-bench.json > /dev/null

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

# Domain 3 (ADR-0026): OpenAlex works + Retraction Watch (needs LM_CONTACT, LM_OPENALEX_KEY,
# LM_LINEAGE_SALT; Retraction Watch CSV cloned into $(LM_DATA_DIR)/science)
science-fetch:
	$(PY) testbed/science/openalex.py all

# paper_claim extraction via claude -p (subscription), cached; a rerun makes no call
science-extract:
	$(PY) testbed/science/extract.py run --extractor haiku --workers 3

# Fresh science database: schema + domain-3 ontology
science-db:
	dropdb --if-exists $(SCIENCE_DB)
	createdb $(SCIENCE_DB)
	for f in schema/*.sql testbed/science/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(SCIENCE_DB) -f $$f || exit 1; done

# Domain 3 replay month by month with checks
science-replay: science-db
	$(PY) testbed/science/replay.py --db dbname=$(SCIENCE_DB)

# MemDerive / DeriveMem (ADR-0029): snapshot in $(LM_DATA_DIR)/memderive (CC BY 4.0)
memderive-extract:
	$(PY) testbed/memderive/extract.py --workers 3

memderive-db:
	dropdb --if-exists $(MEMDERIVE_DB)
	createdb $(MEMDERIVE_DB)
	for f in schema/*.sql testbed/memderive/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(MEMDERIVE_DB) -f $$f || exit 1; done

memderive-replay: memderive-db
	rm -f $(LM_DATA_DIR)/memderive/contexts-lm.jsonl
	$(PY) testbed/memderive/replay.py --db dbname=$(MEMDERIVE_DB)

# answers via claude -p (subscription): BM25, layered-memory v1, hybrid; end questions and maintenance panel
memderive-answer:
	$(PY) testbed/memderive/harness.py run --system bm25
	$(PY) testbed/memderive/harness.py run --system lm
	$(PY) testbed/memderive/harness.py run --system hybrid
	for s in bm25 lm hybrid; do $(PY) testbed/memderive/harness.py maintain --system $$s; done

# scores, maintenance metrics and paired tests from cached answers (no model call)
memderive-score:
	$(PY) testbed/memderive/harness.py compare --systems bm25 lm hybrid --out testbed/results/memderive-compare.json
	for s in bm25 lm hybrid; do $(PY) testbed/memderive/harness.py maintain-score --system $$s --out testbed/results/memderive-maintenance-$$s.json; done
	$(PY) testbed/memderive/significance.py --out testbed/results/memderive-significance.json > /dev/null

# M10 (ADR-0030): one shared database for all domains. World knowledge in public,
# each MemDerive world in its own project scope. Replays run one after the
# other (each with its own checks); results go to $(LM_DATA_DIR)/pool/.
pool-db:
	dropdb --if-exists $(POOL_DB)
	createdb $(POOL_DB)
	for f in schema/*.sql testbed/ontology.sql testbed/security/ontology.sql testbed/science/ontology.sql \
	         testbed/memderive/ontology.sql testbed/deps/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(POOL_DB) -f $$f || exit 1; done

pool-replay: pool-db
	mkdir -p $(LM_DATA_DIR)/pool
	$(PY) testbed/replay.py --db dbname=$(POOL_DB) --out $(LM_DATA_DIR)/pool/wikidata.csv
	$(PY) testbed/science/replay.py --db dbname=$(POOL_DB) --out $(LM_DATA_DIR)/pool/science.csv
	$(PY) testbed/memderive/replay.py --db dbname=$(POOL_DB) --scope-per-world \
	  --out $(LM_DATA_DIR)/pool/memderive.csv --contexts $(LM_DATA_DIR)/pool/memderive-contexts.jsonl
	$(PY) testbed/security/replay.py --db dbname=$(POOL_DB) --out $(LM_DATA_DIR)/pool/security.csv
	$(PY) testbed/worker.py --db dbname=$(POOL_DB) --domain pool --until-idle

# M11 dependency security (ADR-0031): OSV exports for Packagist and npm (needs LM_CONTACT)
deps-fetch:
	$(PY) testbed/deps/osv.py

# version order and OSV ranges against Composer (php) and node-semver (npm), on the exports
deps-version-check:
	LM_OFFLINE=1 $(PY) testbed/deps/version_check.py --out testbed/results/deps-version-check.json

DEPS_DB ?= lm_deps
deps-db:
	dropdb --if-exists $(DEPS_DB)
	createdb $(DEPS_DB)
	for f in schema/*.sql testbed/deps/ontology.sql; do \
	  psql -q -v ON_ERROR_STOP=1 -d $(DEPS_DB) -f $$f || exit 1; done

# domain 4 end to end on synthetic data and a temporary git repository (no network)
test-deps:
	$(PY) testbed/deps/smoke.py > /dev/null
