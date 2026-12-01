-- layered-memory: Standardrecht auf künftige Funktionen wirksam entziehen
-- Korrigiert 004: "alter default privileges in schema public revoke … from
-- public" ist wirkungslos, weil schema-bezogene Standardrechte das globale
-- EXECUTE-Recht von PUBLIC nur ergänzen, nicht entziehen können
-- (Postgres-Doku zu ALTER DEFAULT PRIVILEGES). Wirksam ist nur der globale
-- Eintrag ohne IN SCHEMA, für die Rolle, die die Funktionen anlegt.
-- Er gilt für die Rolle, die diese Migrationen ausführt (Eigentümer).
--
-- Zusätzliche Absicherung: examples/99_privilege_allowlist.sql prüft nach
-- allen Migrationen, dass lm_reader genau die freigegebenen Funktionen
-- ausführen darf.

alter default privileges revoke execute on functions from public;
