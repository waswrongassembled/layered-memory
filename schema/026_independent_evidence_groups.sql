-- layered-memory: independence of evidence by disjoint ancestors
-- (weakness 3, roadmap M8, ADR-0027).
--
-- Counting distinct lineage_key values treats ten labs that analyse the
-- same dataset as ten lineages. With provenance as a graph, a dataset (or
-- method, instrument, author group) is an observation of its own that the
-- dependent claims cite. Two supporting inputs of a claim version are
-- dependent if their current L0 ancestors intersect; the number of
-- independent groups is the number of connected components.
--
-- Supporting inputs: direct inputs with role derived_from or supports.

create or replace function independent_evidence_groups(p_claim_version_id uuid) returns integer
language plpgsql stable as $$
declare
    sets    jsonb := '[]'::jsonb;   -- [[obs ids], ...] one entry per group
    r       record;
    anc     jsonb;
    merged  jsonb;
    rest    jsonb;
    g       jsonb;
begin
    for r in select ci.input_observation_id as obs, ci.input_claim_version_id as cv
               from claim_inputs ci
              where ci.claim_version_id = p_claim_version_id
                and ci.role in ('derived_from', 'supports')
    loop
        if r.obs is not null then
            anc := case when observation_is_current(r.obs) then jsonb_build_array(r.obs) else '[]' end;
        else
            with recursive reach(cv_id) as (
                select r.cv
              union
                select ci.input_claim_version_id
                  from reach x join claim_inputs ci on ci.claim_version_id = x.cv_id
                 where ci.input_claim_version_id is not null
                   and ci.role not in ('contradicts', 'condition')
            )
            select coalesce(jsonb_agg(distinct ci.input_observation_id), '[]') into anc
              from reach x
              join claim_inputs ci on ci.claim_version_id = x.cv_id
                                  and ci.input_observation_id is not null
                                  and ci.role not in ('contradicts', 'condition')
             where observation_is_current(ci.input_observation_id);
        end if;
        if jsonb_array_length(anc) = 0 then
            continue;  -- no current ancestor: not evidence
        end if;
        -- merge every group sharing an ancestor with this input
        merged := anc;
        rest := '[]'::jsonb;
        for g in select * from jsonb_array_elements(sets) loop
            if exists (select 1 from jsonb_array_elements_text(g) a
                        where a.value in (select jsonb_array_elements_text(anc))) then
                merged := merged || g;
            else
                rest := rest || jsonb_build_array(g);
            end if;
        end loop;
        sets := rest || jsonb_build_array(merged);
    end loop;
    return jsonb_array_length(sets);
end $$;
