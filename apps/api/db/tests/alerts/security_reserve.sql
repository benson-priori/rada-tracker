-- The security reserve: a notice stops at the notice share less security_reserve_pct and a security text may use the
-- whole share, both on the day's non-OTP use, in cents and in messages, so a notice storm leaves room for a warning
-- and neither eats OTP's share. Only the worker holds the security entry. The reserve is bounded in the tables and in
-- alerts.sms_budget_set_v2, fixed per day when the day opens, shown by the status read, and kept by the old setter.
select plan(37);

select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset

create function pg_temp.res(p_class text, p_key text, p_cents integer) returns text
language plpgsql as $$
declare
    v_refusal text;
begin
    if p_class = 'notice' then
        select r.refusal into v_refusal from alerts.sms_budget_reserve_notice(p_key, p_cents) r;
    elsif p_class = 'security' then
        select r.refusal into v_refusal from alerts.sms_budget_reserve_security(p_key, p_cents) r;
    else
        select r.refusal into v_refusal from alerts.sms_budget_reserve(p_key, p_cents, p_class) r;
    end if;
    return coalesce(v_refusal, 'ok');
end $$;

select is((select security_reserve_pct from alerts.settings), 5, 'the reserve is seeded at 5 %');

delete from alerts.sms_reservations;
delete from alerts.sms_days;
update alerts.settings set sms_budget_cents = 1000, sms_message_cap = 100, notice_share_pct = 50, otp_share_pct = 80,
                           security_reserve_pct = 10;

set role rada_api;
select throws_ok($$select * from alerts.sms_budget_reserve_security('g:1', 1)$$, '42501', null,
                 'the API cannot reserve as security');
select tap.throws_hint($$select * from alerts.sms_budget_reserve('g:2', 1, 'security')$$, 'RD400', 'class_invalid',
                       'nor pass security as a class to the reserve it holds');
select throws_ok($$select * from alerts.sms_reserve('g:3', 1, 'security')$$, '42501', null,
                 'and the internal reserve is no role''s');
reset role;
set role rada_worker;
select is((select coalesce(refusal, 'ok') from alerts.sms_budget_reserve_security('g:4', 1)), 'ok',
          'the worker holds the security entry');
select throws_ok($$select * from alerts.sms_reserve('g:5', 1, 'otp')$$, '42501', null,
                 'and cannot reach the internal reserve either');
reset role;
select tap.throws_hint($$select * from alerts.sms_budget_reserve_security('a b', 1)$$, 'RD400', 'key_invalid',
                       'the security entry checks the key');
select tap.throws_hint($$select * from alerts.sms_budget_reserve_security('k', 100001)$$, 'RD400', 'estimate_invalid',
                       'and the estimate');

delete from alerts.sms_reservations;
delete from alerts.sms_days;
select is(pg_temp.res('notice', 'c:n1', 400), 'ok', 'a notice may use the notice share less the reserve, in cents');
select is(pg_temp.res('notice', 'c:n2', 1), 'notice_share', 'one cent past it a notice is refused notice_share');
select is(pg_temp.res('security', 'c:s1', 100), 'ok', 'a security text may still use the reserve after the notices');
select is(pg_temp.res('security', 'c:s2', 1), 'notice_share',
          'one cent past the whole share a security text is refused notice_share');
select is(pg_temp.res('otp', 'c:o1', 400), 'ok', 'OTP''s own share is untouched by both');
select is((select class from alerts.sms_reservations where key = 'c:s1'), 'security',
          'the reservation records the security class');
select is((select refused from alerts.sms_days where day = core.operating_day(now())), 2,
          'each refusal counts on the day''s refused total');
select alerts.sms_budget_settle('c:s1', 90, 'accepted');
select is((select row(spent_cents, otp_spent_cents)::text from alerts.sms_budget_status()), '(90,0)',
          'a settled security text counts as non-OTP spend');

delete from alerts.sms_reservations;
delete from alerts.sms_days;
update alerts.settings set sms_budget_cents = 100000, sms_message_cap = 10, security_reserve_pct = 20;
select is((select string_agg(pg_temp.res('notice', 'm:n' || g, 1), ',' order by g) from generate_series(1, 4) g),
          'ok,ok,ok,notice_share', 'in messages a notice stops at the share less the reserve (3 of 10)');
