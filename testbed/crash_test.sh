#!/usr/bin/env bash
# M2-Abnahme: Worker-Absturz mitten in der Welle → nach Neustart gleicher
# Endstand wie ohne Absturz. Nutzt die DB lm_testbed (wird neu angelegt).
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-$HOME/.venvs/layered-memory/bin/python}"
UNTIL="${UNTIL:-2017-06-01T00:00:00Z}"
SNAP="select md5(string_agg(format('%s|%s|%s|%s|%s', c.term_id, c.subject, c.conditions, cv.value, cv.status),
      E'\n' order by c.term_id, c.subject, c.conditions::text))
      from claims c join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested','stale')"
fresh() { make -s testbed-db > /dev/null; "$PY" testbed/load_l0.py --until "$UNTIL" > /dev/null; }
snap() { psql -d lm_testbed -At -c "$SNAP"; }

fresh; "$PY" testbed/worker.py --until-idle > /dev/null; clean=$(snap)
for mode in "--max-jobs 700" "--crash-in-job 900"; do
  fresh
  "$PY" testbed/worker.py $mode --lease '1 second' > /dev/null || true
  "$PY" testbed/worker.py --until-idle > /dev/null
  got=$(snap)
  if [ "$got" != "$clean" ]; then echo "FEHLER: Endstand nach Absturz ($mode) weicht ab"; exit 1; fi
  echo "ok: Absturz ($mode) → gleicher Endstand $got"
done
