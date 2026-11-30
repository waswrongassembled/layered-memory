-- layered-memory: Trigger und Funktionen

-- ---------------------------------------------------------------------------
-- Append-only (ADR-0001)
-- ---------------------------------------------------------------------------
create function forbid_mutation() returns trigger language plpgsql as $$
begin
    raise exception '% ist append-only (ADR-0001)', tg_table_name;
end $$;

create trigger observations_append_only
    before update or delete on observations
    for each row execute function forbid_mutation();

-- ---------------------------------------------------------------------------
-- Scopes (ADR-0008)
-- ---------------------------------------------------------------------------
create function scope_ancestors(p_scope uuid) returns setof uuid
language sql stable as $$
    with recursive up(id, parent_id) as (
        select id, parent_id from scopes where id = p_scope
      union
        select s.id, s.parent_id from scopes s join up on s.id = up.parent_id
    )
    select id from up
$$;

-- Kante darf nur auf eigenen Scope oder Vorfahren zeigen
create function check_edge_scope() returns trigger language plpgsql as $$
declare
    v_own    uuid;
    v_input  uuid;
begin
    select scope_id into v_own from claim_versions where id = new.claim_version_id;
    if new.input_observation_id is not null then
        select scope_id into v_input from observations where id = new.input_observation_id;
    else
        select scope_id into v_input from claim_versions where id = new.input_claim_version_id;
    end if;
    if v_input not in (select scope_ancestors(v_own)) then
        raise exception 'Kante verletzt Scope-Regel: % darf nicht von % abhängen (ADR-0008)', v_own, v_input;
    end if;
    return new;
end $$;

create trigger claim_inputs_scope
    before insert on claim_inputs
    for each row execute function check_edge_scope();

-- ---------------------------------------------------------------------------
-- Outbox (ADR-0011)
-- ---------------------------------------------------------------------------
create function outbox_observation() returns trigger language plpgsql as $$
begin
    insert into outbox_events (scope_id, kind, ref_id, term_id)
    values (new.scope_id, 'observation_added', new.id, new.term_id);
    perform pg_notify('outbox', new.scope_id::text);
    return new;
end $$;

create trigger observations_outbox
    after insert on observations
    for each row execute function outbox_observation();

create function outbox_claim_version() returns trigger language plpgsql as $$
begin
    insert into outbox_events (scope_id, kind, ref_id, term_id)
    select new.scope_id, 'claim_version_added', new.id, c.term_id
      from claims c where c.id = new.claim_id;
    perform pg_notify('outbox', new.scope_id::text);
    return new;
end $$;

create trigger claim_versions_outbox
    after insert on claim_versions
    for each row execute function outbox_claim_version();

-- ---------------------------------------------------------------------------
-- Ontologie-Routing (ADR-0004)
-- ---------------------------------------------------------------------------
create function term_ancestors(p_term text) returns setof text
language sql stable as $$
    with recursive up(id, parent_id) as (
        select id, parent_id from terms where id = p_term
      union
        select t.id, t.parent_id from terms t join up on t.id = up.parent_id
    )
    select id from up
$$;

create function match_subscriptions(p_on_event text, p_term text) returns setof uuid
language sql stable as $$
    select distinct s.deriver_id
      from subscriptions s
      join derivers d on d.id = s.deriver_id and d.status in ('active','shadow')
     where s.on_event = p_on_event
       and (s.term_id = p_term
            or (s.include_subterms and s.term_id in (select term_ancestors(p_term))))
$$;

-- Router: unverarbeitete Ereignisse → Jobs. Ein Worker ruft das in einer Schleife auf.
create function route_outbox(p_limit integer default 100) returns integer
language plpgsql as $$
declare
    e        record;
    d        uuid;
    v_count  integer := 0;
begin
    for e in
        select * from outbox_events where processed_at is null
         order by id limit p_limit for update skip locked
    loop
        if e.term_id is not null then
            for d in select match_subscriptions(
                         case e.kind when 'observation_added' then 'observation' else 'claim' end,
                         e.term_id)
            loop
                insert into jobs (scope_id, deriver_id, trigger_ref, reason)
                values (e.scope_id, d, e.ref_id, 'new_input');
                v_count := v_count + 1;
            end loop;
        end if;
        update outbox_events set processed_at = now() where id = e.id;
    end loop;
    return v_count;
end $$;

