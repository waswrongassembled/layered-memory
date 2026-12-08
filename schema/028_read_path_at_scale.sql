-- layered-memory: read path at E3 size (roadmap M10, ADR-0030). Found by
-- the MCP load test on the 100-fold domain 2 graph (lm_sec_x100: 1.3
-- million claim versions, 2.8 million jobs); query_claims took > 2 min.
--
-- 1. claim_evidence_for(ids): lineage counts for the given versions only.
--    The view claim_evidence (schema/006) is a recursive CTE seeded with
--    every claim version; a filter on claim_version_id is not pushed into
--    the recursion, so reading the counts for one version walks the whole
--    graph. The function seeds the recursion with the requested versions,
--    deduplicates the walk (UNION over root, version, contradiction flag)
--    and looks up inputs per reached version: same columns and semantics as
--    the view. Security invoker: the reader's row-level security applies.
-- 2. Partial indexes for wave_status (called by every read in "auto"
--    consistency): open and failed jobs, stale versions. Without them each
--    call scanned jobs and claim_versions (590 ms on lm_sec_x100).

create or replace function claim_evidence_for(p_ids uuid[])
returns table (claim_version_id uuid, supporting_lineages bigint, contradicting_lineages bigint)
language sql stable as $$
    with recursive reach(root, cv_id, contra) as (
        select cv.id, cv.id, false from claim_versions cv where cv.id = any(p_ids)
      union
        select r.root, ci.input_claim_version_id, r.contra or ci.role = 'contradicts'
          from reach r join claim_inputs ci on ci.claim_version_id = r.cv_id
         where ci.input_claim_version_id is not null
    ),
    leaves as (
        -- lateral: one index lookup per reached version; a plain join is
        -- planned from the misestimated recursion size as a hash join over
        -- all claim_inputs (same planner trap as schema/022)
        select r.root, x.lineage_key, (r.contra or x.role = 'contradicts') as contra
          from reach r
          cross join lateral (
              select o.lineage_key, ci.role
                from claim_inputs ci join observations o on o.id = ci.input_observation_id
               where ci.claim_version_id = r.cv_id and ci.input_observation_id is not null
                 and ci.role <> 'condition' and observation_is_current(o.id)
              offset 0) x  -- fence: keeps the planner from pulling the subquery up
    )
    select cv.id,
           count(distinct l.lineage_key) filter (where not l.contra),
           count(distinct l.lineage_key) filter (where l.contra)
      from claim_versions cv
      left join leaves l on l.root = cv.id
     where cv.id = any(p_ids)
     group by cv.id
$$;

grant execute on function claim_evidence_for(uuid[]) to lm_reader;

create index if not exists jobs_open_by_scope on jobs (scope_id) where status in ('queued', 'running');
create index if not exists jobs_failed_by_scope on jobs (scope_id) where status = 'failed';
create index if not exists claim_versions_stale_by_scope on claim_versions (scope_id) where status = 'stale';
