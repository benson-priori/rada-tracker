-- The rules preview: the proposal in force and its termini, which fleets are due, the save (the built side copied from trips.trips,
-- the proposed side's operating day, its refusals, the seven kept), the owner's reads (scope, another fleet, none
-- yet) and the tenant rows under RLS.
select plan(49);

select tap.mk_tenant('Preview A') as a \gset
select tap.mk_tenant('Preview B') as b \gset
select tap.mk_tenant('Preview C') as c \gset
select tap.mk_tenant('Preview D') as d \gset
update tenancy.tenants set status = 'suspended' where id = :'d';
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KRP 001P']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_member(:'c', :'owner_c', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KRP 001P', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KRP 002P', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KRP 003P', null)).id as vb \gset
insert into fleet.vehicles(tenant_id, plate) values (:'c', 'KRP 004P') returning id as vc \gset
insert into fleet.vehicles(tenant_id, plate) values (:'d', 'KRP 005P') returning id as vd \gset
select tap.luhn_imei('35400239614001') as d1 \gset
select tap.luhn_imei('35400239614002') as d2 \gset
select tap.luhn_imei('35400239614003') as d3 \gset
select tap.luhn_imei('35400239614004') as d4 \gset
select tap.mk_device(:'d1', :'a');
select tap.mk_device(:'d2', :'b');
select tap.mk_device(:'d3', :'c');
select tap.mk_device(:'d4', :'d');
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'v1', :'d1', '2026-10-01', null),
    (:'b', :'vb', :'d2', '2026-10-01', null),
    (:'c', :'vc', :'d3', '2026-10-01', '2026-10-10'),
    (:'d', :'vd', :'d4', '2026-10-01', null);

select timestamptz '2026-10-18 03:00+03' as w_from \gset
select timestamptz '2026-10-21 03:00+03' as w_until \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day, distance_m)
values (:'a', :'v1', 'done', '2026-10-20 08:00+03', '2026-10-20 08:40+03', 'arrived', '2026-10-20', 12340),
       (:'a', :'v1', 'done', '2026-10-20 10:00+03', '2026-10-20 10:45+03', 'arrived', '2026-10-20', 12660),
       (:'a', :'v2', 'short', '2026-10-19 09:00+03', '2026-10-19 09:10+03', 'short_turn', '2026-10-19', 900),
       (:'a', :'v1', 'done', '2026-10-17 08:00+03', '2026-10-17 08:40+03', 'arrived', '2026-10-17', 12000),
       (:'b', :'vb', 'done', '2026-10-20 08:00+03', '2026-10-20 08:40+03', 'arrived', '2026-10-20', 5000);
insert into trips.trips(tenant_id, vehicle_id, status, started_at, operating_day)
values (:'a', :'v1', 'live', '2026-10-20 23:00+03', '2026-10-20');
update trips.trips set zone_set_version = case when started_at = '2026-10-20 08:00+03' then 16 else 17 end
where vehicle_id = :'v1' and operating_day = '2026-10-20' and status = 'done';

create function pg_temp.trip(p_vehicle uuid, p_start text, p_status text default 'done', p_km numeric default 12.3,
                             p_side text default 'proposed')
returns jsonb language sql as $$
    select jsonb_build_object('side', p_side, 'vehicle_id', p_vehicle, 'started_at', p_start,
                              'ended_at', (p_start::timestamptz + interval '40 minutes')::text,
                              'start_zone', 'Odeon', 'end_zone', 'Kahawa', 'status', p_status,
                              'close_reason', 'arrived', 'distance_m', p_km * 1000)
$$;
create function pg_temp.save(p_tenant uuid, p_vehicles uuid[], p_trips jsonb,
                             p_from timestamptz default '2026-10-18 03:00+03',
                             p_until timestamptz default '2026-10-21 03:00+03') returns uuid
language sql as $$
    select trips.rules_preview_save(p_tenant, p_from, p_until, 18, 2, 1, 1, 3, p_vehicles, p_trips)
$$;
create function pg_temp.due(p_tenant uuid, p_since timestamptz) returns boolean language sql as $$
    select exists (select 1 from trips.rules_preview_tenants(p_since, 1000) t where t.tenant_id = p_tenant)
$$;

insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind) values
    (2, :'a', 'South Stage', -1.2172, 36.8916, 150, 'stage'),
    (2, :'a', 'North Stage', -1.2130, 36.8932, 150, 'stage'),
    (1, :'a', 'Old Stage', -1.2000, 36.9000, 150, 'stage'),
    (2, :'b', 'Other Stage', -1.2006, 36.8994, 150, 'stage');
select throws_ok(format($$insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon,
                                 radius_m, kind) values (2, %L, 'Tiny Stage', -1.2, 36.9, 10, 'stage')$$, :'a'),
                 '23514', null, 'a proposal terminus smaller than 25 m is refused');

set local role rada_worker;
select is(((trips.rules_proposal_active()).version, (trips.rules_proposal_active()).engine_version)::text,
          '(3,3)', 'the proposal in force is version 3, engine 3');
select is((select format('%s %s %s', p.overrides ->> 'arrive_min_stay_s', p.overrides ->> 'stage_min_stay_s',
                         p.overrides ->> 'stage_hop_m') from trips.rules_proposal_active() p), '60 300 3000',
          'it waits a minute at a terminus and 5 at a stage, and a stage hop within 3 km is no trip');
select is((select format('%s %s', p.overrides ->> 'stage_queue_ratio', p.overrides ->> 'stage_turn_m')
           from trips.rules_proposal_active() p), '1.5 1500',
          'a queue driven 1.5 times its straight line is a stay at a stage, and a turn within 1.5 km of one arrives');
select is((select format('%s %s', p.overrides ->> 'checkpoint_line_s', p.overrides ->> 'last_checkpoint_on_arrival')
           from trips.rules_proposal_active() p), '30 1',
          'a line between fixes 30 s apart passes a checkpoint, and an arrival passes the route''s last');
select is((select p.overrides ->> 'return_complete_m' from trips.rules_proposal_active() p), '15000',
          'a run of 15 km back to the stage it left is done');
select is((select p.overrides ->> 'detour_ratio' from trips.rules_proposal_active() p), '2.0',
          'an arrival by another road of up to twice the route''s span is done');
select is((select p.overrides ->> 'turn_reach_m' from trips.rules_proposal_active() p), '700',
          'a turn for home within 700 m of a terminus arrives there');
select is((select format('%s %s %s %s', p.overrides ->> 'late_arrival_m', p.overrides ->> 'overnight_park_s',
                         p.overrides ->> 'overnight_start_m', p.overrides ->> 'night_arrival')
           from trips.rules_proposal_active() p), '5000 14400 3000 1',
          'a late arrival 5 km out is a trip, 4 hours parked is the overnight park, a run of 3 km from it to a terminus '
          'is a trip, and a trip that ends there arrived');
select is((select p.overrides ->> 'route_span_ratio' from trips.rules_proposal_active() p), '3',
          'a route more than 3 times the line between its ends does not judge an arrival');
select is((select string_agg(format('%s %s %s', name, kind, radius_m), ', ')
           from trips.rules_proposal_termini(:'a', 2)),
          'North Stage stage 150, South Stage stage 150',
          'the worker reads a fleet''s termini for the proposal, by name, without another fleet''s');
select is((select count(*)::integer from trips.rules_proposal_termini(:'a', 3))
          + (select count(*)::integer from trips.rules_proposal_termini(:'c', 2)), 0,
          'another proposal, or a fleet with none, gives no termini');
select ok(pg_temp.due(:'a', now()), 'a fleet with a fitted vehicle and no preview is due');
select ok(not pg_temp.due(:'c', now()), 'a fleet whose only tracker was removed is not');
select ok(not pg_temp.due(:'d', now()), 'nor is a suspended fleet');
select tap.throws_hint($$select * from trips.rules_preview_tenants(null)$$, 'RD400', 'limit_invalid',
                       'the due list needs a since time');
select tap.throws_hint($$select * from trips.rules_preview_tenants(now(), 0)$$, 'RD400', 'limit_invalid',
                       'and a limit of 1..1000');

select pg_temp.save(:'a', array[:'v1', :'v2']::uuid[],
                    jsonb_build_array(pg_temp.trip(:'v1', '2026-10-20 08:00+03'),
                                      pg_temp.trip(:'v1', '2026-10-20 02:00+03', 'short', 0.4),
                                      pg_temp.trip(:'v1', '2026-10-20 08:00+03', 'partial', 11, 'current'))) as p1 \gset