-- ---------------------------------------------------------------------------
-- Fingerabdruck (ADR-0005)
-- ---------------------------------------------------------------------------
create function input_fingerprint(p_inputs jsonb) returns text
language sql immutable as $$
    select encode(digest(coalesce(string_agg(x->>'id' || ':' || coalesce(x->>'role','derived_from'),
                                             ',' order by x->>'id', x->>'role'), ''), 'sha256'), 'hex')
      from jsonb_array_elements(p_inputs) as x
$$;

-- ---------------------------------------------------------------------------
-- Invalidierung (ADR-0003): transitiv, Jobs nach Tiefe
-- ---------------------------------------------------------------------------
create function invalidate_dependents(
    p_observation_id    uuid default null,
    p_claim_version_id  uuid default null
) returns integer language plpgsql security definer as $$
declare
    r        record;
    v_count  integer := 0;
begin
    if num_nonnulls(p_observation_id, p_claim_version_id) <> 1 then
        raise exception 'genau eine Quelle angeben';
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
        )
        select cv.id, cv.claim_id, cv.scope_id, dr.deriver_id, min(dep.depth) as depth
          from dep
          join claim_versions cv  on cv.id = dep.cv_id
          join derivation_runs dr on dr.id = cv.derivation_run_id
         where cv.status in ('active','contested','stale')
         group by cv.id, cv.claim_id, cv.scope_id, dr.deriver_id
    loop
        update claim_versions set status = 'stale' where id = r.id and status <> 'stale';

        insert into jobs (scope_id, deriver_id, target_claim_id, trigger_ref, reason, depth)
        select r.scope_id, r.deriver_id, r.claim_id,
               coalesce(p_observation_id, p_claim_version_id), 'invalidated', r.depth
         where not exists (select 1 from jobs j
                            where j.target_claim_id = r.claim_id and j.status = 'queued');
        v_count := v_count + 1;
    end loop;
    return v_count;
end $$;

-- Rückzug/Korrektur unten löst die Welle nach oben aus (ADR-0001/0003)
create function on_supersede() returns trigger language plpgsql as $$
begin
    if new.supersedes_observation_id is not null then
        perform invalidate_dependents(p_observation_id => new.supersedes_observation_id);
    end if;
    return new;
end $$;

create trigger observations_supersede
    after insert on observations
    for each row execute function on_supersede();

-- Menschliches Urteil über eine Aussage: Zielaussage neu ableiten
create function on_human_judgement() returns trigger language plpgsql as $$
declare v record;
begin
    if new.kind <> 'human_judgement' or new.target_claim_id is null then
        return new;
    end if;
    select cv.id, cv.scope_id, dr.deriver_id into v
      from claim_versions cv join derivation_runs dr on dr.id = cv.derivation_run_id
     where cv.claim_id = new.target_claim_id and cv.status in ('active','contested','stale');
    if v.id is not null then
        update claim_versions set status = 'stale' where id = v.id;
        insert into jobs (scope_id, deriver_id, target_claim_id, trigger_ref, reason)
        values (v.scope_id, v.deriver_id, new.target_claim_id, new.id, 'new_input');
    end if;
    return new;
end $$;

create trigger observations_human_judgement
    after insert on observations
    for each row execute function on_human_judgement();

-- ---------------------------------------------------------------------------
-- Neue Version schreiben (vom Ableiter-Worker aufgerufen)
-- p_inputs: [{"kind":"observation"|"claim_version","id":"<uuid>","role":"supports"}, ...]
-- ---------------------------------------------------------------------------
create function record_claim_version(
    p_scope            uuid,
    p_term             text,
    p_subject          text,
    p_conditions       jsonb,
    p_deriver_id       uuid,
    p_value            jsonb,
    p_confidence       numeric,
    p_confidence_kind  text,
    p_inputs           jsonb
) returns uuid language plpgsql as $$
declare
    v_claim   uuid;
    v_run     uuid;
    v_old     uuid;
    v_new     uuid;
    v_next    integer;
    v_status  text;
    x         jsonb;
