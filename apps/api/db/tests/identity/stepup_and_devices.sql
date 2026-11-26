-- Step-up grants and SMS codes, and mobile device registration, verification, lockout, staff approval and decline.
select plan(63);

select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('technician') as tech \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select session_id as s1 from identity.session_create(:'owner', 'web', tap.hash('at-1'), tap.hash('rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset

select tap.throws_hint(format('select identity.stepup_grant(%L, now() + interval ''5 minutes'')', gen_random_uuid()),
                       'RD404', 'session_unknown', 'a grant needs a live session');
select tap.throws_hint(format('select identity.stepup_grant(%L, now() - interval ''1 minute'')', :'s1'),
                       'RD400', 'lifetime_invalid', 'a grant cannot end in the past');
select identity.stepup_grant(:'s1', now() + interval '5 minutes');
select ok((select stepped_up from identity.session_get_actor(tap.hash('at-1'))), 'the actor is stepped up');
select ok((select stepped_up_until from identity.session_get_actor(tap.hash('at-1'))) > now(), 'the grant end is reported');
update identity.stepup_grants set until = now() - interval '1 minute' where session_id = :'s1';
select ok(not (select stepped_up from identity.session_get_actor(tap.hash('at-1'))), 'an expired grant does not count');

select is((select outcome from identity.stepup_code_issue(:'s1', tap.hash('c-1'), interval '5 minutes')), 'sent', 'a step-up code is stored');
select is((select phone from identity.stepup_code_issue(:'s1', tap.hash('c-1'), interval '5 minutes')), tap.phone_of(:'owner'),
          'the phone to send it to comes back');
select is((select outcome from identity.stepup_code_issue(:'s1', tap.hash('c-1'), interval '5 minutes')), 'sent', 'three per hour are allowed');
select is((select outcome from identity.stepup_code_issue(:'s1', tap.hash('c-1'), interval '5 minutes')), 'limited', 'the fourth is refused');
select is(identity.stepup_code_verify(:'s1', tap.hash('wrong')), 'wrong', 'a wrong code is wrong');
select is(identity.stepup_code_verify(:'s1', tap.hash('c-1')), 'ok', 'the right code is accepted');
select is(identity.stepup_code_verify(:'s1', tap.hash('c-1')), 'expired', 'the code is single use');

select gen_random_uuid() as d1 \gset
select gen_random_uuid() as d2 \gset
select gen_random_uuid() as d3 \gset
select tap.throws_hint(format('select identity.pin_device_register(%L, %L, %L, %L, %L, %L)',
                              :'ops', :'s1', :'d1', tap.hash('ds-1'), 'phone', 'android'),
                       'RD403', 'not_mobile_user', 'staff do not register mobile devices');
select tap.throws_hint(format('select identity.pin_device_register(%L, %L, %L, %L, %L, %L)',
                              :'owner', :'s1', :'d1', tap.hash('ds-1'), 'phone', 'symbian'),
                       'RD400', 'platform_invalid', 'the platform must be android or ios');
select is(identity.pin_device_register(:'owner', :'s1', :'d1', tap.hash('ds-1'), 'owner phone', 'android'), 'active',
          'an owner user registers an active device');
select ok((select cooling_until from identity.users where id = :'owner') > now(), 'registering starts the cooling period');
select ok(identity.pin_device_verify(:'owner', :'d1', tap.hash('ds-1')), 'the device proves itself with its secret');
select ok(not identity.pin_device_verify(:'owner', :'d1', tap.hash('other')), 'a wrong secret does not');
select ok(not identity.pin_device_verify(:'tech', :'d1', tap.hash('ds-1')),
          'another user holding the device and its secret does not');
select ok(not identity.pin_device_verify(:'owner', gen_random_uuid(), tap.hash('ds-1')), 'nor an unknown device');
select is(identity.pin_device_refusal(:'owner', :'d1', tap.hash('ds-1')), null, 'an active device has nothing to refuse');

select is(identity.pin_device_register(:'tech', :'s1', :'d2', tap.hash('ds-2'), 'tech phone', 'android'), 'active',
          'a technician registers a first device');
select is(identity.pin_device_register(:'tech', :'s1', :'d3', tap.hash('ds-3'), 'second phone', 'android'), 'pending',
          'a second technician device waits for approval');
select ok(not identity.pin_device_verify(:'tech', :'d3', tap.hash('ds-3')), 'a waiting phone does not sign in');
select is(identity.pin_device_refusal(:'tech', :'d3', tap.hash('ds-3')), 'pending', 'and says it waits to its own secret');
select is(identity.pin_device_refusal(:'tech', :'d3', tap.hash('other')), null, 'but to no other secret');
select is(identity.pin_device_refusal(:'owner', :'d3', tap.hash('ds-3')), null, 'nor to another user');
select is(identity.pin_device_refusal(:'tech', gen_random_uuid(), tap.hash('ds-3')), null, 'nor for an unknown device');

select tap.mk_user('technician') as tech2 \gset
select gen_random_uuid() as d4 \gset
select gen_random_uuid() as d5 \gset
select gen_random_uuid() as d6 \gset
select identity.pin_device_register(:'tech2', :'s1', :'d5', tap.hash('ds-5'), 'tech2 phone', 'ios');
select identity.pin_device_register(:'tech2', :'s1', :'d6', tap.hash('ds-6'), 'tech2 new phone', 'ios');
update identity.devices set created_at = now() - interval '1 hour' where id = :'d6';
insert into identity.devices(id, user_id, secret_hash, name, platform, status)
values (:'d4', :'owner', tap.hash('ds-4'), 'owner spare', 'ios', 'pending');

select is((select row(device_id, user_id, name, platform, technician_name, technician_phone, technician_status, total)::text
           from identity.pin_devices_pending(:'ops', :'tech')),
          row(:'d3'::uuid, :'tech'::uuid, 'second phone', 'android', (select name from identity.users where id = :'tech'),
              tap.phone_of(:'tech'), 'active', 1::bigint)::text,
          'a waiting phone is listed with the technician who registered it');
select is(array(select device_id from identity.pin_devices_pending(:'ops')), array[:'d6', :'d3']::uuid[],
          'every technician''s waiting phone is listed oldest first, and no owner''s');
select is(array(select row(device_id, total)::text from identity.pin_devices_pending(:'ops', null, 1)),
          array[row(:'d6'::uuid, 2::bigint)::text], 'a page of one still counts every waiting phone');
select tap.throws_hint(format('select * from identity.pin_devices_pending(%L, null, 0)', :'ops'),
                       'RD400', 'limit_invalid', 'a page holds at least one phone');
select tap.throws_hint(format('select * from identity.pin_devices_pending(%L, null, 101)', :'ops'),
                       'RD400', 'limit_invalid', 'and at most a hundred');
select tap.throws_hint(format('select * from identity.pin_devices_pending(%L)', :'finance'),
                       'RD403', 'permission_denied', 'finance cannot see waiting phones');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'finance', :'tech', :'d3'),
                       'RD403', 'permission_denied', 'nor approve one');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'ops', :'tech', :'d6'),
                       'RD404', 'device_unknown', 'another technician''s phone is unknown');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'ops', :'tech', gen_random_uuid()),
                       'RD404', 'device_unknown', 'and so is a phone nobody registered');

