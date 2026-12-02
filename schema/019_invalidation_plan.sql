-- layered-memory: invalidation cost independent of history size (finding M7,
-- docs/journal.md, testbed/results/bottlenecks.md).
--
-- invalidate_dependents (schema/006) joined the recursive dependency set to
-- claim_versions and derivation_runs in one query. The planner cannot
-- estimate a recursive CTE (domain 2: estimated 142,744 rows, actual 1) and
-- chose hash joins over the whole of derivation_runs, so every call cost
-- time proportional to the history (36 ms at 270,000 claim versions) instead
-- of the number of dependents. record_claim_version and
-- carry_forward_claim_version call it for every write.
--
-- Same semantics; the lookups per dependent are LATERAL subqueries on the
-- primary keys, which forces index lookups per dependent row. The job
-- lookup by target claim gets its own partial index.

create or replace function invalidate_dependents(
    p_observation_id    uuid default null,
    p_claim_version_id  uuid default null
) returns integer language plpgsql security definer
set search_path = public, pg_temp as $$
declare
    r        record;
    v_count  integer := 0;
begin
    if num_nonnulls(p_observation_id, p_claim_version_id) <> 1 then
        raise exception 'give exactly one source';
    end if;

    for r in
        with recursive dep(cv_id, depth) as (
            select ci.claim_version_id, 1
              from claim_inputs ci
             where ci.input_observation_id = p_observation_id
                or ci.input_claim_version_id = p_claim_version_id
          union
            select ci.claim_version_id, d.depth + 1
              from dep d
              join claim_inputs ci on ci.input_claim_version_id = d.cv_id
             where d.depth < 100
        ), agg as materialized (
            select cv_id, max(depth) as depth from dep group by cv_id
        )
        select cv.id, cv.claim_id, cv.scope_id, dr.deriver_id, a.depth
          from agg a
          cross join lateral (select x.id, x.claim_id, x.scope_id, x.derivation_run_id
                                from claim_versions x
                               where x.id = a.cv_id
                                 and x.status in ('active','contested','stale')) cv
          cross join lateral (select y.deriver_id from derivation_runs y
                               where y.id = cv.derivation_run_id) dr
    loop
        update claim_versions set status = 'stale' where id = r.id and status <> 'stale';

        update jobs set depth = greatest(depth, r.depth)
         where target_claim_id = r.claim_id and status = 'queued';
        if not found then
            insert into jobs (scope_id, deriver_id, target_claim_id, trigger_ref, reason, depth)
            values (r.scope_id, r.deriver_id, r.claim_id,
                    coalesce(p_observation_id, p_claim_version_id), 'invalidated', r.depth);
        end if;
        v_count := v_count + 1;
    end loop;
    return v_count;
end $$;

create index if not exists jobs_queued_target on jobs (target_claim_id) where status = 'queued';
