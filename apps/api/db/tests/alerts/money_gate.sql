-- The money property gate on the alert reads (Q11), as on the trip reads: a no_payment or low_payment alert is
-- listed, got, acknowledged or resolved only by a member with payments_view whose package has payments. Without
-- either, the list leaves them out (a filter on such a kind gives an empty page, not a refusal) and the alert's id
-- answers alert_not_found, the same as an alert that does not exist. Every other kind is unaffected.
select plan(15);

select tap.mk_tenant('Alert money') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as viewer \gset
select tap.mk_user('owner_user') as conductor \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'viewer', 'viewer');
select tap.mk_member(:'a', :'conductor', 'member', array['KDM 001M']);
select (fleet.vehicle_create(:'owner', :'a', 'KDM 001M', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDM 002M', null)).id as v2 \gset
select alert_id as x1 from alerts.raise_alert(:'a', 'no_payment', 'warning', 'm1', 'KDM 001M: no M-Pesa', '', :'v1') \gset
select alert_id as x2 from alerts.raise_alert(:'a', 'low_payment', 'info', 'm2', 'KDM 002M: low M-Pesa', '', :'v2') \gset
select alert_id as x3 from alerts.raise_alert(:'a', 'billing.overdue', 'info', 'm3', 'Invoice overdue', '') \gset
select alert_id as x4 from alerts.raise_alert(:'a', 'device.offline', 'warning', 'm4', 'KDM 001M: offline', '', :'v1') \gset

create function pg_temp.kinds(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns text
language sql as $$
    select coalesce(string_agg(l.kind, ',' order by l.kind), '')
    from alerts.list_for_tenant(p_actor, p_tenant, p_filter) l
$$;

select is(pg_temp.kinds(:'owner', :'a'), 'billing.overdue,device.offline,low_payment,no_payment',
          'an owner on a package with payments lists the money alerts with the rest');
select is(pg_temp.kinds(:'viewer', :'a'), 'billing.overdue,device.offline,low_payment,no_payment',
          'so does a viewer who holds payments_view');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'viewer' and perm = 'payments_view';
select is(pg_temp.kinds(:'viewer', :'a'), 'billing.overdue,device.offline',
          'without payments_view the list leaves out no_payment and low_payment');
select is(pg_temp.kinds(:'viewer', :'a', '{"kind": "no_payment"}'), '',
          'and a filter on a money kind gives an empty page, not a refusal');
select tap.throws_hint(format('select alerts.alert_get(%L, %L, %L)', :'viewer', :'a', :'x1'), 'RD404',
                       'alert_not_found', 'a no_payment alert is not found by id');
select tap.throws_hint(format('select alerts.alert_get(%L, %L, %L)', :'viewer', :'a', :'x2'), 'RD404',
                       'alert_not_found', 'nor is a low_payment one');
select is((select kind from alerts.alert_get(:'viewer', :'a', :'x4')), 'device.offline',
          'while any other kind is got as before');
select is(pg_temp.kinds(:'owner', :'a'), 'billing.overdue,device.offline,low_payment,no_payment',
          'the owner, whose role still holds payments_view, is unaffected');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'member' and perm = 'payments_view';
select is(pg_temp.kinds(:'conductor', :'a'), 'device.offline',
          'a scoped member without payments_view lists only the other alerts on their plate');
select tap.throws_hint(format('select alerts.acknowledge(%L, %L, %L)', :'conductor', :'a', :'x1'), 'RD404',
                       'alert_not_found', 'and cannot acknowledge a money alert on it, which is not found');
select is((select status from alerts.acknowledge(:'conductor', :'a', :'x4')), 'acknowledged',
          'but acknowledges any other alert on the plate');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select is(pg_temp.kinds(:'owner', :'a'), 'billing.overdue,device.offline',
          'a package without payments hides the owner''s money alerts too');
select tap.throws_hint(format('select alerts.resolve(%L, %L, %L)', :'owner', :'a', :'x1'), 'RD404',
                       'alert_not_found', 'and the owner cannot resolve one');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$
    select case when p_feature = 'payments' then null else true end
$$;
select is(pg_temp.kinds(:'owner', :'a'), 'billing.overdue,device.offline',
          'an unknown payments answer fails closed');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;
select is((select kind from alerts.alert_get(:'owner', :'a', :'x1')), 'no_payment',
          'with payments back the money alert answers again');

select * from finish();
