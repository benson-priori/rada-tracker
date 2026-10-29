-- SMS budget: reserve, settle and release keep the day's totals exact; refusals come in precedence order; notices
-- stay out of OTP's share and OTP out of notices'; every call is idempotent per key; every error code; who may call
-- what.
select plan(61);

select is((select otp_share_pct from alerts.settings), 80, 'the OTP share is seeded at 80 %');

delete from alerts.sms_reservations;
delete from alerts.sms_days;
update alerts.settings set sms_budget_cents = 1000, sms_message_cap = 10, notice_share_pct = 50;

set role rada_api;
select tap.throws_hint($$select * from alerts.sms_budget_reserve('a b', 10, 'otp')$$, 'RD400', 'key_invalid',
                       'reserve: a key outside the grammar');
select tap.throws_hint($$select * from alerts.sms_budget_reserve('k', -1, 'otp')$$, 'RD400', 'estimate_invalid',
                       'reserve: a negative estimate');
select tap.throws_hint($$select * from alerts.sms_budget_reserve('k', 100001, 'otp')$$, 'RD400', 'estimate_invalid',
                       'reserve: an estimate over 100000');
select tap.throws_hint($$select * from alerts.sms_budget_reserve('k', 10, 'push')$$, 'RD400', 'class_invalid',
                       'reserve: an unknown class');
select tap.throws_hint($$select alerts.sms_budget_settle(null, 10, 'accepted')$$, 'RD400', 'key_invalid',
                       'settle: no key');
select tap.throws_hint($$select alerts.sms_budget_settle('k', 100001, 'accepted')$$, 'RD400', 'estimate_invalid',
                       'settle: an actual cost over 100000');
select tap.throws_hint($$select alerts.sms_budget_settle('k', 10, 'lost')$$, 'RD400', 'outcome_invalid',
                       'settle: an unknown outcome');
select throws_ok($$select alerts.job_release_stale_sms_reservations()$$, '42501', null,
                 'the api cannot run the release job');
reset role;
set role rada_worker;
select tap.throws_hint($$select alerts.job_release_stale_sms_reservations(interval '30 seconds')$$, 'RD400',
                       'window_invalid', 'release: a window under a minute');
select tap.throws_hint($$select alerts.job_release_stale_sms_reservations(interval '2 days')$$, 'RD400',
                       'window_invalid', 'release: a window over a day');
reset role;
set role rada_listener;
select throws_ok($$select * from alerts.sms_budget_reserve('k', 10, 'otp')$$, '42501', null,
                 'the listener cannot reserve');
reset role;
set role rada_worker;
select throws_ok($$select * from alerts.sms_budget_reserve('k', 10, 'otp')$$, '42501', null,
                 'the worker cannot choose a class: it holds only the notice entry');
reset role;

set role rada_api;
select is((select row(allowed, refusal, spent_cents, messages, retry_after)::text
           from alerts.sms_budget_reserve('otp:1', 100, 'otp')), '(t,,0,0,)',
          'an OTP reservation within the budget is allowed, with no retry_after');
reset role;
select is((select row(budget_cents, message_cap, notice_share_pct)::text from alerts.sms_days
           where day = core.operating_day(now())), '(1000,10,50)', 'the day opens with the limits in settings');
select is((select row(spent_cents, messages, reserved_cents, reserved_count, refused)::text
           from alerts.sms_budget_status()), '(0,0,100,1,0)', 'the reservation is held and nothing is spent');
set role rada_api;
select is((select allowed from alerts.sms_budget_reserve('otp:1', 100, 'otp')), true,
          'reserving an open key again is allowed');
reset role;
select is((select reserved_count from alerts.sms_budget_status()), 1, '... and holds nothing more');
set role rada_api;
select alerts.sms_budget_settle('otp:1', 80, 'accepted');
select alerts.sms_budget_settle('otp:1', 80, 'accepted');
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count)::text from alerts.sms_budget_status()),
          '(80,1,0,0)', 'an accepted send counts its actual cost once, however often it is settled');
set role rada_api;
select is((select allowed from alerts.sms_budget_reserve('otp:1', 100, 'otp')), true,
          'a settled key reserves again as a new attempt');
select alerts.sms_budget_settle('otp:1', null, 'rejected');
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count)::text from alerts.sms_budget_status()),
          '(80,1,0,0)', 'a rejected send releases its reservation and costs nothing');
select is((select outcome from alerts.sms_reservations where key = 'otp:1'), 'rejected',
          'the key keeps its last outcome');

set role rada_worker;
select is((select allowed from alerts.sms_budget_reserve_notice('notice:1', 400)), true,
          'a notice within its share is allowed (80 + 400 <= 50 % of 1000)');
