-- The go-live switch (0092): who may put a proposal live and from which day, the history, the rules in force at a time
-- (so a re-run rebuilds a day by the rules that built it), the long return engine 3 may now complete, and the switch
-- from a day already begun that queues the fleet's days since to be rebuilt.
select plan(47);

select tap.mk_tenant('Go-live A') as a \gset
select tap.mk_tenant('Go-live B') as b \gset
select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239619100') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KGL 001G');
select (fleet.vehicle_create(:'owner_a', :'a', 'KGL 001G', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
insert into trips.rules_proposals(version, engine_version, overrides, note)
values (90, 2, '{}', 'An engine 2 proposal, for the engine check');
select (date_trunc('day', now() at time zone 'UTC') + interval '2 days') at time zone 'UTC' as d2 \gset
select :'d2'::timestamptz + interval '1 day' as d3 \gset
select date_trunc('hour', now()) - interval '5 hours' as t1 \gset

create function pg_temp.adopt(p_actor uuid, p_tenant uuid, p_proposal integer, p_from timestamptz) returns text
language sql as $$
    select format('select trips.rules_adopt(%L, %L, %L, %L)', p_actor, p_tenant, p_proposal, p_from)
$$;

select tap.throws_hint(pg_temp.adopt(:'ops', :'a', 3, :'d2'), 'RD403', 'permission_denied',
                       'only a staff with engine_thresholds puts rules live');
select tap.throws_hint(pg_temp.adopt(:'sup', gen_random_uuid(), 3, :'d2'), 'RD404', 'tenant_not_found',
                       'for a fleet that exists');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 3, null), 'RD400', 'rules_live_from_invalid',
                       'from a day it names');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 3, :'d2'::timestamptz - interval '2 days'), 'RD400',
                       'rules_live_from_invalid', 'that has not begun, so no trip already built changes rules');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 3, :'d2'::timestamptz + interval '3 hours'), 'RD400',
                       'rules_live_from_invalid', 'and from the start of that operating day, 03:00 in Nairobi');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 999, :'d2'), 'RD404', 'rules_proposal_unknown',
                       'a proposal that does not exist is refused');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 3, :'d2'), 'RD409', 'rules_engine_mismatch',
                       'a fleet still on engine 2 cannot take an engine 3 proposal: the switch never changes the engine');
select is(trips.engine_version_set(:'sup', :'a', 3), 3, 'staff move the fleet to engine 3 first');
select tap.throws_hint(pg_temp.adopt(:'sup', :'a', 90, :'d2'), 'RD409', 'rules_engine_mismatch',
                       'and then an engine 2 proposal is refused the other way');
select is((select count(*) from trips.rules_adoptions), 0::bigint, 'a refused switch writes nothing');

select is((trips.rules_adopt(:'sup', :'a', 3, :'d2')).proposal_version, 3,
          'a staff super puts proposal 3 live for the fleet from a day to come');
select is((select meta from audit.log where what = 'trips.rules_adopt' order by id desc limit 1),
          jsonb_build_object('proposal', 3, 'live_from', :'d2'::timestamptz), 'and the change is audited');
select is((select count(*) from trips.rules_in_force_for(:'a', now())), 0::bigint,
          'until that day the rules in force still build the fleet''s trips');
select is((select count(*) from trips.rules_in_force_for(:'a', :'d2'::timestamptz - interval '1 second')), 0::bigint,
          'up to the last second before it');
select is((select row(proposal_version, engine_version, overrides ->> 'stage_hop_m', live_from)::text
           from trips.rules_in_force_for(:'a', :'d2')),
          row(3, 3, '3000', :'d2'::timestamptz)::text,
          'from its first second the proposal builds them, with its engine and its overrides');
insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind)
values (3, :'a', 'Zeta Terminus', -1.3, 36.8, 150, 'terminus'), (3, :'a', 'Alpha Stage', -1.2, 36.9, 100, 'stage');
select is((select termini from trips.rules_in_force_for(:'a', :'d2')),
          '[{"name": "Alpha Stage", "lat": -1.2, "lon": 36.9, "radius_m": 100, "kind": "stage"},
            {"name": "Zeta Terminus", "lat": -1.3, "lon": 36.8, "radius_m": 150, "kind": "terminus"}]'::jsonb,
          'with the termini the proposal adds for that fleet, by name, in the same read');
select is((select proposal_version from trips.rules_in_force_for(:'a', :'d2'::timestamptz + interval '20 hours')), 3,
          'all through the day');
select is((select count(*) from trips.rules_in_force_for(:'b', :'d2')), 0::bigint, 'for that fleet alone');

select is((trips.rules_adopt(:'sup', :'a', null, :'d3')).proposal_version, null::integer,
          'switching off is a change too, from a later day');
select is((select count(*) from trips.rules_in_force_for(:'a', :'d3')), 0::bigint,
          'from which the rules in force build the trips again');
select is((select proposal_version from trips.rules_in_force_for(:'a', :'d2'::timestamptz + interval '12 hours')), 3,
          'while a re-run of the day before still rebuilds it with the proposal that built it');
select is((trips.rules_adopt(:'sup', :'a', 3, :'d3')).proposal_version, 3, 'a change of mind for the same day');
select is((select proposal_version from trips.rules_in_force_for(:'a', :'d3')), 3,
          'is a new row, and the later row for a day is the one in force');
select is((select string_agg(coalesce(h.proposal_version::text, 'off') || ' ' || (h.live_from = :'d3'), ', '
                             order by h.n)
           from trips.rules_adoptions_for(:'sup', :'a') with ordinality h(id, tenant_id, proposal_version, live_from,
                                                                           set_by, set_at, n)),
          '3 true, off true, 3 false', 'the history lists every change, the one in force at the latest day first');
