-- 030: fan-out of changes into descendant scopes (roadmap M11, ADR-0031).
--
-- A job runs under the scope of the event that caused it (schema/029: the
-- deriver reads under row-level security of the job's scope). A change in
-- public (a new advisory) can then never reach a claim in a project scope
-- (a project's exposure), because the job cannot see the project's data.
-- A subscription with fan_out = true additionally creates one job per
-- descendant scope of the event's scope; each of these jobs finds its
-- targets under its own scope, so isolation between scopes is kept.

alter table subscriptions add column fan_out boolean not null default false;

create function scope_descendants(p_scope uuid) returns setof uuid
language sql stable as $$
    with recursive down(id) as (
        select id from scopes where parent_id = p_scope
      union
        select s.id from scopes s join down on s.parent_id = down.id
    )
    select id from down
$$;

create or replace function route_outbox(p_limit integer default 100) returns integer
language plpgsql as $$
declare
    e        record;
    m        record;
    s        uuid;
    v_count  integer := 0;
begin
    for e in
        select * from outbox_events where processed_at is null
         order by id limit p_limit for update skip locked
    loop
        if e.term_id is not null then
            for m in
                select s.deriver_id, bool_or(s.fan_out) as fan_out
                  from subscriptions s
                  join derivers d on d.id = s.deriver_id and d.status in ('active','shadow')
                 where s.on_event = case e.kind when 'observation_added' then 'observation' else 'claim' end
                   and (s.term_id = e.term_id
                        or (s.include_subterms and s.term_id in (select term_ancestors(e.term_id))))
                 group by s.deriver_id
            loop
                insert into jobs (scope_id, deriver_id, trigger_ref, reason)
                values (e.scope_id, m.deriver_id, e.ref_id, 'new_input');
                v_count := v_count + 1;
                if m.fan_out then
                    for s in select scope_descendants(e.scope_id) loop
                        insert into jobs (scope_id, deriver_id, trigger_ref, reason)
                        values (s, m.deriver_id, e.ref_id, 'new_input');
                        v_count := v_count + 1;
                    end loop;
                end if;
            end loop;
        end if;
        update outbox_events set processed_at = now() where id = e.id;
    end loop;
    return v_count;
end $$;