begin
    if jsonb_array_length(coalesce(p_inputs, '[]'::jsonb)) = 0 then
        raise exception 'Aussage ohne Eingaben ist nicht erlaubt (ADR-0006/0007)';
    end if;

    insert into claims (scope_id, term_id, subject, conditions)
    values (p_scope, p_term, p_subject, coalesce(p_conditions, '{}'::jsonb))
    on conflict (scope_id, term_id, subject, conditions) do nothing;
    select id into v_claim from claims
     where scope_id = p_scope and term_id = p_term and subject = p_subject
       and conditions = coalesce(p_conditions, '{}'::jsonb);

    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (p_scope, p_deriver_id, input_fingerprint(p_inputs), p_value)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = p_scope and deriver_id = p_deriver_id
       and input_fingerprint = input_fingerprint(p_inputs);

    select id into v_old from claim_versions
     where claim_id = v_claim and status in ('active','stale','contested');
    select coalesce(max(version), 0) + 1 into v_next from claim_versions where claim_id = v_claim;

    v_status := case when exists (select 1 from jsonb_array_elements(p_inputs) e
                                  where e->>'role' = 'contradicts')
                     then 'contested' else 'active' end;

    if v_old is not null then
        update claim_versions set status = 'superseded', superseded_at = now() where id = v_old;
    end if;

    insert into claim_versions (scope_id, claim_id, version, value, confidence, confidence_kind,
                                status, derivation_run_id)
    values (p_scope, v_claim, v_next, p_value, p_confidence, p_confidence_kind, v_status, v_run)
    returning id into v_new;

    for x in select * from jsonb_array_elements(p_inputs) loop
        insert into claim_inputs (claim_version_id, input_observation_id, input_claim_version_id, role)
        values (v_new,
                case when x->>'kind' = 'observation'   then (x->>'id')::uuid end,
                case when x->>'kind' = 'claim_version' then (x->>'id')::uuid end,
                coalesce(x->>'role', 'derived_from'));
    end loop;

    if v_status = 'contested' then
        insert into review_items (scope_id, kind, claim_id, details)
        values (p_scope, 'contested', v_claim, jsonb_build_object('claim_version', v_new))
        on conflict do nothing;
    end if;

    if v_old is not null then
        perform invalidate_dependents(p_claim_version_id => v_old);
    end if;

    update jobs set status = 'done'
     where target_claim_id = v_claim and status in ('queued','running');

    return v_new;
end $$;

-- ---------------------------------------------------------------------------
-- Evidenz je Version bis hinunter nach L0, Unabhängigkeit über lineage_key (ADR-0007)
-- Zurückgezogene Beobachtungen zählen nicht. Ein Widerspruch irgendwo auf dem
-- Pfad macht die darunterliegenden Linien zu widersprechenden Linien.
-- ---------------------------------------------------------------------------
create view claim_evidence as
with recursive reach(root, cv_id, contra, depth) as (
    select id, id, false, 0 from claim_versions
  union all
    select r.root, ci.input_claim_version_id, r.contra or ci.role = 'contradicts', r.depth + 1
      from reach r join claim_inputs ci on ci.claim_version_id = r.cv_id
     where ci.input_claim_version_id is not null and r.depth < 100
),
leaves as (
    select r.root, o.lineage_key, (r.contra or ci.role = 'contradicts') as contra
      from reach r
      join claim_inputs ci on ci.claim_version_id = r.cv_id and ci.input_observation_id is not null
      join observations o  on o.id = ci.input_observation_id
     where ci.role <> 'condition'
       and not exists (select 1 from observations x
                        where x.kind = 'retraction' and x.supersedes_observation_id = o.id)
)
select cv.id as claim_version_id,
       count(distinct l.lineage_key) filter (where not l.contra) as supporting_lineages,
       count(distinct l.lineage_key) filter (where l.contra)     as contradicting_lineages
  from claim_versions cv
  left join leaves l on l.root = cv.id
 group by cv.id;

-- Aussagen ohne Wurzel in L0 (ADR-0007), für den Gärtner
create function ungrounded_claim_versions() returns setof uuid
language sql stable as $$
    with recursive grounded(cv_id) as (
        select distinct ci.claim_version_id from claim_inputs ci where ci.input_observation_id is not null
      union
        select ci.claim_version_id
          from claim_inputs ci join grounded g on ci.input_claim_version_id = g.cv_id
    )
    select cv.id from claim_versions cv
     where cv.status in ('active','contested')
       and cv.id not in (select cv_id from grounded)
$$;

-- Stichprobe für Neuableitung (ADR-0004)
create function sample_for_audit(p_n integer) returns integer
language plpgsql as $$
declare v_count integer;
begin
    insert into jobs (scope_id, deriver_id, target_claim_id, reason)
    select cv.scope_id, dr.deriver_id, cv.claim_id, 'audit'
      from claim_versions cv join derivation_runs dr on dr.id = cv.derivation_run_id
      join derivers d on d.id = dr.deriver_id and d.kind <> 'human'
     where cv.status = 'active'
     order by random() limit p_n;
    get diagnostics v_count = row_count;
    return v_count;
end $$;