select is((select count(*) from trips.rules_adoptions_for(:'sup', :'b')), 0::bigint,
          'and another fleet''s history is its own');
select tap.throws_hint(format('select * from trips.rules_adoptions_for(%L, %L)', :'ops', :'a'), 'RD403',
                       'permission_denied', 'only a staff with engine_thresholds reads it');
select throws_ok(format($$insert into trips.rules_adoptions(tenant_id, proposal_version, live_from, set_by)
                          values (%L, 3, %L, %L)$$, :'a', :'d2'::timestamptz + interval '3 hours', :'sup'),
                 '23514', null, 'the table itself keeps every change at the start of an operating day');

select is(trips.trip_reasons(3, '{"status": "done", "reason": "returned_to_origin"}'), '{}'::text[],
          'engine 3 may complete a long run back to the end it left from');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "done", "reason": "returned_to_origin"}')$$,
                       'RD400', 'trips_invalid', 'engine 2 keeps its rule that a Completed trip arrived');
select is((select trips_written from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '2 hours', 10, 3,
                   format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "returned_to_origin",
                             "route_key": "a-a"}]',
                          :'t1'::timestamptz, :'t1'::timestamptz + interval '90 minutes')::jsonb)),
          1, 'and the engine''s write of one is saved');
select throws_ok(format($$update trips.trips set engine_version = 2 where vehicle_id = %L$$, :'v1'),
                 '23514', null, 'the table still refuses the same close from engine 2');

select (core.operating_day_bounds(core.operating_day(now()))).start_at as today0 \gset
select core.operating_day(now()) as today \gset
update fleet.vehicle_devices set effective_from = :'today0'::timestamptz - interval '40 days' where vehicle_id = :'v1';
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq) values (:'v1', :'a', now(), 1)
on conflict do nothing;
select tap.luhn_imei('35400239619101') as db1 \gset
select tap.mk_device(:'db1', :'b');
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KGL 002G') returning id as vb \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
values (:'b', :'vb', :'db1', :'today0'::timestamptz - interval '40 days', null);
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq) values (:'vb', :'b', now(), 1);

create function pg_temp.back(p_actor uuid, p_tenant uuid, p_proposal integer, p_from timestamptz) returns text
language sql as $$
    select format('select trips.rules_adopt_back(%L, %L, %L, %L)', p_actor, p_tenant, p_proposal, p_from)
$$;

select tap.throws_hint(pg_temp.back(:'ops', :'a', 3, :'today0'::timestamptz - interval '9 days'), 'RD403',
                       'permission_denied', 'only a staff with engine_thresholds rebuilds a fleet''s past by rules');
select tap.throws_hint(pg_temp.back(:'sup', :'a', 3, :'d2'), 'RD400', 'rules_live_from_invalid',
                       'the rebuild starts on a day that has begun; a day to come is the plain switch''s');
select tap.throws_hint(pg_temp.back(:'sup', :'a', 3, :'today0'::timestamptz - interval '90 days'), 'RD400',
                       'rules_live_from_invalid', 'and within the last 90 operating days, today''s included');
select tap.throws_hint(pg_temp.back(:'sup', :'a', 3, :'today0'::timestamptz - interval '5 days' + interval '3 hours'),
                       'RD400', 'rules_live_from_invalid', 'from the start of that operating day');
select tap.throws_hint(pg_temp.back(:'sup', :'a', 90, :'today0'::timestamptz - interval '9 days'), 'RD409',
                       'rules_engine_mismatch', 'with the same engine check as the plain switch');
select is((select row((select count(*) from trips.rules_adoptions), (select count(*) from trips.rerun_queue))::text),
          row(3, 0)::text, 'a refused rebuild writes nothing and queues nothing');

select is((select queued from trips.rules_adopt_back(:'sup', :'a', 3, :'today0'::timestamptz - interval '9 days')), 10,
          'from a day nine back, the fleet''s vehicle has ten operating days queued, today''s included');
select is(array(select q.day from trips.rerun_queue q where q.vehicle_id = :'v1' and q.day_bounded order by q.day),
          array(select :'today'::date - k from generate_series(9, 0, -1) k),
          'each of them bounded to its day');
select is((select count(*) from trips.rerun_queue q where q.vehicle_id = :'vb'), 0::bigint,
          'and another fleet''s vehicles are not queued');
select is((select meta from audit.log where what = 'trips.rules_adopt_back' order by id desc limit 1),
          jsonb_build_object('proposal', 3, 'live_from', :'today0'::timestamptz - interval '9 days', 'days', 10,
                             'rows', 10),
          'the rebuild is audited with its days and rows');
select is((select proposal_version from trips.rules_in_force_for(:'a', :'today0'::timestamptz - interval '9 days')), 3,
          'so the re-run of that day rebuilds it by the proposal');
select is((select count(*) from trips.rules_in_force_for(:'a', :'today0'::timestamptz - interval '9 days'
                                                                - interval '1 second')), 0::bigint,
          'and of the day before by the rules in force');

select is((select queued from trips.rules_adopt_back(:'sup', :'a', null, :'today0'::timestamptz - interval '89 days')),
          41, 'switching off from the oldest day it may queues every day the vehicle had a tracker');
select is((select proposal_version from trips.rules_in_force_for(:'a', :'today0'::timestamptz - interval '9 days')), 3,
          'while a later change still wins from its own day');
select is((select count(*) from trips.rules_in_force_for(:'a', :'today0'::timestamptz - interval '20 days')), 0::bigint,
          'and the days before it are rebuilt by the rules in force');
select is((select count(*) from trips.rerun_queue q where q.vehicle_id = :'vb'), 0::bigint,
          'still for that fleet alone');

select * from finish();
