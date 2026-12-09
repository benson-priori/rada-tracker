-- The go-live switch (0092): who may put a proposal live and from which day, the history, the rules in force at a time
-- (so a re-run rebuilds a day by the rules that built it), and the long return engine 3 may now complete.
select plan(31);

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

select * from finish();
