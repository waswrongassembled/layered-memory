-- layered-memory: claim_jobs without sorting the whole queue (finding M7,
-- ADR-0024).
--
-- claim_jobs (schema/009) selected `status = 'queued' or (status =
-- 'running' and locked_until < now())` ordered by depth, id. The OR cannot
-- use the ordered partial index jobs_queued, so every call read and sorted
-- all queued jobs: at 100-fold domain 2 data, 50,000 queued jobs, 13 ms
-- per call, the largest single cost of a heavy day.
--
-- Now two ordered scans: first expired leases (rare: a crashed worker),
-- then the queue in (depth, id) order. Expired jobs are taken before queued
-- ones regardless of depth; they were already due when they were claimed
-- the first time. The queue index covers target_claim_id, otherwise the
-- planner still prefers reading and sorting all queued rows (estimated for
-- a cursor that reads 10 % of them). Measured on the 100-fold copy: 0.4 ms
-- instead of 13-17 ms per call. job_ready and the row lock work as before.

create index if not exists jobs_queued_order on jobs (depth, id) include (target_claim_id)
    where status = 'queued';
drop index if exists jobs_queued;

-- Claim one job if it is ready and not locked by another worker.
create or replace function try_claim_job(
    p_id      bigint,
    p_target  uuid,
    p_worker  text,
    p_lease   interval
) returns jobs language plpgsql as $$
declare
    j  jobs;
begin
    if not job_ready(p_target) then
        return null;
    end if;
    -- lock the row; locked by another worker -> skip
    perform 1 from jobs
      where id = p_id
        and (status = 'queued' or (status = 'running' and locked_until < now()))
      for update skip locked;
    if not found then
        return null;
    end if;
    update jobs
       set status = 'running', locked_by = p_worker,
           locked_until = now() + p_lease, attempts = attempts + 1
     where id = p_id
    returning * into j;
    return j;
end $$;

-- Two loops, not one UNION ALL: inside a FOR loop the planner sorts a
-- UNION branch instead of reading jobs_queued in order.
create or replace function claim_jobs(
    p_worker  text,
    p_limit   integer  default 10,
    p_lease   interval default interval '5 minutes'
) returns setof jobs language plpgsql as $$
declare
    r  record;
    j  jobs;
    n  integer := 0;
begin
    if p_limit <= 0 then
        return;
    end if;
    for r in select id, target_claim_id from jobs
              where status = 'running' and locked_until < now()
              order by depth, id
    loop
        j := try_claim_job(r.id, r.target_claim_id, p_worker, p_lease);
        continue when j.id is null;
        return next j;
        n := n + 1;
        if n >= p_limit then
            return;
        end if;
    end loop;
    for r in select id, target_claim_id from jobs
              where status = 'queued'
              order by depth, id
    loop
        j := try_claim_job(r.id, r.target_claim_id, p_worker, p_lease);
        continue when j.id is null;
        return next j;
        n := n + 1;
        exit when n >= p_limit;
    end loop;
end $$;
