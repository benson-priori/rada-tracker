-- identity users: who may create which kind, the uniqueness rules, reading and listing, disabling (which signs the
-- user out everywhere) and the two-step phone change.
select plan(25);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('owner_user') as owner \gset
select tap.phone_of(:'owner') as owner_phone \gset

select tap.throws_hint(format('select identity.user_create(%L, %L, %L, null, %L, null)', :'finance', 'owner_user', '+254700111222', 'New Owner'),
                       'RD403', 'permission_denied', 'finance cannot create customers');
select tap.throws_hint(format('select identity.user_create(%L, %L, %L, null, %L, null)', :'ops', 'ghost', '+254700111222', 'New Owner'),
                       'RD400', 'kind_invalid', 'an unknown kind is refused');
select tap.throws_hint(format('select identity.user_create(%L, %L, %L, null, %L, null)', :'ops', 'owner_user', '0700111222', 'New Owner'),
                       'RD400', 'phone_invalid', 'a local-format phone is refused');
select tap.throws_hint(format('select identity.user_create(%L, %L, null, %L, %L, %L)', :'ops', 'staff', 'new@tap.invalid', 'New Staff', 'ops'),
                       'RD403', 'permission_denied', 'ops cannot create staff');
select tap.throws_hint(format('select identity.user_create(%L, %L, %L, null, %L, %L)', :'ops', 'technician', '+254700111333', 'Tech', 'ghost'),
                       'RD400', 'role_invalid', 'a technician needs in_house or contractor');
select tap.throws_hint(format('select identity.user_create(%L, %L, %L, null, %L, null)', :'ops', 'owner_user', :'owner_phone', 'Clone'),
                       'RD409', 'phone_in_use', 'a phone belongs to one user');

select identity.user_create(:'ops', 'owner_user', '+254700111222', null, 'New Owner', null) as created \gset
select is((select kind from identity.user_get(:'ops', :'created')), 'owner_user', 'the new customer can be read by staff');
select is((select phone from identity.user_get(:'created', :'created')), '+254700111222', 'a user can read itself');
select is((select has_password from identity.user_get(:'ops', :'created')), false, 'a customer has no password');
select tap.throws_hint(format('select identity.user_get(%L, %L)', :'owner', :'created'),
                       'RD403', 'permission_denied', 'one customer cannot read another');
select tap.throws_hint(format('select identity.user_get(%L, %L)', :'ops', gen_random_uuid()),
                       'RD404', 'user_unknown', 'an unknown user is not found');

select ok((select count(*) from identity.users_list(:'ops', '{"kind": "owner_user"}')) >= 2::bigint, 'staff list customers');
select is((select count(*) from identity.users_list(:'ops', format('{"q": "%s"}', :'owner_phone')::jsonb)), 1::bigint,
          'the q filter matches a phone prefix');
select identity.user_create(:'ops', 'owner_user', '+254700111444', null, 'Tap_Lit Owner', null);
select identity.user_create(:'ops', 'owner_user', '+254700111555', null, 'TapXLit Owner', null);
select is((select count(*) from identity.users_list(:'ops', '{"q": "tap_lit"}')), 1::bigint,
          'an underscore in q matches only an underscore');
select is((select count(*) from identity.users_list(:'ops', '{"q": "%"}')), 0::bigint,
          'a percent sign in q is not a wildcard');
select is((select count(*) from identity.users_list(:'ops', '{"q": "_"}')), 0::bigint,
          'nor is a lone underscore');
select tap.throws_hint(format('select * from identity.users_list(%L, %L)', :'ops', '{"nope": 1}'),
                       'RD400', 'filter_invalid', 'an unknown filter key is refused');

select session_id as s1 from identity.session_create(:'created', 'web', tap.hash('at-1'), tap.hash('rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.user_set_status(:'ops', :'created', 'disabled');
select is((select count(*) from identity.session_get_actor(tap.hash('at-1'))), 0::bigint, 'disabling signs the user out');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'ops', 'disabled'),
                       'RD403', 'permission_denied', 'disabling a staff user needs staff_manage, even your own');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'super', :'super', 'disabled'),
                       'RD409', 'self_disable', 'a super admin cannot disable itself');

select is(identity.phone_change_begin(:'owner', '+254700999888', tap.hash('pc-1'), interval '10 minutes'), 'sent',
          'a phone change starts with a code to the new number');
select is(identity.phone_change_complete(:'owner', tap.hash('wrong')), 'wrong', 'a wrong code does not change the phone');
select is(identity.phone_change_complete(:'owner', tap.hash('pc-1')), 'ok', 'the right code changes it');
select is((select phone from identity.users where id = :'owner'), '+254700999888', 'the new phone is stored');
select ok((select cooling_until from identity.users where id = :'owner') > now(), 'the change starts the cooling period');

select * from finish();
