-- The runs that are not trips (0062): who may see them, and the per-tenant engine switch that makes them.
-- Visibility resolves owner > fleet > platform > hidden, the seed hides every kind, only a staff with
-- platform_settings sets the platform and per-fleet layers, only an unscoped member of the fleet sets the owner's
-- override, and a hidden kind is simply not listed. Engine version 3 is off for every tenant until a staff super
-- switches one, which is what keeps a deploy from turning it on.
select plan(45);

select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_member(:'a', :'scoped_a', 'manager', array['KDE 551A']);
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'b', :'owner_b', 'owner');

create function pg_temp.shown(p_actor uuid, p_tenant uuid) returns text language sql as $$
    select string_agg(format('%s=%s/%s', g.kind, g.shown::text, g.source), ' ' order by g.ord)
    from trips.noise_visibility_get(p_actor, p_tenant) with ordinality g(kind, shown, source, ord)
$$;

select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=false/platform garage=false/platform car_wash=false/platform fuel=false/platform'
          ' positioning=false/platform',
          'the seed hides every kind for every fleet, in the order the screens list them');
select is((select count(*)::integer from trips.noise_visibility where scope <> 'platform'), 0,
          'the migrations give no fleet and no owner a value of their own');

select lives_ok($$delete from trips.noise_visibility where scope = 'platform' and kind = 'fuel'$$,
                'with no row at any layer');
select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=false/platform garage=false/platform car_wash=false/platform fuel=false/seed'
          ' positioning=false/platform',
          'a kind nobody has decided is hidden, and says so');
select lives_ok($$insert into trips.noise_visibility(scope, tenant_id, kind, visible)
                  values ('platform', null, 'fuel', false)$$, 'the platform row is put back');

select is(trips.noise_visibility_platform_set(:'ops', '{"loop": true, "garage": true}'), 2,
          'a staff with platform_settings sets the platform default for two kinds');
select is(trips.noise_visibility_platform_set(:'ops', '{"loop": true}'), 0,
          'and setting one to what it already is writes nothing');
select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=true/platform garage=true/platform car_wash=false/platform fuel=false/platform'
          ' positioning=false/platform',
          'so every fleet without a value of its own now shows them');
select is(pg_temp.shown(:'owner_b', :'b'),
          'loop=true/platform garage=true/platform car_wash=false/platform fuel=false/platform'
          ' positioning=false/platform',
          'including another fleet, because this layer is the platform''s');
select tap.throws_hint(format($$select trips.noise_visibility_platform_set(%L, '{"loop": null}')$$, :'ops'),
                       'RD400', 'visibility_invalid', 'a platform default is never cleared, it always has a value');
select tap.throws_hint(format($$select trips.noise_visibility_platform_set(%L, '{"shopping": true}')$$, :'ops'),
                       'RD400', 'visibility_invalid', 'an unknown kind is refused');
select tap.throws_hint(format($$select trips.noise_visibility_platform_set(%L, '{"loop": "yes"}')$$, :'ops'),
                       'RD400', 'visibility_invalid', 'and so is a value that is not a boolean');
select tap.throws_hint(format($$select trips.noise_visibility_platform_set(%L, '{"loop": true}')$$, :'owner_a'),
                       'RD403', 'not_staff', 'an owner never sets the platform default');

select is(trips.noise_visibility_fleet_set(:'sup', :'a', '{"loop": false}'), 1,
          'a staff sets one fleet''s value');
select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=false/fleet garage=true/platform car_wash=false/platform fuel=false/platform'
          ' positioning=false/platform',
          'which beats the platform default for that fleet alone');
select is(pg_temp.shown(:'owner_b', :'b'),
          'loop=true/platform garage=true/platform car_wash=false/platform fuel=false/platform'
          ' positioning=false/platform',
          'and leaves every other fleet on the platform default');
select tap.throws_hint(format($$select trips.noise_visibility_fleet_set(%L, %L, '{"loop": false}')$$,
                              :'sup', gen_random_uuid()),
                       'RD404', 'tenant_not_found', 'a per-fleet value needs a fleet that exists');

select is(trips.noise_visibility_set(:'owner_a', :'a', '{"loop": true, "car_wash": true}'), 2,
          'the owner overrides two kinds for their own fleet');
select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=true/owner garage=true/platform car_wash=true/owner fuel=false/platform positioning=false/platform',
          'and the owner''s choice wins over the staff''s per-fleet value and the platform default');
select is(trips.noise_visibility_set(:'owner_a', :'a', '{"loop": null}'), 1,
          'clearing an override is one row');
select is(pg_temp.shown(:'owner_a', :'a'),
          'loop=false/fleet garage=true/platform car_wash=true/owner fuel=false/platform positioning=false/platform',
          'and hands that kind back to the layer below');
select tap.throws_hint(format($$select trips.noise_visibility_set(%L, %L, '{"loop": true}')$$, :'scoped_a', :'a'),
                       'RD403', 'permission_denied',
                       'a member who sees only some plates cannot change a setting of the whole fleet');
select tap.throws_hint(format($$select trips.noise_visibility_set(%L, %L, '{"loop": true}')$$, :'viewer_a', :'a'),
                       'RD403', 'permission_denied', 'nor a member without zones_edit');
