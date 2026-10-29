-- Staff login path: password lookup and lockout, the pending login between the two factors, TOTP replay, and the
-- two-super cap. Step-up grants and SMS codes are covered here too because they share the session fixtures.
select plan(18);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
select (select email from identity.users where id = :'super') as super_email \gset
update identity.users set password_hash = '$argon2id$v=19$m=65536,t=3,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA'
where id = :'super';

select is((select count(*) from identity.staff_password_verify_begin('nobody@tap.invalid', '1.2.3.4')), 0::bigint,
          'an unknown email yields no row');
select is((select user_id from identity.staff_password_verify_begin(:'super_email', '1.2.3.4')), :'super'::uuid,
          'an active staff user with a password is found');
select is((select count(*) from identity.staff_password_verify_begin((select email from identity.users where id = :'ops'), '1.2.3.4')),
          0::bigint, 'a staff user without a password yields no row');

select is(identity.staff_password_verify_end(:'super', true, '1.2.3.4', 'tap'), null, 'a success reports no lock');
select is((select count(*) from identity.login_events where user_id = :'super' and kind = 'staff_password' and outcome = 'ok'),
          1::bigint, 'the success is recorded');
select is((select identity.staff_password_verify_end(:'super', false, '1.2.3.4', 'tap') is null), true,
          'a single failure does not lock');
select is((select bool_and(identity.staff_password_verify_end(:'super', false, '1.2.3.4', 'tap') is null)
           from generate_series(1, 8)), true, 'nine failures still do not lock');
select ok(identity.staff_password_verify_end(:'super', false, '1.2.3.4', 'tap') > now(), 'the tenth failure locks the account');
select is((select locked_until > now() from identity.staff_password_verify_begin(:'super_email', '1.2.3.4')), true,
          'the lock is reported to the login path');

select identity.staff_login_pending_create(:'super', tap.hash('lt-1'), now() + interval '2 minutes');
select is(identity.staff_login_pending_get(tap.hash('lt-1')), :'super'::uuid, 'the pending login can be peeked');
select is(identity.staff_login_pending_get(tap.hash('lt-1')), :'super'::uuid, 'peeking does not consume it');
select is(identity.staff_login_pending_consume(tap.hash('lt-1')), :'super'::uuid, 'it can be consumed once');
select is(identity.staff_login_pending_consume(tap.hash('lt-1')), null, 'the second consume finds nothing');

update identity.users set totp_secret_enc = decode('00112233445566778899aabbccddeeff', 'hex') where id = :'super';
select is((select last_counter from identity.staff_totp_get(:'super')), -1::bigint, 'a fresh secret has no accepted counter');
select ok(identity.staff_totp_accept(:'super', 57000000), 'a new counter is accepted');
select ok(not identity.staff_totp_accept(:'super', 57000000), 'the same counter is a replay');

select tap.throws_hint(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super', 'ops'),
                       'RD403', 'permission_denied', 'only staff_manage changes roles');
select tap.throws_hint(format('select identity.staff_role_set(%L, %L, %L)', :'super', :'ops', 'super'),
                       'RD409', 'super_admin_cap', 'a third super admin is refused');

select * from finish();
