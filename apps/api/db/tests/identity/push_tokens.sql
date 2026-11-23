-- Push tokens: set only from the actor's live mobile session on an active device, one per device, moved when
-- another device sends it, audited only on change; cleared on sign-out even from a locked device; disabled by the
-- worker and live again when the app sends it again; who may call what.
select plan(25);

select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as other \gset
select 'ExponentPushToken[' || md5('push-1') || ']' as t1 \gset
select 'ExponentPushToken[' || md5('push-2') || ']' as t2 \gset
select gen_random_uuid() as d1 \gset
select gen_random_uuid() as d2 \gset
select session_id as w1 from identity.session_create(:'owner', 'web', tap.hash('at-w1'), tap.hash('rt-w1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as w2 from identity.session_create(:'other', 'web', tap.hash('at-w2'), tap.hash('rt-w2'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.pin_device_register(:'owner', :'w1', :'d1', tap.hash('ds-1'), 'owner phone', 'android');
select identity.pin_device_register(:'other', :'w2', :'d2', tap.hash('ds-2'), 'other phone', 'ios');
select session_id as m1 from identity.session_create(:'owner', 'mobile', tap.hash('at-m1'), tap.hash('rt-m1'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d1', false, '1.2.3.4', 'tap-ua') \gset
select session_id as m2 from identity.session_create(:'other', 'mobile', tap.hash('at-m2'), tap.hash('rt-m2'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d2', false, '1.2.3.4', 'tap-ua') \gset

set role rada_api;
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', 'ExponentPushToken[]'),
                       'RD400', 'token_invalid', 'an empty token is refused');
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', 'https://evil.example/x'),
                       'RD400', 'token_invalid', 'anything outside Expo''s grammar is refused');
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'w1', :'t1'),
                       'RD403', 'not_mobile_session', 'a web session cannot set a push token');
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'other', :'m1', :'t1'),
                       'RD403', 'not_mobile_session', 'nor can another user name someone else''s session');
select lives_ok(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', :'t1'),
                'the owner sets a token from their phone');
select lives_ok(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', :'t1'),
                'and may send it again on every start');
select throws_ok(format('select identity.push_token_disable(%L, %L)', :'t1', 'device_not_registered'), '42501', null,
                 'the API cannot disable a token');
reset role;
select is((select row(device_id = :'d1', disabled_at is null)::text from identity.push_tokens where token = :'t1'),
          '(t,t)', 'the token is live on the owner''s device');
select is((select count(*)::integer from audit.log where actor = :'owner' and what = 'identity.push_token_set'), 1,
          'only the change is audited, not the repeat');

set role rada_api;
select identity.push_token_set(:'other', :'m2', :'t1');
reset role;
select is((select string_agg(device_id::text, ',') from identity.push_tokens where token = :'t1'), :'d2',
          'a token another device sends moves to it');
select is((select meta ->> 'moved_from' from audit.log where actor = :'other' and what = 'identity.push_token_set'),
          :'d1', 'and the audit row names the device it left');

set role rada_api;
select identity.push_token_set(:'owner', :'m1', :'t2');
reset role;
select is((select token from identity.push_tokens where device_id = :'d1'), :'t2', 'the owner''s phone holds its new token');

set role rada_worker;
select tap.throws_hint(format('select identity.push_token_disable(%L, %L)', :'t2', 'Not Registered'),
                       'RD400', 'reason_invalid', 'a reason is a snake_case code');
select ok(identity.push_token_disable(:'t2', 'device_not_registered'), 'the worker disables a token Expo forgot');
select ok(not identity.push_token_disable(:'t2', 'device_not_registered'), 'repeating it is a no-op');
select throws_ok(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', :'t2'), '42501', null,
                 'the worker cannot set a token');
reset role;
select is((select disabled_reason from identity.push_tokens where device_id = :'d1'), 'device_not_registered',
          'the token keeps why it was disabled');

set role rada_api;
select identity.push_token_set(:'owner', :'m1', :'t2');
reset role;
select ok((select disabled_at is null and disabled_reason is null from identity.push_tokens where device_id = :'d1'),
          'the app sending it again makes it live again');

update identity.devices set status = 'locked' where id = :'d1';
set role rada_api;
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'owner', :'m1', :'t2'),
                       'RD403', 'not_mobile_session', 'a locked device cannot set a token');
select tap.throws_hint(format('select identity.push_token_clear(%L, %L)', :'owner', :'w1'),
                       'RD403', 'not_mobile_session', 'a web session cannot clear one');
select ok(identity.push_token_clear(:'owner', :'m1'), 'but signing out of a locked phone still clears its token');
select ok(not identity.push_token_clear(:'owner', :'m1'), 'clearing again finds nothing');
reset role;
select is((select count(*)::integer from identity.push_tokens where device_id = :'d1'), 0, 'the token is gone');
select is((select count(*)::integer from audit.log where actor = :'owner' and what = 'identity.push_token_cleared'), 1,
          'only the clear that removed a token is audited');

update identity.sessions set revoked_at = now() where id = :'m2';
set role rada_api;
select tap.throws_hint(format('select identity.push_token_set(%L, %L, %L)', :'other', :'m2', :'t1'),
                       'RD403', 'not_mobile_session', 'a revoked session cannot set a token');
reset role;

select * from finish();