reset role;
select is((select string_agg(format('%s %s %s %s %s', v.plate, r.operating_day, r.status, r.distance_m,
                                    coalesce(r.zone_set_version::text, '-')), ', ' order by v.plate, r.started_at)
           from trips.rules_preview_trips r join fleet.vehicles v on v.id = r.vehicle_id
           where r.preview_id = :'p1' and r.side = 'built'),
          'KRP 001P 2026-10-20 done 12340 16, KRP 001P 2026-10-20 done 12660 17, KRP 002P 2026-10-19 short 900 -',
          'the built side is the closed trips of the vehicles replayed that started in the window, as stored, '
          'each with the zone set it was judged on');
select is((select string_agg(format('%s %s %s', r.operating_day, r.status, r.zone_set_version), ', ')
           from trips.rules_preview_trips r where r.preview_id = :'p1' and r.side = 'current'),
          '2026-10-20 partial 18', 'a trip of the rules in force is kept on its side, on the preview''s zone set');
select is((select string_agg(format('%s %s', r.operating_day, r.distance_m), ', ' order by r.started_at)
           from trips.rules_preview_trips r where r.preview_id = :'p1' and r.side = 'proposed'),
          '2026-10-19 400, 2026-10-20 12300',
          'a proposed trip''s day is its operating day, so a 02:00 start is the night before''s');
select is((select (zone_set_version, live_engine, live_threshold_version, proposal_version, proposed_engine,
                   compares_current)::text
           from trips.rules_previews where id = :'p1'), '(18,2,1,1,3,t)',
          'the header keeps what was compared, the rules in force among it');

set local role rada_worker;
select ok(not pg_temp.due(:'a', now()), 'a fleet with a preview since the given time is not due');
select ok(pg_temp.due(:'a', clock_timestamp() + interval '1 hour'), 'and is due again the next day');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L, %L]::uuid[], '[]')$$, :'a', :'v1', :'vb'),
                       'RD400', 'preview_invalid', 'a vehicle of another fleet is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[], jsonb_build_array(pg_temp.trip(%L, %L)))$$,
                              :'a', :'v1', :'v2', '2026-10-20 08:00+03'),
                       'RD400', 'preview_invalid', 'a proposed trip of a vehicle not replayed is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[], jsonb_build_array(pg_temp.trip(%L, %L)))$$,
                              :'a', :'v1', :'v1', '2026-10-21 03:00+03'),
                       'RD400', 'preview_invalid', 'a proposed trip starting at the window''s end is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[],
                                  jsonb_build_array(pg_temp.trip(%L, %L) - 'status'))$$,
                              :'a', :'v1', :'v1', '2026-10-20 08:00+03'),
                       'RD400', 'preview_invalid', 'a proposed trip without a status is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[],
                                  jsonb_build_array(pg_temp.trip(%L, %L) - 'side'))$$,
                              :'a', :'v1', :'v1', '2026-10-20 08:00+03'),
                       'RD400', 'preview_invalid', 'a replayed trip without a side is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[],
                                  jsonb_build_array(pg_temp.trip(%L, %L, 'done', 12.3, 'built')))$$,
                              :'a', :'v1', :'v1', '2026-10-20 08:00+03'),
                       'RD400', 'preview_invalid', 'a replayed trip cannot claim to be built');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[],
                                  jsonb_build_array(pg_temp.trip(%L, %L) || '{"started_at": "soon"}'))$$,
                              :'a', :'v1', :'v1', '2026-10-20 08:00+03'),
                       'RD400', 'preview_invalid', 'a start that is not a time is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[], '[]', '2026-10-10 03:00+03')$$,
                              :'a', :'v1'),
                       'RD400', 'preview_invalid', 'a window over eight days is refused');
select tap.throws_hint(format($$select pg_temp.save(%L, array[%L]::uuid[], '{"trips": []}')$$, :'a', :'v1'),
                       'RD400', 'preview_invalid', 'trips that are not an array are refused');
reset role;
select is((select count(*)::integer from trips.rules_previews where tenant_id = :'a'), 1,
          'a refused save leaves nothing behind');

set local role rada_worker;
select pg_temp.save(:'a', array[:'v1', :'v2']::uuid[],
                    jsonb_build_array(pg_temp.trip(:'v1', '2026-10-20 09:00+03'),
                                      pg_temp.trip(:'v1', '2026-10-20 09:00+03', 'partial', 11, 'current')))
