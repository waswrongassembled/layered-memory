# ADR-0002: Claims with evidence instead of truths

Status: accepted (2026-12-01)

## Context
A knowledge store that stores "facts" has to decide what is true.
For empirical knowledge it cannot.

## Decision
- What is stored: claim + conditions + edges with a role
  (`derived_from`, `supports`, `contradicts`, `condition`).
- If contradicting edges exist, the version is `contested`. Contradictions
  are not smoothed over and not settled by majority.
- Logical identity of a claim = (type, subject, conditions). The same
  property under different conditions is a different claim.
- Every version has a confidence with a kind (`deterministic`/`calibrated`/`raw`).

## Consequences
+ Honest about uncertainty, good for a calibrated "I don't know".
− Answers become more complex; the live layer has to make them understandable.