select is((select row(allowed, refusal)::text from alerts.sms_budget_reserve_notice('notice:2', 101)),
          '(f,notice_share)', 'a notice past its share is refused (400 + 101 of notices > 50 % of 1000)');
select ok((select abs(retry_after - extract(epoch from (core.operating_day_bounds(core.operating_day(now()))).end_at
                                                   - now())) <= 1
           from alerts.sms_budget_reserve_notice('notice:2', 101)),
          'the refusal points at the next 03:00 Nairobi');
reset role;
set role rada_api;
select is((select allowed from alerts.sms_budget_reserve('otp:2', 100, 'otp')), true,
          'OTP still has the rest of the budget');
select is((select refusal from alerts.sms_budget_reserve('notice:3', 1000, 'notice')), 'budget',
          'over the budget and the share, the refusal says budget');
reset role;
update alerts.sms_days set message_cap = 3 where day = core.operating_day(now());
set role rada_api;
select is((select refusal from alerts.sms_budget_reserve('otp:3', 0, 'otp')), 'message_cap',
          'past the message cap an OTP is refused (1 sent + 2 open + 1 > 3)');
select is((select refusal from alerts.sms_budget_reserve('otp:4', 100000, 'otp')), 'budget',
          'over both the budget and the cap, the budget comes first');
reset role;
update alerts.sms_days set message_cap = 10 where day = core.operating_day(now());
select is((select row(spent_cents, messages, reserved_cents, reserved_count, refused)::text
           from alerts.sms_budget_status()), '(80,1,500,2,5)', 'refusals hold nothing and are counted');

set role rada_worker;
select alerts.sms_budget_settle('nores:1', 50, 'accepted');
select alerts.sms_budget_settle('nores:2', null, 'indeterminate');
select alerts.sms_budget_settle('nores:3', 70, 'temporary');
select alerts.sms_budget_settle('notice:1', null, 'indeterminate');
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count)::text from alerts.sms_budget_status()),
          '(530,4,100,1)',
          'unreserved spends count, an indeterminate send counts its estimate, a temporary failure nothing');
select is((select string_agg(key || '=' || status, ',' order by key) from alerts.sms_reservations
           where key like 'nores:%'), 'nores:1=settled,nores:2=settled,nores:3=settled',
          'an unreserved key is recorded settled');
set role rada_worker;
select alerts.sms_budget_settle('nores:1', 50, 'accepted');
reset role;
select is((select spent_cents from alerts.sms_budget_status()), 530::bigint, '... so settling it again is a no-op');

insert into alerts.sms_days(day, budget_cents, message_cap, notice_share_pct, otp_share_pct, reserved_cents,
                            reserved_count, otp_reserved_cents, otp_reserved_count)
values (core.operating_day(now()) - 1, 1000, 10, 50, 80, 70, 1, 70, 1);
insert into alerts.sms_reservations(key, day, class, estimate_cents, status, reserved_at)
values ('otp:y', core.operating_day(now()) - 1, 'otp', 70, 'open', now() - interval '1 day');
set role rada_api;
select alerts.sms_budget_settle('otp:y', 60, 'accepted');
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count)::text
           from alerts.sms_budget_status(core.operating_day(now()) - 1)), '(60,1,0,0)',
          'a reservation is settled on the day it was made');
select is((select spent_cents from alerts.sms_budget_status()), 530::bigint, '... and today is untouched');

update alerts.sms_reservations set reserved_at = now() - interval '20 minutes' where key = 'otp:2';
set role rada_worker;
select is(alerts.job_release_stale_sms_reservations(interval '15 minutes'), 1, 'an abandoned reservation is released');
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count)::text from alerts.sms_budget_status()),
          '(630,5,0,0)', '... and counted as spent, since the send may have gone');
select is((select outcome from alerts.sms_reservations where key = 'otp:2'), 'indeterminate',
          '... and settled indeterminate');
set role rada_api;
select alerts.sms_budget_settle('otp:2', 10, 'accepted');
reset role;
select is((select spent_cents from alerts.sms_budget_status()), 630::bigint, 'a late settle after the release is a no-op');
set role rada_worker;
select is(alerts.job_release_stale_sms_reservations(), 0, 'a second run releases nothing');

select is((select row(budget_cents, message_cap, spent_cents, messages, reserved_cents, reserved_count, refused,
                      notice_share_pct)::text from alerts.sms_budget_status(core.operating_day(now()) + 30)),
          '(1000,10,0,0,0,0,0,50)', 'a day with no traffic reads as zeros against the configured limits');
reset role;
select is((select count(*) from alerts.sms_days where day = core.operating_day(now()) + 30), 0::bigint,
          '... and reading it creates nothing');

set role rada_worker;
select tap.throws_hint($$select * from alerts.sms_budget_reserve_notice('a b', 10)$$, 'RD400', 'key_invalid',
                       'the notice entry validates the key as reserve does');
