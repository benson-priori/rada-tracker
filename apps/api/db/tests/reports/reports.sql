-- The three report reads (reports spec sections 4 and 5): isolation and scope, the money property gate, the
-- feature gates (on the real package first, then stubbed), the bounds, the operating day at 03:00, reports equal to
-- hesabu, a reversal lowering both, the export's keyset and audit, and the cents_per_km vectors.
select plan(68);

select tap.mk_tenant('Rep A') as a \gset
select tap.mk_tenant('Rep B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'scoped_a', 'manager', array['KDA 001A']);
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 003A', null)).id as v3 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 004A', null)).id as v4 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 001B', null)).id as vb \gset
update fleet.vehicles set status = 'sold' where id = :'v3';
update fleet.vehicles set status = 'retired' where id = :'v4';

select core.operating_day(now()) as today \gset
select core.operating_day(now()) - 2 as d \gset
select (core.operating_day_bounds(:'d'::date)).start_at as b0 \gset

select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                       'RD403', 'feature_off', 'the real gate: with no account and no choice a tenant is on Standard, '
                       'which has the reports but no reports_csv');
select tap.mk_premium(:'a');
select lives_ok(format('select * from reports.export_rows(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                'and a Premium choice opens the export at once');

create function pg_temp.trip(p_tenant uuid, p_vehicle uuid, p_start timestamptz, p_reason text, p_distance integer,
                             p_expected integer, p_taken integer) returns uuid language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, distance_m,
                            expected_cents, taken_cents, operating_day)
    values (p_tenant, p_vehicle, 'done', p_start, p_start + interval '40 minutes', p_reason, p_distance, p_expected,
            p_taken, core.operating_day(p_start))
    returning id
$$;
create function pg_temp.pay(p_tenant uuid, p_vehicle uuid, p_trip uuid, p_amount integer, p_at timestamptz,
                            p_state text) returns void language sql as $$
    insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id,
                                  trip_id, state)
    values (p_tenant, 'R' || substr(md5(random()::text), 1, 12), 'daraja_c2b', p_amount, p_at,
            core.operating_day(p_at), p_vehicle, p_trip, p_state)
$$;
create function pg_temp.export_all(p_actor uuid, p_tenant uuid, p_to date, p_days integer, p_limit integer)
returns uuid[] language plpgsql as $$
declare
    v_ids uuid[] := '{}';
    v_started timestamptz;
    v_trip uuid;
    v_n integer;
    r record;
begin
    loop
        v_n := 0;
        for r in select * from reports.export_rows(p_actor, p_tenant, p_to, p_days, v_started, v_trip, p_limit) loop
            v_ids := v_ids || r.trip_id;
            v_started := r.started_at;
            v_trip := r.trip_id;
            v_n := v_n + 1;
        end loop;
        exit when v_n < p_limit;
    end loop;
    return v_ids;
end $$;

select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz - interval '1 minute', 'arrived', 2000, 3000, null) as t0 \gset
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '1 hour', 'arrived', 12000, 10000, 12000) as t1 \gset
select pg_temp.trip(:'a', :'v1', :'b0'::timestamptz + interval '3 hours', 'turned_back', 3000, 5000, null) as t2 \gset
select pg_temp.trip(:'a', :'v2', :'b0'::timestamptz, 'arrived', 9000, 8000, 7000) as t3 \gset
select pg_temp.trip(:'a', :'v3', :'b0'::timestamptz + interval '4 hours', 'arrived', 4000, null, null) as t4 \gset
select pg_temp.trip(:'b', :'vb', :'b0'::timestamptz + interval '1 hour', 'arrived', 50000, 99000, 99000) as tb \gset
select pg_temp.pay(:'a', :'v1', :'t1', 5000, :'b0'::timestamptz + interval '70 minutes', 'matched');
select pg_temp.pay(:'a', :'v1', :'t1', 7000, :'b0'::timestamptz + interval '80 minutes', 'matched');
select pg_temp.pay(:'a', :'v2', :'t3', 7000, :'b0'::timestamptz + interval '10 minutes', 'matched');
select pg_temp.pay(:'a', :'v2', null, 1500, :'b0'::timestamptz + interval '5 hours', 'pending');
select pg_temp.pay(:'a', :'v2', null, 500, :'b0'::timestamptz + interval '6 hours', 'unmatched');
select pg_temp.pay(:'a', :'v2', null, 900, :'b0'::timestamptz + interval '7 hours', 'rejected');
select pg_temp.pay(:'b', :'vb', :'tb', 99000, :'b0'::timestamptz + interval '70 minutes', 'matched');
insert into payments.cash_handins(tenant_id, vehicle_id, operating_day, amount_cents, by_user)
values (:'a', :'v1', :'d', 2000, :'owner_a');
insert into trips.odometer_days(vehicle_id, operating_day, tenant_id, km_m, anomalies, decreases, first_at, last_at)
values (:'v1', :'d', :'a', 15000, 0, 0, :'b0'::timestamptz, :'b0'::timestamptz + interval '5 hours');

