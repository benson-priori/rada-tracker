-- alerts.job_idle_at_terminus: the usual wait learned from the fleet's own trips, the factor and the floor read from
-- alerts.settings, one raise per wait with the vehicle, the trip, the place and since, nothing for a stage, a terminus
-- with too few waits, a fix outside the zone or older than the trip, a silent tracker, a live trip, a sold vehicle
-- or the alerts feature off, nothing outside the day window or for a wait that began before it, the resolve on a new
-- trip or on leaving the zone (acknowledged too), a place drawn by hand or named from the phone as much as a learned
-- terminus, the usual wait kept across a rename, nothing for an overnight place, a garage or a car wash, every error
-- code and the wrong role. The waits are minutes old, so
-- the file needs an hour of today (Nairobi) behind it and skips before 01:00.
select plan(24);
select (now() at time zone 'Africa/Nairobi')::time < time '01:00' as too_early \gset
\if :too_early
select skip('the waits start before 01:00 Nairobi', 24);
\else

select tap.mk_tenant('Idle A') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_member(:'a', :'owner', 'owner');
insert into fleet.zone_sets(tenant_id, version, status, published_at) values (:'a', 1, 'published', now())
returning id as zs \gset
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main, kind) values
    (:'a', :'zs', 'Kencom', -1.2864, 36.8250, 100, true, 'terminus'),
    (:'a', :'zs', 'Githurai', -1.2000, 36.9000, 100, true, 'terminus'),
    (:'a', :'zs', 'Stage X', -1.3000, 36.8000, 100, false, 'stage'),
    (:'a', :'zs', 'Night Park', -1.3100, 36.8000, 100, true, 'night'),
    (:'a', :'zs', 'Garage', -1.3200, 36.8000, 100, true, 'garage'),
    (:'a', :'zs', 'Wash', -1.3300, 36.8000, 100, true, 'car_wash');
insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main) values
    (:'a', :'zs', 'Drawn', '{}', -1.3400, 36.8000, 100, true),
    (:'a', :'zs', 'New Name', '{Old Name}', -1.3500, 36.8000, 100, true);

create temp table ctx as select :'owner'::uuid as owner, :'a'::uuid as tenant;
create function pg_temp.vehicle(p_plate text) returns uuid
language sql as $$ select (fleet.vehicle_create(c.owner, c.tenant, p_plate, null)).id from pg_temp.ctx c $$;

create function pg_temp.trip(p_vehicle uuid, p_from text, p_to text, p_started timestamptz, p_ended timestamptz)
returns uuid
language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, end_zone, route_key,
                            close_reason, operating_day)
    select v.tenant_id, v.id, case when p_ended is null then 'live' else 'done' end, p_started, p_ended, p_from, p_to,
           'githurai-kencom', case when p_ended is not null then 'arrived' end, core.operating_day(p_started)
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;

create function pg_temp.at_stand(p_plate text, p_imei text, p_zone text, p_ended interval,
                                 p_fix_lat double precision default -1.2864, p_fix_lon double precision default 36.8250,
                                 p_fix_age interval default interval '2 minutes',
                                 p_seen interval default interval '1 minute', p_live boolean default false)
returns uuid
language plpgsql as $$
declare
    v_vehicle uuid := pg_temp.vehicle(p_plate);
    v_tenant uuid;
begin
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = v_vehicle;
    perform tap.mk_device(p_imei, v_tenant);
    update devices.devices set first_seen = now() - interval '6 days', last_seen = now() - p_seen where imei = p_imei;
    insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
    values (v_tenant, v_vehicle, p_imei, now() - interval '5 days');
    insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, ignition)
    values (p_imei, v_tenant, now() - p_fix_age, now() - p_fix_age, p_fix_lat, p_fix_lon, 0);
    perform pg_temp.trip(v_vehicle, 'Githurai', p_zone, now() - p_ended - interval '50 minutes',
                         case when not p_live then now() - p_ended end);
    return v_vehicle;
end $$;

select pg_temp.vehicle('KDI 099A') as vh \gset
create function pg_temp.noon(p_days_ago integer) returns timestamptz
language sql as $$
    select (((now() at time zone 'Africa/Nairobi')::date - p_days_ago) + time '12:00') at time zone 'Africa/Nairobi'
$$;
select pg_temp.trip(:'vh', 'Githurai', 'Kencom', pg_temp.noon(k) - interval '1 hour', pg_temp.noon(k)),
       pg_temp.trip(:'vh', 'Kencom', 'Githurai', pg_temp.noon(k) + interval '10 minutes',
                    pg_temp.noon(k) + interval '1 hour')
from generate_series(1, 5) k;
select pg_temp.trip(:'vh', 'Githurai', 'Stage X', pg_temp.noon(k) + interval '90 minutes',
                    pg_temp.noon(k) + interval '150 minutes')
