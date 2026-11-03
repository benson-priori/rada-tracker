-- fleet zone sets: the draft, the termini (one or more main zones), versioning on publish, and what the engine
-- reads. Then the live map and the two worker reads that resolve a device or a payment to the vehicle of the moment.
select plan(45);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.luhn_imei('35400239591100') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset

select is((fleet.zone_set_create(:'owner_a', :'a')).status, 'draft', 'a zone set starts as a draft');
select is((fleet.zone_set_create(:'owner_a', :'a')).id, (fleet.zone_set_current(:'owner_a', :'a', true)).id,
          'a second call returns the same draft');
select is((fleet.zone_upsert(:'owner_a', :'a', null, 'Kencom', -1.2864, 36.8237, 150)).name, 'Kencom',
          'a zone is added to the draft');
select tap.throws_hint(format('select * from fleet.zone_upsert(%L, %L, null, %L, -1.2, 36.8, 5)', :'owner_a', :'a', 'Too small'),
                       'RD400', 'zone_invalid', 'a five-metre radius is refused');
select tap.throws_hint(format('select * from fleet.zone_upsert(%L, %L, null, %L, -1.2, 36.8, 200)', :'member_a', :'a', 'Nope'),
                       'RD403', 'permission_denied', 'a member cannot edit zones');
select tap.throws_hint(format('select * from fleet.zone_set_publish(%L, %L)', :'owner_a', :'a'),
                       'RD409', 'main_zone_required', 'a set without a main stage cannot be published');

select (fleet.zone_upsert(:'owner_a', :'a', null, 'Githurai Stage', -1.2000, 36.9200, 300, true)).id as main_zone \gset
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 1, 'the first published set is version 1');
select is((fleet.zone_set_current(:'owner_a', :'a')).status, 'published', 'and it is what fleet.zone_set_current returns');
select is((fleet.zone_set_current(:'owner_a', :'a')).zones, 2, 'with both zones');
select is((select name from fleet.zones_list(:'owner_a', :'a') limit 1), 'Githurai Stage', 'the main stage is listed first');
select tap.throws_hint(format('select * from fleet.zone_set_publish(%L, %L)', :'owner_a', :'a'),
                       'RD409', 'zone_set_empty', 'there is nothing left to publish');

select is((fleet.zone_set_create(:'owner_a', :'a')).zones, 2, 'a new draft starts from what is live');
select tap.throws_hint(format('select fleet.zone_delete(%L, %L, %L)', :'owner_a', :'a', :'main_zone'),
                       'RD409', 'zone_set_published', 'a zone of a published set cannot be deleted');
select ok(fleet.zone_delete(:'owner_a', :'a', (select z.id from fleet.zones z
                                               join fleet.zone_sets s on s.id = z.zone_set_id
                                               where s.status = 'draft' and not z.main limit 1)),
          'a zone of the draft can be deleted');
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 2, 'publishing again takes the next version');
select is((select version from fleet.zone_set_for_engine(:'a')), 2, 'the engine reads the newest published version');
select is((select jsonb_array_length(zones) from fleet.zone_set_for_engine(:'a')), 1, 'with its zones as one array');
select is((select routes from fleet.zone_set_for_engine(:'a')), '[]'::jsonb, 'and no routes until some are learned');
select is((select zones -> 0 ->> 'name' from fleet.zone_set_for_engine(:'a')), 'Githurai Stage',
          'the main stage comes first in the engine payload');

select (fleet.zone_upsert(:'owner_a', :'a', null, 'Thika Terminus', -1.0333, 37.0693, 300, true)).id as far_end \gset
select is((select count(*) from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
           where s.tenant_id = :'a' and s.status = 'draft' and z.main), 2::bigint,
          'a second terminus leaves the first one main');
select is((fleet.zone_upsert(:'owner_a', :'a', :'far_end', 'Thika Terminus', -1.0333, 37.0693, 300, null)).main, true,
          'an update without main keeps the flag');
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 3, 'a set with two termini is published');
select is((select count(*) from jsonb_array_elements((select zones from fleet.zone_set_for_engine(:'a'))) z
           where (z ->> 'main')::boolean), 2::bigint, 'and the engine reads both as main');
select (fleet.zone_set_create(:'owner_a', :'a')).id as draft_a \gset
select is((select count(*) from fleet.zones z where z.zone_set_id = :'draft_a' and z.main), 2::bigint,
          'a new draft copies both termini');
