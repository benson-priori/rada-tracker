-- The notification life: claim (destination, recipient checks, the tenant cap taken once), the begin_send fence,
-- every mark outcome and its retry safety, the sweep, quiet hours, the tenant cap setter, the quiet hours setter,
-- and the prune. Every error code, the wrong role and the wrong staff permission.
select plan(80);

select tap.mk_tenant('Notify A') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as nophone \gset
select tap.mk_user('owner_user') as leaver \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'nophone', 'manager');
select tap.mk_member(:'a', :'leaver', 'manager');
update identity.users set phone = null, email = 'nophone@tap.invalid' where id = :'nophone';
select tap.phone_of(:'owner') as phone \gset
update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
delete from alerts.tenant_days;

select notification_id as n1 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n1') \gset
select notification_id as n2 from alerts.notification_enqueue(:'a', :'nophone', 'test.n', '{}', 'n2') \gset
select notification_id as n3 from alerts.notification_enqueue(:'a', :'leaver', 'test.n', '{}', 'n3') \gset
select notification_id as n4
from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n4', p_severity => 'critical') \gset
update tenancy.memberships set status = 'removed' where user_id = :'leaver';

set role rada_worker;
select tap.throws_hint('select * from alerts.notification_claim_batch(''bad worker!'')', 'RD400', 'worker_invalid',
                       'a worker name outside the grammar is refused');
select tap.throws_hint('select * from alerts.notification_claim_batch(''w1'', 0)', 'RD400', 'limit_invalid',
                       'a limit of 0 is refused');
select tap.throws_hint('select * from alerts.notification_claim_batch(''w1'', 50, 10)', 'RD400', 'lease_invalid',
                       'a lease under 30 seconds is refused');
select string_agg(id || '/' || idempotency_key || '/' || destination, ',' order by id) as claimed,
       string_agg(claim_token::text, ',' order by id) as tokens
from alerts.notification_claim_batch('w1', 50, 120) \gset
reset role;
select is(:'claimed', format('%s/ntf:%s/%s,%s/ntf:%s/%s', :'n1', :'n1', :'phone', :'n4', :'n4', :'phone'),
          'the claim returns the sendable rows with a stable idempotency key and the phone resolved now');
select is(:'tokens', (select string_agg(claim_seq::text, ',' order by id) from alerts.notifications
                      where id in (:'n1', :'n4')), 'and each row with the token of its claim');
select claim_seq as c1 from alerts.notifications where id = :'n1' \gset
select claim_seq as c4 from alerts.notifications where id = :'n4' \gset
select is((select row(status, last_error, not_before = now() + interval '1 hour')::text from alerts.notifications
           where id = :'n2'), '(parked,no_contact,t)', 'a recipient with no phone is parked for an hour');
select is((select row(status, last_error)::text from alerts.notifications where id = :'n3'),
          '(failed,recipient_inactive)', 'a recipient who left the tenant is failed');
select is((select sms_count from alerts.tenant_days where tenant_id = :'a' and day = core.operating_day(now())), 2,
          'each claimed sms took one slot of the tenant''s day; the parked and failed ones took none');
set role rada_worker;
select is((select count(*) from alerts.notification_claim_batch('w2')), 0::bigint,
          'a second claim finds nothing: claimed rows are held and the parked one waits');

select tap.throws_hint(format('select alerts.notification_begin_send(%s, -1)', :'n1'), 'RD409',
                       'notification_state', 'another claim''s token cannot begin the send');
select tap.throws_hint(format('select alerts.notification_begin_send(999999999, %s)', :'c1'), 'RD404',
                       'notification_not_found', 'an unknown notification is not found');
select lives_ok(format('select alerts.notification_begin_send(%s, %s)', :'n1', :'c1'), 'the claimer begins the send');
select lives_ok(format('select alerts.notification_begin_send(%s, %s)', :'n1', :'c1'), 'and may repeat it');

select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L)', :'n1', :'c1', 'delivered'), 'RD400',
                       'outcome_invalid', 'an unknown outcome is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, %L)', :'n1', :'c1', 'failed', 'Provider said no'),
                       'RD400', 'error_invalid', 'provider prose as an error is refused');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L, null, 0)', :'n1', :'c1', 'retry'), 'RD400',
                       'retry_after_invalid', 'a retry_after of 0 is refused');