-- ---------------------------------------------------------------------------
-- Schreibpfad: mechanische Prüfungen eines Vorschlags (ADR-0006, validation.md)
-- ---------------------------------------------------------------------------
create function evaluate_proposal(p_proposal uuid, p_deriver uuid) returns text
language plpgsql as $$
declare
    p         proposals;
    checks    jsonb := '[]'::jsonb;
    ok        boolean := true;
    e         jsonb;
    v_scope   uuid;
    v_new     uuid;
    v_lineages integer;
begin
    select * into p from proposals where id = p_proposal for update;

    -- 1. Evidenz vorhanden
    if jsonb_array_length(p.evidence) = 0 then
        checks := checks || '[{"check":"evidence_present","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"evidence_present","ok":true}]';
    end if;

    -- 2. Begriff existiert in der Ontologie
    if p.term_id is null or not exists (select 1 from terms where id = p.term_id) then
        checks := checks || '[{"check":"term_known","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"term_known","ok":true}]';
    end if;

    -- 3. Jede zitierte Evidenz existiert und ist aus dem Scope sichtbar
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

    -- 4. Unabhängige Belege (Warnung, kein Ausschluss)
    select count(distinct o.lineage_key) into v_lineages
      from jsonb_array_elements(p.evidence) ev
      join observations o on o.id = (ev->>'id')::uuid
     where ev->>'kind' = 'observation';
    checks := checks || jsonb_build_array(jsonb_build_object(
        'check','independent_lineages','value',v_lineages,'ok',v_lineages >= 2));

    if not ok then
        update proposals set status = 'rejected', check_results = checks, decided_at = now()
         where id = p_proposal;
        return 'rejected';
    end if;

    if v_lineages < 2 then
        update proposals set status = 'needs_review', check_results = checks where id = p_proposal;
        insert into review_items (scope_id, kind, proposal_id, details)
        values (p.scope_id, 'proposal', p_proposal, jsonb_build_object('reason','thin_evidence'));
        return 'needs_review';
    end if;

    v_new := record_claim_version(p.scope_id, p.term_id, p.subject, p.conditions, p_deriver,
                                  p.value, 0.5, 'raw', p.evidence);
    update proposals set status = 'accepted', check_results = checks, decided_at = now(),
                         resulting_claim_version_id = v_new
     where id = p_proposal;
    return 'accepted';
end $$;

-- ---------------------------------------------------------------------------
-- Zeitreise, Herkunft, Releases (architecture.md §6, ADR-0012)
-- ---------------------------------------------------------------------------
create function claims_as_of(p_scope uuid, p_at timestamptz)
returns table (claim_id uuid, term_id text, subject text, conditions jsonb,
               version integer, value jsonb, status text)
language sql stable as $$
    select c.id, c.term_id, c.subject, c.conditions, cv.version, cv.value, cv.status
      from claim_versions cv join claims c on c.id = cv.claim_id
     where cv.scope_id in (select scope_ancestors(p_scope))
       and cv.recorded_at <= p_at
       and (cv.superseded_at is null or cv.superseded_at > p_at)
       and cv.status <> 'retracted'
$$;

create function provenance(p_claim_version uuid)
returns table (depth integer, claim_version_id uuid, deriver text, role text,
               observation_id uuid, observation_kind text, lineage_key text)
language sql stable as $$
    with recursive up(cv_id, depth) as (
        select p_claim_version, 0
      union
        select ci.input_claim_version_id, u.depth + 1
          from up u join claim_inputs ci on ci.claim_version_id = u.cv_id
         where ci.input_claim_version_id is not null and u.depth < 100
    )
    select u.depth, u.cv_id, d.name || '@' || d.version, ci.role,
           ci.input_observation_id, o.kind, o.lineage_key
      from up u
      join claim_versions cv  on cv.id = u.cv_id
      join derivation_runs dr on dr.id = cv.derivation_run_id
      join derivers d         on d.id = dr.deriver_id
      left join claim_inputs ci on ci.claim_version_id = u.cv_id and ci.input_observation_id is not null
      left join observations o  on o.id = ci.input_observation_id
     order by u.depth
$$;

create function create_release(p_scope uuid, p_label text, p_actor uuid) returns uuid
language plpgsql as $$
declare v_release uuid;
begin
    insert into releases (scope_id, label, created_by) values (p_scope, p_label, p_actor)
    returning id into v_release;
    insert into release_members (release_id, claim_version_id)
    select v_release, cv.id from claim_versions cv
     where cv.scope_id in (select scope_ancestors(p_scope))
       and cv.status in ('active','contested');
    return v_release;
end $$;