select is(core.operating_day(:'b0'::timestamptz), :'d'::date, '03:00 Nairobi opens the operating day');
select is(core.operating_day(:'b0'::timestamptz - interval '1 minute'), :'d'::date - 1, 'and 02:59 is the day before');

select is((select f from reports.fleet_days(:'owner_a', :'a', :'d', 1) f),
          (:'d', 3, 3, 28000, 'mixed', 18000, 21000, 2000, 750, 25000)::reports.fleet_day_t,
          'a fleet day: paid runs, odometer km where there is a row and gps elsewhere, takings by hesabu''s rule,
           and the paid runs'' own km apart, without the turned-back run or the km between trips');
select is((select count(*)::integer from reports.fleet_days(:'owner_a', :'a', :'d', 3)), 3,
          'one row per day of the range');
select is((select f from reports.fleet_days(:'owner_a', :'a', :'d', 3) f where f.day = :'d'::date - 1),
          (:'d'::date - 1, 1, 1, 2000, 'gps', 3000, 0, 0, 0, 2000)::reports.fleet_day_t,
          'the 02:59 trip is the day before''s');
select is((select f from reports.fleet_days(:'owner_a', :'a', :'d', 3) f where f.day = :'d'::date - 2),
          (:'d'::date - 2, 0, 0, 0, null, 0, 0, 0, null, 0)::reports.fleet_day_t,
          'an empty day is zeros, with no km source and no rate under 1 km');

select is((select string_agg(v.plate, ',' order by v.plate) from reports.vehicle_days(:'owner_a', :'a', :'d', 1) v),
          'KDA 001A,KDA 002A,KDA 003A',
          'the active vehicles and a sold one that drove in the range; a retired idle one and tenant B never');
select is((select v from reports.vehicle_days(:'owner_a', :'a', :'d', 1) v where v.vehicle_id = :'v1'),
          (:'v1', 'KDA 001A', :'d', 1, 15000, 'odometer', 10000, 12000, 2000, 800)::reports.vehicle_day_t,
          'a vehicle day with an odometer row');
select is((select v from reports.vehicle_days(:'owner_a', :'a', :'d', 1) v where v.vehicle_id = :'v2'),
          (:'v2', 'KDA 002A', :'d', 1, 9000, 'gps', 8000, 9000, 0, 1000)::reports.vehicle_day_t,
          'a day without IO 16 is gps, and pending and unmatched money counts while rejected never does');
select is((select string_agg(x::text, ',') from (
               select v.day, sum(v.trips), sum(v.km_m), sum(v.expected_cents), sum(v.taken_cents), sum(v.cash_cents)
               from reports.vehicle_days(:'owner_a', :'a', :'d', 3) v group by v.day order by v.day) x),
          (select string_agg(x::text, ',') from (
               select f.day, f.trips, f.km_m, f.expected_cents, f.taken_cents, f.cash_cents
               from reports.fleet_days(:'owner_a', :'a', :'d', 3) f order by f.day) x),
          'the fleet''s days are the sums of its vehicle days');
select is((select string_agg(distinct v.plate, ',') from reports.vehicle_days(:'owner_a', :'a', :'d'::date - 2, 1) v),
          'KDA 001A,KDA 002A', 'a sold vehicle drops out of a range it did not drive in');
select is((select string_agg(distinct v.plate, ',') from reports.vehicle_days(:'owner_a', :'a', :'d', 1, null, 2) v),
          'KDA 001A,KDA 002A', 'p_limit counts vehicles');
select is((select string_agg(distinct v.plate, ',') from reports.vehicle_days(:'owner_a', :'a', :'d', 1, 'KDA 002A', 2) v),
          'KDA 003A', 'and the next page starts after the last plate');
select is((select count(*)::integer from reports.vehicle_days(:'owner_a', :'a', :'d', 3, null, 1)), 3,
          'a vehicle has a row for every day of the range, idle ones too');

select is((select count(*)::integer from payments.hesabu(:'owner_a', :'a', :'d') h
           join reports.vehicle_days(:'owner_a', :'a', :'d', 1) v on v.vehicle_id = h.vehicle_id
           where (h.trips, h.expected_cents, h.mpesa_cents, h.cash_cents)
                 = (v.trips, v.expected_cents, v.taken_cents, v.cash_cents)),
          3, 'the reports and hesabu agree for every vehicle that day, the sold one that drove included');
select set_config('app.tenant_id', :'a', true);
select is((select string_agg(k.vehicle_id || '/' || k.operating_day || '/' || k.mpesa_cents, ','
                             order by k.vehicle_id, k.operating_day)
           from payments.vehicle_day_takings(:'a', :'d'::date - 2, :'d') k where k.mpesa_cents > 0),
          (select string_agg(y.vehicle_id || '/' || y.day || '/' || y.m, ',' order by y.vehicle_id, y.day)
           from (select x.vehicle_id, x.day, sum(x.amount)::bigint as m
                 from (select t.vehicle_id, t.operating_day as day, p.amount_cents as amount
                       from trips.trips t
                       join payments.payments p on p.trip_id = t.id and p.state in ('matched', 'assigned')
                       where t.tenant_id = :'a' and t.operating_day between :'d'::date - 2 and :'d'
                       union all
                       select p.vehicle_id, p.operating_day, p.amount_cents
                       from payments.payments p
                       where p.tenant_id = :'a' and p.operating_day between :'d'::date - 2 and :'d'
                         and p.vehicle_id is not null and p.state in ('pending', 'unmatched')) x
                 group by x.vehicle_id, x.day) y),
          'the takings read from the trips'' totals equal the payments themselves');

select is((select f from reports.fleet_days(:'scoped_a', :'a', :'d', 1) f),
          (:'d', 1, 1, 15000, 'odometer', 10000, 12000, 2000, 800, 12000)::reports.fleet_day_t,
          'a scoped manager''s fleet is their plates only');
select is((select string_agg(distinct v.plate, ',') from reports.vehicle_days(:'scoped_a', :'a', :'d', 3) v),
          'KDA 001A', 'and so are their vehicle days');
select is((select string_agg(e.plate, ',') from reports.export_rows(:'scoped_a', :'a', :'d', 1) e),
          'KDA 001A,KDA 001A', 'and their export');

select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'another tenant''s owner is refused the fleet days');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 1)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'the vehicle days');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'and the export');
select is((select f from reports.fleet_days(:'owner_b', :'b', :'d', 1) f),
          (:'d', 1, 1, 50000, 'gps', 99000, 99000, 0, 1980, 50000)::reports.fleet_day_t,
          'tenant B sees its own day and nothing of A''s');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'viewer' and perm = 'payments_view';
