-- PINs: the first one only from the user's own mobile session; a try counted before the API checks the hash, the
-- limit sets a lock that refuses every try until it passes, a right PIN clears the count; a reset on the user's own
-- active phone sets the new PIN, clears the lock, revokes every session and deletes the other phones' push tokens;
-- rate_limit_clear ends a wait early; who may call what.
select plan(53);

select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as other \gset
select '$argon2id$v=19$m=65536,t=3,p=4$' || md5('pin-1') as h1 \gset
select '$argon2id$v=19$m=65536,t=3,p=4$' || md5('pin-2') as h2 \gset
select 'ExponentPushToken[' || md5('pin-push-1') || ']' as t1 \gset
select 'ExponentPushToken[' || md5('pin-push-2') || ']' as t2 \gset
select 'ExponentPushToken[' || md5('pin-push-3') || ']' as t3 \gset
select gen_random_uuid() as d1 \gset
select gen_random_uuid() as d2 \gset
select gen_random_uuid() as d3 \gset
select session_id as w1 from identity.session_create(:'owner', 'web', tap.hash('at-pw1'), tap.hash('rt-pw1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as w3 from identity.session_create(:'other', 'web', tap.hash('at-pw3'), tap.hash('rt-pw3'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.pin_device_register(:'owner', :'w1', :'d1', tap.hash('pin-ds-1'), 'owner phone', 'android');
select identity.pin_device_register(:'owner', :'w1', :'d2', tap.hash('pin-ds-2'), 'owner tablet', 'android');
select identity.pin_device_register(:'other', :'w3', :'d3', tap.hash('pin-ds-3'), 'other phone', 'ios');
select session_id as m1 from identity.session_create(:'owner', 'mobile', tap.hash('at-pm1'), tap.hash('rt-pm1'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d1', false, '1.2.3.4', 'tap-ua') \gset
select session_id as m2 from identity.session_create(:'owner', 'mobile', tap.hash('at-pm2'), tap.hash('rt-pm2'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d2', false, '1.2.3.4', 'tap-ua') \gset
select session_id as m3 from identity.session_create(:'other', 'mobile', tap.hash('at-pm3'), tap.hash('rt-pm3'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d3', false, '1.2.3.4', 'tap-ua') \gset

set role rada_api;
select tap.throws_hint(format('select identity.pin_set_first(%L, %L, %L)', :'owner', :'m1', 'plain-text'),
                       'RD400', 'hash_invalid', 'only an argon2id hash is stored');
select tap.throws_hint(format('select identity.pin_set_first(%L, %L, %L)', :'owner', :'w1', :'h1'),
                       'RD403', 'not_mobile_session', 'a web session cannot set the first PIN');
select tap.throws_hint(format('select identity.pin_set_first(%L, %L, %L)', :'other', :'m1', :'h1'),
                       'RD403', 'not_mobile_session', 'nor can another user name someone else''s phone session');
select ok(not identity.pin_status(:'owner'), 'no PIN yet');
select ok(identity.pin_set_first(:'owner', :'m1', :'h1'), 'the first PIN is stored from the owner''s phone');
select ok(not identity.pin_set_first(:'owner', :'m2', :'h2'), 'a second first PIN is refused');
select ok(identity.pin_status(:'owner'), 'the owner has a PIN now');
select throws_ok('select pin_hash from identity.pins', '42501', null, 'the API never reads a PIN hash directly');
reset role;
select is((select pin_hash from identity.pins where user_id = :'owner'), :'h1', 'the first hash stays');
select is((select count(*)::integer from audit.log where actor = :'owner' and what = 'identity.pin_set'), 1,
          'setting it is audited once');
select throws_ok(format('insert into identity.pins(user_id, pin_hash) values (%L, %L)', :'other', 'plain-text'),
                 '23514', null, 'the table itself refuses anything but an argon2id hash');

set role rada_api;
select tap.throws_hint(format('select * from identity.pin_verify_begin(%L, %L, 3, %L, %L, %L)',
                              :'d1', 'short', '15 minutes', '1.2.3.4', 'tap-ua'),
                       'RD400', 'hash_invalid', 'a secret hash is 64 hex chars');
select tap.throws_hint(format('select * from identity.pin_verify_begin(%L, %L, 0, %L, %L, %L)',
                              :'d1', tap.hash('pin-ds-1'), '15 minutes', '1.2.3.4', 'tap-ua'),
                       'RD400', 'limit_invalid', 'at least one try');
select tap.throws_hint(format('select * from identity.pin_verify_begin(%L, %L, 3, %L, %L, %L)',
                              :'d1', tap.hash('pin-ds-1'), '30 seconds', '1.2.3.4', 'tap-ua'),
                       'RD400', 'limit_invalid', 'a lock of at least a minute');
select tap.throws_hint(format('select * from identity.pin_verify_begin(%L, %L, 3, %L, %L, %L)',
                              :'d1', tap.hash('pin-ds-1'), '2 days', '1.2.3.4', 'tap-ua'),
                       'RD400', 'limit_invalid', 'and of at most a day');
select is((select outcome from identity.pin_verify_begin(:'d1', tap.hash('wrong'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          'invalid_device', 'a wrong secret is an unknown phone');
select is((select row(outcome, user_id)::text
           from identity.pin_verify_begin(gen_random_uuid(), tap.hash('pin-ds-1'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(invalid_device,)', 'so is an unknown phone, naming nobody');
select is((select outcome from identity.pin_verify_begin(:'d3', tap.hash('pin-ds-3'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          'no_pin', 'a phone whose user has no PIN says so to its holder');
select is((select row(outcome, user_id = :'owner', pin_hash = :'h1', locked_until is null)::text
           from identity.pin_verify_begin(:'d1', tap.hash('pin-ds-1'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(check,t,t,t)', 'the first try hands the API the hash to check');
reset role;
select is((select wrong::integer from identity.pins where user_id = :'owner'), 1, 'and is counted before the check');

set role rada_api;
select is(identity.pin_verify_end(:'owner', false, :'d1', '1.2.3.4', 'tap-ua'), null::timestamptz,
          'a wrong PIN under the limit is no lock');
select is((select row(outcome, locked_until is null)::text
           from identity.pin_verify_begin(:'d2', tap.hash('pin-ds-2'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(check,t)', 'the count is the user''s, from any of their phones');
select is(identity.pin_verify_end(:'owner', false, :'d2', '1.2.3.4', 'tap-ua'), null::timestamptz,
          'the second wrong PIN is no lock either');
select is((select row(outcome, locked_until = now() + interval '15 minutes')::text
           from identity.pin_verify_begin(:'d1', tap.hash('pin-ds-1'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(check,t)', 'the try that reaches the limit sets the lock before the check');
select is(identity.pin_verify_end(:'owner', false, :'d1', '1.2.3.4', 'tap-ua'), now() + interval '15 minutes',
          'and its wrong answer reports the lock');
select is((select row(outcome, locked_until = now() + interval '15 minutes', pin_hash)::text
           from identity.pin_verify_begin(:'d1', tap.hash('pin-ds-1'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(locked,t,)', 'while it lasts no try is checked, the right PIN included');
reset role;
select is((select wrong::integer from identity.pins where user_id = :'owner'), 3, 'a refused try is not counted');
select is((select count(*)::integer from core.events
           where aggregate = 'security:pin_locked' and payload ->> 'subject' = :'owner'), 1,
          'reaching the limit raises one security alert');
select is((select string_agg(outcome, ',' order by id) from identity.login_events
           where kind = 'pin_verify' and user_id = :'owner'),
          'wrong,wrong,locked,locked', 'every try but a right one leaves a login event');

update identity.pins set locked_until = now() - interval '1 second' where user_id = :'owner';
set role rada_api;
select is((select row(outcome, locked_until is null)::text
           from identity.pin_verify_begin(:'d1', tap.hash('pin-ds-1'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          '(check,t)', 'a lock that has passed starts the count again');
select is(identity.pin_verify_end(:'owner', true, :'d1', '1.2.3.4', 'tap-ua'), null::timestamptz,
          'a right PIN answers no lock');
reset role;
select is((select row(wrong, locked_until is null)::text from identity.pins where user_id = :'owner'), '(0,t)',
          'and clears the count');
set role rada_api;
select tap.throws_hint(format('select identity.pin_verify_end(%L, true, %L, %L, %L)', :'other', :'d3', '1.2.3.4', 'tap-ua'),
                       'RD404', 'user_unknown', 'there is nothing to end for a user without a PIN');

select identity.push_token_set(:'owner', :'m1', :'t1');
select identity.push_token_set(:'owner', :'m2', :'t2');
select identity.push_token_set(:'other', :'m3', :'t3');
reset role;
update identity.pins set wrong = 3, locked_until = now() + interval '15 minutes' where user_id = :'owner';
set role rada_api;
select tap.throws_hint(format('select identity.pin_reset(%L, %L, %L, %L, %L, %L)',
                              :'owner', :'d1', tap.hash('pin-ds-1'), 'plain-text', '1.2.3.4', 'tap-ua'),
                       'RD400', 'hash_invalid', 'a reset stores only an argon2id hash');
select tap.throws_hint(format('select identity.pin_reset(%L, %L, %L, %L, %L, %L)',
                              :'owner', :'d3', tap.hash('pin-ds-3'), :'h2', '1.2.3.4', 'tap-ua'),
                       'RD404', 'device_unknown', 'another user''s phone cannot reset it, even with its own secret');
select tap.throws_hint(format('select identity.pin_reset(%L, %L, %L, %L, %L, %L)',
                              :'owner', :'d1', tap.hash('wrong'), :'h2', '1.2.3.4', 'tap-ua'),
                       'RD404', 'device_unknown', 'nor the owner''s phone without its secret');
select is(identity.pin_reset(:'owner', :'d1', tap.hash('pin-ds-1'), :'h2', '1.2.3.4', 'tap-ua'), 2,
          'a reset counts the sessions it ended away from this phone: the web and the tablet');
reset role;
select is((select row(pin_hash = :'h2', wrong, locked_until is null)::text from identity.pins where user_id = :'owner'),
          '(t,0,t)', 'the new PIN is set and the lock is gone');
select is((select count(*)::integer from identity.sessions where user_id = :'owner' and revoked_at is null), 0,
          'every session of the user is revoked, this phone''s older one too');
select is((select string_agg(device_id::text, ',') from identity.push_tokens where device_id in (:'d1', :'d2')), :'d1',
          'only this phone keeps its push token');
select is((select count(*)::integer from identity.push_tokens where device_id = :'d3'), 1,
          'another user''s token is untouched');
select ok((select revoked_at is null from identity.sessions where id = :'m3'), 'and so is their session');
select is((select meta from audit.log where actor = :'owner' and what = 'identity.pin_reset'),
          jsonb_build_object('device_id', :'d1'::uuid, 'sessions_ended', 2, 'push_tokens_removed', 1),
          'the reset is audited with what it ended');
select is((select count(*)::integer from identity.login_events
           where kind = 'pin_reset' and outcome = 'ok' and user_id = :'owner'), 1, 'and logged as a sign-in event');

update identity.devices set status = 'locked' where id = :'d2';
set role rada_api;
select is((select outcome from identity.pin_verify_begin(:'d2', tap.hash('pin-ds-2'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          'phone_locked', 'a locked phone is told so, holding its own secret');
reset role;
update identity.devices set status = 'pending' where id = :'d2';
set role rada_api;
select is((select outcome from identity.pin_verify_begin(:'d2', tap.hash('pin-ds-2'), 3, '15 minutes', '1.2.3.4', 'tap-ua')),
          'phone_pending', 'and a waiting one');
reset role;
select is((select wrong::integer from identity.pins where user_id = :'owner'), 0,
          'a phone that may not sign in never counts a try');

select identity.rate_limit_hit('tap:pin-gap', 30, 1);
select is((select r.allowed from identity.rate_limit_hit('tap:pin-gap', 30, 1) r), false, 'a one-hit window is spent');
set role rada_api;
select lives_ok('select identity.rate_limit_clear(''tap:pin-gap'')', 'the API clears a wait that no longer applies');
select tap.throws_hint('select identity.rate_limit_clear('''')', 'RD400', 'key_invalid', 'an empty key is refused');
reset role;
select is((select r.allowed from identity.rate_limit_hit('tap:pin-gap', 30, 1) r), true, 'and the next hit is allowed');

set role rada_worker;
select throws_ok(format('select identity.pin_reset(%L, %L, %L, %L, %L, %L)',
                        :'owner', :'d1', tap.hash('pin-ds-1'), :'h1', '1.2.3.4', 'tap-ua'),
                 '42501', null, 'the worker cannot reset a PIN');
select throws_ok(format('select * from identity.pin_verify_begin(%L, %L, 3, %L, %L, %L)',
                        :'d1', tap.hash('pin-ds-1'), '15 minutes', '1.2.3.4', 'tap-ua'),
                 '42501', null, 'nor start a PIN try');
reset role;

select * from finish();
