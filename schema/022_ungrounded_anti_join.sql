-- layered-memory: ungrounded_claim_versions as an anti join (finding M7,
-- ADR-0024).
--
-- The check (schema/006) ended with `cv.id not in (select cv_id from
-- grounded)`. Postgres hashes a NOT IN subquery only if the whole set fits
-- into work_mem; otherwise it scans the set once per row. At 100-fold
-- domain 2 data (937,000 claim versions, 4.4 million edges, default
-- work_mem 4 MB) the grounded set no longer fits: one call ran for more
-- than 30 minutes. NOT EXISTS is planned as a hash anti join that may spill
-- to disk: 7 s on the same data, same result.
--
-- Same semantics: claim_inputs.claim_version_id is not null, so NOT IN and
-- NOT EXISTS cannot differ on nulls.

create or replace function ungrounded_claim_versions() returns setof uuid
language sql stable as $$
    with recursive grounded(cv_id) as (
        select distinct ci.claim_version_id from claim_inputs ci
         where ci.input_observation_id is not null
           and observation_is_current(ci.input_observation_id)
      union
        select ci.claim_version_id
          from claim_inputs ci join grounded g on ci.input_claim_version_id = g.cv_id
    )
    select cv.id from claim_versions cv
     where cv.status in ('active','contested')
       and not exists (select 1 from grounded g where g.cv_id = cv.id)
$$;
