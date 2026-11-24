-- Partition maintenance: status, idempotent creation, default-partition guard, retention drops, the bounded
-- device-events prune, role gates.
select plan(21);

select date_trunc('month', now() at time zone 'UTC')::date as month0 \gset

select is((select (partitions, months_ahead, default_rows) from telemetry.partition_status() where relation = 'telemetry.positions'), (4, 3, 0::bigint), 'post_migrate created the current month plus three ahead for positions');
select is((select (partitions, months_ahead, default_rows) from telemetry.partition_status() where relation = 'telemetry.raw_packets'), (4, 3, 0::bigint), 'and for raw packets');
set role rada_worker;
select is(telemetry.job_ensure_partitions(3), 0, 'running the job again creates nothing');
select is(telemetry.job_ensure_partitions(5), 4, 'extending the horizon creates two months per table');
reset role;
select is((select months_ahead from telemetry.partition_status() where relation = 'telemetry.positions'), 5, 'status reflects the new horizon');

insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash)
values ('354002395635202', (:'month0'::date + interval '10 months')::timestamp at time zone 'UTC', null, 0, 0, '{}', md5('{}')::uuid);
select is((select default_rows from telemetry.partition_status() where relation = 'telemetry.positions'), 1::bigint, 'a row with no partition lands in the default partition');
select tap.throws_hint('select telemetry.job_ensure_partitions(12)', 'RD409', 'default_partition_not_empty', 'the job refuses to create a month whose rows sit in the default partition');

set role rada_owner;
create table telemetry.positions_202001 partition of telemetry.positions for values from ('2020-01-01 00:00+00') to ('2020-02-01 00:00+00');
create table telemetry.raw_packets_202001 partition of telemetry.raw_packets for values from ('2020-01-01 00:00+00') to ('2020-02-01 00:00+00');
reset role;
insert into telemetry.device_events(imei, time, kind, value)
values ('354002395635202', '2020-01-15 00:00+00', 'ignition', 1), ('354002395635202', '2020-01-16 00:00+00', 'ignition', 0),
       ('354002395635202', date_trunc('second', now()) - interval '1 day', 'ignition', 7),
       ('354002395635202', (:'month0'::date - interval '13 months')::timestamp at time zone 'UTC', 'ignition', 5),
       ('354002395635202', (:'month0'::date - interval '13 months')::timestamp at time zone 'UTC' - interval '1 second',
        'ignition', 4);
select is(telemetry.retention_cut(13), (:'month0'::date - interval '13 months')::date,
          'the cut-off is the first day of the oldest whole UTC month kept');
select tap.throws_hint('select telemetry.job_apply_retention(0, 3)', 'RD400', 'retention_invalid', 'retention must keep at least a month');
set role rada_worker;
select is(telemetry.job_apply_retention(13, 3), 2, 'two old partitions are dropped');
reset role;
select is((select count(*) from pg_class where relname in ('positions_202001', 'raw_packets_202001')), 0::bigint, 'and they are gone');
select is((select count(*) from telemetry.device_events where time < '2021-01-01'), 2::bigint,
          'the partition drop leaves device events to their own prune, so no long delete runs under the parent lock');
select tap.throws_hint('select telemetry.job_prune_device_events(0, 10)', 'RD400', 'retention_invalid',
                       'the device-events prune keeps at least a month too');
select tap.throws_hint('select telemetry.job_prune_device_events(13, 0)', 'RD400', 'limit_invalid',
                       'and refuses a limit under 1');
set role rada_worker;
select is(telemetry.job_prune_device_events(13, 2), 2, 'the prune deletes at most the limit of old device events');
select is(telemetry.job_prune_device_events(13, 2), 1, 'and the next call the rest, up to a second before the cut-off');
select is(telemetry.job_prune_device_events(13, 2), 0, 'then nothing older than the cut-off is left');
select throws_ok('select telemetry.retention_cut(13)', '42501', null, 'the cut-off helper is internal');
reset role;
select is((select string_agg(value::text, ',' order by value) from telemetry.device_events where imei = '354002395635202'),
          '5,7', 'an event at the cut-off and a recent one are kept: the same whole-month boundary as the partition drop');
select is((select format('%s %s %s', am.amname, a.attname, array_to_string(c.reloptions, ','))
           from pg_index i join pg_class c on c.oid = i.indexrelid join pg_am am on am.oid = c.relam
                join pg_attribute a on a.attrelid = i.indrelid and a.attnum = i.indkey[0]
           where i.indexrelid = 'telemetry.device_events_by_time'::regclass),
          'brin time autosummarize=on',
          'the prune''s page has a summarised BRIN on time, so a day with nothing old does not read every event');
set role rada_worker;
select throws_ok('select * from telemetry.positions limit 1', '42501', null, 'rada_worker cannot read positions directly');
reset role;

select * from finish();
