-- Delivery reports (DB-20): the provider's id kept on a sent notification, every report kept by that id in either
-- order, the state rules, the grammar refusals, the table's own constraints, who may call what, the delivery
-- columns in notifications_list, and the prune.
select plan(39);

select tap.mk_tenant('Delivery A') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_member(:'a', :'owner', 'owner');
update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
delete from alerts.tenant_days;

select notification_id as n1 from alerts.notification_enqueue(:'a', :'owner', 'test.d', '{}', 'd1') \gset
select notification_id as n2 from alerts.notification_enqueue(:'a', :'owner', 'test.d', '{}', 'd2') \gset
select notification_id as n3 from alerts.notification_enqueue(:'a', :'owner', 'test.d', '{}', 'd3') \gset
set role rada_worker;
select count(*) as claimed from alerts.notification_claim_batch('w1', 50, 120) \gset
reset role;
select notification_id as n4 from alerts.notification_enqueue(:'a', :'owner', 'test.d', '{}', 'd4') \gset
select claim_seq as c1 from alerts.notifications where id = :'n1' \gset
select claim_seq as c2 from alerts.notifications where id = :'n2' \gset
select claim_seq as c3 from alerts.notifications where id = :'n3' \gset
select is(:'claimed'::integer, 3, 'three notices are claimed');

set role rada_worker;
select alerts.notification_begin_send(:'n1', :'c1');
select alerts.notification_begin_send(:'n2', :'c2');
select alerts.notification_begin_send(:'n3', :'c3');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, %L)', :'n1', :'c1', 'sent',
                              'africastalking'), 'RD400', 'provider_ref_invalid', 'a provider without its ref is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, null, %L)', :'n1', :'c1', 'sent',
                              'ATXid_1'), 'RD400', 'provider_ref_invalid', 'a ref without its provider is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, %L, %L)', :'n1', :'c1', 'retry',
                              'africastalking', 'ATXid_1'), 'RD400', 'provider_ref_invalid',
                       'a ref with any outcome but sent is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, %L, %L)', :'n1', :'c1', 'sent',
                              'africastalking', 'ATXid 1'), 'RD400', 'provider_ref_invalid',
                       'a ref outside the adapters'' grammar is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, %L, %L)', :'n1', :'c1', 'sent',
                              'AfricasTalking', 'ATXid_1'), 'RD400', 'provider_ref_invalid',
                       'a provider outside the grammar is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, null, %L, %L)', :'n1', :'c1', 'sent',
                              'africastalking', repeat('a', 101)), 'RD400', 'provider_ref_invalid',
                       'a ref over 100 characters is refused');
select throws_ok($$select * from alerts.delivery_report_record('africastalking', 'ATXid_1', 'delivered')$$, '42501',
                 null, 'the worker cannot record a report');
reset role;

set role rada_api;
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'unknown')),
          '(recorded,)', 'the API keeps a report that beats its mark, with no notification yet');
reset role;

set role rada_worker;
select is(alerts.notification_mark(:'n1', :'c1', 'sent', null, null, 'africastalking', 'ATXid_1'), 'sent',
          'the sender marks it sent with the provider''s id');
select is(alerts.notification_mark(:'n1', :'c1', 'sent', null, null, 'africastalking', 'ATXid_other'), 'sent',
          'a repeated mark gets the status back, whatever ref it carries');
reset role;
select is((select row(provider, provider_ref, last_error)::text from alerts.notifications where id = :'n1'),
          '(africastalking,ATXid_1,)', 'and changes nothing: the row keeps the first ref');

select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'failed', 'blacklisted')),
          format('(recorded,%s)', :'n1'), 'the report that came first now finds its notification; unknown becomes failed');
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'failed', 'user_inactive')),
          format('(repeat,%s)', :'n1'), 'the same state again is a repeat');
select is((select row(state, failure_reason, reports)::text from alerts.delivery_reports where provider_ref = 'ATXid_1'),
          '(failed,blacklisted,3)', 'which keeps the first reason and counts every report');
select is((select row(delivery, delivery_reason, delivery_at = now())::text
           from alerts.notifications_list(:'owner', :'a') where id = :'n1'),
          '(failed,blacklisted,t)', 'the owner''s list shows the failure and its reason');
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'unknown')),
          format('(ignored,%s)', :'n1'), 'unknown never replaces failed');
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'delivered')),
          format('(recorded,%s)', :'n1'), 'failed becomes delivered, a delivery being proof');
