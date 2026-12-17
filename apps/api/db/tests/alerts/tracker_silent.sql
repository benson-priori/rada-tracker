-- alerts.job_tracker_silent: one raise per silence and none on a re-run; nothing for an unlinked, freshly linked,
-- quarantined, retired, never-reported or inside-the-window device, a sold vehicle or a suspended tenant; the
-- alerts gate; paging past known keys; a fresh key once last_seen moves; the key ignores the TimeZone; the parked
-- window for ignition off or unknown, on the silence and the link's age; a two-argument call; the lost-power reason
-- under the staff threshold and never for a healthy, missing or unreadable reading; every error code and the wrong
-- role.
select plan(44);

select tap.mk_tenant('Silent A') as a \gset
select tap.mk_tenant('Silent B') as b \gset
select tap.mk_tenant('Silent C') as c \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_member(:'c', :'owner_c', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDS 101A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 102A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 103A', null)).id as v3 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 104A', null)).id as v4 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 105A', null)).id as v5 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 106A', null)).id as v6 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 107A', null)).id as v7 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 108A', null)).id as v8 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 109A', null)).id as v9 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 110A', null)).id as v10 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 111A', null)).id as v11 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 112A', null)).id as v12 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 113A', null)).id as v13 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDS 114A', null)).id as v14 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDS 101B', null)).id as vb \gset
select (fleet.vehicle_create(:'owner_c', :'c', 'KDS 101C', null)).id as vc \gset

create function pg_temp.tracker(p_tenant uuid, p_vehicle uuid, p_imei text, p_seen interval,
                                p_linked interval default interval '5 days', p_closed interval default null,
                                p_reported boolean default true, p_ignition integer default 1,
                                p_io jsonb default '{}') returns text
language plpgsql as $$
begin
    perform tap.mk_device(p_imei, p_tenant);
    update devices.devices set first_seen = now() - interval '6 days', last_seen = now() - p_seen
    where imei = p_imei;
    insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
    values (p_tenant, p_vehicle, p_imei, now() - p_linked, now() - p_closed);
    if p_reported then
        insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, ignition, io)
        values (p_imei, p_tenant, now() - p_seen - interval '1 minute', now() - p_seen, -1.3, 36.8, p_ignition, p_io);
    end if;
    return p_imei;
end $$;
select pg_temp.tracker(:'a', :'v1', '356307042441001', '3 hours') as d1 \gset
select pg_temp.tracker(:'a', :'v2', '356307042441002', '3 hours') as d2 \gset
select pg_temp.tracker(:'a', :'v3', '356307042441003', '3 hours', p_reported => false);
select pg_temp.tracker(:'a', :'v4', '356307042441004', '5 minutes');
select pg_temp.tracker(:'a', :'v5', '356307042441005', '3 hours', p_closed => '1 hour');
select pg_temp.tracker(:'a', :'v6', '356307042441006', '3 hours') as d6 \gset
select pg_temp.tracker(:'a', :'v7', '356307042441007', '3 hours', p_linked => '5 minutes');
select pg_temp.tracker(:'a', :'v8', '356307042441008', '3 hours');
select pg_temp.tracker(:'b', :'vb', '356307042441009', '2 hours');
select pg_temp.tracker(:'c', :'vc', '356307042441010', '4 hours');
update devices.devices set quarantined = true where imei = :'d2';
update devices.devices set status = 'retired' where imei = :'d6';
update fleet.vehicles set status = 'sold' where id = :'v8';
update tenancy.tenants set status = 'suspended' where id = :'c';

set role rada_worker;
select tap.throws_hint('select * from alerts.job_tracker_silent(''5 minutes'')', 'RD400', 'window_invalid',
                       'a silence under 10 minutes is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(''25 hours'')', 'RD400', 'window_invalid',
                       'a silence over 24 hours is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(null)', 'RD400', 'window_invalid',
                       'a missing silence is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(p_limit => 0)', 'RD400', 'limit_invalid',
                       'a limit under 1 is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(p_limit => 1001)', 'RD400', 'limit_invalid',
                       'a limit over 1000 is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(''30 minutes'', 500, ''20 minutes'')', 'RD400',
                       'parked_invalid', 'a parked window shorter than the silent one is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(p_parked_for => ''25 hours'')', 'RD400',
                       'parked_invalid', 'a parked window over 24 hours is refused');
select tap.throws_hint('select * from alerts.job_tracker_silent(p_parked_for => null)', 'RD400', 'parked_invalid',
                       'a missing parked window is refused');
