-- The member-facing alert procedures: list and get with the vehicle scope, paging by (raised_at, id), the
-- acknowledge and resolve transitions with their retries, the notification history, the wrong tenant, the wrong
-- permission and the wrong role.
select plan(33);

select tap.mk_tenant('Api A') as a \gset
select tap.mk_tenant('Api B') as b \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as viewer \gset
select tap.mk_user('owner_user') as conductor \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'viewer', 'viewer');
select tap.mk_member(:'a', :'conductor', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDA 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 001B', null)).id as vb \gset
select alert_id as x1 from alerts.raise_alert(:'a', 'no_payment', 'warning', 'x1', 'KDA 001A: no M-Pesa', '', :'v1') \gset
select alert_id as x2 from alerts.raise_alert(:'a', 'low_payment', 'info', 'x2', 'KDA 002A: low M-Pesa', '', :'v2') \gset
select alert_id as x3 from alerts.raise_alert(:'a', 'billing.overdue', 'info', 'x3', 'Invoice overdue', '') \gset
select alert_id as xb from alerts.raise_alert(:'b', 'no_payment', 'warning', 'xb', 'KDB 001B: no M-Pesa', '', :'vb') \gset
update alerts.alerts set raised_at = now() - interval '3 minutes' where id = :'x1';
update alerts.alerts set raised_at = now() - interval '2 minutes' where id = :'x2';
update alerts.alerts set raised_at = now() - interval '1 minute' where id = :'x3';

set role rada_api;
select is((select string_agg(id::text, ',') from alerts.list_for_tenant(:'owner', :'a')),
          concat_ws(',', :'x3', :'x2', :'x1'), 'an owner lists every alert of the tenant, newest first');
select is((select string_agg(id::text || '/' || plate, ',') from alerts.list_for_tenant(:'conductor', :'a')),
          :'x1' || '/KDA 001A', 'a member scoped to one plate sees that plate''s alerts and no fleet-wide one');
select is((select count(*) from alerts.list_for_tenant(:'viewer', :'a')), 3::bigint, 'fleet_view is enough to list');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L)', :'owner_b', :'a'), 'RD403',
                       'not_a_member', 'another tenant''s owner cannot list');
select is((select string_agg(id::text, ',') from alerts.list_for_tenant(:'owner', :'a', '{"limit": 1}')), :'x3',
          'the first page');
select is((select string_agg(id::text, ',')
           from alerts.list_for_tenant(:'owner', :'a', jsonb_build_object(
               'limit', 1, 'before_at', (select raised_at from alerts.alert_get(:'owner', :'a', :'x3')),
               'before_id', :'x3'))), :'x2', 'the next page starts strictly after the cursor');
select is((select string_agg(id::text, ',')
           from alerts.list_for_tenant(:'owner', :'a', jsonb_build_object('vehicle', :'v2', 'status', 'open',
                                                                           'kind', 'low_payment'))),
          :'x2', 'filters on vehicle, status and kind');
select is((select count(*) from alerts.list_for_tenant(:'owner', :'a',
                                                       jsonb_build_object('since', now() - interval '90 seconds'))),
          1::bigint, 'and on since');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L, %L)', :'owner', :'a', '{"colour": "red"}'),
                       'RD400', 'filter_invalid', 'an unknown key is refused');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L, %L)', :'owner', :'a', '{"limit": 0}'),
                       'RD400', 'filter_invalid', 'a limit of 0 is refused');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L, %L)', :'owner', :'a', '{"before_id": "x"}'),
                       'RD400', 'filter_invalid', 'half a cursor is refused');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L, %L)', :'owner', :'a', '{"vehicle": "KDA 001A"}'),
                       'RD400', 'filter_invalid', 'a vehicle that is not a uuid is refused');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L, %L)', :'owner', :'a', '{"status": 1}'),
                       'RD400', 'filter_invalid', 'a mistyped value is refused');

select is((select plate from alerts.alert_get(:'conductor', :'a', :'x1')), 'KDA 001A',
          'a scoped member gets an alert on their plate, with the plate');
