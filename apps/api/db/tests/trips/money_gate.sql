-- The money property gate on the trip reads (Q11): list_for_day, trip_get and live_for_tenant give expected_cents
-- and taken_cents only to a member with payments_view whose package has payments, as the reports do. Without
-- either the money is null, every other column is unchanged and the read is never refused for it. The route median,
-- money with nothing else in it, is refused outright without the package's payments.
select plan(12);

select tap.mk_tenant('Trip money') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDT 001T', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDT 002T', null)).id as v2 \gset
select now() - interval '70 minutes' as started \gset
select core.operating_day(:'started'::timestamptz) as d \gset

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, distance_m,
                        expected_cents, taken_cents, operating_day)
values (:'a', :'v1', 'done', :'started', :'started'::timestamptz + interval '40 minutes', 'arrived', 9000, 15000,
        9000, :'d')
returning id as done_trip \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, distance_m, expected_cents, taken_cents,
                        operating_day)
values (:'a', :'v2', 'live', now() - interval '10 minutes', 2000, 12000, 3000,
        core.operating_day(now() - interval '10 minutes'))
returning id as live_trip \gset

create function pg_temp.money(p_actor uuid, p_tenant uuid, p_day date, p_trip uuid, p_live uuid) returns text
language sql as $$
    select concat_ws(' ',
        (select row(t.expected_cents, t.taken_cents, t.distance_m)::text
         from trips.list_for_day(p_actor, p_tenant, p_day) t where t.id = p_trip),
        (select row(t.expected_cents, t.taken_cents, t.distance_m)::text
         from trips.trip_get(p_actor, p_tenant, p_trip) t),
        (select row(t.expected_cents, t.taken_cents, t.distance_m)::text
         from trips.live_for_tenant(p_actor, p_tenant) t where t.id = p_live))
$$;

select is(pg_temp.money(:'owner_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(15000,9000,9000) (15000,9000,9000) (12000,3000,2000)',
          'an owner on a package with payments sees the money in all three reads');
select is(pg_temp.money(:'viewer_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(15000,9000,9000) (15000,9000,9000) (12000,3000,2000)',
          'so does a viewer who holds payments_view');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'viewer' and perm = 'payments_view';
select is(pg_temp.money(:'viewer_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(,,9000) (,,9000) (,,2000)',
          'without payments_view the money is null in all three and the distance unchanged');
select is((select count(*)::integer from trips.list_for_day(:'viewer_a', :'a', :'d') t
           where t.id = :'done_trip'), 1,
          'and the day still lists the trip');
select is((select count(*)::integer from trips.live_for_tenant(:'viewer_a', :'a')), 1,
          'as the live read lists the trip on the road');
select is(pg_temp.money(:'owner_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(15000,9000,9000) (15000,9000,9000) (12000,3000,2000)',
          'the owner, whose role still holds payments_view, is unaffected');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select is(pg_temp.money(:'owner_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(,,9000) (,,9000) (,,2000)',
          'a package without payments hides the owner''s trip money too');
select lives_ok(format('select * from trips.trip_get(%L, %L, %L)', :'owner_a', :'a', :'done_trip'),
                'and the trip itself is still answered');
select tap.throws_hint(format('select * from trips.expected_for_route(%L, %L, %L)', :'owner_a', :'a', 'ngong-town'),
                       'RD403', 'feature_off', 'while the route median is refused with feature_off');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select null::boolean $$;
select is(pg_temp.money(:'owner_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(,,9000) (,,9000) (,,2000)',
          'an unknown feature answer fails closed');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;
select is(pg_temp.money(:'owner_a', :'a', :'d', :'done_trip', :'live_trip'),
          '(15000,9000,9000) (15000,9000,9000) (12000,3000,2000)',
          'with payments back on the money answers again');
select lives_ok(format('select * from trips.expected_for_route(%L, %L, %L)', :'owner_a', :'a', 'ngong-town'),
                'and the route median is answered again');