from generate_series(1, 2) k;

select pg_temp.at_stand('KDI 001A', '356307042442001', 'Kencom', '45 minutes') as v1 \gset
select pg_temp.at_stand('KDI 002A', '356307042442002', 'Kencom', '15 minutes') as v2 \gset
select pg_temp.at_stand('KDI 003A', '356307042442003', 'Stage X', '45 minutes', -1.3000, 36.8000);
select pg_temp.at_stand('KDI 004A', '356307042442004', 'Githurai', '45 minutes', -1.2000, 36.9000);
select pg_temp.at_stand('KDI 005A', '356307042442005', 'Kencom', '45 minutes', -1.2000, 36.9000);
select pg_temp.at_stand('KDI 006A', '356307042442006', 'Kencom', '45 minutes', p_seen => '2 hours');
select pg_temp.at_stand('KDI 007A', '356307042442007', 'Kencom', '45 minutes', p_live => true);
select pg_temp.at_stand('KDI 008A', '356307042442008', 'Kencom', '45 minutes', p_fix_age => '50 minutes');
select pg_temp.at_stand('KDI 010A', '356307042442010', 'Kencom', '30 minutes') as v10 \gset
select pg_temp.at_stand('KDI 013A', '356307042442013', 'Kencom', '45 minutes') as v13 \gset
update fleet.vehicles set status = 'sold' where id = :'v13';
select t.id as trip1 from trips.trips t where t.vehicle_id = :'v1' \gset

update alerts.settings set idle_day_start = '00:00', idle_day_end = '23:59:59.999999', idle_min_samples = 3,
    idle_factor_pct = 200, idle_min_minutes = 40;

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'alerts' $$;
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(0,0,0)',
          'with the alerts feature off nothing is considered or raised');
reset role;
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;

set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(1,1,0)',
          'usual wait 10 minutes, factor 200 % and floor 40 minutes: only the 45-minute wait is raised');
reset role;
select is((select row(a.vehicle_id, a.trip_id, a.dedupe_key, a.severity, a.status)::text
           from alerts.alerts a where a.kind = 'idle_at_terminus'),
          format('(%s,%s,idle_at_terminus:%s,warning,open)', :'v1', :'trip1', :'trip1'),
          'the alert carries the vehicle and the trip, keyed on the trip');
select is((select row(a.title, a.body)::text from alerts.alerts a where a.kind = 'idle_at_terminus'),
          format('("KDI 001A idle at Kencom","No trip since %s.")',
                 to_char((now() - interval '45 minutes') at time zone 'Africa/Nairobi', 'HH24:MI')),
          'the title names the plate and the place, the body the Nairobi time of the trip''s end');
select is((select a.payload - 'since' from alerts.alerts a where a.kind = 'idle_at_terminus'),
          '{"place": "Kencom", "lat": -1.2864, "lon": 36.8250, "radius_m": 100, "usual_minutes": 10,
            "idle_minutes": 45, "samples": 5}'::jsonb,
          'the payload carries the place, the zone, the usual and current wait and the sample count');
select is((select (a.payload ->> 'since')::timestamptz from alerts.alerts a where a.kind = 'idle_at_terminus'),
          now() - interval '45 minutes', 'and since, the trip''s end');
select ok(exists (select 1 from alerts.notifications n join alerts.alerts a on a.id = n.alert_id
                  where a.kind = 'idle_at_terminus' and n.user_id = :'owner'
                    and n.template = 'alert.idle_at_terminus'),
          'the owner is told with the idle_at_terminus wording');

set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(0,0,0)',
          'a second run adds nothing: a wait already raised is left out');
reset role;

update alerts.settings set idle_min_minutes = 5;
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(1,1,0)',
          'the floor is read from the settings: at 5 minutes the 30-minute wait is over twice the usual');
reset role;
select ok(exists (select 1 from alerts.alerts a where a.kind = 'idle_at_terminus' and a.vehicle_id = :'v10'),
          'and it is that vehicle''s');

update alerts.settings set idle_factor_pct = 100;
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(1,1,0)',
          'the factor is read from the settings: at 100 % the 15-minute wait is over the usual');
reset role;
select ok(exists (select 1 from alerts.alerts a where a.kind = 'idle_at_terminus' and a.vehicle_id = :'v2'),
          'and it is that vehicle''s');

select pg_temp.at_stand('KDI 011A', '356307042442011', 'Kencom', '45 minutes') as v11 \gset
update alerts.settings
set idle_day_end = ((now() at time zone 'Africa/Nairobi') - interval '1 minute')::time;
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(0,0,0)',
          'outside the day window nothing is raised');
