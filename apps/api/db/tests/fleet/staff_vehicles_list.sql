-- fleet.staff_vehicles_list / staff_vehicles_count: the office's vehicle list across every fleet. Only a staff role
-- holding vehicle_reassign reaches it, the filter is checked rather than ignored, the fleet's name travels with each
-- row, q finds a plate or a fleet name and nothing else, and the page is cut in the database in plate order.
-- Every assertion filters on q, because this list spans the whole platform and other tests' fleets are on it too.
select plan(28);

select tap.mk_tenant('Zanzibar Sacco') as a \gset
select tap.mk_tenant('Watamu Shuttles') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'support') as support \gset

select (fleet.vehicle_create(:'owner_a', :'a', 'KDS 001A', 'Toyota Hiace')).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDS 003A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDS 002B', null)).id as v3 \gset
select fleet.vehicle_set_status(:'owner_a', :'a', :'v2', 'sold');

select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L)', :'ops'),
                       'RD403', 'permission_denied', 'an ops staff cannot list vehicles across fleets');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L)', :'finance'),
                       'RD403', 'permission_denied', 'nor finance');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L)', :'support'),
                       'RD403', 'permission_denied', 'nor support');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L)', :'owner_a'),
                       'RD403', 'not_staff', 'and an owner never sees other fleets'' vehicles');
select tap.throws_hint(format('select fleet.staff_vehicles_count(%L)', :'ops'),
                       'RD403', 'permission_denied', 'the count is gated the same way as the list');
select tap.throws_hint(format('select fleet.staff_vehicles_count(%L)', :'owner_a'),
                       'RD403', 'not_staff', 'for an owner too');

select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L, %L)', :'super', '{"tenant_id": "x"}'),
                       'RD400', 'filter_invalid', 'an unknown filter key is refused, not ignored');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L, %L)', :'super', '{"q": 7}'),
                       'RD400', 'filter_invalid', 'and a mistyped one');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L, %L)', :'super',
                              jsonb_build_object('q', repeat('x', 61))::text),
                       'RD400', 'filter_invalid', 'a search longer than a fleet name is refused');
select tap.throws_hint(format('select fleet.staff_vehicles_count(%L, %L)', :'super', '{"nope": true}'),
                       'RD400', 'filter_invalid', 'the count checks the same filter');
select tap.throws_hint(format('select * from fleet.staff_vehicles_list(%L, %L)', :'super', '{"offset": -1}'),
                       'RD400', 'filter_invalid', 'an offset below zero is refused');

select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "KDS"}')), 3::bigint,
          'the super''s one list holds the vehicles of both fleets');
select is(fleet.staff_vehicles_count(:'super', '{"q": "KDS"}'), 3::bigint, 'and the count agrees with it');
select is((select tenant_name from fleet.staff_vehicles_list(:'super', '{"q": "KDS001A"}')), 'Zanzibar Sacco',
          'each row carries the name of the fleet that holds the vehicle');
select is((select tenant_name from fleet.staff_vehicles_list(:'super', '{"q": "KDS002B"}')), 'Watamu Shuttles',
          'including a vehicle in another fleet');
select is((select plate from fleet.staff_vehicles_list(:'super', '{"q": "KDS", "limit": 1}')), 'KDS 001A',
          'the list is in plate order, which holds still between pages');
select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "KDS", "limit": 1}')), 1::bigint,
          'a limit cuts the page in the database');
select is(fleet.staff_vehicles_count(:'super', '{"q": "KDS", "limit": 1}'), 3::bigint,
          'while the total ignores the limit, so a screen can offer every page');
select is((select plate from fleet.staff_vehicles_list(:'super', '{"q": "KDS", "limit": 1, "offset": 1}')),
          'KDS 002B', 'the next page starts where the last one ended');
select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "KDS", "offset": 9}')), 0::bigint,
          'and a page past the end is empty rather than an error');
select is((select plate from fleet.staff_vehicles_list(:'super', '{"q": "kds 001a"}')), 'KDS 001A',
          'a search ignores case and spaces in the plate');
select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "zanzibar"}')), 2::bigint,
          'and finds a fleet by name, which is how the office looks for a vehicle in the wrong one');
select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "%"}')), 0::bigint,
          'a per cent sign is text, not a wildcard, so it matches only itself');
select is((select count(*) from fleet.staff_vehicles_list(:'super', '{"q": "KDS", "status": "sold"}')), 1::bigint,
          'the status filter narrows the list');

select ok(has_function_privilege('rada_api', 'fleet.staff_vehicles_list(uuid,jsonb)', 'execute'),
          'rada_api may call fleet.staff_vehicles_list');
select ok(has_function_privilege('rada_api', 'fleet.staff_vehicles_count(uuid,jsonb)', 'execute'),
          'and fleet.staff_vehicles_count');
select ok(not has_function_privilege('rada_api', 'fleet.staff_vehicles_matching(jsonb,integer,integer)', 'execute'),
          'but never the internal matching function, which checks nothing itself');
select ok(not has_function_privilege('rada_api', 'fleet.staff_vehicle_filter_check(jsonb)', 'execute'),
          'nor the filter check');

select * from finish();