reset role;

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'alerts' $$;
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(0,0)',
          'with the alerts feature off nothing is considered or raised');
reset role;
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$
    select case when p_feature = 'alerts' then null else true end
$$;
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(0,0)',
          'an unknown alerts answer fails closed');
reset role;
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;

set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent(p_limit => 1)), '(1,1)',
          'a page of one raises one silence');
reset role;
select is((select vehicle_id from alerts.alerts where kind = 'tracker_silent'), :'v1'::uuid,
          'the oldest silence goes first');
select is((select dedupe_key from alerts.alerts where kind = 'tracker_silent'),
          'tracker_silent:' || :'v1' || ':'
              || (select (extract(epoch from d.last_seen) * 1000000)::bigint::text
                  from devices.devices d where d.imei = :'d1'),
          'the key names the vehicle and last_seen in microseconds');
select is((select row(severity, title, body)::text from alerts.alerts where kind = 'tracker_silent'),
          '(warning,"KDS 101A: tracker silent","No position for over 30 minutes.")',
          'the title names the plate and the body the minutes');
select ok((select (a.payload->>'last_seen_at')::timestamptz = d.last_seen
                  and (a.payload->>'last_fix_at')::timestamptz = l.time
                  and (a.payload->>'since')::timestamptz = d.last_seen
           from alerts.alerts a, devices.devices d, telemetry.latest l
           where a.kind = 'tracker_silent' and d.imei = :'d1' and l.imei = :'d1'),
          'the payload carries last_seen, the last fix and since');

set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent(p_limit => 1)), '(1,1)',
          'the next page moves past the known key');
reset role;
select is((select vehicle_id from alerts.alerts where kind = 'tracker_silent' and tenant_id = :'b'), :'vb'::uuid,
          'and raises the next silence, in another tenant');
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(0,0)',
          'a re-run raises nothing');
reset role;
select is((select count(*) from alerts.alerts where kind = 'tracker_silent'), 2::bigint,
          'nothing for an unlinked, freshly linked, quarantined, retired, never-reported or recent device, a sold '
          'vehicle or a suspended tenant');

set timezone = 'Pacific/Kiritimati';
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(0,0)',
          'the key does not depend on the TimeZone');
reset role;
reset timezone;

update devices.devices set last_seen = now() - interval '40 minutes' where imei = :'d1';
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(1,1)',
          'a tracker that reported and went quiet again raises a fresh silence');
reset role;
select is((select count(distinct dedupe_key) from alerts.alerts where kind = 'tracker_silent' and vehicle_id = :'v1'),
          2::bigint, 'under a new key');

select pg_temp.tracker(:'a', :'v9', '356307042441011', '40 minutes', p_ignition => 0);
select pg_temp.tracker(:'a', :'v10', '356307042441012', '4 hours', p_ignition => 0);
select pg_temp.tracker(:'a', :'v11', '356307042441013', '40 minutes', p_ignition => null);
select pg_temp.tracker(:'a', :'v12', '356307042441014', '4 hours', p_ignition => null);
select pg_temp.tracker(:'a', :'v13', '356307042441015', '4 hours', p_linked => '1 hour', p_ignition => 0);
select pg_temp.tracker(:'a', :'v14', '356307042441016', '40 minutes', p_linked => '40 minutes');
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(3,3)',
          'with the default 3-hour parked window three of the six raise');
reset role;
create function pg_temp.raised(p_vehicle uuid) returns bigint language sql as $$
    select count(*) from alerts.alerts where kind = 'tracker_silent' and vehicle_id = p_vehicle
$$;
select is(pg_temp.raised(:'v14'), 1::bigint, 'a running tracker silent 40 minutes raises');
select is(pg_temp.raised(:'v9'), 0::bigint, 'a parked tracker silent 40 minutes does not');
select is(pg_temp.raised(:'v10'), 1::bigint, 'a parked tracker silent 4 hours does');
select is(pg_temp.raised(:'v11') || '/' || pg_temp.raised(:'v12'), '0/1',
          'an unknown ignition counts as parked');
select is(pg_temp.raised(:'v13'), 0::bigint, 'the parked window applies to the link''s age too');
select is((select body from alerts.alerts where kind = 'tracker_silent' and vehicle_id = :'v10'),
          'No position for over 180 minutes.', 'a parked silence names the parked window');
select is((select body from alerts.alerts where kind = 'tracker_silent' and vehicle_id = :'v14'),
          'No position for over 30 minutes.', 'a running silence names the silent window');
