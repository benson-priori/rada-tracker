-- Account deletion requests: opened by an app user with an optional reason, one open per person, a repeat returns it;
-- every call signs the person out everywhere (sessions, step-up grants, push tokens) and leaves others alone; only the
-- caller's own request is read back; staff cannot open one; who may call what.
select plan(22);

select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('technician') as other \gset
select tap.mk_user('staff', 'ops') as ops \gset
select 'ExponentPushToken[' || md5('del-1') || ']' as t1 \gset
select 'ExponentPushToken[' || md5('del-2') || ']' as t2 \gset
select gen_random_uuid() as d1 \gset
select gen_random_uuid() as d2 \gset
select session_id as w1 from identity.session_create(:'owner', 'web', tap.hash('at-w1'), tap.hash('rt-w1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as w2 from identity.session_create(:'other', 'web', tap.hash('at-w2'), tap.hash('rt-w2'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.pin_device_register(:'owner', :'w1', :'d1', tap.hash('ds-1'), 'owner phone', 'android');
select identity.pin_device_register(:'other', :'w2', :'d2', tap.hash('ds-2'), 'other phone', 'ios');
update identity.devices set status = 'active' where id in (:'d1', :'d2');
select session_id as m1 from identity.session_create(:'owner', 'mobile', tap.hash('at-m1'), tap.hash('rt-m1'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d1', false, '1.2.3.4', 'tap-ua') \gset
select session_id as m2 from identity.session_create(:'other', 'mobile', tap.hash('at-m2'), tap.hash('rt-m2'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d2', false, '1.2.3.4', 'tap-ua') \gset
select identity.push_token_set(:'owner', :'m1', :'t1');
select identity.push_token_set(:'other', :'m2', :'t2');
select identity.stepup_grant(:'m1', now() + interval '5 minutes');

select tap.throws_hint(format('select * from identity.deletion_request_open(%L, %L)', :'owner', repeat('x', 201)),
                       'RD400', 'reason_invalid', 'a reason longer than 200 characters is refused');
select tap.throws_hint(format('select * from identity.deletion_request_open(%L, null)', :'ops'),
                       'RD403', 'not_mobile_user', 'a staff account cannot ask from an app');
select is((select count(*)::integer from identity.deletion_requests), 0, 'neither refusal stored a request');
select is((select count(*)::integer from identity.sessions where user_id = :'owner' and revoked_at is not null), 0,
          'nor signed anyone out');

select * from identity.deletion_request_open(:'owner', '  moving to another app  ') \gset r1_
select is(:'r1_created'::boolean, true, 'the first request is created');
select is(:'r1_status'::text, 'open', 'and is open');
select is(:'r1_reason'::text, 'moving to another app', 'with the reason trimmed');
select is(:'r1_due_by'::timestamptz, :'r1_requested_at'::timestamptz + interval '30 days', 'due 30 days after asking');
select is((select count(*)::integer from identity.sessions
           where user_id = :'owner' and revoked_at is null), 0, 'every session of the person is revoked, this one too');
select is((select count(*)::integer from identity.session_get_actor(tap.hash('at-m1'))), 0,
          'the calling token no longer signs in');
select is((select count(*)::integer from identity.stepup_grants where session_id = :'m1'), 0,
          'the step-up grant is gone');
select is((select count(*)::integer from identity.push_tokens where device_id = :'d1'), 0, 'the push token is deleted');
select is((select count(*)::integer from identity.sessions where user_id = :'other' and revoked_at is null), 2,
          'another person''s sessions are untouched');
select is((select count(*)::integer from identity.push_tokens where device_id = :'d2'), 1,
          'and their push token too');
select is((select meta->>'request_id' from audit.log where actor = :'owner' and what = 'identity.deletion_requested'),
          :'r1_id', 'the request is audited');

select session_id as m3 from identity.session_create(:'owner', 'mobile', tap.hash('at-m3'), tap.hash('rt-m3'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d1', false, '1.2.3.4', 'tap-ua') \gset
select * from identity.deletion_request_open(:'owner', '') \gset r2_
select is(:'r2_created'::boolean, false, 'a repeat while one is open creates nothing');
select is(:'r2_id'::text, :'r1_id', 'it returns the open request');
select is(:'r2_reason'::text, 'moving to another app', 'and keeps its reason');
select is((select revoked_at is not null from identity.sessions where id = :'m3'), true, 'and signs out again');
select is((select count(*)::integer from audit.log where actor = :'owner' and what = 'identity.deletion_requested'), 1,
          'a repeat is not audited again');

select is((select id::text from identity.deletion_request_get(:'owner')), :'r1_id', 'the person reads their request');
select is((select count(*)::integer from identity.deletion_request_get(:'other')), 0,
          'another person reads none, not someone else''s');

select * from finish();
