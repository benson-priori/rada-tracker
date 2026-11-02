-- The money gate on a money alert's SMS, as on its reads: a no_payment or low_payment alert is queued for, and
-- claimed for, only members whose role holds payments_view as well as alerts_manage. Any other alert, and any notice
-- with no alert, reaches the same members as before. A member who loses payments_view while the row waits is failed
-- recipient_out_of_scope at the claim and never returned. An alert's template is never queued directly, without its alert.
select plan(20);

select tap.mk_tenant('Money SMS') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as mgr \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'mgr', 'manager');
select (fleet.vehicle_create(:'owner', :'a', 'KDM 101M', null)).id as v1 \gset
update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
delete from alerts.tenant_days;

create function pg_temp.who(p_dedupe text, p_owner uuid, p_mgr uuid) returns text
language sql as $$
    select coalesce(string_agg(case n.user_id when p_owner then 'owner' when p_mgr then 'manager' else 'other' end,
                               ',' order by case n.user_id when p_owner then 1 when p_mgr then 2 else 3 end), '')
    from alerts.notifications n where n.dedupe_key = p_dedupe
$$;
create function pg_temp.state(p_dedupe text, p_user uuid) returns text
language sql as $$
    select row(n.status, n.last_error)::text from alerts.notifications n
    where n.dedupe_key = p_dedupe and n.user_id = p_user
$$;

select hasnt_function('alerts', 'recipient_entitled', array['text', 'text[]', 'text', 'text'],
                      'the four-argument recipient_entitled is gone, so no caller skips the money flag');

select is((select notifications from alerts.raise_alert(:'a', 'no_payment', 'warning', 'm-a1', 'KDM 101M: no M-Pesa',
                                                        '', :'v1')), 2,
          'with payments_view on both roles a no_payment alert notifies both members');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'manager' and perm = 'payments_view';
select is((select notifications from alerts.raise_alert(:'a', 'no_payment', 'warning', 'm-b1', 'KDM 101M: no M-Pesa',
                                                        '', :'v1')), 1,
          'without payments_view on the manager role a no_payment alert notifies one member');
select is(pg_temp.who('alert:' || (select id from alerts.alerts where dedupe_key = 'm-b1')::text, :'owner', :'mgr'),
          'owner', 'and that member is the owner, whose role still holds payments_view');
select alert_id as lp from alerts.raise_alert(:'a', 'low_payment', 'info', 'm-b2', 'KDM 101M: low M-Pesa', '', :'v1') \gset
select is(pg_temp.who('alert:' || :'lp', :'owner', :'mgr'), 'owner', 'a low_payment alert is gated the same way');
select alert_id as off from alerts.raise_alert(:'a', 'device.offline', 'warning', 'm-b3', 'KDM 101M: offline', '',
                                               :'v1') \gset
select is(pg_temp.who('alert:' || :'off', :'owner', :'mgr'), 'owner,manager',
          'any other alert still reaches the manager');
select is(alerts.notify_members(:'a', :'v1', 'alerts_manage', 'test.n', '{}', 'plain-b4'), 2,
          'and so does a notice with no alert');
select is(alerts.recipient_entitled('manager', null, 'alerts_manage', null, false), true,
          'recipient_entitled lets a non-money notice through for alerts_manage alone');
select is(alerts.recipient_entitled('manager', null, 'alerts_manage', null, true), false,
          'but not a money notice');
select is(alerts.recipient_entitled('manager', null, 'alerts_manage', null, null), false,
          'and a null money flag is read as money');
select is(alerts.recipient_entitled('owner', null, 'alerts_manage', null, true), true,
          'a role with both permissions is entitled to a money notice');

insert into identity.permission_matrix(kind, role, perm) values ('owner_user', 'manager', 'payments_view');
select alert_id as wait from alerts.raise_alert(:'a', 'no_payment', 'warning', 'm-c1', 'KDM 101M: no M-Pesa', '',
                                                :'v1') \gset
select is(pg_temp.who('alert:' || :'wait', :'owner', :'mgr'), 'owner,manager',
          'with payments_view back the manager is queued a money alert');
delete from identity.permission_matrix where kind = 'owner_user' and role = 'manager' and perm = 'payments_view';
set role rada_worker;
select string_agg(id::text, ',') as batch from alerts.notification_claim_batch('w1', 500) \gset
reset role;
select is(pg_temp.state('alert:' || :'wait', :'mgr'), '(failed,recipient_out_of_scope)',
          'a manager who lost payments_view while the money row waited is failed at the claim');
select ok(not ((select id from alerts.notifications where dedupe_key = 'alert:' || :'wait' and user_id = :'mgr')::text
               = any(string_to_array(:'batch', ','))),
          'and that row is not in the batch the worker gets');
select is(pg_temp.state('alert:' || :'wait', :'owner'), '(claimed,)', 'while the owner''s row is claimed');
select is(pg_temp.state('alert:' || :'off', :'mgr'), '(claimed,)',
          'and the manager''s row of the other alert is claimed in the same batch');
select is(pg_temp.state('plain-b4', :'mgr'), '(claimed,)', 'as is their notice with no alert');

select tap.throws_hint(format('select alerts.notification_enqueue(%L, %L, %L, %L, %L)', :'a', :'mgr', 'alert.no_payment',
                              '{"title": "t", "body": "b"}', 'direct-money'),
                       'RD400', 'template_invalid', 'an alert''s template cannot be queued without its alert');
select is(pg_temp.who('direct-money', :'owner', :'mgr'), '', 'so nothing is queued for anyone');
select tap.throws_hint(format('select alerts.notification_enqueue(%L, %L, %L, %L, %L)', :'a', :'mgr', 'alert.device_offline',
                              '{"title": "t", "body": "b"}', 'direct-other'),
                       'RD400', 'template_invalid', 'nor any other alert''s, money or not');

select * from finish();
