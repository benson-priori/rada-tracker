-- identity sessions: creation rules, actor resolution, idle and absolute expiry, refresh rotation with reuse
-- detection, revocation and listing.
select plan(21);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('staff', 'ops') as staff \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.hash('at-1') as at1 \gset
select tap.hash('rt-1') as rt1 \gset
select tap.hash('at-2') as at2 \gset
select tap.hash('rt-2') as rt2 \gset
select tap.hash('at-3') as at3 \gset
select tap.hash('rt-3') as rt3 \gset

select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, %L, %L)',
                              :'owner', 'desktop', :'at1', :'rt1', '1.2.3.4', 'tap'),
                       'RD400', 'kind_invalid', 'an unknown session kind is refused');
select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, %L, %L)',
                              :'owner', 'staff', :'at1', :'rt1', '1.2.3.4', 'tap'),
                       'RD400', 'kind_invalid', 'an owner user cannot open a staff session');
select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, %L, %L)',
                              :'owner', 'web', 'short', :'rt1', '1.2.3.4', 'tap'),
                       'RD400', 'hash_invalid', 'a malformed token hash is refused');
select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 10, now() + interval ''12 hours'', null, false, %L, %L)',
                              :'owner', 'web', :'at1', :'rt1', '1.2.3.4', 'tap'),
                       'RD400', 'lifetime_invalid', 'an idle timeout under a minute is refused');
select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', %L, false, %L, %L)',
                              :'owner', 'mobile', :'at1', :'rt1', gen_random_uuid(), '1.2.3.4', 'tap'),
                       'RD404', 'device_unknown', 'a mobile session needs a registered device');
select tap.throws_hint(format('select * from identity.session_create(%L, %L, %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, %L, %L)',
                              gen_random_uuid(), 'web', :'at1', :'rt1', '1.2.3.4', 'tap'),
                       'RD404', 'user_unknown', 'an unknown user is refused');

select session_id as s1, new_device as nd1
from identity.session_create(:'owner', 'web', :'at1', :'rt1', now() + interval '15 minutes', 1800,
                             now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select ok(:'nd1'::boolean, 'the first session from a user agent is a new device');
select is((select session_id from identity.session_create(:'owner', 'web', :'at1', :'rt1', now() + interval '15 minutes', 1800,
                                                          now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua')),
          :'s1'::uuid, 'the same token hash returns the existing session');
select session_id as s2, new_device as nd2
from identity.session_create(:'owner', 'web', :'at2', :'rt2', now() + interval '15 minutes', 1800,
                             now() + interval '12 hours', null, true, '1.2.3.4', 'tap-ua') \gset
select ok(not :'nd2'::boolean, 'a second session from the same user agent is not a new device');

select is((select user_id from identity.session_get_actor(:'at1')), :'owner'::uuid, 'the actor resolves from the token hash');
select is((select memberships -> 0 ->> 'role' from identity.session_get_actor(:'at1')), 'owner', 'memberships carry the tenant role');
select is((select count(*) from identity.session_get_actor(tap.hash('nothing'))), 0::bigint, 'an unknown hash resolves to nothing');
select is((select count(*) from identity.sessions_list(:'owner')), 2::bigint, 'both live sessions are listed');

update identity.sessions set last_seen = now() - interval '1 hour' where id = :'s2';
select is((select count(*) from identity.session_get_actor(:'at2')), 0::bigint, 'an idle session no longer resolves');
update identity.sessions set last_seen = now(), absolute_expires_at = now() - interval '1 minute' where id = :'s2';
select is((select count(*) from identity.session_get_actor(:'at2')), 0::bigint, 'a session past its absolute lifetime no longer resolves');

select is((select outcome from identity.session_refresh(:'rt1', :'at3', :'rt3', now() + interval '15 minutes', null, '1.2.3.4', 'tap-ua')),
          'rotated', 'a current refresh hash rotates');
select is((select user_id from identity.session_get_actor(:'at3')), :'owner'::uuid, 'the rotated access token resolves');
select is((select outcome from identity.session_refresh(:'rt1', tap.hash('at-4'), tap.hash('rt-4'), now() + interval '15 minutes', null, '1.2.3.4', 'tap-ua')),
          'reused', 'presenting the previous refresh hash is reuse');
select is((select count(*) from identity.session_get_actor(:'at3')), 0::bigint, 'reuse revoked the whole session');

select ok(identity.session_revoke(:'owner', :'s2'), 'the owner revokes its own session');
select ok(not identity.session_revoke(:'owner', :'s2'), 'revoking twice is false');

select * from finish();
