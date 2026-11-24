-- The checkpoint map's read: trips.trip_checkpoints_get returns a judged trip's route checkpoints in route order and
-- none for a trip that was not judged. An unknown trip, another tenant's and one outside the actor's vehicle scope
-- get the same trip_not_found as trips.trip_get, which shares its access check (trips.visible_trip).
select plan(10);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDC 001C']);
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 001C', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 002C', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDC 003C', null)).id as v3 \gset
select date_trunc('hour', now()) - interval '5 hours' as t1 \gset

create function pg_temp.trip(p_tenant uuid, p_vehicle uuid, p_start interval) returns uuid language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason,
                            operating_day)
    values (p_tenant, p_vehicle, 'done', date_trunc('hour', now()) - interval '5 hours' + p_start,
            date_trunc('hour', now()) - interval '4 hours' + p_start, 'alpha-bravo', 'arrived',
            core.operating_day(date_trunc('hour', now()) - interval '5 hours' + p_start))
    returning id
$$;
select pg_temp.trip(:'a', :'v1', '0') as judged \gset
select pg_temp.trip(:'a', :'v1', '2 hours') as unjudged \gset
select pg_temp.trip(:'a', :'v2', '0') as unscoped \gset
select pg_temp.trip(:'b', :'v3', '0') as other \gset

insert into trips.trip_checkpoints(trip_id, tenant_id, idx, lat, lon, passed_at, counted)
values (:'judged', :'a', 3, -1.2950, 36.8010, null, false),
       (:'judged', :'a', 1, -1.2810, 36.8230, :'t1'::timestamptz + interval '10 minutes', true),
       (:'judged', :'a', 2, -1.2880, 36.8120, :'t1'::timestamptz + interval '40 minutes', false),
       (:'unscoped', :'a', 1, -1.2810, 36.8230, null, false),
       (:'unscoped', :'a', 2, -1.2880, 36.8120, null, false),
       (:'other', :'b', 1, -1.2810, 36.8230, null, false),
       (:'other', :'b', 2, -1.2880, 36.8120, null, false);

select is((select array_agg(row(c.idx, c.lat, c.lon, c.passed_at, c.counted)::text order by c.n)
           from trips.trip_checkpoints_get(:'owner_a', :'a', :'judged') with ordinality
                c(idx, lat, lon, passed_at, counted, n)),
          array[row(1::smallint, -1.2810::float8, 36.8230::float8, :'t1'::timestamptz + interval '10 minutes', true)::text,
                row(2::smallint, -1.2880::float8, 36.8120::float8, :'t1'::timestamptz + interval '40 minutes', false)::text,
                row(3::smallint, -1.2950::float8, 36.8010::float8, null::timestamptz, false)::text],
          'the owner reads a judged trip''s checkpoints in route order: counted, passed out of order, and missed');
select is((select count(*) from trips.trip_checkpoints_get(:'member_a', :'a', :'judged')), 3::bigint,
          'a member scoped to the trip''s vehicle reads them too');
select is((select count(*) from trips.trip_checkpoints_get(:'owner_a', :'a', :'unjudged')), 0::bigint,
          'a trip that was not judged against a learned route has none');

select is((select count(*) from trips.trip_checkpoints_get(:'viewer_a', :'a', :'judged')), 3::bigint,
          'and so does a viewer, whose role holds fleet_view');

create function pg_temp.err(p_fn text, p_actor uuid, p_trip uuid) returns text language plpgsql as $$
declare v_code text; v_msg text; v_hint text;
begin
    execute format('select * from trips.%I(%L, %L, %L)', p_fn, p_actor, current_setting('tap.a'), p_trip);
    return 'no error';
exception when others then
    get stacked diagnostics v_code = returned_sqlstate, v_msg = message_text, v_hint = pg_exception_hint;
    return v_code || ' ' || v_msg || ' ' || coalesce(v_hint, '<null>');
end $$;
select set_config('tap.a', :'a', false);

select is(pg_temp.err('trip_checkpoints_get', :'owner_a', gen_random_uuid()), 'RD404 no such trip trip_not_found',
          'an unknown trip is not found');
select is(pg_temp.err('trip_checkpoints_get', :'owner_a', :'other'), 'RD404 no such trip trip_not_found',
          'another tenant''s judged trip gets the same code, message and hint');
select is(pg_temp.err('trip_checkpoints_get', :'member_a', :'unscoped'), 'RD404 no such trip trip_not_found',
          'and so does a judged trip on a vehicle outside the member''s scope, never zero rows');
select tap.throws_hint(format('select * from trips.trip_checkpoints_get(%L, %L, %L)', :'owner_b', :'a', :'judged'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused first');

select is((select status from trips.trip_get(:'member_a', :'a', :'judged')), 'done',
          'trips.trip_get still reads a trip in scope through the shared check');
select is(pg_temp.err('trip_get', :'member_a', :'unscoped') || ', ' || pg_temp.err('trip_get', :'owner_a', :'other'),
          'RD404 no such trip trip_not_found, RD404 no such trip trip_not_found',
          'and gives a trip outside the scope, and another tenant''s, the same answer');

select * from finish();
