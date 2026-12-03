-- Engine version 2's excursions: engine_apply upserts them on the vehicle and its exit time, so a re-sent one replaces
-- the stored one and a call without them still works, a malformed one is refused as excursions_invalid before the
-- table's checks would name a constraint, and a tenant reads only its own. Since 0062 each one also carries what kind
-- of noise run it was and how many loops it made, with the engine version 2 meaning (a loop, once) as the default.
-- Since 0080 a positioning run, a move to where the vehicle parks, is one of the kinds.
select plan(33);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611350') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDE 551A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDE 551A', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
select set_config('tap.v1', :'v1', false);

create function pg_temp.at(p interval) returns timestamptz language sql stable as $$
    select date_trunc('hour', now()) - interval '5 hours' + p
$$;
create function pg_temp.x(p_exit interval, p_return interval, p_dist integer, p_zone text default 'Alpha')
returns jsonb language sql stable as $$
    select jsonb_build_object('zone', p_zone, 'exited_at', pg_temp.at(p_exit), 'returned_at', pg_temp.at(p_return),
                              'distance_m', p_dist)
$$;
create function pg_temp.refused_x(p_excursions jsonb) returns text language sql stable as $$
    select format('select trips_written from trips.engine_apply(%L, %L, %L, 1, 2, %L, %L, %L)',
                  current_setting('tap.v1'), '{}', pg_temp.at('5 hours'), '[]', '[]', p_excursions)
$$;

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours'), 1, 2, '[]', '[]',
                   jsonb_build_array(pg_temp.x('30 minutes', '45 minutes', 1200),
                                     pg_temp.x('2 hours', null, 300, 'Bravo')))),
          0, 'engine_apply writes a batch of excursions and no trips');
select is((select array_agg(row(zone, exited_at, returned_at, distance_m, engine_version, tenant_id)::text
                            order by exited_at)
           from trips.excursions where vehicle_id = :'v1'),
          array[row('Alpha', pg_temp.at('30 minutes'), pg_temp.at('45 minutes'), 1200, 2, :'a'::uuid)::text,
                row('Bravo', pg_temp.at('2 hours'), null::timestamptz, 300, 2, :'a'::uuid)::text],
          'each lands under the vehicle''s tenant, one that never came back with no return');

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 30 minutes'), 1, 2, '[]',
                   '[]', jsonb_build_array(pg_temp.x('30 minutes', '45 minutes', 1500),
                                           pg_temp.x('2 hours', null, 300, 'Bravo')))),
          0, 'the excursions are sent again');
select is((select array_agg(distance_m order by exited_at) from trips.excursions where vehicle_id = :'v1'),
          array[1500, 300], 'a re-sent excursion replaces the stored one, never doubling it');

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 45 minutes'), 1, 2, '[]',
                                                         '[]')),
          0, 'a call without excursions still works');
select is((select count(*) from trips.excursions where vehicle_id = :'v1'), 2::bigint, 'and leaves the stored ones');

select tap.throws_hint(pg_temp.refused_x('{}'), 'RD400', 'excursions_invalid', 'excursions is an array');
select tap.throws_hint(pg_temp.refused_x(
                           (select jsonb_agg(pg_temp.x(make_interval(mins => g), null, 100)) from generate_series(1, 101) g)),
                       'RD400', 'excursions_invalid', 'a batch has at most 100 excursions');
select tap.throws_hint(pg_temp.refused_x('["out"]'), 'RD400', 'excursions_invalid', 'an excursion is an object');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100) - 'zone')),
                       'RD400', 'excursions_invalid', 'an excursion has a zone');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100, ''))),
                       'RD400', 'excursions_invalid', 'a zone is never empty');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100) || '{"zone": 7}')),
                       'RD400', 'excursions_invalid', 'a zone is a name');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100) - 'exited_at')),
                       'RD400', 'excursions_invalid', 'an excursion has an exit time');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100)
                                                           || '{"exited_at": "soon"}')),
                       'RD400', 'excursions_invalid', 'an exit time is a timestamp');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '10 minutes', 100))),
                       'RD400', 'excursions_invalid', 'a return is never at the exit');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('20 minutes', '10 minutes', 100))),
                       'RD400', 'excursions_invalid', 'nor before it');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', -1))),
                       'RD400', 'excursions_invalid', 'a distance is never negative');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100)
                                                           || '{"distance_m": 1.5}')),
                       'RD400', 'excursions_invalid', 'a distance is whole metres');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100)
                                                           || '{"distance_m": "700"}')),
                       'RD400', 'excursions_invalid', 'a distance is a number');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100),
                                                           pg_temp.x('10 minutes', '25 minutes', 200, 'Bravo'))),
                       'RD400', 'excursions_invalid', 'a batch names an exit time once');
select is((select count(*) from trips.excursions where vehicle_id = :'v1'), 2::bigint,
          'a refused batch writes nothing');

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('4 hours'), 1, 3, '[]', '[]',
                   jsonb_build_array(pg_temp.x('30 minutes', '45 minutes', 1500) || '{"kind": "garage", "loops": 1}',
                                     pg_temp.x('2 hours', null, 300, 'Bravo') || '{"kind": "loop", "loops": 4}'))),
          0, 'engine version 3 sends the kind of noise run and the loop count');
select is((select array_agg(row(kind, loops)::text order by exited_at) from trips.excursions where vehicle_id = :'v1'),
          array[row('garage', 1)::text, row('loop', 4)::text], 'and both are stored on the vehicle''s own rows');
select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('4 hours 15 minutes'), 1, 2, '[]',
                   '[]', jsonb_build_array(pg_temp.x('30 minutes', '45 minutes', 1500)))),
          0, 'version 2 sends neither');
select is((select row(kind, loops)::text from trips.excursions
           where vehicle_id = :'v1' and exited_at = pg_temp.at('30 minutes')),
          row('loop', 1)::text, 'so an excursion without them is one loop, which is what version 2 recorded');
select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('4 hours 20 minutes'), 1, 3, '[]',
                   '[]', jsonb_build_array(pg_temp.x('2 hours', '2 hours 20 minutes', 2600, 'Bravo')
                                           || '{"kind": "positioning"}'))),
          0, 'engine version 3 sends a positioning run, a move to where the vehicle parks');
select is((select row(kind, returned_at, distance_m)::text from trips.excursions
           where vehicle_id = :'v1' and exited_at = pg_temp.at('2 hours')),
          row('positioning', pg_temp.at('2 hours 20 minutes'), 2600)::text,
          'and it is stored as that kind, ending where the vehicle parked');

select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100)
                                                           || '{"kind": "shopping"}')),
                       'RD400', 'excursions_invalid', 'a kind is one of the five');
select tap.throws_hint(pg_temp.refused_x(jsonb_build_array(pg_temp.x('10 minutes', '20 minutes', 100)
                                                           || '{"loops": 0}')),
                       'RD400', 'excursions_invalid', 'a run made at least one loop');

select throws_ok(format('update trips.excursions set returned_at = exited_at where vehicle_id = %L', :'v1'),
                 '23514', null, 'the table refuses a return at the exit');
select throws_ok(format('update trips.excursions set distance_m = -1 where vehicle_id = %L', :'v1'),
                 '23514', null, 'the table refuses a negative distance');

set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select count(*) from trips.excursions), 0::bigint, 'another tenant sees no excursions');
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from trips.excursions), 2::bigint, 'and the owning tenant sees its own');
reset role;
select set_config('app.tenant_id', '', true);

select * from finish();