select is((select f from reports.fleet_days(:'viewer_a', :'a', :'d', 1) f),
          (:'d', 3, 3, 28000, 'mixed', null, null, null, null, 25000)::reports.fleet_day_t,
          'without payments_view the money columns are null and the rest unchanged');
select is((select v from reports.vehicle_days(:'viewer_a', :'a', :'d', 1) v where v.vehicle_id = :'v1'),
          (:'v1', 'KDA 001A', :'d', 1, 15000, 'odometer', null, null, null, null)::reports.vehicle_day_t,
          'in the vehicle days too');
select is((select count(*) filter (where e.expected_cents is null and e.taken_cents is null and e.payments is null)
                  || '/' || count(*)
           from reports.export_rows(:'viewer_a', :'a', :'d', 1) e),
          '4/4', 'and in the export');

insert into tenancy.support_grants(tenant_id, granted_by, until) values (:'a', :'owner_a', now() + interval '1 hour');
select is((select f from reports.fleet_days(:'support', :'a', :'d', 1) f),
          (:'d', 3, 3, 28000, 'mixed', 18000, 21000, 2000, 750, 25000)::reports.fleet_day_t,
          'support under a grant reads the reports with money, as its row in the matrix says');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'support', :'a', :'d'),
                       'RD403', 'permission_denied', 'but may not export');
