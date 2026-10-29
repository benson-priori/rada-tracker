-- identity.otp_issue and otp_verify: outcome order, budgets consumed before the lookup, single use, lockout.
select plan(16);

select tap.mk_user('owner_user') as owner \gset
select tap.phone_of(:'owner') as phone \gset
select tap.hash('123456') as good \gset
select tap.hash('999999') as bad \gset

select tap.throws_hint(format('select * from identity.otp_issue(%L, %L, %L, interval ''5 minutes'')', '0712345678', '1.2.3.4', :'good'),
                       'RD400', 'phone_invalid', 'a local-format phone is refused');
select tap.throws_hint(format('select * from identity.otp_issue(%L, %L, %L, interval ''5 minutes'')', :'phone', '1.2.3.4', 'not-a-hash'),
                       'RD400', 'hash_invalid', 'a malformed code hash is refused');
select tap.throws_hint(format('select * from identity.otp_issue(%L, %L, %L, interval ''2 hours'')', :'phone', '1.2.3.4', :'good'),
                       'RD400', 'lifetime_invalid', 'a ttl beyond an hour is refused');

select is((select outcome from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), 'sent', 'a known phone gets a code');
select is((select user_id from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), :'owner'::uuid, 'the user is returned');
select is((select outcome from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), 'sent', 'three sends per hour are allowed');
select is((select outcome from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), 'phone_limited', 'the fourth send is refused');
select is((select outcome from identity.otp_issue('+254700000001', '1.2.3.4', :'good', interval '5 minutes')), 'unknown_phone',
          'an unknown phone gets the same generic outcome');
select is((select count(*) from identity.rate_limit_hits h where h.key like 'otp_send:phone:%'), 4::bigint,
          'the unknown phone consumed its own budget');

select is((select outcome from identity.otp_verify(:'phone', :'bad', '1.2.3.4', 'tap')), 'wrong', 'a wrong code is wrong');
select is((select outcome from identity.otp_verify(:'phone', :'good', '1.2.3.4', 'tap')), 'ok', 'the right code is accepted');
select is((select kind from identity.otp_verify(:'phone', :'good', '1.2.3.4', 'tap')), null, 'the code is single use');

delete from identity.rate_limit_hits;
select is((select outcome from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), 'sent', 'a fresh window allows a resend');
update identity.otp_state set expires_at = now() - interval '1 minute' where phone = :'phone';
select is((select outcome from identity.otp_verify(:'phone', :'good', '1.2.3.4', 'tap')), 'expired', 'an expired code is expired');

update identity.otp_state set wrong = 4 where phone = :'phone';
select is((select outcome from identity.otp_verify(:'phone', :'bad', '1.2.3.4', 'tap')), 'locked', 'the fifth wrong attempt locks the phone');
select is((select outcome from identity.otp_issue(:'phone', '1.2.3.4', :'good', interval '5 minutes')), 'locked',
          'a locked phone cannot ask for a new code');

select * from finish();
