-- layered-memory: Korrekturen an Invalidierung und Evidenz (Review 01.12.2026)
--   A5  Jobtiefe = längster statt kürzester Pfad
--   A7  "überholt" einheitlich: jede Beobachtung mit supersedes_observation_id
--       auf mich, unabhängig von kind
--   A10 claim_evidence lief mit Rechten des Eigentümers und umging RLS:
--       lm_reader sah IDs und Linienzahlen fremder Scopes

-- ---------------------------------------------------------------------------
-- A7: Ist eine Beobachtung noch aktuell (nicht überholt)?
-- ---------------------------------------------------------------------------
create function observation_is_current(p_observation uuid) returns boolean
language sql stable as $$
    select not exists (select 1 from observations x
                        where x.supersedes_observation_id = p_observation)
$$;
grant execute on function observation_is_current(uuid) to lm_reader;

create index observations_supersedes on observations (supersedes_observation_id)
    where supersedes_observation_id is not null;

-- ---------------------------------------------------------------------------
-- A7 + A10: Evidenz je Version. Gleiche Spalten wie in 002; überholte
-- Beobachtungen zählen nicht mehr, egal welcher Art die Korrektur ist.
-- security_invoker: RLS des Lesers greift (Postgres >= 15).
-- ---------------------------------------------------------------------------
create or replace view claim_evidence with (security_invoker = true) as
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
       and observation_is_current(o.id)
)
select cv.id as claim_version_id,
       count(distinct l.lineage_key) filter (where not l.contra) as supporting_lineages,
       count(distinct l.lineage_key) filter (where l.contra)     as contradicting_lineages
  from claim_versions cv
  left join leaves l on l.root = cv.id
 group by cv.id;

-- Gärtner: geerdet nur über aktuelle Beobachtungen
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
       and cv.id not in (select cv_id from grounded)
$$;

-- ---------------------------------------------------------------------------
-- A5: Invalidierung mit längster Pfadlänge als Tiefe. Ein Knoten in einer
-- Raute wird damit nach allen seinen Eingaben aus derselben Welle
-- eingeplant. Ein bereits wartender Job wird auf die größere Tiefe gehoben.
-- ---------------------------------------------------------------------------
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
        select cv.id, cv.claim_id, cv.scope_id, dr.deriver_id, max(dep.depth) as depth
          from dep
          join claim_versions cv  on cv.id = dep.cv_id
          join derivation_runs dr on dr.id = cv.derivation_run_id
         where cv.status in ('active','contested','stale')
         group by cv.id, cv.claim_id, cv.scope_id, dr.deriver_id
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