delete from identity.permission_matrix where kind = 'owner_user' and role = 'viewer' and perm = 'export';
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'viewer_a', :'a', :'d'),
                       'RD403', 'permission_denied', 'nor may a member without export');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select is((select f from reports.fleet_days(:'owner_a', :'a', :'d', 1) f),
          (:'d', 3, 3, 28000, 'mixed', null, null, null, null, 25000)::reports.fleet_day_t,
          'without the payments feature the owner''s money columns are null');
select is((select count(*) filter (where e.expected_cents is null and e.taken_cents is null and e.payments is null)
                  || '/' || count(*)
           from reports.export_rows(:'owner_a', :'a', :'d', 1) e),
          '4/4', 'in the export too');
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'reports' $$;
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                       'RD403', 'feature_off', 'without reports the fleet days are refused');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                       'RD403', 'feature_off', 'and the vehicle days');
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'membership is checked first, so a stranger learns nothing of the package');
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'reports_csv' $$;
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                       'RD403', 'feature_off', 'without reports_csv the export is refused');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1)', :'owner_b', :'a', :'d'),
                       'RD403', 'not_a_member', 'nor of the export''s');
select lives_ok(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_a', :'a', :'d'),
                'while the reads stay open');
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;

select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 3661)', :'owner_a', :'a', :'d'),
                       'RD400', 'range_invalid', 'more than ten years is refused');
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 0)', :'owner_a', :'a', :'d'),
                       'RD400', 'range_invalid', 'a range that ends before it starts is refused');
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, null)', :'owner_a', :'a', :'d'),
                       'RD400', 'range_invalid', 'a null length is refused');
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_a', :'a', :'today'::date + 1),
                       'RD400', 'range_invalid', 'a range ending after today is refused');
select tap.throws_hint(format('select * from reports.fleet_days(%L, %L, %L, 1)', :'owner_a', :'a', '-infinity'),
                       'RD400', 'range_invalid', 'a range ending at minus infinity is refused, never an endless series');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 31)', :'owner_a', :'a', '-infinity'),
                       'RD400', 'range_invalid', 'by the vehicle days too, which run the same series');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 3661, null, 1)', :'owner_a', :'a', :'d'),
                       'RD400', 'range_invalid', 'by the vehicle days too');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 3661)', :'owner_a', :'a', :'d'),
                       'RD400', 'range_invalid', 'and by the export');
select is((select string_agg(f.day::text, ',') from reports.fleet_days(:'owner_a', :'a') f), :'today',
          'by default the report is today');
select is((select count(*)::integer from reports.fleet_days(:'owner_a', :'a', null, 400)), 400,
          'and more than a year is allowed');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 32, null, 200)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'a vehicle page over 6200 rows is refused');
select lives_ok(format('select * from reports.vehicle_days(%L, %L, %L, 31, null, 200)', :'owner_a', :'a', :'d'),
                    'and one of 6200 is allowed');