select is(identity.pin_device_approve(:'ops', :'tech', :'d3'), true, 'approving the waiting phone reports a change');
select is((select string_agg(status, ' ' order by status) from identity.devices where user_id = :'tech'),
          'active locked', 'approval makes the new device the only active one');
update identity.devices set approved_at = now() - interval '1 hour' where id = :'d3';
select is(identity.pin_device_approve(:'ops', :'tech', :'d3'), false, 'approving the active phone again changes nothing');
select is((select count(*)::int from audit.log where what = 'identity.device_approved' and meta ->> 'device_id' = :'d3'),
          1, 'and writes no second audit row');
select is((select approved_at from identity.devices where id = :'d3'), now() - interval '1 hour',
          'nor moves the approval time');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'ops', :'tech', :'d2'),
                       'RD409', 'device_not_pending', 'the locked old phone cannot be approved back');
select is((select string_agg(status, ' ' order by status) from identity.devices where user_id = :'tech'),
          'active locked', 'so the new phone stays the only active one');
select is((select count(*)::int from identity.pin_devices_pending(:'ops', :'tech')), 0,
          'the approved phone no longer waits');
select is((select count(*)::int from audit.log where what = 'users.viewed' and actor = :'ops'), 0,
          'listing waiting phones writes no read audit row');

