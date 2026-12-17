-- identity.email_otp_issue, email_otp_verify, stepup_email_issue, staff_login_otp_create, staff_login_otp_verify.
select plan(20);

select tap.mk_user('owner_user') as owner \gset
update identity.users set email = 'owner-tap@rada.example' where id = :'owner'::uuid;
select tap.mk_user('staff', 'ops') as staff \gset
update identity.users set email = 'staff-tap@rada.example' where id = :'staff'::uuid;
select tap.mk_user('owner_user') as no_email_owner \gset
update identity.users set email = null where id = :'no_email_owner'::uuid;
select tap.hash('123456') as good \gset
select tap.hash('999999') as bad \gset
select tap.hash('login-token-1') as ltok \gset

select session_id as s_owner from identity.session_create(:'owner', 'web', tap.hash('e-at-1'), tap.hash('e-rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as s_staff from identity.session_create(:'staff', 'staff', tap.hash('e-at-2'), tap.hash('e-rt-2'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as s_no_email from identity.session_create(:'no_email_owner', 'web', tap.hash('e-at-3'), tap.hash('e-rt-3'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset

select tap.throws_hint(format('select * from identity.email_otp_issue(%L, %L, %L, interval ''5 minutes'')', 'not-an-email', '1.2.3.4', :'good'),
                       'RD400', 'email_invalid', 'a malformed email is refused');
select tap.throws_hint(format('select * from identity.email_otp_issue(%L, %L, %L, interval ''5 minutes'')', 'owner-tap@rada.example', '1.2.3.4', 'not-a-hash'),
                       'RD400', 'hash_invalid', 'a malformed code hash is refused');
select tap.throws_hint(format('select * from identity.email_otp_issue(%L, %L, %L, interval ''2 hours'')', 'owner-tap@rada.example', '1.2.3.4', :'good'),
                       'RD400', 'lifetime_invalid', 'a ttl beyond an hour is refused');

select is((select outcome from identity.email_otp_issue('OWNER-TAP@rada.example', '1.2.3.4', :'good', interval '5 minutes')), 'sent',
          'a known email gets a code case-insensitively');
select is((select user_id from identity.email_otp_issue('owner-tap@rada.example', '1.2.3.4', :'good', interval '5 minutes')), :'owner'::uuid,
          'the user is returned');
select is((select count(*) from generate_series(1, 8) as g,
                  lateral identity.email_otp_issue('owner-tap@rada.example', '1.2.4.' || g, :'good', interval '5 minutes') r
           where r.outcome = 'sent'), 8::bigint, 'ten sends per hour are allowed');
select is((select outcome from identity.email_otp_issue('owner-tap@rada.example', '1.2.3.4', :'good', interval '5 minutes')), 'email_limited',
          'the eleventh send is refused');
select is((select outcome from identity.email_otp_issue('nobody@rada.example', '1.2.3.4', :'good', interval '5 minutes')), 'unknown_email',
          'an unknown email gets the generic outcome');

select is((select outcome from identity.email_otp_verify('owner-tap@rada.example', :'bad', '1.2.3.4', 'tap')), 'wrong', 'a wrong code is wrong');
select is((select outcome from identity.email_otp_verify('OWNER-TAP@rada.example', :'good', '1.2.3.4', 'tap')), 'ok', 'the right code is accepted');
select is((select kind from identity.email_otp_verify('owner-tap@rada.example', :'good', '1.2.3.4', 'tap')), null, 'the code is single use');

delete from identity.rate_limit_hits;
select is((select outcome from identity.email_otp_issue('owner-tap@rada.example', '1.2.3.4', :'good', interval '5 minutes')), 'sent', 'a fresh window allows a resend');
update identity.email_otp_state set expires_at = now() - interval '1 minute' where email = 'owner-tap@rada.example';
select is((select outcome from identity.email_otp_verify('owner-tap@rada.example', :'good', '1.2.3.4', 'tap')), 'expired', 'an expired code is expired');

update identity.email_otp_state set wrong = 4 where email = 'owner-tap@rada.example';
select is((select outcome from identity.email_otp_verify('owner-tap@rada.example', :'bad', '1.2.3.4', 'tap')), 'locked', 'the fifth wrong attempt locks the email');

-- stepup_email_issue works for both owner_user and staff sessions, and refuses users without email
select is((select email from identity.stepup_email_issue(:'s_owner'::uuid, :'good', interval '5 minutes')), 'owner-tap@rada.example',
          'owner step-up returns email');
select is((select email from identity.stepup_email_issue(:'s_staff'::uuid, :'good', interval '5 minutes')), 'staff-tap@rada.example',
          'staff step-up returns email');
select tap.throws_hint(format('select * from identity.stepup_email_issue(%L::uuid, %L, interval ''5 minutes'')', :'s_no_email', :'good'),
                       'RD400', 'email_missing', 'a user without email cannot request email step-up');

-- staff_login_otp_create and staff_login_otp_verify
select lives_ok(format('select identity.staff_login_otp_create(%L::uuid, %L, %L, now() + interval ''2 minutes'')', :'staff', :'ltok', :'good'),
                'staff login otp row is created');
select is((select outcome from identity.staff_login_otp_verify(:'ltok', :'bad', '1.2.3.4', 'tap')), 'wrong', 'wrong staff otp is rejected');
select is((select outcome from identity.staff_login_otp_verify(:'ltok', :'good', '1.2.3.4', 'tap')), 'ok', 'right staff otp is accepted');

select * from finish();