select is((select row(state, failure_reason, reports)::text from alerts.delivery_reports where provider_ref = 'ATXid_1'),
          '(delivered,,5)', 'with the failure reason cleared');
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'failed', 'blacklisted')),
          format('(ignored,%s)', :'n1'), 'delivered is final');
select is((select row(result, notification_id)::text
           from alerts.delivery_report_record('africastalking', 'ATXid_1', 'delivered')),
          format('(repeat,%s)', :'n1'), 'and delivered again is a repeat');
select is((select status from alerts.notifications where id = :'n1'), 'sent',
          'no report changes the notification''s status');

set role rada_worker;
select is(alerts.notification_mark(:'n2', :'c2', 'sent', null, null, 'africastalking', 'ATXid_1'), 'sent',
          'a second notification given a ref another holds is still sent');
select alerts.notification_mark(:'n3', :'c3', 'sent', null, null, 'fake', 'ATXid_1');
reset role;
select is((select row(status, provider, provider_ref, last_error)::text from alerts.notifications where id = :'n2'),
          '(sent,,,provider_ref_taken)', 'with no ref and the provider''s fault named');
select is((select row(provider, provider_ref)::text from alerts.notifications where id = :'n3'), '(fake,ATXid_1)',
          'the same id from another provider is another message');
select is((select row(delivery, delivery_reason, delivery_at)::text
           from alerts.notifications_list(:'owner', :'a') where id = :'n2'),
          '(,,)', 'a notification no report names shows no delivery');

select tap.throws_hint($$select * from alerts.delivery_report_record('Africa', 'ATXid_2', 'delivered')$$, 'RD400',
                       'report_invalid', 'a report from a provider outside the grammar is refused');
select tap.throws_hint($$select * from alerts.delivery_report_record('africastalking', 'ATXid 2', 'delivered')$$, 'RD400',
                       'report_invalid', 'a report with a ref outside the grammar is refused');
select tap.throws_hint($$select * from alerts.delivery_report_record('africastalking', null, 'delivered')$$, 'RD400',
                       'report_invalid', 'a report with no ref is refused');
select tap.throws_hint($$select * from alerts.delivery_report_record('africastalking', 'ATXid_2', 'Success')$$, 'RD400',
                       'report_invalid', 'a state outside the vocabulary is refused');
select tap.throws_hint($$select * from alerts.delivery_report_record('africastalking', 'ATXid_2', 'delivered', 'blacklisted')$$,
                       'RD400', 'report_invalid', 'a reason with a state other than failed is refused');
select tap.throws_hint($$select * from alerts.delivery_report_record('africastalking', 'ATXid_2', 'failed', 'User In BlackList')$$,
                       'RD400', 'report_invalid', 'provider prose as a reason is refused');

select throws_ok(format('update alerts.notifications set provider = %L, provider_ref = %L where id = %s', 'fake', 'q1',
                        :'n4'), '23514', null, 'the table refuses a ref on a notification that was not sent');
select throws_ok(format('update alerts.notifications set provider_ref = null where id = %s', :'n3'), '23514', null,
                 'and a provider without its ref');
select throws_ok(format('update alerts.notifications set provider = %L, provider_ref = %L where id = %s',
                        'africastalking', 'ATXid_1', :'n2'), '23505', null, 'and a second notification with one ref');
select throws_ok($$insert into alerts.delivery_reports(provider, provider_ref, state, failure_reason)
                   values ('fake', 'r9', 'delivered', 'blacklisted')$$, '23514', null,
                 'and a stored report with a reason but no failure');

select result as otp from alerts.delivery_report_record('africastalking', 'ATXid_otp', 'delivered') \gset
insert into alerts.delivery_reports(provider, provider_ref, state) values ('africastalking', 'ATXid_otp2', 'delivered');
update alerts.delivery_reports set last_at = now() - interval '8 days';
select is((select row(notifications, reservations, reports)::text from alerts.job_prune('90 days', 1)), '(0,0,1)',
          'the prune drops a report no notification holds after 7 days, at most the limit per call');
select is((select row(notifications, reservations, reports)::text from alerts.job_prune()), '(0,0,1)',
          'the other on the next call, and it keeps one a notification holds');
update alerts.notifications set updated_at = now() - interval '100 days' where id = :'n1';
select is((select row(notifications, reservations, reports)::text from alerts.job_prune()), '(1,0,1)',
          'which goes in the same call as its notification');

select * from finish();
