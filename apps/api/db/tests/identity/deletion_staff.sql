-- Staff work the account deletion queue: only staff read it, oldest first and keyset paged; only staff who may edit
-- customers complete or decline; a decline needs a reason and ends the request; completing erases the person's
-- details, disables the account, ends memberships, signs them out, locks their phones and drops their push tokens;
-- the active owner of a tenant that still has other members cannot be erased.
select plan(27);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as sup \gset
select tap.mk_user('owner_user') as a \gset
select tap.mk_user('owner_user') as b \gset
select tap.mk_user('technician') as c \gset
select tap.mk_user('technician') as bm \gset
select tap.mk_tenant() as ta \gset
select tap.mk_tenant() as tb \gset
select tap.mk_member(:'ta', :'a', 'owner');
select tap.mk_member(:'tb', :'b', 'owner');
select tap.mk_member(:'tb', :'bm', 'member');

select id as ra from identity.deletion_request_open(:'a', null) \gset
select id as rb from identity.deletion_request_open(:'b', 'switching') \gset
select id as rc from identity.deletion_request_open(:'c', null) \gset
update identity.deletion_requests set requested_at = now() - interval '3 days' where id = :'ra';
update identity.deletion_requests set requested_at = now() - interval '2 days' where id = :'rb';
update identity.deletion_requests set requested_at = now() - interval '1 day' where id = :'rc';

select 'ExponentPushToken[' || md5('del-staff-a') || ']' as ta_token \gset
select gen_random_uuid() as da \gset
select session_id as wa from identity.session_create(:'a', 'web', tap.hash('at-wa'), tap.hash('rt-wa'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select identity.pin_device_register(:'a', :'wa', :'da', tap.hash('ds-a'), 'a phone', 'android');
update identity.devices set status = 'active' where id = :'da';
select session_id as ma from identity.session_create(:'a', 'mobile', tap.hash('at-ma'), tap.hash('rt-ma'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'da', false, '1.2.3.4', 'tap-ua') \gset
select identity.push_token_set(:'a', :'ma', :'ta_token');
insert into identity.pins(user_id, pin_hash) values (:'a', '$argon2id$v=19$m=65536,t=3,p=4$' || md5('del-pin-a'));

select tap.throws_hint(format('select * from identity.deletion_requests_list(%L)', :'a'),
                       'RD403', 'not_staff', 'an app user cannot read the queue');
select tap.throws_hint(format('select * from identity.deletion_requests_list(%L, null, null, 0)', :'ops'),
                       'RD400', 'limit_invalid', 'a limit below 1 is refused');
select tap.throws_hint(format('select * from identity.deletion_requests_list(%L, null, null, 101)', :'ops'),
                       'RD400', 'limit_invalid', 'a limit above 100 is refused');
select is((select count(*)::integer from identity.deletion_requests_list(:'sup')), 3,
          'support may read the queue');
select is(array(select user_id from identity.deletion_requests_list(:'ops', null, null, 2)),
          array[:'a', :'b']::uuid[], 'the first page holds the two oldest');
select requested_at as pb_at, id as pb_id from identity.deletion_requests_list(:'ops', null, null, 2)
    offset 1 limit 1 \gset
select is(array(select user_id from identity.deletion_requests_list(:'ops', :'pb_at', :'pb_id', 2)),
          array[:'c']::uuid[], 'the next page starts after the last row');

select tap.throws_hint(format('select * from identity.deletion_request_complete(%L, %L)', :'sup', :'ra'),
                       'RD403', 'permission_denied', 'support cannot complete a request');
select tap.throws_hint(format('select * from identity.deletion_request_decline(%L, %L, %L)', :'sup', :'rc', 'no'),
                       'RD403', 'permission_denied', 'support cannot decline a request');
select tap.throws_hint(format('select * from identity.deletion_request_decline(%L, %L, %L)', :'ops', :'rc', '   '),
                       'RD400', 'reason_invalid', 'a decline needs a reason');
select tap.throws_hint(format('select * from identity.deletion_request_decline(%L, %L, %L)', :'ops', :'rc',
                              repeat('x', 201)),
                       'RD400', 'reason_invalid', 'a decline reason over 200 characters is refused');
select tap.throws_hint(format('select * from identity.deletion_request_decline(%L, %L, %L)', :'ops',
                              gen_random_uuid(), 'no'),
                       'RD404', 'deletion_request_not_found', 'declining an unknown request is 404');
select tap.throws_hint(format('select * from identity.deletion_request_complete(%L, %L)', :'ops', gen_random_uuid()),
                       'RD404', 'deletion_request_not_found', 'completing an unknown request is 404');

select is((select status from identity.deletion_request_decline(:'ops', :'rc', '  asked by mistake  ')), 'declined',
          'ops declines a request');
select is((select decline_reason from identity.deletion_requests where id = :'rc'), 'asked by mistake',
          'with the reason trimmed');
select tap.throws_hint(format('select * from identity.deletion_request_complete(%L, %L)', :'ops', :'rc'),
                       'RD409', 'deletion_request_state', 'a declined request cannot be completed');
select is((select status || ':' || (phone is not null or email is not null)::text from identity.users where id = :'c'), 'active:true',
          'the declined person keeps their account');

select tap.throws_hint(format('select * from identity.deletion_request_complete(%L, %L)', :'ops', :'rb'),
                       'RD409', 'sole_owner', 'the owner of a tenant with other members cannot be erased');
select is((select r.status || ':' || m.status from identity.deletion_requests r, tenancy.memberships m
           where r.id = :'rb' and m.user_id = :'b'), 'open:active', 'the refusal changed nothing');

select is((select status from identity.deletion_request_complete(:'ops', :'ra')), 'completed',
          'ops completes a lone owner''s request');
select is((select row(name, phone, email, status)::text from identity.users where id = :'a'), '(,,,disabled)',
          'the name, phone and email are erased and the account disabled');
select is((select count(*)::integer from identity.sessions where user_id = :'a' and revoked_at is null), 0,
          'every session is revoked');
select is((select count(*)::integer from identity.push_tokens t join identity.devices d on d.id = t.device_id
           where d.user_id = :'a'), 0, 'the push tokens are gone');
select is((select string_agg(distinct status, ',') from identity.devices where user_id = :'a'), 'locked',
          'the phones are locked');
select is((select count(*)::integer from identity.pins where user_id = :'a'), 0, 'the PIN hash is gone');
select is((select status from tenancy.memberships where user_id = :'a'), 'removed', 'the membership ended');
select is((select meta->>'user_id' from audit.log where actor = :'ops' and what = 'identity.deletion_completed'),
          :'a'::text, 'the completion is audited');
select is(array(select user_id from identity.deletion_requests_list(:'ops')), array[:'b']::uuid[],
          'only the refused request is still queued');

select * from finish();