select tap.throws_hint(format('select alerts.notification_mark(999999999, %s, %L)', :'c1', 'sent'), 'RD404',
                       'notification_not_found', 'marking an unknown notification is not found');
select tap.throws_hint(format('select alerts.notification_mark(%s, -1, %L)', :'n1', 'sent'), 'RD409',
                       'notification_state', 'another claim''s token cannot mark it');
select is(alerts.notification_mark(:'n1', :'c1', 'sent'), 'sent', 'the claimer marks it sent');
reset role;
select is((select row(attempts, sent_at is not null, lease_until)::text from alerts.notifications where id = :'n1'),
          '(1,t,)', 'sent counts an attempt, stamps sent_at and drops the lease');
set role rada_worker;
select is(alerts.notification_mark(:'n1', :'c1', 'sent'), 'sent', 'a mark retried after a lost connection is safe');
select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L)', :'n1', :'c1', 'failed'), 'RD409',
                       'notification_state', 'a different outcome after the fact is refused');

select tap.throws_hint(format('select alerts.notification_mark(%s, %s, %L)', :'n4', :'c4', 'retry'), 'RD409',
                       'notification_state', 'a send outcome needs begin_send first');
select alerts.notification_begin_send(:'n4', :'c4');
select is(alerts.notification_mark(:'n4', :'c4', 'retry', 'provider_timeout', 30), 'queued',
          'a temporary failure goes back to the queue');
reset role;
select is((select row(attempts, not_before = now() + interval '30 seconds', send_started_at, last_error)::text
           from alerts.notifications where id = :'n4'), '(1,t,,provider_timeout)',
          'after retry_after, with the attempt counted and the fence cleared');
update alerts.notifications set status = 'claimed', claimed_by = 'w1', lease_until = now() + interval '1 minute',
                                send_started_at = now(), attempts = 4 where id = :'n4';
set role rada_worker;
select is(alerts.notification_mark(:'n4', :'c4', 'retry'), 'failed', 'the fifth temporary failure is final');

select notification_id as n5 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n5') \gset
select count(*) from alerts.notification_claim_batch('w1');
reset role;
select claim_seq as c5 from alerts.notifications where id = :'n5' \gset
set role rada_worker;
select is(alerts.notification_mark(:'n5', :'c5', 'parked', 'sms_budget_exceeded'), 'parked',
          'a budget refusal parks the row without begin_send');
reset role;
select is((select row(not_before, attempts, cap_day = core.operating_day(now()))::text from alerts.notifications
           where id = :'n5'), '(,0,t)', 'parked with no retry_after waits for a wake, counting no attempt');
update alerts.notifications set not_before = now() where id = :'n5';
set role rada_worker;
select is((select string_agg(id::text, ',') from alerts.notification_claim_batch('w1')), :'n5',
          'woken, it is claimed again');
reset role;
select claim_seq as c5b from alerts.notifications where id = :'n5' \gset
select is((select sms_count from alerts.tenant_days where tenant_id = :'a' and day = core.operating_day(now())), 3,
          'without taking a second slot');

set role rada_api;
select tap.throws_hint(format('select alerts.tenant_cap_set(%L, %L, 3)', :'owner', :'a'), 'RD403', 'not_staff',
                       'an owner cannot set a tenant cap');
select tap.throws_hint(format('select alerts.tenant_cap_set(%L, %L, 3)', :'finance', :'a'), 'RD403',
                       'permission_denied', 'staff without customers_edit cannot');
select tap.throws_hint(format('select alerts.tenant_cap_set(%L, %L, -1)', :'ops', :'a'), 'RD400', 'cap_invalid',
                       'a negative cap is refused');
select tap.throws_hint(format('select alerts.tenant_cap_set(%L, %L, 3)', :'ops', gen_random_uuid()), 'RD404',
                       'tenant_not_found', 'an unknown tenant is not found');
