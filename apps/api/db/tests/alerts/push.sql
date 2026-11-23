-- Push beside SMS: notify_members queues a push row only for a member with a live token on a phone that still holds
-- a live mobile session, the claim sends it to that token or fails it no_push_token when the session ended while it
-- waited, push takes no SMS cap slot, and Expo receipts are fetched once, kept as delivery reports and disable a
-- token Expo forgot unless the app set it since. Each way a session ends is in push_session_end.sql.
select plan(26);

select tap.mk_tenant('Push A') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as manager \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'manager', 'manager');
update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
delete from alerts.tenant_days;
select 'ExponentPushToken[' || md5('push-a') || ']' as t1 \gset
select gen_random_uuid() as d1 \gset
select gen_random_uuid()::text as tk1 \gset
select gen_random_uuid()::text as tk2 \gset
select session_id as w1 from identity.session_create(:'owner', 'web', tap.hash('at-w1'), tap.hash('rt-w1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.pin_device_register(:'owner', :'w1', :'d1', tap.hash('ds-1'), 'owner phone', 'android');
select session_id as m1 from identity.session_create(:'owner', 'mobile', tap.hash('at-m1'), tap.hash('rt-m1'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d1', false, '1.2.3.4', 'tap-ua') \gset
set role rada_api;
select identity.push_token_set(:'owner', :'m1', :'t1');
reset role;

select is(alerts.notify_members(:'a', null, 'vehicles_edit', 'test.p', '{}', 'p1'), 3,
          'two SMS and one push: only the owner holds a token');
select is((select string_agg(channel, ' ' order by channel) from alerts.notifications where user_id = :'owner'),
          'push sms', 'the owner''s push row sits beside the SMS');
set role rada_worker;
select is((select string_agg(channel || ':' || (destination = :'t1')::text, ' ' order by channel, user_id = :'owner')
           from alerts.notification_claim_batch('w1', 50, 120)),
          'push:true sms:false sms:false', 'the claim sends the push row to the token, the SMS rows to phones');
reset role;
select is((select push_device_id from alerts.notifications where channel = 'push' and dedupe_key = 'p1'), :'d1'::uuid,
          'the push row keeps the device it went to');
select is((select sms_count::integer from alerts.tenant_days where tenant_id = :'a'), 2, 'push takes no slot of the SMS cap');

select id as n1, claim_seq as c1 from alerts.notifications where channel = 'push' and dedupe_key = 'p1' \gset
set role rada_worker;
select alerts.notification_begin_send(:'n1', :'c1');
select alerts.notification_mark(:'n1', :'c1', 'sent', null, null, 'expo', :'tk1');
reset role;
select is(alerts.notify_members(:'a', null, 'vehicles_edit', 'test.p', '{}', 'p2'), 3, 'a second notice, the same fan-out');
set role rada_worker;
select count(*) from alerts.notification_claim_batch('w1', 50, 120);
reset role;
select id as n2, claim_seq as c2 from alerts.notifications where channel = 'push' and dedupe_key = 'p2' \gset
set role rada_worker;
select alerts.notification_begin_send(:'n2', :'c2');
select alerts.notification_mark(:'n2', :'c2', 'sent', null, null, 'expo', :'tk2');
select is((select count(*)::integer from alerts.push_receipts_due()), 0, 'no receipt is asked for in the first minutes');
reset role;
update alerts.notifications set sent_at = now() - interval '20 minutes' where id = :'n1';
update alerts.notifications set sent_at = now() - interval '30 minutes' where id = :'n2';
update identity.push_tokens set set_at = now() - interval '25 minutes' where device_id = :'d1';

set role rada_worker;
select is((select string_agg(ticket, ',' order by ticket = :'tk1') from alerts.push_receipts_due()),
          :'tk2' || ',' || :'tk1', 'both tickets are due, the older send first');
select is((select ticket from alerts.push_receipts_due(1)), :'tk2', 'the limit takes the oldest');
select tap.throws_hint('select * from alerts.push_receipts_due(0)', 'RD400', 'limit_invalid', 'the limit is 1 to 1000');
select tap.throws_hint(format('select * from alerts.push_receipt_record(%L, %L, %L)', :'tk1', 'delivered',
                              'device_not_registered'), 'RD400', 'report_invalid', 'a reason comes only with failed');
select is((select row(result, notification_id, token_disabled)::text
           from alerts.push_receipt_record(:'tk2', 'failed', 'device_not_registered')),
          format('(recorded,%s,f)', :'n2'), 'a receipt about a token the app set again since disables nothing');
select is((select row(result, notification_id, token_disabled)::text
           from alerts.push_receipt_record(:'tk1', 'failed', 'device_not_registered')),
          format('(recorded,%s,t)', :'n1'), 'device_not_registered disables the device''s token');
select is((select row(result, notification_id, token_disabled)::text
           from alerts.push_receipt_record(:'tk1', 'failed', 'device_not_registered')),
          format('(repeat,%s,f)', :'n1'), 'repeating the receipt changes nothing');
select is((select row(result, notification_id, token_disabled)::text
           from alerts.push_receipt_record(gen_random_uuid()::text, 'delivered')),
          '(recorded,,f)', 'a receipt no notification holds is kept and names none');
select is((select count(*)::integer from alerts.push_receipts_due()), 0, 'a ticket with a report is never asked again');
reset role;
select is((select disabled_reason from identity.push_tokens where device_id = :'d1'), 'device_not_registered',
          'the token is disabled with the reason');
select is((select row(state, failure_reason)::text from alerts.delivery_reports where provider = 'expo' and provider_ref = :'tk1'),
          '(failed,device_not_registered)', 'the receipt is a delivery report of provider expo');
select is((select status from alerts.notifications where id = :'n1'), 'sent', 'and leaves the notification sent');

set role rada_api;
select throws_ok('select * from alerts.push_receipts_due()', '42501', null, 'the API cannot list receipts');
select throws_ok(format('select * from alerts.push_receipt_record(%L, %L)', :'tk1', 'delivered'), '42501', null,
                 'nor record one');
reset role;

select is(alerts.notify_members(:'a', null, 'vehicles_edit', 'test.p', '{}', 'p3'), 2,
          'with the token disabled no push row is queued');
set role rada_worker;
select count(*) from alerts.notification_claim_batch('w1', 50, 120);
reset role;

set role rada_api;
select identity.push_token_set(:'owner', :'m1', :'t1');
reset role;
select is(alerts.notify_members(:'a', null, 'vehicles_edit', 'test.p', '{}', 'p4'), 3,
          'the app set it again, so the push row is queued');
update identity.sessions set revoked_at = now() where id = :'m1';
set role rada_worker;
select is((select count(*)::integer from alerts.notification_claim_batch('w1', 50, 120)), 2,
          'the phone signed out before the claim, so only the SMS rows are claimed');
reset role;
select is((select row(status, last_error)::text from alerts.notifications where channel = 'push' and dedupe_key = 'p4'),
          '(failed,no_push_token)', 'the push row fails no_push_token; the SMS beside it carries the message');
select is(alerts.notify_members(:'a', null, 'vehicles_edit', 'test.p', '{}', 'p5'), 2,
          'with the phone signed out the token is kept but no push row is queued');

select * from finish();
