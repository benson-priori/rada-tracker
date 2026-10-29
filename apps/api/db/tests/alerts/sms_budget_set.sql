-- alerts.sms_budget_set: staff with platform_settings only; every limit required and in range; the settings
-- and today's meter row change at once; notifications parked on the budget wake; audited; a repeat changes nothing.
select plan(25);

select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_tenant('Sms budget') as t \gset
delete from alerts.sms_reservations;
delete from alerts.sms_days;
insert into alerts.sms_days(day, budget_cents, message_cap, notice_share_pct, otp_share_pct, spent_cents, messages)
values (core.operating_day(now()), 1000, 10, 70, 80, 900, 9);
select set_config('app.bypass_rls', 'on', true);
insert into alerts.notifications(tenant_id, user_id, channel, template, dedupe_key, severity, status, last_error,
                                 not_before, expires_at)
values (:'t', :'owner', 'sms', 'test.notice', 'budget', 'info', 'parked', 'sms_budget_exceeded',
        now() + interval '5 hours', now() + interval '1 day'),
       (:'t', :'owner', 'sms', 'test.notice', 'cap', 'info', 'parked', 'tenant_cap',
        now() + interval '5 hours', now() + interval '1 day'),
       (:'t', :'owner', 'sms', 'test.notice', 'stale', 'info', 'parked', 'sms_budget_exceeded',
        now() + interval '5 hours', now() - interval '1 minute');
select set_config('app.bypass_rls', '', true);

set role rada_api;
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 80)', :'owner'), 'RD403', 'not_staff',
                       'an owner cannot set the SMS limits');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 80)', :'finance'), 'RD403',
                       'permission_denied', 'finance staff, without platform_settings, cannot');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, null, 50, 20, 60, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a null budget is refused, never read as no limit');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 0, 50, 20, 60, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a zero budget is refused');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 0, 20, 60, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a zero message cap is refused');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 1000001, 60, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a tenant cap over 1000000 is refused');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 9, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a notice share under 10 % is refused');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 91, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'a notice share over 90 % is refused, so OTP keeps a tenth');
select lives_ok(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 80)', :'ops'),
                'ops staff set the limits');
reset role;

select is((select row(sms_budget_cents, sms_message_cap, tenant_daily_cap, notice_share_pct, otp_share_pct,
                      updated_by)::text
           from alerts.settings), format('(5000,50,20,60,80,%s)', :'ops'),
          'the settings hold the new limits');
select is((select row(budget_cents, message_cap, notice_share_pct, spent_cents, messages)::text from alerts.sms_days
           where day = core.operating_day(now())), '(5000,50,60,900,9)',
          'today''s meter takes them at once and keeps its spend');
set role rada_worker;
select is((select allowed from alerts.sms_budget_reserve_notice('after:raise', 100)), true,
          'a notice refused under the old budget is allowed under the new one');
reset role;
select set_config('app.bypass_rls', 'on', true);
select ok((select not_before <= now() from alerts.notifications where dedupe_key = 'budget'),
          'a notification parked on the budget wakes');
select ok((select not_before > now() from alerts.notifications where dedupe_key = 'cap'),
          'one parked on the tenant cap does not');
select ok((select not_before > now() from alerts.notifications where dedupe_key = 'stale'),
          'an expired one is left for the sweep');
select is((select row(meta -> 'old' ->> 'budget_cents', meta -> 'new' ->> 'budget_cents', meta ->> 'woken')::text
           from audit.log where what = 'alerts.sms_budget_set' and actor = :'ops'), '(50000,5000,1)',
          'audited with the old and new values and the rows woken');

set role rada_api;
select alerts.sms_budget_set(:'ops', 5000, 50, 20, 60, 80);
reset role;
select is((select string_agg(meta ->> 'woken', ',' order by id) from audit.log where what = 'alerts.sms_budget_set'),
          '1,0', 'a repeat changes nothing and wakes nothing');
set role rada_api;
select lives_ok(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 90, 80)', :'ops'),
                'a notice share of 90 % is the most');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 49)', :'ops'), 'RD400',
                       'budget_invalid', 'an OTP share under 50 % is refused');
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 91)', :'ops'), 'RD400',
                       'budget_invalid', 'an OTP share over 90 % is refused, so notices keep a tenth');
select lives_ok(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, 60)', :'ops'), 'ops set an OTP share of 60 %');
reset role;
select is((select row(s.otp_share_pct, d.otp_share_pct)::text from alerts.settings s, alerts.sms_days d
           where d.day = core.operating_day(now())), '(60,60)', 'the settings and today''s meter take it at once');
select is((select row(meta -> 'old' ->> 'otp_share_pct', meta -> 'new' ->> 'otp_share_pct')::text from audit.log
           where what = 'alerts.sms_budget_set' order by id desc limit 1), '(80,60)', 'audited with the old and new share');
set role rada_api;
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 5000, 50, 20, 60, null)', :'ops'), 'RD400',
                       'budget_invalid', 'a null OTP share is refused, never read as no limit');
reset role;
select is((select row(s.otp_share_pct, d.otp_share_pct)::text from alerts.settings s, alerts.sms_days d
           where d.day = core.operating_day(now())), '(60,60)', 'and the refused call changes nothing');

select * from finish();