select gen_random_uuid() as d7 \gset
select gen_random_uuid() as d8 \gset
select gen_random_uuid() as d9 \gset
select identity.pin_device_register(:'tech', :'s1', :'d7', tap.hash('ds-7'), 'stranger phone', 'android');
select identity.pin_device_register(:'tech', :'s1', :'d8', tap.hash('ds-8'), 'replacement', 'android');
select identity.pin_device_register(:'tech', :'s1', :'d9', tap.hash('ds-9'), 'reinstall', 'android');
select tap.throws_hint(format('select identity.pin_device_decline(%L, %L, %L)', :'finance', :'tech', :'d7'),
                       'RD403', 'permission_denied', 'finance cannot decline a waiting phone');
select is(identity.pin_device_decline(:'ops', :'tech', :'d7'), true, 'declining a waiting phone reports a change');
select is((select status from identity.devices where id = :'d7'), 'locked', 'the declined phone is locked');
select is(identity.pin_device_refusal(:'tech', :'d7', tap.hash('ds-7')), 'locked', 'and says so to its own secret');
select is((select status from identity.devices where id = :'d3'), 'active', 'and the active phone is untouched');
select is(identity.pin_device_decline(:'ops', :'tech', :'d7'), false, 'declining it again changes nothing');
select is((select count(*)::int from audit.log where what = 'identity.device_declined' and meta ->> 'device_id' = :'d7'),
          1, 'and writes no second audit row');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'ops', :'tech', :'d7'),
                       'RD409', 'device_not_pending', 'a declined phone cannot be approved');
select tap.throws_hint(format('select identity.pin_device_decline(%L, %L, %L)', :'ops', :'tech', :'d3'),
                       'RD409', 'device_not_pending', 'the active phone cannot be declined');
select tap.throws_hint(format('select identity.pin_device_decline(%L, %L, %L)', :'ops', :'tech', :'d6'),
                       'RD404', 'device_unknown', 'nor another technician''s phone');

select is(identity.pin_device_approve(:'ops', :'tech', :'d8'), true, 'approving one of two waiting phones');
select is((select string_agg(status, ' ' order by status) from identity.devices where user_id = :'tech'),
          'active locked locked locked locked', 'locks the old phone and the other waiting one');
select is((select array(select jsonb_array_elements_text(meta -> 'locked') order by 1) from audit.log
           where what = 'identity.device_approved' and meta ->> 'device_id' = :'d8'),
          array(select x from unnest(array[:'d3', :'d9']::text[]) x order by 1),
          'the approval records every phone it locked');

update identity.users set status = 'disabled' where id = :'tech2';
select is((select technician_status from identity.pin_devices_pending(:'ops', :'tech2')), 'disabled',
          'a disabled technician''s waiting phone is listed with their status');
select tap.throws_hint(format('select identity.pin_device_approve(%L, %L, %L)', :'ops', :'tech2', :'d6'),
                       'RD409', 'user_disabled', 'but cannot be approved');
select is(identity.pin_device_decline(:'ops', :'tech2', :'d6'), true, 'it can be declined');
select is((select count(*)::int from identity.pin_devices_pending(:'ops', :'tech2')), 0, 'which clears it from the queue');

select * from finish();
