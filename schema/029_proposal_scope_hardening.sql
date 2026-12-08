-- layered-memory: proposals cannot probe other scopes (roadmap M10,
-- ADR-0030; finding of the security review of 674dba5).
--
-- evaluate_proposal (schema/027) marked evidence from scopes the proposer
-- cannot see as unresolvable but went on: it checked whether a quote occurs
-- in that evidence (evidence_located), read checker verdicts on it and
-- counted its lineages, and returned all of it in check_results. A model
-- could use the answers as an oracle on the content of other scopes.
-- Now any unresolvable evidence rejects the proposal at once, before any
-- check reads evidence content; the lineage count only covers visible
-- observations. The checkers in testbed/review.py only rate visible
-- evidence and read claims of visible scopes.
--
-- Derivers also read only visible data from now on: the worker runs them
-- on an lm_reader connection with the job's scope (testbed/worker.py), so
-- they need to read term contracts.

grant select on term_contracts to lm_reader;

create or replace function evaluate_proposal(p_proposal uuid, p_deriver uuid) returns text
language plpgsql as $$
declare
    p          proposals;
    checks     jsonb := '[]'::jsonb;
    ok         boolean := true;
    review     text;
    e          jsonb;
    i          integer := 0;
    v_scope    uuid;
    v_new      uuid;
    v_lineages integer;
    v_check    boolean;
    v_verdict  text;
    v_rate     proposer_error_rate;
begin
    select * into p from proposals where id = p_proposal for update;

    -- 1. evidence present
    if jsonb_array_length(p.evidence) = 0 then
        checks := checks || '[{"check":"evidence_present","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"evidence_present","ok":true}]';
    end if;

    -- 2. term exists in the ontology
    if p.term_id is null or not exists (select 1 from terms where id = p.term_id) then
        checks := checks || '[{"check":"term_known","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"term_known","ok":true}]';
    end if;

    -- 3. every cited piece of evidence exists and is visible from the scope
    for e in select * from jsonb_array_elements(p.evidence) loop
        v_scope := case e->>'kind'
            when 'observation'   then (select scope_id from observations   where id = (e->>'id')::uuid)
            when 'claim_version' then (select scope_id from claim_versions where id = (e->>'id')::uuid)
        end;
        if v_scope is null or v_scope not in (select scope_ancestors(p.scope_id)) then
            checks := checks || jsonb_build_array(jsonb_build_object(
                'check','evidence_resolvable','ok',false,'id',e->>'id'));
            ok := false;
        end if;
    end loop;

    -- schema/029: stop before any check reads evidence content. Evidence the
    -- proposer cannot see is neither located, rated nor counted, so the
    -- result reveals nothing about other scopes.
    if not ok then
        update proposals set status = 'rejected', check_results = checks, decided_at = now()
         where id = p_proposal;
        return 'rejected';
    end if;

    -- 4. relevance (schema/025): location and independent verdict per evidence
    select coalesce(evidence_check, false) into v_check from term_contracts where term_id = p.term_id;
    if coalesce(v_check, false) then
        for e in select * from jsonb_array_elements(p.evidence) loop
            if not evidence_located(e) then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_located','ok',false,'index',i));
                ok := false;
            end if;
            select case when bool_or(verdict = 'not_supports') then 'not_supports'
                        when bool_or(verdict = 'supports') then 'supports' end
              into v_verdict
              from evidence_verdicts v join derivers d on d.id = v.checker_id
             where v.proposal_id = p_proposal and v.evidence_index = i;
            if v_verdict = 'not_supports' then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_supports','ok',false,'index',i));
                ok := false;
            elsif v_verdict is null then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_supports','ok',null,'index',i));
                review := coalesce(review, 'evidence_unchecked');
            end if;
            i := i + 1;
        end loop;
        select * into v_rate from proposer_error_rate where proposed_by = p.proposed_by;
        if v_rate.decided >= 5 and v_rate.error_rate > 0.3 then
            checks := checks || jsonb_build_array(jsonb_build_object(
                'check','proposer_error_rate','value',v_rate.error_rate,'ok',false));
            review := coalesce(review, 'proposer_error_rate');
        end if;
    end if;

    -- 5. independent lineages (warning, not exclusion)
    select count(distinct o.lineage_key) into v_lineages
      from jsonb_array_elements(p.evidence) ev
      join observations o on o.id = (ev->>'id')::uuid
     where ev->>'kind' = 'observation'
       and o.scope_id in (select scope_ancestors(p.scope_id));
    checks := checks || jsonb_build_array(jsonb_build_object(
        'check','independent_lineages','value',v_lineages,'ok',v_lineages >= 2));

    if not ok then
        update proposals set status = 'rejected', check_results = checks, decided_at = now()
         where id = p_proposal;
        return 'rejected';
    end if;

    if v_lineages < 2 then
        review := coalesce(review, 'thin_evidence');
    end if;
    -- a reported contradiction never changes a claim by itself (schema/027)
    if p.kind = 'contradiction' then
        review := 'contradiction';
    end if;
    if review is not null then
        update proposals set status = 'needs_review', check_results = checks where id = p_proposal;
        insert into review_items (scope_id, kind, proposal_id, details)
        values (p.scope_id, 'proposal', p_proposal,
                jsonb_build_object('reason', review, 'target_version_id', p.target_version_id));
        return 'needs_review';
    end if;

    v_new := record_claim_version(p.scope_id, p.term_id, p.subject, p.conditions, p_deriver,
                                  p.value, 0.5, 'raw', p.evidence);
    update proposals set status = 'accepted', check_results = checks, decided_at = now(),
                         resulting_claim_version_id = v_new
     where id = p_proposal;
    return 'accepted';
end $$;
