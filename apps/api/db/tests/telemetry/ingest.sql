-- telemetry.ingest_batch: validation, dedupe, rejection window, ignition edges as store.save_records, latest,
-- clock flags, quarantine, events, raw immutability, role gates.
select plan(35);

select tap.mk_tenant('A') as a \gset
select tap.luhn_imei('35400239563100') as d \gset
select tap.luhn_imei('35400239563200') as retired \gset
select tap.mk_device(:'d', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'retired', null, 'retired');
select now() - interval '10 minutes' as t0 \gset

select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', '000000000000000', 'p', '', '[]'), 'RD404', 'device_unknown', 'unknown device is refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', 'abc', 'p', '', '[]'), 'RD400', 'imei_invalid', 'bad IMEI is refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', :'retired', 'p', '', '[]'), 'RD409', 'device_retired', 'retired device is refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', :'d', 'p', '', '{"a":1}'), 'RD400', 'records_invalid', 'non-array records refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, (select jsonb_agg(tap.rec(now())) from generate_series(1, 1001)))', :'d', 'p', ''), 'RD400', 'batch_too_large', 'more than 1000 records refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, decode(repeat(''00'', 70001), ''hex''), %L)', :'d', 'p', '[]'), 'RD400', 'packet_too_large', 'oversized raw packet refused');
select tap.throws_hint(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', :'d', 'p', '', '[{"time": "garbage", "lat": 1, "lon": 1, "io": {}}]'), 'RD400', 'records_invalid', 'malformed time refused');

select is((select (inserted, duplicates, rejected, quarantined) from telemetry.ingest_batch(:'d', 'p', decode('0800', 'hex'), '[]')), (0, 0, 0, false), 'empty batch returns zeros');
select is((select count(*) from telemetry.raw_packets where imei = :'d'), 1::bigint, 'and still stores the raw packet');

select jsonb_build_array(
    tap.rec(:'t0'::timestamptz, -1.3, 36.8, '{"239": 0}'),
    tap.rec(:'t0'::timestamptz + interval '10 seconds', -1.31, 36.81, '{"239": 1}'),
    tap.rec(:'t0'::timestamptz + interval '20 seconds', -1.32, 36.82, '{"239": 1}')) as batch1 \gset
set role rada_listener;
select is((select (inserted, duplicates, rejected, quarantined) from telemetry.ingest_batch(:'d', 'p', decode('0803', 'hex'), :'batch1')), (3, 0, 0, false), 'three fresh records inserted');
select is((select (inserted, duplicates, rejected) from telemetry.ingest_batch(:'d', 'p', decode('0803', 'hex'), :'batch1')), (0, 3, 0), 'a resent packet is all duplicates');
reset role;
select is((select count(*) from telemetry.positions where imei = :'d'), 3::bigint, 'three position rows');
select is((select count(*) from telemetry.raw_packets where imei = :'d'), 3::bigint, 'every packet is kept raw');
select is((select string_agg(value::text, ',' order by time) from telemetry.device_events where imei = :'d' and kind = 'ignition'), '0,1', 'ignition edges: first value and the change, as store.save_records');
select is((select (time, ignition, tenant_id, lat) from telemetry.latest where imei = :'d'), (:'t0'::timestamptz + interval '20 seconds', 1, :'a'::uuid, -1.32::double precision), 'latest is the newest record with the final ignition and the tenant');
select is((select count(*) from core.events where aggregate = 'device:' || :'d' and type = 'telemetry.received'), 1::bigint, 'one telemetry.received per batch with new rows');
select is((select payload->>'count' from core.events where aggregate = 'device:' || :'d' and type = 'telemetry.received'), '3', 'the event carries the inserted count');
select is((select last_seen is not null from devices.devices where imei = :'d'), true, 'devices.last_seen is bumped');
select is((select tenant_id from telemetry.positions where imei = :'d' limit 1), :'a'::uuid, 'positions carry the tenant');

select jsonb_build_array(
    tap.rec(now() + interval '10 minutes', -1.3, 36.8, '{"239": 1}'),
    tap.rec(now() - interval '100 days', -1.3, 36.8, '{"239": 1}'),
    tap.rec(:'t0'::timestamptz + interval '30 seconds', 95, 36.8, '{"239": 1}'),
    tap.rec(:'t0'::timestamptz + interval '40 seconds', -1.33, 36.83, '{"239": 1}')) as batch2 \gset
select is((select (inserted, duplicates, rejected) from telemetry.ingest_batch(:'d', 'p', decode('0804', 'hex'), :'batch2')), (1, 0, 3), 'future, stale and out-of-range records are counted as rejected');
select is((select count(*) from telemetry.device_events where imei = :'d' and kind = 'ignition'), 2::bigint, 'no edge when ignition is unchanged');

select jsonb_build_array(tap.rec(:'t0'::timestamptz - interval '1 hour', -1.2, 36.7, '{"239": 0}')) as batch3 \gset
select is((select (inserted, duplicates, rejected) from telemetry.ingest_batch(:'d', 'p', decode('0801', 'hex'), :'batch3')), (1, 0, 0), 'an older buffered record is accepted');
select is((select value from telemetry.device_events where imei = :'d' and kind = 'clock_backwards'), 3640::bigint, 'and flagged as a backwards jump of the right size');
select is((select time from telemetry.latest where imei = :'d'), :'t0'::timestamptz + interval '40 seconds', 'latest did not move backwards');
select is((select count(*) from telemetry.device_events where imei = :'d' and kind = 'ignition'), 3::bigint, 'the old record compared against latest ignition adds an edge');

select jsonb_build_array(
    tap.rec(:'t0'::timestamptz + interval '50 seconds', -1.34, 36.84, '{"239": 1}'),
    tap.rec(:'t0'::timestamptz + interval '50 seconds', -1.34, 36.84, '{"239": 1}')) as batch4 \gset
select is((select (inserted, duplicates) from telemetry.ingest_batch(:'d', 'p', decode('0802', 'hex'), :'batch4')), (1, 1), 'a duplicate inside one packet counts once');

update devices.devices set quarantined = true where imei = :'d';
select jsonb_build_array(tap.rec(:'t0'::timestamptz + interval '60 seconds', -1.35, 36.85, '{"239": 1}')) as batch5 \gset
select is((select (inserted, quarantined) from telemetry.ingest_batch(:'d', 'p', decode('0801', 'hex'), :'batch5')), (1, true), 'a quarantined device still stores rows and says so');
select is((select quarantined from telemetry.positions where imei = :'d' and time = :'t0'::timestamptz + interval '60 seconds'), true, 'the row is flagged quarantined');
select is((select count(*) from core.events where aggregate = 'device:' || :'d' and type = 'telemetry.received'), 4::bigint, 'no event for a quarantined batch');
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '55 seconds', 10)), 0::bigint, 'positions_since hides quarantined rows');
update devices.devices set quarantined = false where imei = :'d';

set role rada_owner;
select set_config('app.bypass_rls', 'on', true);
select throws_ok(format('update telemetry.raw_packets set records = 0 where imei = %L', :'d'), 'RD403', null, 'raw packets cannot be updated');
select throws_ok(format('delete from telemetry.raw_packets where imei = %L', :'d'), 'RD403', null, 'raw packets cannot be deleted');
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from telemetry.positions where imei = :'d'), 7::bigint, 'RLS as rada_owner in tenant context sees the tenant rows');
select set_config('app.tenant_id', '', true);
select is((select count(*) from telemetry.positions), 0::bigint, 'and nothing without context');
reset role;
set role rada_api;
select throws_ok(format('select * from telemetry.ingest_batch(%L, %L, %L, %L)', :'d', 'p', '', '[]'), '42501', null, 'rada_api cannot ingest');
reset role;

select * from finish();