from generate_series(1, 7);
reset role;
select is((select count(*)::integer from trips.rules_previews where tenant_id = :'a'), 7,
          'only the newest seven previews are kept');
select is((select count(*)::integer from trips.rules_preview_trips where preview_id = :'p1'), 0,
          'and the oldest goes with its trips');
insert into trips.rules_previews(tenant_id, built_at, from_at, until_at, zone_set_version, live_engine,
                                 live_threshold_version, proposal_version, proposed_engine)
values (:'b', now(), '2026-10-18 03:00+03', '2026-10-21 03:00+03', 18, 2, 1, 1, 3);
select ok(pg_temp.due(:'b', now() - interval '1 hour'),
          'a preview that did not replay the rules in force leaves its fleet due');
select is((select count(*)::integer from trips.rules_preview_latest(:'owner_b', :'b')), 0,
          'and is never read');
select pg_temp.save(:'b', array[:'vb']::uuid[], '[]') as pb \gset
select id as newest from trips.rules_previews where tenant_id = :'a' order by built_at desc, id desc limit 1 \gset

set local role rada_api;
select is((select (l.preview_id = :'newest', l.proposal_version, l.proposal_note is not null)::text
           from trips.rules_preview_latest(:'owner_a', :'a') l), '(t,1,t)',
          'the owner reads the newest preview and the proposal''s words');
select is((select string_agg(format('%s %s %s/%s/%s %s %s/%s/%s %s/%s/%s', plate, operating_day, built_trips,
                                    built_done, built_km, built_zone_sets, current_trips, current_done, current_km,
                                    proposed_trips, proposed_done, proposed_km), ', '
                             order by plate, operating_day desc)
           from trips.rules_preview_days(:'owner_a', :'a')),
          'KRP 001P 2026-10-20 2/2/25.0 {16,17} 1/0/11.0 1/1/12.3, KRP 002P 2026-10-19 1/0/0.9 {} 0/0/0.0 0/0/0.0',
          'one row per vehicle and day with either side counted, by plate then the newest day');
select is((select string_agg(plate, ', ') from trips.rules_preview_days(:'member_a', :'a')), 'KRP 001P',
          'a member with a vehicle scope sees only their plates');
select is((select string_agg(format('%s %s', side, status), ', ' order by side, started_at)
           from trips.rules_preview_day(:'owner_a', :'a', :'v1', '2026-10-20')),
          'built done, built done, current partial, proposed done',
          'a day lists the built side first, then the rules in force, then the proposal, each by start');
select is((select count(*)::integer from trips.rules_preview_day(:'member_a', :'a', :'v2', '2026-10-19')), 0,
          'a vehicle outside the scope gives no rows');
select is((select count(*)::integer from trips.rules_preview_day(:'owner_b', :'b', :'v1', '2026-10-20')), 0,
          'nor does another fleet''s vehicle');
select tap.throws_hint(format($$select * from trips.rules_preview_days(%L, %L)$$, :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'another fleet''s owner cannot read the preview');
select is((select count(*)::integer from trips.rules_preview_latest(:'owner_c', :'c'))
          + (select count(*)::integer from trips.rules_preview_days(:'owner_c', :'c')), 0,
          'a fleet with no preview yet reads none');
reset role;

set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is(((select count(*)::integer from trips.rules_previews), (select count(*)::integer from trips.rules_preview_trips))::text,
          '(2,1)', 'a tenant sees only its own previews (the old-shape one and the saved one) and their trips');
select is((select string_agg(name, ', ') from trips.rules_proposal_termini), 'Other Stage',
          'and only its own proposal termini');
reset role;
select set_config('app.tenant_id', '', true);

select lives_ok($$update trips.rules_proposals
                     set overrides = overrides || '{"late_arrival_m": 5000, "overnight_park_s": 14400,
                                                    "overnight_start_m": 3000, "night_arrival": 1}'::jsonb
                   where version = 3$$,
                'a proposal may try a late arrival and starting and ending trips at the overnight park');
select throws_ok($$update trips.rules_proposals set overrides = overrides || '{"home_m": 1}'::jsonb where version = 3$$,
                 '23514', null, 'and still names no threshold the replay does not know');

select * from finish();