select is((select string_agg(coalesce(a.payload->'ignition', '"absent"')::text, ',' order by v.plate)
           from alerts.alerts a join fleet.vehicles v on v.id = a.vehicle_id
           where a.kind = 'tracker_silent' and a.vehicle_id in (:'v10', :'v12', :'v14')),
          '0,null,1', 'the payload carries the fix''s ignition, null when unknown');

set role rada_worker;
select is((select row(raised, considered)::text
           from alerts.job_tracker_silent('30 minutes', 500, '30 minutes')), '(3,3)',
          'a parked window equal to the silent one is allowed and used for the parked three');
select is((select row(raised, considered)::text from alerts.job_tracker_silent('30 minutes'::interval, 500)),
          '(0,0)', 'a call naming only the first two still runs');
reset role;
select is((select count(*) from pg_proc where proname = 'job_tracker_silent'
           and pronamespace = 'alerts'::regnamespace), 1::bigint, 'the two-argument function is gone');

select tap.mk_tenant('Silent P') as p \gset
select tap.mk_user('owner_user') as owner_p \gset
select tap.mk_member(:'p', :'owner_p', 'owner');
create temp table power(plate text primary key, io jsonb not null);
insert into power values
    ('KDS 201A', '{"66": 1165}'), ('KDS 202A', '{"66": 5999}'), ('KDS 203A', '{"66": 6000}'),
    ('KDS 204A', '{"66": 12300}'), ('KDS 205A', '{"66": 27800}'), ('KDS 206A', '{"67": 3900}'),
    ('KDS 207A', '{"66": null}'), ('KDS 208A', '{"66": "low"}'), ('KDS 209A', '{"66": 0}');
select count(pg_temp.tracker(:'p', (fleet.vehicle_create(:'owner_p', :'p', w.plate, null)).id,
                             '356307042442' || substr(w.plate, 5, 3), '3 hours', p_io => w.io))
from power w;
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(9,9)',
          'every silence raises, whatever its power reading');
reset role;
create function pg_temp.said(p_body text) returns text language sql as $$
    select string_agg(v.plate, ',' order by v.plate)
    from alerts.alerts a join fleet.vehicles v on v.id = a.vehicle_id
    where a.kind = 'tracker_silent' and v.plate like 'KDS 2%' and a.body = p_body
$$;
select is(pg_temp.said('The tracker lost power. No position for over 30 minutes.'), 'KDS 201A,KDS 202A,KDS 209A',
          'under 6 volts the body says the tracker lost power');
select is(pg_temp.said('No position for over 30 minutes.'),
          'KDS 203A,KDS 204A,KDS 205A,KDS 206A,KDS 207A,KDS 208A',
          'a reading at or over it, missing or unreadable keeps the wording');
select is((select row(a.title, a.severity, a.payload ->> 'reason', a.payload ->> 'power_mv')::text
           from alerts.alerts a join fleet.vehicles v on v.id = a.vehicle_id
           where a.kind = 'tracker_silent' and v.plate = 'KDS 201A'),
          '("KDS 201A: tracker silent",warning,power_lost,1165)',
          'the title and severity stay, and the payload carries the reason and the reading');
select is((select count(*) from alerts.alerts a join fleet.vehicles v on v.id = a.vehicle_id
           where a.kind = 'tracker_silent' and (a.payload ? 'reason' or a.payload ? 'power_mv')
             and v.plate not in ('KDS 201A', 'KDS 202A', 'KDS 209A')), 0::bigint,
          'no other payload names a reason');
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(0,0)',
          'the reason is no part of the key, so a re-run raises nothing');
reset role;
update alerts.settings set tracker_power_lost_volts = 13;
update devices.devices d set last_seen = now() - interval '2 hours'
from fleet.vehicle_devices vd join fleet.vehicles v on v.id = vd.vehicle_id
where d.imei = vd.imei and v.plate = 'KDS 204A';
set role rada_worker;
select is((select row(raised, considered)::text from alerts.job_tracker_silent()), '(1,1)',
          'a new silence after staff raise the threshold');
reset role;
select is(pg_temp.said('The tracker lost power. No position for over 30 minutes.'),
          'KDS 201A,KDS 202A,KDS 204A,KDS 209A', 'is judged by the new threshold, and raised alerts keep their words');

select ok(has_function_privilege('rada_worker', 'alerts.job_tracker_silent(interval,integer,interval)', 'execute'),
          'rada_worker may run the job');
select ok(not has_function_privilege('rada_api', 'alerts.job_tracker_silent(interval,integer,interval)', 'execute'),
          'rada_api may not');

select * from finish();
