-- How far back each page goes: reports.first_days finds the first day with a trip, with money and with either, keeps a
-- scoped member to their plates and hides the money day from a member who may not see money.
select plan(10);

select tap.mk_tenant('First A') as a \gset
select tap.mk_tenant('First B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'scoped_a', 'manager', array['KDF 002A']);
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_premium(:'a');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDF 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDF 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDF 001B', null)).id as vb \gset
select core.operating_day(now()) as today \gset
select set_config('tap.today', :'today', false);
select set_config('tap.tenant', :'a', false);

create function pg_temp.trip(p_tenant uuid, p_vehicle uuid, p_ago integer) returns void language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, distance_m,
                            expected_cents, operating_day)
    select p_tenant, p_vehicle, 'done', b.at, b.at + interval '40 minutes', 'arrived', 9000, 10000,
           current_setting('tap.today')::date - p_ago
    from (select (core.operating_day_bounds(current_setting('tap.today')::date - p_ago)).start_at
                 + interval '3 hours' as at) b
$$;
create function pg_temp.paid(p_tenant uuid, p_vehicle uuid, p_ago integer) returns void language sql as $$
    insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id,
                                  state)
    select p_tenant, 'F' || substr(md5(random()::text), 1, 12), 'daraja_c2b', 500,
           (core.operating_day_bounds(current_setting('tap.today')::date - p_ago)).start_at + interval '6 hours',
           current_setting('tap.today')::date - p_ago, p_vehicle, 'unmatched'
$$;
create function pg_temp.ago(p_actor uuid) returns text language sql as $$
    select concat_ws(' ', coalesce((current_setting('tap.today')::date - f.trips_from)::text, '-'),
                     coalesce((current_setting('tap.today')::date - f.payments_from)::text, '-'),
                     coalesce((current_setting('tap.today')::date - f.reports_from)::text, '-'))
    from reports.first_days(p_actor, current_setting('tap.tenant')::uuid) f
$$;

select is(pg_temp.ago(:'owner_a'), '- - -', 'a fleet with nothing yet has one row of nulls');
select pg_temp.trip(:'b', :'vb', 90);
select pg_temp.paid(:'b', :'vb', 95);
select is(pg_temp.ago(:'owner_a'), '- - -', 'and another fleet''s history never shows');
select pg_temp.trip(:'a', :'v1', 50);
select pg_temp.trip(:'a', :'v1', 12);
select pg_temp.trip(:'a', :'v2', 30);
select is(pg_temp.ago(:'owner_a'), '50 - 50', 'trips start on their first day, and so do the reports');
select pg_temp.paid(:'a', null, 60);
select pg_temp.paid(:'a', :'v2', 20);
select is(pg_temp.ago(:'owner_a'), '50 60 60', 'money with no vehicle counts for a member who sees the whole fleet');
insert into payments.cash_handins(tenant_id, vehicle_id, operating_day, amount_cents, by_user)
values (:'a', :'v2', :'today'::date - 25, 100, :'owner_a');
select is(pg_temp.ago(:'scoped_a'), '30 25 30', 'a scoped member gets their plates'' own first days, cash included');
insert into trips.odometer_days(tenant_id, vehicle_id, operating_day, km_m, anomalies, decreases, first_at, last_at)
values (:'a', :'v1', :'today'::date - 70, 5000, 0, 0, now() - interval '70 days', now() - interval '70 days');
select is(pg_temp.ago(:'owner_a'), '50 60 70', 'an odometer reading counts for the reports only');
select is(pg_temp.ago(:'scoped_a'), '30 25 30', 'and not for a member who may not see that vehicle');
select is(pg_temp.ago(:'viewer_a'), case when tenancy.member_holds(m, 'payments_view') then '50 60 70' else '50 - 70' end,
          'a viewer''s money day follows their money permission')
from tenancy.assert_member(:'viewer_a', :'a', 'fleet_view') m;
select tap.throws_hint(format('select * from reports.first_days(%L, %L)', :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select is(pg_temp.ago(:'owner_a'), '50 - 70', 'without the payments feature the money day is hidden');

select * from finish();
