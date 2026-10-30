-- identity.security_alert_recipients: active staff among the named users, the active supers when none are named,
-- by user id; disabled, unknown and non-staff ids dropped; an empty list tells nobody; only the worker may call it.
select plan(10);

select tap.mk_user('staff', 'super') as super1 \gset
select tap.mk_user('staff', 'super') as super2 \gset
select tap.mk_user('staff', 'super') as gone \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('owner_user') as owner \gset
update identity.users set phone = '+254799900001' where id = :'super1';
update identity.users set phone = '+254799900003' where id = :'ops';
update identity.users set status = 'disabled' where id in (:'gone', :'finance');

select set_has(
    'select user_id from identity.security_alert_recipients()',
    format('values (%L::uuid), (%L::uuid)', :'super1', :'super2'),
    'with no users named, every active super is told');
select is(
    (select count(*)::int from identity.security_alert_recipients() r
     join identity.users u on u.id = r.user_id
     where not (u.kind = 'staff' and u.status = 'active' and u.staff_role = 'super')),
    0, 'and nobody else: not ops, not a disabled super');
select is(
    (select array_agg(r.user_id order by r.n) from identity.security_alert_recipients() with ordinality r(user_id, phone, n)),
    (select array_agg(r.user_id order by r.user_id) from identity.security_alert_recipients() r),
    'the supers come by user id');
select results_eq(
    format('select user_id, phone from identity.security_alert_recipients(array[%L, %L, %L, %L, %L, %L, %L]::uuid[])',
           :'ops', :'finance', :'owner', '00000000-0000-4000-8000-0000000000ff', :'super1', :'gone', :'ops'),
    format('select * from (values (%L::uuid, %L::text), (%L::uuid, %L::text)) v(user_id, phone) order by user_id',
           :'ops', '+254799900003', :'super1', '+254799900001'),
    'named users: only the active staff, once each, by user id, with their phones');
select is(
    (select phone from identity.security_alert_recipients(array[:'super2']::uuid[])),
    null, 'a staff member with no phone is returned with a null phone');
select is_empty('select * from identity.security_alert_recipients(array[]::uuid[])',
    'an empty list tells nobody; it never widens to the supers');
select is_empty(format('select * from identity.security_alert_recipients(array[%L, %L]::uuid[])', :'gone', :'finance'),
    'disabled staff are never told, even when named');
select ok(has_function_privilege('rada_worker', 'identity.security_alert_recipients(uuid[])', 'execute'),
    'the worker may call it');
select ok(not has_function_privilege('rada_api', 'identity.security_alert_recipients(uuid[])', 'execute'),
    'the API may not');
select ok(not has_function_privilege('rada_listener', 'identity.security_alert_recipients(uuid[])', 'execute'),
    'nor the listener');

select * from finish();
