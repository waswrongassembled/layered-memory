#!/usr/bin/env bash
# Spielt Schema und Beispiele in eine frische Datenbank ein.
set -euo pipefail
DB="${1:-lm_test}"
cd "$(dirname "$0")/.."
dropdb --if-exists "$DB"
createdb "$DB"
for f in schema/*.sql examples/*.sql; do
  echo "### $f"
  psql -q -v ON_ERROR_STOP=1 -d "$DB" -f "$f"
done
