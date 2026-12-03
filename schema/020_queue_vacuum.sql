-- layered-memory: bounded cost of the job queue with growing history
-- (finding M7, ADR-0024).
--
-- jobs and outbox_events keep every processed row (history, crash test,
-- statistics); the work queues are partial indexes on them (jobs_queued,
-- jobs_queued_target, outbox_unprocessed). A row leaving the queue leaves a
-- dead index entry until vacuum. With the default autovacuum threshold
-- (20 % of the table) the number of dead entries every claim_jobs call has
-- to step over grows with the history: in domain 2 after 730 days 189,000
-- dead rows, claim_jobs 6.4 ms per call (730 ms cold), 0.08 ms after a
-- vacuum. Per job the unbatched replay went from 1.7 to 8.2 ms.
--
-- A fixed threshold instead of a share of the table keeps the number of
-- dead entries bounded independent of the history. claim_versions gets the
-- same for its partial index on the current version (one update per new
-- version).

alter table jobs set (
    autovacuum_vacuum_scale_factor = 0,
    autovacuum_vacuum_threshold = 5000,
    autovacuum_vacuum_insert_scale_factor = 0,
    autovacuum_vacuum_insert_threshold = 20000,
    autovacuum_analyze_scale_factor = 0,
    autovacuum_analyze_threshold = 20000
);

alter table outbox_events set (
    autovacuum_vacuum_scale_factor = 0,
    autovacuum_vacuum_threshold = 5000,
    autovacuum_vacuum_insert_scale_factor = 0,
    autovacuum_vacuum_insert_threshold = 20000
);

alter table claim_versions set (
    autovacuum_vacuum_scale_factor = 0,
    autovacuum_vacuum_threshold = 10000
);
