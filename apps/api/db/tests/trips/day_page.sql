-- trips.list_for_day as pages: newest first by started_at then id, a trip-id cursor that pages without a repeat or
-- a gap across a tie, a cursor the call would not list giving no rows, and the limit refused outside 1..500.
select plan(14);

select tap.mk_tenant('Day page A') as a \gset
select tap.mk_tenant('Day page B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDP 001P']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDP 001P', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDP 002P', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDP 003P', null)).id as vb \gset
select date '2026-10-20' as d \gset
select timestamptz '2026-10-20 12:00+03' as noon \gset

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day)
select :'a', v, 'done', :'noon'::timestamptz + h * interval '1 hour', :'noon'::timestamptz + h * interval '1 hour'
       + interval '30 minutes', 'arrived', :'d'
from (values (:'v1'::uuid, 0), (:'v1'::uuid, 1), (:'v1'::uuid, 2), (:'v2'::uuid, 2), (:'v2'::uuid, 4)) x(v, h);
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day)
values (:'a', :'v1', 'done', '2026-10-21 12:00+03', '2026-10-21 12:30+03', 'arrived', date '2026-10-21')
returning id as other_day \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day)
values (:'b', :'vb', 'done', :'noon', :'noon'::timestamptz + interval '30 minutes', 'arrived', :'d')
returning id as other_tenant \gset
select id as v2_trip from trips.trips where vehicle_id = :'v2' and started_at = :'noon'::timestamptz + interval '4 hours' \gset

create temp table expected as
    select t.id, t.vehicle_id, row_number() over (order by t.started_at desc, t.id desc) as n
    from trips.trips t where t.tenant_id = :'a' and t.operating_day = :'d';
create function pg_temp.ids(p_actor uuid, p_vehicle uuid, p_before uuid, p_limit integer) returns text
language sql as $$
    select string_agg(l.id::text, ' ' order by l.started_at desc, l.id desc)
    from trips.list_for_day(p_actor, (select tenant_id from tenancy.memberships where user_id = p_actor limit 1),
                            date '2026-10-20', p_vehicle, p_before, p_limit) l
$$;
create function pg_temp.want(p_from integer, p_to integer, p_vehicle uuid default null) returns text
language sql as $$
    select string_agg(e.id::text, ' ' order by e.n)
    from (select id, row_number() over (order by n) as n from expected
          where p_vehicle is null or vehicle_id = p_vehicle) e
    where e.n between p_from and p_to
$$;

select is(pg_temp.ids(:'owner_a', null, null, null), pg_temp.want(1, 5),
          'no limit is the whole day, newest first, ties by id');
select is((select count(*)::integer from expected e1 join expected e2 on e1.n = e2.n - 1
           join trips.trips t1 on t1.id = e1.id join trips.trips t2 on t2.id = e2.id
           where t1.started_at = t2.started_at), 1, 'the fixture holds one tie, two vehicles starting together');
select is(pg_temp.ids(:'owner_a', null, null, 2), pg_temp.want(1, 2), 'the first page of two');
select is(pg_temp.ids(:'owner_a', null, (select id from expected where n = 2), 2), pg_temp.want(3, 4),
          'the cursor continues past the tie with no repeat and no gap');
select is(pg_temp.ids(:'owner_a', null, (select id from expected where n = 4), 2), pg_temp.want(5, 5),
          'and the last page is short');
select is(pg_temp.ids(:'owner_a', :'v1', (select id from expected where vehicle_id = :'v1' order by n limit 1), 1),
          pg_temp.want(2, 2, :'v1'), 'a vehicle filter pages within that vehicle');

select is(pg_temp.ids(:'owner_a', null, :'other_day', 2), null, 'a cursor from another day gives no rows');
select is(pg_temp.ids(:'owner_a', null, :'other_tenant', 2), null, 'nor one of another tenant');
select is(pg_temp.ids(:'owner_a', :'v1', :'v2_trip', 2), null, 'nor one outside the vehicle filter');
select is(pg_temp.ids(:'member_a', null, :'v2_trip', 2), null, 'nor one outside the member''s scope');
select is(pg_temp.ids(:'owner_a', null, gen_random_uuid(), 2), null, 'nor an unknown id');
select is(pg_temp.ids(:'member_a', null, null, null), pg_temp.want(1, 3, :'v1'),
          'a scoped member pages only their plate');

select tap.throws_hint(format('select * from trips.list_for_day(%L, %L, %L, null, null, 0)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint(format('select * from trips.list_for_day(%L, %L, %L, null, null, 501)', :'owner_a', :'a', :'d'),
                       'RD400', 'limit_invalid', 'a limit over 500 is refused');

select * from finish();
