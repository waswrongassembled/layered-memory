-- layered-memory: Jobs mit Lease für echte Worker (Review C10, Testbed Phase 4)
-- Ein Worker holt Jobs mit claim_jobs(), meldet sie mit complete_job() oder
-- fail_job() zurück. Läuft die Lease ab (Worker abgestürzt), wird der Job
-- wieder vergeben. Ein Job ist erst bereit, wenn keine Eingabe seiner
-- Zielaussage mehr 'stale' ist (ADR-0003).
--
-- record_claim_version schließt ab 008 keine Jobs mehr pauschal; das war ein
-- verlorenes Update, wenn während der Berechnung eine neue Invalidierung
-- für dieselbe Aussage eintraf.

alter table jobs
    add column locked_by     text,
    add column locked_until  timestamptz,
    add column attempts      integer not null default 0,
    add column last_error    text,
    add column finished_at   timestamptz;

create index jobs_running_lease on jobs (locked_until) where status = 'running';

-- Bereit = kein Ziel (neue Eingabe über Abonnement) oder keine Eingabe der
-- aktuellen Version des Ziels ist selbst 'stale'
create function job_ready(p_target_claim uuid) returns boolean
language sql stable as $$
    select p_target_claim is null or not exists (
        select 1
          from claim_versions cv
          join claim_inputs ci   on ci.claim_version_id = cv.id
          join claim_versions iv on iv.id = ci.input_claim_version_id
         where cv.claim_id = p_target_claim
           and cv.status in ('active','stale','contested')
           and iv.status = 'stale')
$$;

create function claim_jobs(
    p_worker  text,
    p_limit   integer  default 10,
    p_lease   interval default interval '5 minutes'
) returns setof jobs language plpgsql as $$
begin
    return query
    with picked as (
        select j.id from jobs j
         where (j.status = 'queued'
                or (j.status = 'running' and j.locked_until < now()))
           and job_ready(j.target_claim_id)
         order by j.depth, j.id
         limit p_limit
         for update skip locked
    )
    update jobs j
       set status = 'running', locked_by = p_worker,
           locked_until = now() + p_lease, attempts = j.attempts + 1
      from picked where j.id = picked.id
    returning j.*;
end $$;

create function complete_job(p_job bigint, p_worker text) returns void
language plpgsql as $$
begin
    update jobs set status = 'done', finished_at = now(), locked_until = null
     where id = p_job and status = 'running' and locked_by = p_worker;
    if not found then
        raise exception 'Job % gehört nicht (mehr) Worker %', p_job, p_worker;
    end if;
end $$;

create function fail_job(p_job bigint, p_worker text, p_error text,
                         p_max_attempts integer default 5) returns void
language plpgsql as $$
begin
    update jobs
       set status = case when attempts >= p_max_attempts then 'failed' else 'queued' end,
           last_error = p_error, locked_by = null, locked_until = null,
           finished_at = case when attempts >= p_max_attempts then now() end
     where id = p_job and status = 'running' and locked_by = p_worker;
    if not found then
        raise exception 'Job % gehört nicht (mehr) Worker %', p_job, p_worker;
    end if;
end $$;
