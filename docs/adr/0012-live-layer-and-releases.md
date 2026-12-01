# ADR-0012: Live layer and releases

Status: proposed

## Decision
- The top layer is not stored but derived at query time (like the
  hyperlocal live computation of the weather platform).
- To keep answers reproducible anyway, they refer to a release: a frozen set
  of versions (`releases`, `release_members`) or to `claims_as_of(point in
  time)`.
- Releases are also created deliberately when a state is cited or passed on.
