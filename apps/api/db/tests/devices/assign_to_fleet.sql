-- devices.assign_to_fleet: staff put a stock tracker into an active fleet, never one fleet's tracker into another,
-- and the owner can then link it to a vehicle.
select plan(17);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_tenant('Suspended') as s \gset
update tenancy.tenants set status = 'suspended' where id = :'s';
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_device(tap.luhn_imei('35400239570100')) as free \gset
select tap.mk_device(tap.luhn_imei('35400239570200')) as live \gset
update devices.devices set online = true where imei = :'live';
select tap.mk_device(tap.luhn_imei('35400239570300'), :'b') as taken \gset
select tap.mk_device(tap.luhn_imei('35400239570400'), null, 'retired') as retired \gset
select * from telemetry.ingest_batch(:'free', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '2 minutes')));

select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'support', :'free', :'a'),
                       'RD403', 'permission_denied', 'staff without inventory_edit cannot assign');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'owner_a', :'free', :'a'),
                       'RD403', 'not_staff', 'an owner cannot assign a tracker to their own fleet');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', '000000000000000', gen_random_uuid()),
                       'RD404', 'tenant_not_found', 'an unknown fleet is refused before the device is read');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', :'free', :'s'),
                       'RD403', 'tenant_inactive', 'a suspended fleet takes no tracker');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', '000000000000000', :'a'),
                       'RD404', 'device_unknown', 'an IMEI not in inventory is refused');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', :'taken', :'a'),
                       'RD409', 'device_not_in_stock', 'a tracker in another fleet is never moved');
select is((select tenant_id from devices.devices where imei = :'taken'), :'b'::uuid, 'and it stays in its fleet');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', :'retired', :'a'),
                       'RD409', 'device_not_in_stock', 'a retired tracker is refused');
select is((select count(*) from devices.devices where imei = :'free' and tenant_id is null and status = 'stock'),
          1::bigint, 'a refused call leaves the stock unit in stock');

select is((select (status, tenant_id) from devices.assign_to_fleet(:'super', :'free', :'a')),
          ('assigned'::text, :'a'::uuid), 'an offline stock unit enters the fleet as assigned');
select is((select tenant_id from telemetry.latest where imei = :'free'), :'a'::uuid,
          'its position from before the allocation joins the fleet');
select is((select count(*) from audit.log where what = 'devices.device_allocated' and tenant = :'a'
           and actor = :'super' and meta ->> 'imei' = :'free' and meta ->> 'by' = 'staff'), 1::bigint,
          'the allocation is audited against the fleet');
select is((select status from devices.assign_to_fleet(:'super', :'live', :'a')), 'online',
          'a unit online now enters the fleet as online');
select tap.throws_hint(format('select devices.assign_to_fleet(%L, %L, %L)', :'super', :'free', :'b'),
                       'RD409', 'device_not_in_stock', 'a second assign, to any fleet, is refused');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select lives_ok(format('select fleet.vehicle_link_device(%L, %L, %L, %L)', :'owner_a', :'a', :'v1', :'free'),
                'the owner links the assigned tracker to a vehicle');
select is((select count(*) from telemetry.latest_for_tenant(:'owner_a', :'a') l where l.imei = :'free'), 1::bigint,
          'and sees it in the fleet');
select is((select count(*) from telemetry.latest_for_tenant(:'owner_a', :'a') l where l.imei = :'taken'), 0::bigint,
          'but never another fleet''s tracker');

select * from finish();