select tap.throws_hint(format($$select trips.noise_visibility_set(%L, %L, '{"loop": true}')$$, :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'nor another fleet''s owner');

select is((select string_agg(format('%s=%s/%s/%s/%s', d.kind, d.platform_shown::text, d.fleet_shown::text,
                                    d.owner_shown::text, d.shown::text), ' ' order by d.ord)
           from trips.noise_visibility_detail(:'sup', :'a')
                with ordinality d(kind, platform_shown, fleet_shown, owner_shown, shown, ord)),
          'loop=true/false//false garage=true///true car_wash=false//true/true fuel=false///false'
          ' positioning=false///false',
          'the office panel reads the three layers apart and what is in force');
select is((select string_agg(format('%s=%s/%s/%s/%s', d.kind, d.platform_shown::text, d.fleet_shown::text,
                                    d.owner_shown::text, d.shown::text), ' ' order by d.ord)
           from trips.noise_visibility_detail(:'sup')
                with ordinality d(kind, platform_shown, fleet_shown, owner_shown, shown, ord)),
          'loop=true///true garage=true///true car_wash=false///false fuel=false///false positioning=false///false',
          'and the platform layer alone when no fleet is named');
select tap.throws_hint(format($$select * from trips.noise_visibility_detail(%L, %L)$$, :'sup', gen_random_uuid()),
                       'RD404', 'tenant_not_found', 'a detail read names a fleet that exists');
select tap.throws_hint(format($$select * from trips.noise_visibility_detail(%L, %L)$$, :'owner_a', :'a'),
                       'RD403', 'not_staff', 'and only staff read it');

select tap.luhn_imei('35400239611350') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDE 551A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDE 551A', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '4 days' where vehicle_id = :'v1';

-- Runs are placed inside yesterday's operating day, so the file passes whatever hour it runs.
select core.operating_day(now()) - 1 as noise_day \gset
select b.start_at as noise_day_start from core.operating_day_bounds(:'noise_day') b \gset

select is((select trips_written from trips.engine_apply(:'v1', '{}', now() - interval '10 minutes', 1, 3, '[]', '[]',
                   jsonb_build_array(
                       jsonb_build_object('zone', 'Alpha',
                                          'exited_at', :'noise_day_start'::timestamptz + interval '9 hours',
                                          'returned_at', :'noise_day_start'::timestamptz + interval '9 hours 40 minutes',
                                          'distance_m', 2400, 'kind', 'loop', 'loops', 3),
                       jsonb_build_object('zone', 'Alpha',
                                          'exited_at', :'noise_day_start'::timestamptz + interval '6 hours',
                                          'returned_at', :'noise_day_start'::timestamptz + interval '8 hours',
                                          'distance_m', 7000, 'kind', 'garage', 'loops', 1),
                       jsonb_build_object('zone', 'Alpha',
                                          'exited_at', :'noise_day_start'::timestamptz - interval '6 hours',
                                          'returned_at', :'noise_day_start'::timestamptz - interval '5 hours',
                                          'distance_m', 1200, 'kind', 'loop', 'loops', 1)))),
          0, 'engine version 3 records three noise runs and no trips');

select trips.noise_visibility_set(:'owner_a', :'a', '{"garage": false}');
select is((select count(*) from trips.noise_runs_for_day(:'owner_a', :'a', :'v1', :'noise_day'::date)),
          0::bigint, 'a day lists nothing while every kind of its runs is hidden');
select is(trips.noise_visibility_set(:'owner_a', :'a', '{"loop": true, "garage": true}'), 2,
          'the owner asks to see loops and garage visits');
select is((select string_agg(format('%s %s %s %s', n.kind, n.zone, n.distance_m, n.loops), ' | '
                             order by n.exited_at desc)
           from trips.noise_runs_for_day(:'owner_a', :'a', :'v1', :'noise_day'::date) n),
          'loop Alpha 2400 3 | garage Alpha 7000 1',
          'and the day lists them newest first with the place, the distance and the loop count');
select is((select count(*) from trips.noise_runs_for_day(:'owner_a', :'a', :'v1', :'noise_day'::date - 1)),
          1::bigint, 'a run belongs to the operating day it left in, like a trip');
select is(trips.noise_visibility_set(:'owner_a', :'a', '{"garage": false}'), 1, 'the owner hides garage visits');
select is((select string_agg(n.kind, ' ') from trips.noise_runs_for_day(:'owner_a', :'a', :'v1', :'noise_day'::date) n),
          'loop', 'so the garage visit is not listed, though it is still recorded');
select is((select count(*) from trips.excursions e where e.vehicle_id = :'v1'), 3::bigint,
          'every noise run is kept whatever is shown: visibility never decides what happened');
select tap.throws_hint(format($$select * from trips.noise_runs_for_day(%L, %L, %L, current_date)$$,
                              :'owner_b', :'b', :'v1'),
                       'RD404', 'vehicle_not_found', 'another fleet''s owner reads no vehicle of this one');

select is(trips.engine_version_for(:'a'), 2, 'every tenant is on engine version 2 until someone moves it');
select is(trips.engine_version_for(gen_random_uuid()), 2, 'and so is a tenant that does not exist');
select tap.throws_hint(format($$select trips.engine_version_set(%L, %L, 3)$$, :'ops', :'a'),
                       'RD403', 'permission_denied', 'only a staff with engine_thresholds switches the engine');
select tap.throws_hint(format($$select trips.engine_version_set(%L, %L, 4)$$, :'sup', :'a'),
                       'RD400', 'engine_version_invalid', 'the version is 2 or 3');
select tap.throws_hint(format($$select trips.engine_version_set(%L, %L, 3)$$, :'sup', gen_random_uuid()),
                       'RD404', 'tenant_not_found', 'and names a tenant that exists');
select is(trips.engine_version_set(:'sup', :'a', 3), 3, 'a staff super moves one fleet to version 3');
select is(array[trips.engine_version_for(:'a'), trips.engine_version_for(:'b')], array[3, 2],
          'which moves that fleet alone');
select is(trips.engine_version_set(:'sup', :'a', 2), 2, 'and can move it straight back');

select * from finish();
