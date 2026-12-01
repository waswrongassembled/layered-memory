# ADR-0020: Rollout of new derivers over existing data, shadow first

Status: accepted (2026-12-01, open-questions #22)

## Context
Subscriptions only act on new events (fault scenario 4): a new deriver
reaches only entities for which a new observation happens to arrive. The job
reason `rollout` existed in the schema but was not used. New versions of
existing derivers could run in shadow (ADR-0005), but only for new events,
and there was no way to release them.

## Decision
1. `enqueue_rollout(deriver, scope)` (schema/014) creates one `rollout` job
   with depth 1000 per current subscribed input (current observation or
   active/contested version). Running waves (depth 0–n) take precedence.
2. The worker treats `rollout` like an incoming event, without the
   equivalence check of the trigger, and computes each target once per
   process (duplicates skipped).
3. New versions: register as `shadow` → rollout → check `shadow_diff` →
   `promote_deriver` (old version `retired`) → second rollout writes
   versions. Commands in `testbed/rollout.py`.
4. A version is also written when value and inputs are the same, if the
   current version comes from a different deriver; otherwise the provenance
   would name the retired deriver.
5. Versions of retired derivers are not carried forward
   (`can_carry_forward` = false) but recomputed.

## Consequences
+ A new deriver reaches the whole existing data (testbed: elevation band for
  45 of 45 cities instead of 1).
+ Version switch without a gap: acceptance density v2 – 46 `shadow_diff`,
  then all 46 densities from v2, later changes without errors.
− Dedup only per process: several workers or a restart compute targets twice
  (same result, only extra work). Finer would be dedup in the job table;
  only needed for large data sets (domain 3).
− A rollout is a large flood of jobs. With depth 1000 it blocks no waves,
  but extends `wave_open` (ADR-0019): readers read from the last release in
  the meantime. For long rollouts a separate criterion is needed (exclude
  rollout jobs from `wave_open`?) – open.

## Rejected alternatives
- Backfill automatically on registration: a wrong deriver would overwrite
  the existing data without a check.
- Rollout in one large batch outside the jobs: bypasses lease, crash safety
  and ordering by depth.