select lives_ok(format('select alerts.tenant_cap_set(%L, %L, 3)', :'ops', :'a'), 'ops cap the tenant at 3');
reset role;
set role rada_worker;
select notification_id as n6 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n6') \gset
select is((select count(*) from alerts.notification_claim_batch('w1')), 0::bigint, 'over the cap nothing is claimed');
reset role;
select is((select row(status, last_error, not_before = alerts.next_opday_start(now()))::text
           from alerts.notifications where id = :'n6'), '(parked,tenant_cap,t)',
          'the row is parked until the next operating day');
set role rada_api;
select alerts.tenant_cap_set(:'ops', :'a', 10);
reset role;
select ok((select not_before <= now() from alerts.notifications where id = :'n6'), 'raising the cap wakes it');
select is((select meta ->> 'woken' from audit.log where what = 'alerts.tenant_cap_set' order by id desc limit 1), '1',
          'the raise is audited with the rows woken');
set role rada_worker;
select is((select string_agg(id::text, ',') from alerts.notification_claim_batch('w1')), :'n6',
          'and the next claim takes it');
reset role;
select claim_seq as c6a from alerts.notifications where id = :'n6' \gset
select is((select sms_count from alerts.tenant_days where tenant_id = :'a' and day = core.operating_day(now())), 4,
          'with a slot under the new cap');
set role rada_api;
select alerts.tenant_cap_set(:'ops', :'a', null);
reset role;
select is((select count(*) from alerts.tenant_caps where tenant_id = :'a'), 0::bigint, 'null removes the override');
select is((select meta ->> 'new_cap' from audit.log where what = 'alerts.tenant_cap_set' order by id desc limit 1),
          '50', 'and the platform default applies again');

select notification_id as n7 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n7') \gset
update alerts.notifications set lease_until = now() - interval '1 second' where id = :'n6';
update alerts.notifications set send_started_at = now(), lease_until = now() - interval '1 second' where id = :'n5';
update alerts.notifications set expires_at = now() - interval '1 second' where id = :'n7';
set role rada_worker;
select is((select row(requeued, unknown, expired)::text from alerts.job_notifications_sweep()), '(1,1,1)',
          'the sweep requeues one lapsed claim, gives up on one that began sending, and expires one');
reset role;
select is((select row(status, attempts)::text from alerts.notifications where id = :'n6'), '(queued,0)',
          'a lapsed claim that never began sending is queued again, counting no attempt');
select is((select row(status, last_error, attempts)::text from alerts.notifications where id = :'n5'),
          '(unknown,claim_expired,1)', 'one that began sending is unknown and never resent');
select is((select row(status, last_error)::text from alerts.notifications where id = :'n7'), '(expired,expired)',
          'an unsent row past its expiry is expired');
set role rada_worker;
select is(alerts.notification_mark(:'n5', :'c5b', 'sent'), 'sent', 'its claim may still record the true outcome');
select count(*) from alerts.notification_claim_batch('w1');
reset role;
select claim_seq as c6b from alerts.notifications where id = :'n6' \gset
set role rada_worker;
select tap.throws_hint(format('select alerts.notification_begin_send(%s, %s)', :'n6', :'c6a'), 'RD409',
                       'notification_state',
                       'the token of a claim the sweep took back is refused, though the same worker name holds the row again');
reset role;
update alerts.notifications set lease_until = now() - interval '1 second' where id = :'n6';
set role rada_worker;
select tap.throws_hint(format('select alerts.notification_begin_send(%s, %s)', :'n6', :'c6b'), 'RD409',
                       'notification_state', 'a claim whose lease ran out is no longer held');
reset role;

-- A claim that has not begun the send hands the row back.
select notification_id as n10 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n10') \gset
update alerts.notifications set not_before = now() - interval '1 minute' where id = :'n10';
set role rada_worker;
select count(*) from alerts.notification_claim_batch('w1');
reset role;
select claim_seq as c10 from alerts.notifications where id = :'n10' \gset
select sms_count as used from alerts.tenant_days where tenant_id = :'a' and day = core.operating_day(now()) \gset
set role rada_worker;
select tap.throws_hint(format('select alerts.notification_release(%s, -1)', :'n10'), 'RD409',
                       'notification_state', 'another claim''s token cannot release it');
