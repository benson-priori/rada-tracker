-- telemetry.latest_for_device and positions_for_device: who may read one device, the vehicle scope, and the RLS
-- context the shared helper leaves behind in each branch (a tenant read must run under the tenant policy).
select plan(17);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.luhn_imei('35400239571100') as d1 \gset
select tap.luhn_imei('35400239571200') as d2 \gset
select tap.luhn_imei('35400239571300') as d3 \gset
select tap.luhn_imei('35400239571400') as stock \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'d2', :'a', 'assigned', 'KDA 002A');
select tap.mk_device(:'d3', :'b', 'assigned', 'KDB 001B');
select tap.mk_device(:'stock');
select now() - interval '10 minutes' as t0 \gset
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(:'t0'::timestamptz, -1.30, 36.80, '{"239": 0}'),
                      tap.rec(:'t0'::timestamptz + interval '10 seconds', -1.31, 36.81, '{"239": 1}'),
                      tap.rec(:'t0'::timestamptz + interval '20 seconds', -1.32, 36.82, '{"239": 1}')));

select is((telemetry.latest_for_device(:'ops', :'d1')).imei, :'d1', 'staff with inventory_view read a device');
select is((telemetry.latest_for_device(:'ops', :'d3')).imei, :'d3', 'staff read across tenants');
select is((telemetry.latest_for_device(:'ops', :'d1'))."time", :'t0'::timestamptz + interval '20 seconds',
          'the latest position is the newest accepted record');
select is((telemetry.latest_for_device(:'ops', :'stock'))."time", null,
          'a device with no position comes back with null position columns');
select is((telemetry.latest_for_device(:'owner_a', :'d1')).imei, :'d1', 'the tenant owner reads its device');
select is((telemetry.latest_for_device(:'member_a', :'d1')).imei, :'d1', 'a scoped member reads a plate in scope');

select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'member_a', :'d2'),
                       'RD404', 'device_not_found', 'a scoped member cannot read a plate outside the scope');
select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'owner_b', :'d1'),
                       'RD404', 'device_not_found', 'the owner of another tenant learns nothing');
select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'owner_a', :'stock'),
                       'RD404', 'device_not_found', 'a stock device is invisible to a tenant actor');
select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'finance', :'d1'),
                       'RD404', 'device_not_found', 'staff without inventory_view fall through to the tenant path');
select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'ops', '12345'),
                       'RD400', 'imei_invalid', 'an imei must be 15 digits');
select tap.throws_hint(format('select telemetry.latest_for_device(%L, %L)', :'ops', tap.luhn_imei('35400239579900')),
                       'RD404', 'device_not_found', 'an unknown imei is not found');

select telemetry.latest_for_device(:'owner_a', :'d1');
select is(current_setting('app.bypass_rls', true), 'off', 'a tenant read leaves tenant RLS in force');
select is(current_setting('app.tenant_id', true), :'a', 'and the tenant of the device in context');
select telemetry.latest_for_device(:'ops', :'d1');
select is(current_setting('app.bypass_rls', true), 'on', 'a staff read runs with RLS lifted');

select is((select array_agg(lat order by seq) from telemetry.positions_for_device(:'owner_a', :'d1', null, 10)),
          array[-1.30, -1.31, -1.32]::double precision[], 'positions come back oldest first');
select is((select count(*) from telemetry.positions_for_device(:'member_a', :'d1', :'t0'::timestamptz, 10)), 2::bigint,
          'the cursor is exclusive');

select * from finish();
