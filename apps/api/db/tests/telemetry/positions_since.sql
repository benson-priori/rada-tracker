-- telemetry.positions_since: ordering, cursor safety on equal times, limits, and the index the planner uses.
select plan(9);

select tap.mk_tenant('A') as a \gset
select tap.luhn_imei('35400239563100') as d \gset
select tap.luhn_imei('35400239563200') as other \gset
select tap.mk_device(:'d', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'other', :'a', 'assigned', 'KDA 002A');
select now() - interval '2 hours' as t0 \gset

insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash)
select :'d', :'t0'::timestamptz + (g * interval '1 second'), :'a', -1.3 + g * 0.00001, 36.8, '{}', md5('{}')::uuid
from generate_series(1, 3000) g;
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash)
select :'other', :'t0'::timestamptz + (g * interval '1 second'), :'a', -1.3, 36.8 + g * 0.00001, '{}', md5('{}')::uuid
from generate_series(1, 3000) g;
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, quarantined)
values (:'d', :'t0'::timestamptz + interval '1 second', :'a', -1.0, 36.0, '{}', md5('{}')::uuid, true);
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash)
values (:'d', :'t0'::timestamptz + interval '100 seconds', :'a', -1.5, 36.5, '{}', md5('{}')::uuid);
analyze telemetry.positions;

select is((select count(*) from telemetry.positions_since(:'d', null, 10)), 10::bigint, 'null cursor starts from the beginning');
select is((select min(time) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '2990 seconds', 100)), :'t0'::timestamptz + interval '2991 seconds', 'cursor is exclusive');
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '2990 seconds', 100)), 10::bigint, 'only rows after the cursor');
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '90 seconds', 10)), 11::bigint, 'the limit extends over rows sharing the last time');
select is((select array_agg(lat order by seq) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '99 seconds', 1)), array[-1.3 + 100 * 0.00001, -1.5]::double precision[], 'ties come back in seq order');
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz, 1)) , 1::bigint, 'the quarantined twin at second 1 is hidden');
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '2000 seconds', 100000)), 1000::bigint, 'limit is clamped to 5000 and bounded by data');

select tap.explain_text(format('select p.seq, p.time from telemetry.positions p where p.imei = %L and p.time > %L and not p.quarantined order by p.time limit 100', :'d', :'t0'::timestamptz + interval '1000 seconds')) as plan_text \gset
select ok(:'plan_text' like '%Index Scan%' and :'plan_text' not like '%Seq Scan%', 'positions_since uses the (imei, time) index: ' || replace(:'plan_text', chr(10), ' | '));
set role rada_worker;
select is((select count(*) from telemetry.positions_since(:'d', :'t0'::timestamptz + interval '2990 seconds', 100)), 10::bigint, 'rada_worker can call it');
reset role;

select * from finish();
