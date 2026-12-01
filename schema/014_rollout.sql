-- layered-memory: Rollout über den Bestand (open-questions #22, ADR-0020)
-- Neue Ableiter oder Abonnements erreichen sonst nur neue Beobachtungen.
--   enqueue_rollout   Jobs (Grund 'rollout') für alle aktuellen Eingaben,
--                     die ein Ableiter abonniert. Tiefe 1000: nachrangig,
--                     laufende Wellen gehen vor.
--   promote_deriver   Schattenversion aktiv schalten, ältere Versionen
--                     desselben Namens stilllegen.
--   can_carry_forward Versionen eines stillgelegten Ableiters werden nicht
--                     fortgeschrieben (sonst Ausnahme in record_claim_version),
--                     sondern vom neuen Ableiter neu gerechnet.

create function enqueue_rollout(p_deriver uuid, p_scope uuid) returns integer
language plpgsql as $$
declare
    d   derivers;
    n   integer := 0;
    k   integer;
    s   subscriptions;
begin
    select * into d from derivers where id = p_deriver;
    if d.id is null then
        raise exception 'unbekannter Ableiter %', p_deriver;
    elsif d.status = 'retired' then
        raise exception 'Ableiter %@% ist stillgelegt', d.name, d.version;
    end if;
    for s in select * from subscriptions where deriver_id = p_deriver loop
        if s.on_event = 'observation' then
            insert into jobs (scope_id, deriver_id, trigger_ref, reason, depth)
            select o.scope_id, p_deriver, o.id, 'rollout', 1000
              from observations o
             where o.scope_id in (select scope_ancestors(p_scope))
               and o.kind <> 'retraction'
               and (o.term_id = s.term_id
                    or (s.include_subterms and s.term_id in (select term_ancestors(o.term_id))))
               and observation_is_current(o.id)
             order by o.id;
        else
            insert into jobs (scope_id, deriver_id, trigger_ref, reason, depth)
            select cv.scope_id, p_deriver, cv.id, 'rollout', 1000
              from claim_versions cv join claims c on c.id = cv.claim_id
             where cv.scope_id in (select scope_ancestors(p_scope))
               and cv.status in ('active', 'contested')
               and (c.term_id = s.term_id
                    or (s.include_subterms and s.term_id in (select term_ancestors(c.term_id))))
             order by cv.id;
        end if;
        get diagnostics k = row_count;
        n := n + k;
    end loop;
    return n;
end $$;

create function promote_deriver(p_deriver uuid) returns void
language plpgsql as $$
declare d derivers;
begin
    select * into d from derivers where id = p_deriver for update;
    if d.id is null then
        raise exception 'unbekannter Ableiter %', p_deriver;
    elsif d.status <> 'shadow' then
        raise exception 'nur Schattenversionen werden freigeschaltet (%@% ist %)', d.name, d.version, d.status;
    end if;
    update derivers set status = 'retired'
     where name = d.name and id <> d.id and status = 'active';
    update derivers set status = 'active' where id = d.id;
end $$;

-- wie 008, zusätzlich: stillgelegter Ableiter → nicht fortschreiben
create or replace function can_carry_forward(p_claim uuid) returns boolean
language plpgsql stable as $$
declare
    v_cv       claim_versions;
    d          derivers;
    e          record;
    v_replaced integer := 0;
begin
    select * into v_cv from claim_versions
     where claim_id = p_claim and status in ('active','stale','contested');
    if v_cv.id is null or v_cv.status <> 'stale' then
        return false;
    end if;
    select dv.* into d from derivation_runs dr join derivers dv on dv.id = dr.deriver_id
     where dr.id = v_cv.derivation_run_id;
    if d.reads_provenance or not d.early_cutoff or d.status = 'retired' then
        return false;
    end if;
    for e in
        select ci.input_observation_id, iv.id as iv_id, iv.status as iv_status
          from claim_inputs ci
          left join claim_versions iv on iv.id = ci.input_claim_version_id
         where ci.claim_version_id = v_cv.id
    loop
        if e.input_observation_id is not null then
            if not observation_is_current(e.input_observation_id) then
                return false;
            end if;
        elsif e.iv_status in ('active','contested') then
            null;
        elsif e.iv_status = 'superseded' and current_equivalent(e.iv_id) is not null then
            v_replaced := v_replaced + 1;
        else
            return false;
        end if;
    end loop;
    return v_replaced > 0;
end $$;