select tap.throws_hint(format('select alerts.notification_release(999999999, %s)', :'c10'), 'RD404',
                       'notification_not_found', 'releasing an unknown notification is not found');
select lives_ok(format('select alerts.notification_release(%s, %s)', :'n10', :'c10'),
                'the claimer releases a row it has not begun to send');
select lives_ok(format('select alerts.notification_release(%s, %s)', :'n10', :'c10'), 'and may repeat it');
select tap.throws_hint(format('select alerts.notification_begin_send(%s, %s)', :'n10', :'c10'), 'RD409',
                       'notification_state', 'a released claim cannot begin the send');
reset role;
select is((select row(status, attempts, last_error, last_outcome, lease_until,
                      not_before = now() - interval '1 minute')::text
           from alerts.notifications where id = :'n10'), '(queued,0,,,,t)',
          'the row is queued again in its place, with no attempt and no error');
set role rada_worker;
select is((select string_agg(id::text, ',') from alerts.notification_claim_batch('w1')), :'n10',
          'the next claim takes it');
reset role;
select is((select sms_count from alerts.tenant_days where tenant_id = :'a' and day = core.operating_day(now())),
          :'used'::integer, 'without a second slot of the tenant''s cap');
select claim_seq as c10b from alerts.notifications where id = :'n10' \gset
set role rada_worker;
select alerts.notification_begin_send(:'n10', :'c10b');
select tap.throws_hint(format('select alerts.notification_release(%s, %s)', :'n10', :'c10b'), 'RD409',
                       'notification_state', 'once the send has begun the claim is marked, never released');
select lives_ok(format('select alerts.notification_release(%s, %s)', :'n6', :'c6b'),
                'a claim whose lease ran out may still release the row, as the sweep would');
reset role;
select is((select row(status, attempts)::text from alerts.notifications where id = :'n6'), '(queued,0)',
          'which is queued again, counting no attempt');

-- A notice queued by notify_members is sent only to members still entitled to it when it is claimed.
select tap.mk_user('owner_user') as scoped \gset
select tap.mk_user('owner_user') as demoted \gset
select tap.mk_member(:'a', :'scoped', 'manager', array['KDA 001A']);
select tap.mk_member(:'a', :'demoted', 'manager');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 001A', null)).id as va \gset
select alerts.notify_members(:'a', :'va', 'alerts_manage', 'test.n', '{}', 'scope1');
update tenancy.memberships set vehicle_scope = array['KDA 999Z'] where user_id = :'scoped';
update tenancy.memberships set role = 'viewer' where user_id = :'demoted';
set role rada_worker;
select count(*) from alerts.notification_claim_batch('w1');
reset role;
select is((select row(status, last_error)::text from alerts.notifications where dedupe_key = 'scope1' and user_id = :'scoped'),
          '(failed,recipient_out_of_scope)', 'a member whose scope lost the plate while the notice waited is not sent it');
select is((select row(status, last_error)::text from alerts.notifications where dedupe_key = 'scope1' and user_id = :'demoted'),
          '(failed,recipient_out_of_scope)', 'nor one whose role lost the permission');
select is((select status from alerts.notifications where dedupe_key = 'scope1' and user_id = :'owner'), 'claimed',
          'a member still entitled is');

update alerts.settings set quiet_start = '21:00', quiet_end = '06:30';
select is(array[alerts.in_quiet_hours('2026-10-23 22:00+03'), alerts.in_quiet_hours('2026-10-23 06:29+03'),
                alerts.in_quiet_hours('2026-10-23 06:30+03'), alerts.in_quiet_hours('2026-10-23 12:00+03'),
                alerts.in_quiet_hours('2026-10-23 21:00+03'), alerts.in_quiet_hours('2026-10-23 20:59+03'),
                alerts.in_quiet_hours('2026-10-23 19:30Z')],
          array[true, true, false, false, true, false, true],
          'quiet hours cross midnight in Nairobi time: the start is in, the end is out');
