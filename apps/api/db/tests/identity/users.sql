-- identity users: who may create which kind, the uniqueness rules, reading and listing, disabling (which signs the
-- user out everywhere) and the two-step phone change.
select plan(40);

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
select is((select count(*) from identity.users_list(:'ops', format('{"q": "%s"}', right(:'owner_phone', 6))::jsonb)), 1::bigint,
          'q finds any part of a phone number');
select is(identity.users_count(:'ops', format('{"q": "%s", "limit": 1, "offset": 5}', :'owner_phone')::jsonb), 1::bigint,
          'the count takes the same filter and ignores its page');
select is((select count(*) from identity.users_list(:'ops', format('{"q": "%s", "offset": 1}', :'owner_phone')::jsonb)), 0::bigint,
          'a page past the end is empty');
select is((select count(*) from identity.users_list(:'ops', '{"q": "_"}') u
            where strpos(coalesce(u.name, '') || coalesce(u.email, ''), '_') = 0), 0::bigint,
          'nor is a lone underscore: it finds only the users whose details hold one');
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

select count(*) as pc_logged from identity.login_events where user_id = :'owner' and kind = 'phone_change' \gset
select is(identity.phone_change_complete(:'owner', tap.hash('pc-1')), 'expired',
          'once the change is done its code is spent, inside its lifetime too');
select is((select count(*) from generate_series(1, 6) g
           where identity.phone_change_complete(:'owner', tap.hash('any-' || g)) = 'expired'), 6::bigint,
          'every other code is expired too, and six of them do not lock');
select ok((select c.wrong = 0 and c.locked_until is null and c.code_hash is null and c.new_phone = '+254700999888'
           from identity.phone_changes c where c.user_id = :'owner' and c.completed_at is not null),
          'the completed change is left as it was');
select is((select old_phone from identity.phone_change_notice(:'owner')), :'owner_phone',
          'so the notice can still reach the number that was replaced');
select is((select phone from identity.users where id = :'owner'), '+254700999888', 'and the phone stays the new one');
select is((select count(*) from identity.login_events where user_id = :'owner' and kind = 'phone_change'),
          :'pc_logged'::bigint, 'and none of those attempts is logged as one');
select tap.throws_hint(format('select identity.phone_change_begin(%L, %L, %L, %L)', :'owner', '+254700999666',
                                     tap.hash('pc-3'), '10 minutes'),
                       'RD403', 'cooling_period', 'a second change waits until the cooling period is over');
select is((select count(*) from identity.rate_limit_hits where key = 'phone_change:' || :'owner'), 1::bigint,
          'and the refused begin is not counted');
select is((select old_phone from identity.phone_change_notice(:'owner')), :'owner_phone',
          'so the number put aside for the notice stays');

select tap.mk_user('owner_user') as owner2 \gset
select is((select array_agg(identity.phone_change_begin(:'owner2', '+254700999888', tap.hash('pc-2-' || g), interval '10 minutes'))
           from generate_series(1, 3) g), array['phone_in_use', 'phone_in_use', 'phone_in_use'],
          'a taken number is refused');
select is(identity.phone_change_begin(:'owner2', '+254700999777', tap.hash('pc-2-4'), interval '10 minutes'), 'limited',
          'and each refusal counts against the hourly limit, so a free number after three is limited');
select is(identity.phone_change_begin(:'owner2', '+254700999888', tap.hash('pc-2-5'), interval '10 minutes'), 'limited',
          'a taken number past the limit answers limited too');

select * from finish();
