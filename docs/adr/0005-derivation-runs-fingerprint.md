# ADR-0005: Derivation runs with an input fingerprint

Status: proposed

## Context
Model derivations are not deterministic. A run without any data change can
turn out differently. That would make values flicker and trigger unnecessary
invalidation waves.

## Decision
- `derivers`: name, version, kind, model ID, prompt hash, rule source.
- `derivation_runs` unique per (scope, deriver, input fingerprint).
  Same inputs → the result is reused.
- New deriver versions run in shadow mode first. Deviations go to the review
  queue (`shadow_diff`), and only then is the switch made.

## Consequences
+ Reproducible and measurable when changing models.