update alerts.settings set quiet_start = '12:00', quiet_end = '12:00';
select is(alerts.in_quiet_hours('2026-10-23 12:00+03'), false, 'equal times mean no quiet hours');
update alerts.settings set quiet_start = ((now() at time zone 'Africa/Nairobi') - interval '1 hour')::time,
                           quiet_end = ((now() at time zone 'Africa/Nairobi') + interval '1 hour')::time;
select notification_id as n8 from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n8') \gset
select notification_id as n9
from alerts.notification_enqueue(:'a', :'owner', 'test.n', '{}', 'n9', p_severity => 'critical') \gset
set role rada_worker;
select is((select string_agg(id::text, ',') from alerts.notification_claim_batch('w1')), :'n9',
          'during quiet hours only the critical row is claimed');
reset role;

set role rada_api;
select tap.throws_hint(format('select alerts.quiet_hours_set(%L, %L, %L)', :'owner', '22:00', '05:00'), 'RD403',
                       'not_staff', 'an owner cannot set quiet hours');
select tap.throws_hint(format('select alerts.quiet_hours_set(%L, %L, %L)', :'finance', '22:00', '05:00'), 'RD403',
                       'permission_denied', 'finance staff, without platform_settings, cannot');
select tap.throws_hint(format('select alerts.quiet_hours_set(%L, null, %L)', :'ops', '05:00'), 'RD400',
                       'quiet_hours_invalid', 'a null time is refused, never read as off');
select alerts.quiet_hours_set(:'ops', '22:00', '05:00');
reset role;
select is((select row(quiet_start, quiet_end, updated_by)::text from alerts.settings),
          format('(22:00:00,05:00:00,%s)', :'ops'), 'ops set the window');
select is((select meta -> 'new' ->> 'start' from audit.log where what = 'alerts.quiet_hours_set'), '22:00:00',
          'audited');

update alerts.notifications set updated_at = now() - interval '100 days' where id in (:'n1', :'n2');
insert into alerts.notifications(tenant_id, user_id, channel, template, dedupe_key, severity, status, last_error,
                                 expires_at, updated_at)
values (:'a', :'owner', 'sms', 'test.n', 'old-failed', 'info', 'failed', 'recipient_inactive', now(),
        now() - interval '100 days');
insert into alerts.sms_reservations(key, day, class, estimate_cents, status, outcome, reserved_at, settled_at)
values ('old:1', current_date - 100, 'notice', 80, 'settled', 'accepted', now() - interval '100 days',
        now() - interval '100 days'),
       ('old:2', current_date - 100, 'notice', 80, 'settled', 'accepted', now() - interval '100 days',
        now() - interval '100 days'),
       ('new:1', current_date, 'notice', 80, 'settled', 'accepted', now(), now());
set role rada_worker;
select tap.throws_hint('select * from alerts.job_prune(''1 day'')', 'RD400', 'window_invalid',
                       'a keep under 7 days is refused');
select tap.throws_hint('select * from alerts.job_prune(''731 days'')', 'RD400', 'window_invalid',
                       'a keep over 730 days is refused');
select is((select row(notifications, reservations)::text from alerts.job_prune('730 days')), '(0,0)',
          'the 730-day ceiling itself is accepted, though an interval compare counts 2 years as 720 days');
select tap.throws_hint('select * from alerts.job_prune(''90 days'', 0)', 'RD400', 'limit_invalid',
                       'a limit under 1 is refused');
select is((select row(notifications, reservations)::text from alerts.job_prune('90 days', 1)), '(1,1)',
          'the prune deletes the old sent notification and one old settled reservation, at most the limit of each');
select is((select row(notifications, reservations)::text from alerts.job_prune('90 days', 1)), '(1,1)',
          'and the other one on the next call, so the caller repeats while a count equals its limit');
reset role;
select is((select string_agg(id::text, ',') from alerts.notifications where id in (:'n1', :'n2')), :'n2',
          'a parked notification is kept however old');
set role rada_api;
select throws_ok('select * from alerts.notification_claim_batch(''w1'')', '42501', null,
                 'the api cannot claim notifications');
reset role;

select * from finish();