select lives_ok(format('select * from reports.vehicle_days(%L, %L, %L, 3660, null, 1)', :'owner_a', :'a', :'d'),
                    'so is one vehicle over the longest range');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 1, null, 0)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'a vehicle page of 0 is refused');
select tap.throws_hint(format('select * from reports.vehicle_days(%L, %L, %L, 1, null, 201)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'and of 201');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1, null, null, 1001)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'an export page of 1001 is refused');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1, null, null, null)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'and a null one');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1, now(), null)', :'owner_a', :'a', :'d'),
                       'RD400', 'cursor_invalid', 'a cursor with a time and no trip is refused');
select tap.throws_hint(format('select * from reports.export_rows(%L, %L, %L, 1, null, %L)', :'owner_a', :'a', :'d', :'t1'),
                       'RD400', 'cursor_invalid', 'and one with a trip and no time');

select is((select array_agg(e.trip_id) from reports.export_rows(:'owner_a', :'a', :'d', 1) e),
          array[:'t3', :'t1', :'t2', :'t4']::uuid[],
          'the export is the trips started in the day''s bounds, 03:00 in and 02:59 out, by start');
select is((select (e.day, e.plate, e.expected_cents, e.taken_cents, e.payments)::text
           from reports.export_rows(:'owner_a', :'a', :'d', 1) e where e.trip_id = :'t1'),
          (:'d'::date, 'KDA 001A', 10000, 12000, 2)::text, 'a row carries the trip''s money and its payment count');

select count(*) as audits_before from audit.log where what = 'reports.export' and actor = :'owner_a' \gset
select is(pg_temp.export_all(:'owner_a', :'a', :'d', 2, 2), array[:'t0', :'t3', :'t1', :'t2', :'t4']::uuid[],
          'pages of 2 return each trip once, in order');
select is((select count(*) from audit.log where what = 'reports.export' and actor = :'owner_a') - :audits_before,
          3::bigint, 'every page is audited');
select is((select meta - 'after_started' from audit.log where what = 'reports.export' and actor = :'owner_a'
           order by id desc limit 1),
          jsonb_build_object('from', :'d'::date - 1, 'to', :'d'::date, 'after_trip', :'t2', 'limit', 2, 'rows', 1),
          'with the range, the cursor, the limit and the rows returned');
select is((select count(*)::integer
           from reports.export_rows(:'owner_a', :'a', :'d', 1, now(), gen_random_uuid())), 0,
          'a made-up cursor past the range returns nothing');
select is((select (meta->>'rows')::integer from audit.log where what = 'reports.export' and actor = :'owner_a'
           order by id desc limit 1), 0, 'and is audited all the same');

select tap.mk_user('staff', 'finance') as finance \gset
select id as p7 from payments.payments where trip_id = :'t1' and amount_cents = 7000 \gset
select payments.mark_reversed(:'finance', :'p7', 'Safaricom reversal R7');
select is((select f.taken_cents from reports.fleet_days(:'owner_a', :'a', :'d', 1) f), 14000::bigint,
          'a matched payment marked reversed lowers the fleet day''s takings by its amount');
select is((select h.mpesa_cents from payments.hesabu(:'owner_a', :'a', :'d') h where h.vehicle_id = :'v1'), 5000::bigint,
          'and hesabu''s, through the same trip total');

select is((select string_agg(coalesce(reports.cents_per_km(v.taken, v.km)::text, 'null'), ',' order by v.n)
           from (values (1, 0, 1000), (2, 1000, 999), (3, 1000, 1000), (4, 1, 2000), (5, 3, 2000), (6, 5, 2000),
                        (7, 1, 3000), (8, 2, 3000), (9, 12345, 6789), (10, null, 5000), (11, 5000, null),
                        (12, 21000, 28000)) v(n, taken, km)),
          '0,null,1000,1,2,3,0,1,1818,null,null,750',
          'cents_per_km: round(taken * 1000 / km_m) half up, null under 1 km or on a null input');
