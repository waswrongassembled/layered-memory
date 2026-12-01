# ADR-0013: No personal data in lineages of public sources

Status: accepted (2026-12-01)

## Context
`testbed-plan.md` planned to fetch `user` and `comment` per revision for
Wikidata and to keep unreferenced claims with
`lineage_key = wikidata-user:<name>`. Usernames are partly real names,
comments often contain names. Both ended up in the `public` scope, contrary
to ADR-0009 and `validation.md` (review 2026-12-01, finding A2).

## Decision
- Wikidata: `user` and `comment` are not fetched
  (`rvprop=ids|timestamp|content`). Data minimisation over convenience.
- Unreferenced claims get `lineage_key = wikidata:unreferenced`: one shared
  lineage. Without a source, no independence can be claimed.
- In general: `lineage_key` in the `public` scope contains no personal names
  or personal identifiers. For domain 2 (author groups) this is decided
  separately before it starts.

## Consequences
+ No personal data in L0 of test domain 1.
− Fault scenario 1 (vandalism) cannot be detected via the editor, only via
  the value. This is sufficient for the testbed because the case is injected
  synthetically.

## Rejected alternatives
- Salted hash of the username: still pseudonymised personal data under the
  GDPR; little benefit for the testbed.
