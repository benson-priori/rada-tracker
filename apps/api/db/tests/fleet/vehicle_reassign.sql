-- fleet.vehicle_reassign: a staff super moves a vehicle between fleets. Only a super reaches it, the destination
-- must be a known active fleet, a live trip blocks the move, the vehicle's current state (tracker, link, latest
-- position, engine state, night spots) lands in the new fleet, the tracker keeps the status it had, its outstanding
-- commands are cancelled and every historical row stays with the old fleet.
select plan(40);

select tap.mk_tenant('Reassign A') as a \gset
select tap.mk_tenant('Reassign B') as b \gset
select tap.mk_tenant('Reassign Suspended') as s \gset
update tenancy.tenants set status = 'suspended' where id = :'s';
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'support') as support \gset

select tap.mk_device(tap.luhn_imei('35400239590100'), :'a', 'assigned', 'KDR 001A') as d1 \gset
select tap.mk_device(tap.luhn_imei('35400239590200'), :'a', 'assigned', 'KDR 002A') as d2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDR 001A', 'Toyota Hiace')).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDR 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDR 003A', null)).id as v3 \gset
select lives_ok(format('select fleet.vehicle_link_device(%L, %L, %L, %L)', :'owner_a', :'a', :'v1', :'d1'),
                'the fleet links its tracker to the vehicle');
select lives_ok(format('select fleet.vehicle_set_payment_target(%L, %L, %L, %L, %L)',
                       :'owner_a', :'a', :'v1', 'till', '540021'),
                'and points its money at a till');
update fleet.vehicle_payment_targets set effective_from = now() - interval '1 day' where vehicle_id = :'v1';
select fleet.vehicle_link_device(:'owner_a', :'a', :'v2', :'d2');
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '3 minutes')));
-- The tracker's own condition: a unit found tampered with, and one that has gone quiet. Neither says anything about
-- which fleet owns it, so neither may change when the vehicle moves.
update devices.devices set status = 'tamper' where imei = :'d1';
update devices.devices set status = 'offline' where imei = :'d2';
insert into devices.commands(imei, tenant_id, command, status, source)
values (:'d1', :'a', 'getinfo', 'queued', 'tap');
insert into devices.commands(imei, tenant_id, command, status, source, sent_at)
values (:'d1', :'a', 'getver', 'sent', 'tap', now() - interval '1 minute');
insert into devices.commands(imei, tenant_id, command, status, source, sent_at, answered_at, response)
values (:'d1', :'a', 'getstatus', 'answered', 'tap', now() - interval '9 minutes',
        now() - interval '8 minutes', 'ok');
insert into trips.engine_states(vehicle_id, tenant_id, state, engine_version)
values (:'v1', :'a', '{"phase": "idle"}'::jsonb, 2);
insert into fleet.auto_night_spots(vehicle_id, idx, tenant_id, lat, lon, radius_m)
values (:'v1', 1, :'a', -1.31, 36.81, 150);
insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, ended_at, operating_day, route_key)
values (:'a', :'v1', :'d1', 'done', now() - interval '2 days', now() - interval '2 days' + interval '40 minutes',
        (now() - interval '2 days')::date, 'tap-route');
insert into trips.odometer_days(tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases, first_at, last_at)
values (:'a', (now() - interval '2 days')::date, :'v1', 18000, 0, 0, now() - interval '2 days',
        now() - interval '2 days' + interval '40 minutes');

select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'ops', :'v1', :'b', 'wrong fleet'),
                       'RD403', 'permission_denied', 'an ops staff cannot move a vehicle between fleets');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'finance', :'v1', :'b', 'wrong fleet'),
                       'RD403', 'permission_denied', 'nor finance');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'support', :'v1', :'b', 'wrong fleet'),
                       'RD403', 'permission_denied', 'nor support');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'owner_a', :'v1', :'b', 'wrong fleet'),
                       'RD403', 'not_staff', 'and an owner can never move their own vehicle to another fleet');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'b', '  '),
                       'RD400', 'reason_invalid', 'a blank reason is refused');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'b',
                              repeat('x', 201)),
                       'RD400', 'reason_invalid', 'and a reason over 200 characters');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1',
                              gen_random_uuid(), 'wrong fleet'),
                       'RD404', 'tenant_not_found', 'an unknown destination fleet is refused');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'s', 'wrong fleet'),
                       'RD403', 'tenant_inactive', 'a suspended fleet takes no vehicle');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', gen_random_uuid(), :'b',
                              'wrong fleet'),
                       'RD404', 'vehicle_not_found', 'an unknown vehicle is refused');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'a', 'wrong fleet'),
                       'RD400', 'same_tenant', 'and a vehicle already in that fleet');

insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, operating_day)
values (:'a', :'v1', :'d1', 'live', now() - interval '20 minutes', now()::date);
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'b', 'wrong fleet'),
                       'RD409', 'trip_live', 'a vehicle on a live trip is not moved');
select is((select tenant_id from fleet.vehicles where id = :'v1'), :'a'::uuid,
          'a refused call leaves the vehicle in its fleet');