select tap.throws_hint(format('select alerts.alert_get(%L, %L, %L)', :'conductor', :'a', :'x2'), 'RD404',
                       'alert_not_found', 'an alert on another plate is not found for a scoped member');
select tap.throws_hint(format('select alerts.alert_get(%L, %L, %L)', :'conductor', :'a', :'x3'), 'RD404',
                       'alert_not_found', 'nor is a fleet-wide one');
select tap.throws_hint(format('select alerts.alert_get(%L, %L, %L)', :'owner', :'a', :'xb'), 'RD404',
                       'alert_not_found', 'another tenant''s alert is not found, even by id');

select tap.throws_hint(format('select alerts.acknowledge(%L, %L, %L)', :'viewer', :'a', :'x1'), 'RD403',
                       'permission_denied', 'a viewer cannot acknowledge');
select tap.throws_hint(format('select alerts.acknowledge(%L, %L, %L)', :'conductor', :'a', :'x2'), 'RD404',
                       'alert_not_found', 'a scoped member cannot acknowledge outside the scope');
select is((select row(status, acknowledged_by)::text from alerts.acknowledge(:'conductor', :'a', :'x1')),
          format('(acknowledged,%s)', :'conductor'), 'the conductor acknowledges the alert on their plate');
select is((select row(status, acknowledged_by)::text from alerts.acknowledge(:'owner', :'a', :'x1')),
          format('(acknowledged,%s)', :'conductor'), 'acknowledging again returns it unchanged');
select tap.throws_hint(format('select alerts.resolve(%L, %L, %L, %L)', :'owner', :'a', :'x1', repeat('n', 201)),
                       'RD400', 'note_invalid', 'a note over 200 characters is refused');
select is((select row(status, resolved_by, resolution_note)::text
           from alerts.resolve(:'owner', :'a', :'x1', 'driver paid cash')),
          format('(resolved,%s,"driver paid cash")', :'owner'), 'the owner resolves it with a note');
select is((select resolution_note from alerts.resolve(:'owner', :'a', :'x1', 'another note')), 'driver paid cash',
          'resolving again returns it unchanged, keeping the first note');
select tap.throws_hint(format('select alerts.acknowledge(%L, %L, %L)', :'owner', :'a', :'x1'), 'RD409', 'alert_state',
                       'a resolved alert cannot be acknowledged');
select is((select row(status, resolved_by)::text from alerts.resolve(:'owner', :'a', :'x2')),
          format('(resolved,%s)', :'owner'), 'an open alert can be resolved directly');
reset role;
select is((select string_agg(what, ',' order by id) from audit.log where tenant = :'a' and what like 'alerts.%'),
          'alerts.acknowledge,alerts.resolve,alerts.resolve', 'each transition is audited once; the repeats are not');

select count(*) as notified from alerts.notifications n where n.tenant_id = :'a' \gset
set role rada_api;
select is((select count(*) from alerts.notifications_list(:'owner', :'a')), :'notified'::bigint,
          'an unscoped member sees every notification of the tenant');
select is((select string_agg(distinct user_id::text, ',') from alerts.notifications_list(:'conductor', :'a')),
          :'conductor', 'a scoped member sees only their own');
select is((select count(*) from alerts.notifications_list(:'owner', :'a', null, 1,
                                                           (select max(id) from alerts.notifications_list(:'owner', :'a')))),
          1::bigint, 'paged by id');
select tap.throws_hint(format('select * from alerts.notifications_list(%L, %L, null, 0)', :'owner', :'a'), 'RD400',
                       'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint(format('select * from alerts.notifications_list(%L, %L)', :'viewer', :'a'), 'RD403',
                       'permission_denied', 'a viewer cannot read the notification history');
reset role;
set role rada_worker;
select throws_ok(format('select * from alerts.list_for_tenant(%L, %L)', :'owner', :'a'), '42501', null,
                 'the worker cannot call the member procedures');
reset role;

select * from finish();
