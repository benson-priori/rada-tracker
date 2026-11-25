-- Staff who may edit technicians switch one technician's phone auto-approval on until a future date and off again;
-- while it is in date that technician's new phone is active on registration and their other phones are locked and
-- signed out, as a staff approval would do; without it, or past its date, a second phone waits for approval.
select plan(25);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as sup \gset
select tap.mk_user('owner_user') as own \gset
select tap.mk_user('technician') as t1 \gset
select tap.mk_user('technician') as t2 \gset
select tap.mk_user('technician') as t3 \gset
select tap.mk_user('technician') as gone \gset
update identity.users set status = 'disabled' where id = :'gone';

select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, now() + interval ''7 days'')', :'sup', :'t1'),
                       'RD403', 'permission_denied', 'support cannot switch auto-approval on');
select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, now() + interval ''7 days'')', :'own', :'t1'),
                       'RD403', 'not_staff', 'an app user cannot switch auto-approval on');
select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, now() - interval ''1 hour'')', :'ops', :'t1'),
                       'RD400', 'until_invalid', 'the date cannot be in the past');
select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, null)', :'ops', :'t1'),
                       'RD400', 'until_invalid', 'the date is required');
select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, now() + interval ''7 days'')', :'ops', :'own'),
                       'RD404', 'technician_unknown', 'only a technician can have the switch');
select tap.throws_hint(format('select * from identity.phone_auto_approve_set(%L, %L, now() + interval ''7 days'')', :'ops', :'gone'),
                       'RD409', 'user_disabled', 'a disabled technician cannot have the switch');

select is((select user_id from identity.phone_auto_approve_set(:'ops', :'t1', now() + interval '7 days')), :'t1'::uuid,
          'ops may switch it on');
select is((select until from identity.phone_auto_approve_set(:'ops', :'t1', now() + interval '14 days')),
          now() + interval '14 days', 'a repeat replaces the date');
select is((select count(*)::integer from identity.phone_auto_approvals where user_id = :'t1'), 1,
          'one switch per technician');
select is((select count(*)::integer from audit.log where actor = :'ops' and what = 'identity.phone_auto_approve_set'), 2,
          'each set is audited');

insert into identity.phone_auto_approvals(user_id, until, set_by, set_at)
values (:'t3', now() - interval '1 day', :'ops', now() - interval '8 days');
select is(array(select user_id from identity.phone_auto_approvals_list(:'sup')), array[:'t1']::uuid[],
          'support may read the switches still in date');
select tap.throws_hint(format('select * from identity.phone_auto_approvals_list(%L)', :'own'),
                       'RD403', 'not_staff', 'an app user cannot read the switches');

select gen_random_uuid() as d11 \gset
select gen_random_uuid() as d12 \gset
select gen_random_uuid() as d13 \gset
select gen_random_uuid() as d21 \gset
select gen_random_uuid() as d22 \gset
select gen_random_uuid() as d31 \gset
select gen_random_uuid() as d32 \gset
select session_id as w1 from identity.session_create(:'t1', 'web', tap.hash('at-pa-w1'), tap.hash('rt-pa-w1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as w2 from identity.session_create(:'t2', 'web', tap.hash('at-pa-w2'), tap.hash('rt-pa-w2'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select session_id as w3 from identity.session_create(:'t3', 'web', tap.hash('at-pa-w3'), tap.hash('rt-pa-w3'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset

select identity.pin_device_register(:'t2', :'w2', :'d21', tap.hash('ds-pa-21'), 't2 phone', 'android');
select is(identity.pin_device_register(:'t2', :'w2', :'d22', tap.hash('ds-pa-22'), 't2 new phone', 'android'), 'pending',
          'without the switch a second phone waits for approval');
select identity.pin_device_register(:'t3', :'w3', :'d31', tap.hash('ds-pa-31'), 't3 phone', 'android');
select is(identity.pin_device_register(:'t3', :'w3', :'d32', tap.hash('ds-pa-32'), 't3 new phone', 'android'), 'pending',
          'a switch past its date has no effect');

select identity.pin_device_register(:'t1', :'w1', :'d11', tap.hash('ds-pa-11'), 't1 phone', 'android');
select session_id as m11 from identity.session_create(:'t1', 'mobile', tap.hash('at-pa-m11'), tap.hash('rt-pa-m11'),
    now() + interval '15 minutes', 1800, now() + interval '30 days', :'d11', false, '1.2.3.4', 'tap-ua') \gset
select identity.stepup_grant(:'m11', now() + interval '5 minutes');
select is(identity.pin_device_register(:'t1', :'w1', :'d12', tap.hash('ds-pa-12'), 't1 review phone', 'android'), 'active',
          'with the switch in date a second phone is active at once');
select is((select status from identity.devices where id = :'d11'), 'locked', 'the older phone is locked');
select ok((select revoked_at is not null from identity.sessions where id = :'m11'), 'the older phone is signed out');
select is((select count(*)::integer from identity.stepup_grants where session_id = :'m11'), 0,
          'its step-up grant is dropped');
select is((select meta->>'device_id' from audit.log where what = 'identity.device_auto_approved'), :'d12'::text,
          'the automatic approval is audited once, for the new phone');
select is((select meta->'locked' from audit.log where what = 'identity.device_auto_approved'),
          jsonb_build_array(:'d11'::text), 'the audit names the phone it locked');

select tap.throws_hint(format('select identity.phone_auto_approve_clear(%L, %L)', :'sup', :'t1'),
                       'RD403', 'permission_denied', 'support cannot switch auto-approval off');
select ok(identity.phone_auto_approve_clear(:'ops', :'t1'), 'clearing a switch says so');
select ok(not identity.phone_auto_approve_clear(:'ops', :'t1'), 'clearing again finds nothing');
select is((select count(*)::integer from audit.log where actor = :'ops' and what = 'identity.phone_auto_approve_cleared'), 1,
          'only the real clear is audited');
select is(identity.pin_device_register(:'t1', :'w1', :'d13', tap.hash('ds-pa-13'), 't1 third phone', 'android'), 'pending',
          'once cleared, a new phone waits again');

select * from finish();
