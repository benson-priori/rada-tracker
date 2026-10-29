-- Step-up grants and SMS codes, and mobile device registration, verification, lockout and staff approval.
select plan(21);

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
select ok(identity.pin_device_verify(:'d1', tap.hash('ds-1')), 'the device proves itself with its secret');
select ok(not identity.pin_device_verify(:'d1', tap.hash('other')), 'a wrong secret does not');

select is(identity.pin_device_register(:'tech', :'s1', :'d2', tap.hash('ds-2'), 'tech phone', 'android'), 'active',
          'a technician registers a first device');
select is(identity.pin_device_register(:'tech', :'s1', :'d3', tap.hash('ds-3'), 'second phone', 'android'), 'pending',
          'a second technician device waits for approval');
select identity.pin_device_approve(:'ops', :'tech', :'d3');
select is((select string_agg(status, ' ' order by status) from identity.devices where user_id = :'tech'),
          'active locked', 'approval makes the new device the only active one');

select * from finish();