select is((select count(*) from devices.commands where imei = :'d1' and status in ('queued', 'sent')), 2::bigint,
          'and leaves its outstanding commands alone');
update trips.trips set status = 'done', ended_at = now() where vehicle_id = :'v1' and status = 'live';

select is((select (fleet.vehicle_reassign(:'super', :'v1', :'b', 'enrolled under the wrong sacco')).tenant_id),
          :'b'::uuid, 'the super moves the vehicle and the answer shows the new fleet');
select is((select tenant_id from fleet.vehicles where id = :'v1'), :'b'::uuid, 'the vehicle row is in the new fleet');
select is((select (tenant_id, status) from devices.devices where imei = :'d1'), (:'b'::uuid, 'tamper'::text),
          'the tracker moves and keeps the status it had: the move changes who owns it, not what it is doing');
select is((select count(*) from fleet.vehicle_devices
           where vehicle_id = :'v1' and effective_to is null and tenant_id = :'b'), 1::bigint,
          'the open device link is in the new fleet');
select is((select tenant_id from telemetry.latest where imei = :'d1'), :'b'::uuid,
          'the latest position follows, so the vehicle shows on the new fleet''s map');
select is((select tenant_id from trips.engine_states where vehicle_id = :'v1'), :'b'::uuid,
          'the trip engine''s state follows, so the next trip is written under the new fleet');
select is((select tenant_id from fleet.auto_night_spots where vehicle_id = :'v1' and idx = 1), :'b'::uuid,
          'and the learned night spots, which are current state of this vehicle');
select is((select count(*) from devices.commands where imei = :'d1' and status = 'cancelled'), 2::bigint,
          'the queued and the sent command are cancelled, so the old fleet''s question is never answered');
select is((select count(*) from devices.commands
           where imei = :'d1' and status = 'answered' and response = 'ok'), 1::bigint,
          'a command already answered is left exactly as it was, under the fleet that asked it');
select is((select count(*) from trips.trips where vehicle_id = :'v1' and tenant_id = :'a'), 2::bigint,
          'every trip stays with the fleet that ran it');
select is((select count(*) from trips.trips where tenant_id = :'b'), 0::bigint,
          'and none of that history appears in the new fleet');
select is((select count(*) from trips.vehicle_days where vehicle_id = :'v1' and tenant_id = :'a'), 2::bigint,
          'the old fleet keeps every day the vehicle earned under it, the day of the move included');
select is((select count(*) from trips.odometer_days where vehicle_id = :'v1' and tenant_id = :'a'), 1::bigint,
          'and the odometer days');
select is((select count(*) from fleet.vehicle_payment_targets
           where vehicle_id = :'v1' and effective_to is null), 0::bigint,
          'the open payment target is closed, because the till and the package belong to the fleet');
select is((select count(*) from fleet.vehicle_payment_targets
           where vehicle_id = :'v1' and tenant_id = :'a' and effective_to is not null), 1::bigint,
          'and the window it was in force stays on the old fleet''s record');
select is((select count(*) from audit.log where what = 'fleet.vehicle_reassigned' and actor = :'super'
             and tenant = :'b'
             and meta ->> 'vehicle_id' = :'v1' and meta ->> 'from_tenant' = :'a' and meta ->> 'to_tenant' = :'b'
             and meta ->> 'plate' = 'KDR 001A' and meta ->> 'imei' = :'d1'
             and (meta ->> 'commands_cancelled')::integer = 2
             and meta ->> 'reason' = 'enrolled under the wrong sacco'), 1::bigint,
          'exactly one audit row, against the destination fleet, carrying the reason');
select is((select count(*) from core.events
           where aggregate = 'vehicle:' || :'v1' and type = 'fleet.vehicle_reassigned'), 1::bigint,
          'and one outbox event on the vehicle''s stream');
select is((select count(*) from fleet.vehicles_list(:'owner_b', :'b')), 1::bigint,
          'the new fleet''s owner now sees the vehicle');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a')), 2::bigint,
          'and the old fleet''s owner sees only the vehicles it kept');
select tap.throws_hint(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v1', :'b', 'again'),
                       'RD400', 'same_tenant', 'moving it to the same fleet again is refused');

select lives_ok(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v2', :'b', 'wrong sacco too'),
                'a second vehicle moves, this one with a quiet tracker');
select is((select (tenant_id, status) from devices.devices where imei = :'d2'), (:'b'::uuid, 'offline'::text),
          'and its tracker is still offline afterwards, in the new fleet');
select lives_ok(format('select fleet.vehicle_reassign(%L, %L, %L, %L)', :'super', :'v3', :'b', 'no tracker on it'),
                'a vehicle with no tracker and no payment target moves too');

select ok(has_function_privilege('rada_api', 'fleet.vehicle_reassign(uuid,uuid,uuid,text)', 'execute'),
          'rada_api may call fleet.vehicle_reassign');
select ok(not has_function_privilege('rada_worker', 'fleet.vehicle_reassign(uuid,uuid,uuid,text)', 'execute'),
          'and no other process role may');

select * from finish();