select is((select string_agg(pg_temp.res('security', 'm:s' || g, 1), ',' order by g) from generate_series(1, 3) g),
          'ok,ok,notice_share', 'and a security text at the whole share (5 of 10)');
select is((select string_agg(pg_temp.res('otp', 'm:o' || g, 1), ',' order by g) from generate_series(1, 5) g),
          'ok,ok,ok,ok,ok', 'with the rest of the cap still OTP''s');
select is((select row(security_reserve_pct, security_reserve_cents, security_reserve_messages)::text
           from alerts.sms_budget_status()), '(20,20000,2)', 'the status read shows the reserve in cents and messages');

update alerts.settings set notice_share_pct = 41, security_reserve_pct = 2;
select is((select row(security_reserve_pct, security_reserve_cents, security_reserve_messages)::text
           from alerts.sms_budget_status(core.operating_day(now()) + 30)), '(2,2000,1)',
          'a day not yet open reads the settings, and the reserve in messages is what the floors leave it (1 at 2 %)');
update alerts.settings set notice_share_pct = 45, security_reserve_pct = 5;
select is((select security_reserve_pct from alerts.sms_budget_status()), 20,
          'today''s row keeps the reserve it opened with');
select is((select row(security_reserve_pct, security_reserve_cents, security_reserve_messages)::text
           from alerts.sms_budget_status(core.operating_day(now()) + 30)), '(5,5000,0)',
          'and at a small cap the reserve can floor to no message, which ops can see');

select throws_ok($$update alerts.settings set security_reserve_pct = 21$$, '23514', null,
                 'the settings refuse a reserve over 20');
select throws_ok($$update alerts.settings set security_reserve_pct = 0$$, '23514', null, 'or under 1');
select throws_ok($$update alerts.settings set security_reserve_pct = 45$$, '23514', null,
                 'or not below the notice share');
select throws_ok($$update alerts.sms_days set security_reserve_pct = 50$$, '23514', null,
                 'and a day''s row holds the same bounds');

select lives_ok(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 60, 80, 8)', :'ops'),
                'ops staff set the reserve');
select is((select row(s.notice_share_pct, s.security_reserve_pct, d.security_reserve_pct)::text
           from alerts.settings s, alerts.sms_days d where d.day = core.operating_day(now())), '(60,8,8)',
          'in the settings and today''s row at once');
select is((select row(meta -> 'old' ->> 'security_reserve_pct', meta -> 'new' ->> 'security_reserve_pct')::text
           from audit.log where what = 'alerts.sms_budget_set' order by id desc limit 1), '(5,8)',
          'audited with the old and new reserve');
select tap.throws_hint(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 60, 80, null)', :'ops'), 'RD400',
                       'budget_invalid', 'a null reserve is refused');
select tap.throws_hint(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 60, 80, 21)', :'ops'), 'RD400',
                       'budget_invalid', 'a reserve over 20');
select tap.throws_hint(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 15, 80, 15)', :'ops'), 'RD400',
                       'budget_invalid', 'a reserve not below the notice share');
select tap.throws_hint(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 60, 80, 8)', :'finance'), 'RD403',
                       'permission_denied', 'finance staff, without platform_settings, cannot');
select tap.throws_hint(format('select alerts.sms_budget_set_v2(%L, 1000, 10, 20, 60, 80, 8)', :'owner'), 'RD403',
                       'not_staff', 'nor can an owner');

select alerts.sms_budget_set(:'ops', 1000, 10, 20, 70, 80);
select is((select row(notice_share_pct, security_reserve_pct)::text from alerts.settings), '(70,8)',
          'the old setter keeps the reserve as it is');
select alerts.sms_budget_set_v2(:'ops', 1000, 10, 20, 70, 80, 12);
select tap.throws_hint(format('select alerts.sms_budget_set(%L, 1000, 10, 20, 10, 80)', :'ops'), 'RD400',
                       'budget_invalid', 'and refuses a share at or below it as budget_invalid');

select * from finish();