reset role;
update alerts.settings
set idle_day_end = '23:59:59.999999',
    idle_day_start = ((now() at time zone 'Africa/Nairobi') - interval '30 minutes')::time;
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(0,0,0)',
          'a wait that began before the day started raises nothing');
reset role;
update alerts.settings set idle_day_start = '00:00';
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(1,1,0)',
          'with the day started before it, that wait is raised');
reset role;
select is((select string_agg(v.plate, ',' order by v.plate) from alerts.alerts a
           join fleet.vehicles v on v.id = a.vehicle_id where a.kind = 'idle_at_terminus'),
          'KDI 001A,KDI 002A,KDI 010A,KDI 011A',
          'nothing for a stage, too few waits, a fix outside or older than the trip, a silent tracker, a live trip '
          'or a sold vehicle');

update alerts.alerts set raised_at = raised_at - interval '10 minutes' where kind = 'idle_at_terminus';
select pg_temp.trip(:'v1', 'Kencom', null, now() - interval '1 minute', null);
update alerts.alerts set status = 'acknowledged', acknowledged_at = now(), acknowledged_by = :'owner'
where kind = 'idle_at_terminus' and vehicle_id = :'v2';
select pg_temp.trip(:'v2', 'Kencom', null, now() - interval '2 minutes', null);
update telemetry.latest set lat = -1.2000, lon = 36.9000, time = now()
where imei = '356307042442010';
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(0,0,3)',
          'three waits ended');
reset role;
select is((select string_agg(v.plate || ':' || a.resolution_note, ',' order by v.plate) from alerts.alerts a
           join fleet.vehicles v on v.id = a.vehicle_id
           where a.kind = 'idle_at_terminus' and a.status = 'resolved' and a.resolved_at = now()
             and a.resolved_by is null),
          'KDI 001A:trip_started,KDI 002A:trip_started,KDI 010A:left_terminus',
          'a new trip or a fix outside the zone resolves the alert, acknowledged or not, with no actor');
select is((select a.status from alerts.alerts a where a.kind = 'idle_at_terminus' and a.vehicle_id = :'v11'),
          'open', 'a vehicle still standing keeps its alert');

create function pg_temp.waited(p_plate text, p_zone text) returns void
language sql as $$
    with v as materialized (select pg_temp.vehicle(p_plate) as id)
    select pg_temp.trip(v.id, 'Githurai', p_zone, pg_temp.noon(k) - interval '1 hour', pg_temp.noon(k)),
           pg_temp.trip(v.id, p_zone, 'Githurai', pg_temp.noon(k) + interval '10 minutes',
                        pg_temp.noon(k) + interval '1 hour')
    from v, generate_series(1, 5) k
$$;
select pg_temp.waited('KDI 020A', 'Night Park'), pg_temp.waited('KDI 021A', 'Garage'),
       pg_temp.waited('KDI 022A', 'Wash'), pg_temp.waited('KDI 023A', 'Drawn'),
       pg_temp.waited('KDI 024A', 'Old Name');
select pg_temp.at_stand('KDI 030A', '356307042442030', 'Night Park', '45 minutes', -1.3100, 36.8000),
       pg_temp.at_stand('KDI 031A', '356307042442031', 'Garage', '45 minutes', -1.3200, 36.8000),
       pg_temp.at_stand('KDI 032A', '356307042442032', 'Wash', '45 minutes', -1.3300, 36.8000),
       pg_temp.at_stand('KDI 033A', '356307042442033', 'Drawn', '45 minutes', -1.3400, 36.8000),
       pg_temp.at_stand('KDI 034A', '356307042442034', 'New Name', '45 minutes', -1.3500, 36.8000);
set role rada_worker;
select is((select row(raised, considered, resolved)::text from alerts.job_idle_at_terminus()), '(2,2,0)',
          'a place trips end at raises however it was made; an overnight place, a garage and a car wash do not');
reset role;
select is((select string_agg(a.title || ':' || (a.payload ->> 'samples'), ',' order by a.title)
           from alerts.alerts a where a.kind = 'idle_at_terminus' and a.status = 'open' and a.title ~ '03.A'),
          'KDI 033A idle at Drawn:5,KDI 034A idle at New Name:5',
          'the one with no learned kind, and the renamed one on the waits seen under its old name');

set role rada_api;
select throws_ok('select * from alerts.job_idle_at_terminus()', '42501', null, 'the API role cannot run the job');
reset role;
set role rada_worker;
select tap.throws_hint('select * from alerts.job_idle_at_terminus(0)', 'RD400', 'limit_invalid',
                       'a limit under 1 is refused');
select tap.throws_hint('select * from alerts.job_idle_at_terminus(1001)', 'RD400', 'limit_invalid',
                       'a limit over 1000 is refused');
reset role;

\endif
select * from finish();
