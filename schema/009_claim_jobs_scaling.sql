-- layered-memory: claim_jobs skaliert mit der Warteschlange (Entscheidung E1,
-- open-questions #19). Bisher wurde job_ready() für jeden wartenden Job
-- ausgewertet, bevor sortiert und begrenzt wurde: Aufwand je geholtem Job
-- ~ Länge der Warteschlange, je Welle also quadratisch (Testbed: Juni 2018,
-- 2.014 Jobs, 7,9 s). Jetzt: Kandidaten in Reihenfolge (depth, id) ansehen,
-- job_ready nur prüfen, bis p_limit Jobs gefunden sind. Gleiche Signatur
-- und gleiche Semantik.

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
    for r in
        select id, target_claim_id from jobs
         where status = 'queued' or (status = 'running' and locked_until < now())
         order by depth, id
    loop
        continue when not job_ready(r.target_claim_id);
        -- Zeile sperren; von einem anderen Worker gesperrt → überspringen
        perform 1 from jobs
          where id = r.id
            and (status = 'queued' or (status = 'running' and locked_until < now()))
          for update skip locked;
        continue when not found;
        update jobs
           set status = 'running', locked_by = p_worker,
               locked_until = now() + p_lease, attempts = attempts + 1
         where id = r.id
        returning * into j;
        return next j;
        n := n + 1;
        exit when n >= p_limit;
    end loop;
end $$;
