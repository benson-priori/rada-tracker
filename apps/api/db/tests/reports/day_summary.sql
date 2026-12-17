-- The owner app's day summary: reports.day_summary counts each vehicle's closed paid runs with their distance and
-- driving time, says whether M-Pesa was linked that day, and agrees with reports.vehicle_days on trips, km and M-Pesa.
select plan(12);

select tap.mk_tenant('Sum A') as a \gset
select tap.mk_tenant('Sum B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'scoped_a', 'manager', array['KDS 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_premium(:'a');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDS 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDS 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDS 001B', null)).id as vb \gset

select core.operating_day(now()) - 1 as d \gset
select (core.operating_day_bounds(:'d'::date)).start_at as b0 \gset

create function pg_temp.trip(p_tenant uuid, p_vehicle uuid, p_start timestamptz, p_reason text, p_distance integer,
                             p_taken integer) returns uuid language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, distance_m,
                            expected_cents, taken_cents, operating_day)
    values (p_tenant, p_vehicle, 'done', p_start, p_start + interval '40 minutes', p_reason, p_distance, 10000,
            p_taken, core.operating_day(p_start))
    returning id
$$;
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '1 hour', 'arrived', 12000, 12000);
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '3 hours', 'short_turn', 6000, 6000);
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '5 hours', 'turned_back', 3000, null);
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '7 hours', 'arrived', 4000, null);
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz - interval '2 hours', 'arrived', 9000, 9000);
select pg_temp.trip(:'b', :'vb', :'b0'::timestamptz + interval '1 hour', 'arrived', 7000, 7000);
insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id,
                              state)
values (:'a', 'R' || substr(md5(random()::text), 1, 12), 'daraja_c2b', 500, :'b0'::timestamptz + interval '6 hours',
        :'d', :'v1', 'unmatched');
insert into fleet.vehicle_payment_targets(tenant_id, vehicle_id, kind, till, effective_from, effective_to, set_by)
values (:'a', :'v1', 'till', '174379', :'b0'::timestamptz - interval '30 days', null, :'owner_a'),
       (:'a', :'v2', 'till', '600100', :'b0'::timestamptz - interval '30 days', :'b0'::timestamptz - interval '1 hour',
        :'owner_a');

create function pg_temp.fig(p_actor uuid, p_plate text, p_day date) returns text language sql as $$
    select row(s.trips_done, s.trip_distance_m, s.trip_duration_s, s.km_m, s.mpesa_linked, s.mpesa_cents)::text
    from reports.day_summary(p_actor, current_setting('tap.tenant')::uuid, p_day) s where s.plate = p_plate
$$;
select set_config('tap.tenant', :'a', false);

select is((select array_agg(s.plate order by n) from reports.day_summary(:'owner_a', :'a', :'d') with ordinality s(
               vehicle_id, plate, trips_done, trip_distance_m, trip_duration_s, km_m, mpesa_linked, mpesa_cents, n)),
          array['KDS 001A', 'KDS 002A'], 'every vehicle of the fleet, by plate, and no other fleet''s');
select is(pg_temp.fig(:'owner_a', 'KDS 001A', :'d'), '(3,22000,7200,25000,t,18500)',
          'the closed paid runs of the day, money or not yet, with their own distance and driving time, and M-Pesa; without an odometer the km are every trip''s, the turned back one too');
select is(pg_temp.fig(:'owner_a', 'KDS 002A', :'d'), '(0,0,0,0,f,0)',
          'an idle vehicle reads zeros, and a till that ended before the day is not linked');
select is((select array_agg(row(s.vehicle_id, s.trips_done, s.km_m, s.mpesa_cents)::text order by s.plate)
           from reports.day_summary(:'owner_a', :'a', :'d') s),
          (select array_agg(row(v.vehicle_id, v.trips, v.km_m, v.taken_cents)::text order by v.plate)
           from reports.vehicle_days(:'owner_a', :'a', :'d', 1) v),
          'the trips, km and M-Pesa are reports.vehicle_days'' own');
select is(pg_temp.fig(:'owner_a', 'KDS 001A', null), '(0,0,0,0,t,0)', 'no day means today, which has nothing yet');
select is((select array_agg(s.plate) from reports.day_summary(:'scoped_a', :'a', :'d') s), array['KDS 001A'],
          'a scoped member reads only their plates');
select is(pg_temp.fig(:'scoped_a', 'KDS 001A', :'d'), pg_temp.fig(:'owner_a', 'KDS 001A', :'d'),
          'with the same figures');
insert into trips.odometer_days(tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases, first_at,
                                last_at)
values (:'a', :'d', :'v1', 61000, 0, 0, :'b0', :'b0'::timestamptz + interval '20 hours'),
       (:'a', :'d', :'v2', 8000, 0, 0, :'b0', :'b0'::timestamptz + interval '20 hours');
select is(pg_temp.fig(:'owner_a', 'KDS 001A', :'d') || pg_temp.fig(:'owner_a', 'KDS 002A', :'d'),
          '(3,22000,7200,61000,t,18500)(0,0,0,8000,f,0)',
          'with an odometer the km are everything driven, on a trip or not, and the trips'' own figures stay');
select tap.throws_hint(format('select * from reports.day_summary(%L, %L, %L)', :'owner_a', :'a',
                              core.operating_day(now()) + 1), 'RD400', 'range_invalid', 'a future day is refused');
select tap.throws_hint(format('select * from reports.day_summary(%L, %L, %L)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select is(pg_temp.fig(:'owner_a', 'KDS 001A', :'d'), '(3,22000,7200,61000,,)',
          'without the payments feature neither the M-Pesa nor its link is shown');
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'reports' $$;
select tap.throws_hint(format('select * from reports.day_summary(%L, %L, %L)', :'owner_a', :'a', :'d'),
                       'RD403', 'feature_off', 'without reports the summary is refused, like the fleet days');

select * from finish();
