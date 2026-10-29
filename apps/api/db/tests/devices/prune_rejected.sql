-- devices.job_prune_rejected holds its cut-off to at most a day ago, so a future time or a null cannot empty the
-- table of the scanners it is tracking now.
select plan(4);

delete from devices.rejected_connections;
insert into devices.rejected_connections(imei, first_seen, last_seen)
values ('tp-hour', now() - interval '1 hour', now() - interval '1 hour'),
       ('tp-old', now() - interval '3 days', now() - interval '3 days');

set role rada_worker;
select is(devices.job_prune_rejected(null), 0, 'a null cut-off deletes nothing');
select is(devices.job_prune_rejected(now() + interval '1 year'), 1, 'a future cut-off deletes only rows over a day old');
reset role;
select is((select string_agg(imei, ',') from devices.rejected_connections), 'tp-hour',
          'a row seen an hour ago stays');
set role rada_worker;
select is(devices.job_prune_rejected(now() - interval '30 minutes'), 0, 'and a cut-off within the day keeps it too');
reset role;

select * from finish();