select (fleet.zone_upsert(:'owner_a', :'a', z.id, z.name, z.lat, z.lon, z.radius_m, false)).main as unticked
from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'draft' and z.name = 'Thika Terminus' \gset
select is(:'unticked'::boolean, false, 'an update with main false unticks that terminus');
select is((select array_agg(z.name) from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
           where s.tenant_id = :'a' and s.status = 'draft' and z.main), array['Githurai Stage'],
          'and leaves the other terminus main');
select fleet.zone_upsert(:'owner_a', :'a', z.id, z.name, z.lat, z.lon, z.radius_m, false)
from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'draft' and z.name = 'Githurai Stage';
select tap.throws_hint(format('select * from fleet.zone_set_publish(%L, %L)', :'owner_a', :'a'),
                       'RD409', 'main_zone_required', 'a set whose termini are all unticked cannot be published');

select now() - interval '5 minutes' as t0 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(:'t0'::timestamptz, -1.30, 36.80, '{"239": 1}')));
select is((select count(*) from fleet.latest_positions(:'owner_a', :'a')), 2::bigint, 'the map shows every active vehicle');
select is((select lat from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'),
          -1.30::double precision, 'a vehicle with a reporting device carries its position');
select is((select imei from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 002A'), null,
          'a vehicle with no device is still on the map, without a position');
select is((select count(*) from fleet.latest_positions(:'member_a', :'a')), 1::bigint, 'a scoped member sees only their plate');
select is((select moving from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), false,
          'a device reporting no movement input and no speed is not moving');
select is((select stale from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), false,
          'a position five minutes old is not yet stale at twice a 300 s stop period');
select is((select quarantined from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), false,
          'an attested device is not quarantined');
select is((select zone_name from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), null,
          'a vehicle outside every zone has no zone name');
update telemetry.latest set io = '{"240": 1}'::jsonb, lat = -1.2000, lon = 36.9200 where imei = :'d1';
select is((select moving from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), true,
          'the movement input decides, not the speed');
select is((select zone_name from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), 'Githurai Stage',
          'a vehicle inside a published zone carries its name');
update telemetry.latest set time = now() - interval '2 hours' where imei = :'d1';
select is((select stale from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), true,
          'two hours of silence is stale');
select is((select moving from fleet.latest_positions(:'owner_a', :'a') p where p.plate = 'KDA 001A'), false,
          'and a stale vehicle is never moving, whatever its last packet said');

select is((select plate from fleet.vehicle_for_imei(:'d1')), 'KDA 001A', 'the worker resolves a device to its vehicle');
select is((select count(*) from fleet.vehicle_for_imei(:'d1', now() - interval '1 day')), 0::bigint,
          'and to nothing at a time before the link existed');
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'paybill', null, '400200', ' kda001a ');
select is((select plate from fleet.vehicle_by_payment_target('400200', 'KDA001A')), 'KDA 001A',
          'a paybill plus account reference resolves to the vehicle, trimmed and case-insensitively');
select is((select count(*) from fleet.vehicle_by_payment_target('400200', 'SOMEONE ELSE')), 0::bigint,
          'an account reference that matches nothing resolves to nothing');

select tap.mk_tenant('C') as c \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_member(:'c', :'owner_c', 'owner');
select (fleet.zone_upsert(:'owner_c', :'c', null, 'Kencom Stage', -1.2860, 36.8260, 100, true)).id as kencom \gset
select s.id as draft_c from fleet.zone_sets s where s.tenant_id = :'c' and s.status = 'draft' \gset
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m)
select :'c', :'draft_c', 'Stage ' || n, -1.28 + n * 0.001, 36.82, 100 from generate_series(1, 199) n;
select tap.throws_hint(format('select * from fleet.zone_upsert(%L, %L, null, %L, -1.0, 36.9, 100, false)',
                              :'owner_c', :'c', 'One Too Many'),
                       'RD409', 'zone_set_too_large', 'a draft of 200 zones takes no more');
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m)
values (:'c', :'draft_c', 'Stage 200', -1.0, 36.8, 100);
select tap.throws_hint(format('select * from fleet.zone_set_publish(%L, %L)', :'owner_c', :'c'),
                       'RD409', 'zone_set_too_large', 'and a draft over the cap is refused at publish with the same status');

select * from finish();
