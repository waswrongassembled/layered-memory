# ADR-0019: Read from the last consistent release during a wave

Status: accepted (2026-12-01, roadmap M5, weakness 8 part 4, MemTX)

## Context
A wave (new observation → router → jobs by depth) takes up to 2.2 s per
monthly step in the testbed. During that time a reader sees a mixed state:
the population figure is new, the density still old, or a claim is missing
entirely because its version is `stale` and `query_claims` returns only
`active`/`contested`. Such a state never existed. MemTX calls this gating of
read access during validation; the testbed plan (weakness 8) provides for
reading from the last consistent release. Releases exist since ADR-0012.

## Decision
1. `wave_status(scope)` (schema/012) counts unprocessed outbox events, open
   and failed jobs and `stale` versions in the scope and its ancestors. Wave
   open = outbox or jobs open. lm_reader calls `wave_status()` without a
   parameter; the scope comes from `app.scope` (schema/013, after a security
   finding: with a parameter the activity of foreign scopes could be
   queried). lm_reader does not see jobs themselves.
2. When idle, the worker creates a release `auto:<time>` with
   `release_if_settled`, only if a version has changed since the last
   release.
3. `query_claims` and `answer` have `consistency`:
   `auto` (default; wave open → last `auto:` release, otherwise live),
   `live` (current state, even half-finished), `release` (always release).
   Every row carries `read_from` (`live` | `release:<id>` | `as_of`).
4. Status in release mode: from the edges (contradicts → contested), not the
   current status of the version (which may have become `stale` in the
   meantime).
5. Failed jobs do not keep the wave open; their `stale` versions are missing
   from the next release and are reported in `wave_status`.

## Consequences
+ During a wave readers get a state that really existed, and see where it
  comes from.
+ Read sets (ADR on weakness 6) record the release versions. If those
  change, the trigger reports the episode as before.
− A release holds all current versions as rows. In the testbed ~1,100 per
  release, one per monthly step: 119 releases, 131,619 rows after replay;
  runtime +3 % compared with E1. Too expensive at scale; then a watermark
  (`claims_as_of` with a point in time) instead of a member list. Measure
  before rebuilding.
− With a global wave every reader reads old data, even for claims the wave
  does not touch at all. Finer (only affected claims from the release) is
  possible, but only needed once waves become long.
− Permanently open wave (worker stopped) → readers get an ever older
  release. `wave_status` makes that visible; a circuit breaker is still
  missing.

## Rejected alternatives
- Block reads until the wave is done: blocks agents, potentially for long
  in domain 3 (broad dependencies).
- Return `stale` versions and mark them: the mixed state remains, merely
  visible; suffices as the option `live`, not as the default.
- One snapshot transaction (REPEATABLE READ) per reader: a wave consists of
  many transactions, a snapshot in the middle of the wave is still a mixed
  state.
