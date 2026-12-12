-- Prototype domain: documents assembled from scanned pages (ADR-0032).
-- Loaded after schema/*.sql (make test-docs). Synthetic data only.
--
--   L0  doc.page        one page of one scan batch; identity = batch + position
--                       (the scan instance), never the content. Payload holds
--                       the page's regions with their local signals.
--   L0  doc.correction  a human correction of the grouping (split, join, move,
--                       hide, unhide); undo = retraction of the correction
--   L1  doc.grouping    the documents of one batch: ordered page regions,
--                       confidence, decision rule, issues, auto or review

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0001-000000000031', 'service', 'scan-intake'),
    ('00000000-0000-0000-0001-000000000032', 'person',  'reviewer'),
    ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('doc',            null,  'Documents assembled from scanned pages',          null),
    ('doc.page',       'doc', 'One page of a scan batch with its regions',       null),
    ('doc.correction', 'doc', 'Human correction of the document grouping',       null),
    ('doc.grouping',   'doc', 'Documents of one scan batch (grouped regions)',   null)
on conflict (id) do nothing;

create index if not exists observations_doc_batch
    on observations (term_id, (payload->>'batch'))
    where term_id in ('doc.page', 'doc.correction');

-- windows (ADR-0033): one grouping per window of a large batch
create index if not exists observations_doc_window
    on observations (term_id, (payload->>'batch'), (payload->>'window'))
    where term_id in ('doc.page', 'doc.correction');