select is((select refusal from alerts.sms_budget_reserve_notice('ntf:w1', 51)), 'notice_share',
          'the worker''s notice entry is held to the notice share (450 + 51 of notices > 500)');
reset role;
update alerts.sms_days set notice_share_pct = 90 where day = core.operating_day(now());
set role rada_worker;
select is((select allowed from alerts.sms_budget_reserve_notice('ntf:w2', 10)), true, 'within the share it reserves');
reset role;
select is((select class from alerts.sms_reservations where key = 'ntf:w2'), 'notice', '... always as a notice');
set role rada_api;
select is((select allowed from alerts.sms_budget_reserve_notice('ntf:w3', 10)), true, 'the api reserves notices the same way');
reset role;
select is((select class from alerts.sms_reservations where key = 'ntf:w3'), 'notice', '... also as a notice');

delete from alerts.sms_reservations;
delete from alerts.sms_days;
update alerts.settings set sms_budget_cents = 1000, sms_message_cap = 100, notice_share_pct = 50;
set role rada_worker;
select alerts.sms_budget_settle('stray:1', 300, 'accepted');
select is((select refusal from alerts.sms_budget_reserve_notice('calm:1', 201)), 'notice_share',
          'spend with no reservation counts against notices, never against OTP''s share (300 + 201 > 500)');
reset role;
set role rada_api;
select is((select count(*) from generate_series(1, 6) g
           cross join lateral alerts.sms_budget_reserve('burst:' || g, 100, 'otp') r where r.allowed), 6::bigint,
          'OTP may pass the notice share');
select is((select allowed from alerts.sms_budget_reserve_notice('calm:2', 100)), true,
          'an OTP burst past the share no longer stops notices: they are held to their own use (300 + 100 <= 500)');
select alerts.sms_budget_settle('burst:1', 90, 'accepted');
select alerts.sms_budget_settle('calm:2', null, 'accepted');
reset role;
update alerts.sms_reservations set reserved_at = now() - interval '20 minutes' where key = 'burst:2';
set role rada_worker;
select alerts.job_release_stale_sms_reservations();
reset role;
select is((select row(spent_cents, messages, reserved_cents, reserved_count, otp_spent_cents, otp_messages,
                      otp_reserved_cents, otp_reserved_count)::text
           from alerts.sms_days where day = core.operating_day(now())), '(590,4,400,4,190,2,400,4)',
          'settle and release move OTP''s own counters with the totals');
update alerts.sms_days set budget_cents = 100000, message_cap = 14 where day = core.operating_day(now());
set role rada_worker;
select is((select allowed from alerts.sms_budget_reserve_notice('calm:3', 10)), true,
          'the message share is per class too: 2 notices + 1 <= 7, though the day holds 8 messages');
reset role;

delete from alerts.sms_reservations;
delete from alerts.sms_days;
update alerts.settings set sms_budget_cents = 1000, sms_message_cap = 10, notice_share_pct = 50, otp_share_pct = 80;
set role rada_api;
select is((select count(*) from generate_series(1, 4) g
           cross join lateral alerts.sms_budget_reserve('ceil:' || g, 200, 'otp') r where r.allowed), 4::bigint,
          'OTP reserves up to its share of the budget (4 x 200 = 80 % of 1000)');
select is((select row(allowed, refusal)::text from alerts.sms_budget_reserve('ceil:5', 1, 'otp')), '(f,otp_share)',
          'one cent more passes the OTP share and is refused, with money left in the day');
reset role;
select is((select otp_share_pct from alerts.sms_days where day = core.operating_day(now())), 80,
          'the day opens with the OTP share in settings');
set role rada_worker;
select is((select allowed from alerts.sms_budget_reserve_notice('ceil:n1', 200)), true,
          'notices keep the part OTP cannot take (800 + 200 <= 1000)');
reset role;
update alerts.sms_days set budget_cents = 100000, message_cap = 6 where day = core.operating_day(now());
set role rada_api;
select is((select refusal from alerts.sms_budget_reserve('ceil:6', 0, 'otp')), 'otp_share',
          'the message share holds too: 4 OTP + 1 > 80 % of 6, though the day has room for a sixth message');
select is((select refusal from alerts.sms_budget_reserve('ceil:7', 100000, 'otp')), 'budget',
          'over the budget and the share, the refusal says budget');
select alerts.sms_budget_settle('ceil:1', 0, 'rejected');
select is((select allowed from alerts.sms_budget_reserve('ceil:8', 0, 'otp')), true,
          'a rejected OTP gives its part of the share back');
reset role;
select is((select refused from alerts.sms_budget_status()), 3, 'every refusal is counted');

select * from finish();
