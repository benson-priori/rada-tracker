-- identity.staff_phone_set: refusals, the first set, the same number again, a replace, the audit and the
-- staff_trust_reset alert without the number, and who is texted security alerts once a super has a phone.
select plan(20);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as sam \gset
select tap.mk_user('staff', 'ops') as gone \gset
select tap.mk_user('owner_user') as owner \gset
update identity.users set status = 'disabled' where id = :'gone';
update identity.users set trusted_from = now() - interval '100 hours' where id = :'sam';

create function pg_temp.alerts(p_user uuid) returns integer language sql as $$
    select count(*)::integer from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
      and e.payload ->> 'what' = 'phone'
$$;
create function pg_temp.alert(p_user uuid) returns jsonb language sql as $$
    select e.payload from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
      and e.payload ->> 'what' = 'phone'
    order by e.id desc limit 1
$$;
create function pg_temp.audits(p_user uuid) returns integer language sql as $$
    select count(*)::integer from audit.log a
    where a.what = 'identity.staff_phone_set' and a.meta ->> 'user_id' = p_user::text
$$;
create function pg_temp.audit(p_user uuid) returns jsonb language sql as $$
    select a.meta || jsonb_build_object('actor', a.actor) from audit.log a
    where a.what = 'identity.staff_phone_set' and a.meta ->> 'user_id' = p_user::text
    order by a.id desc limit 1
$$;
create function pg_temp.trusted(p_user uuid) returns timestamptz language sql as $$
    select u.trusted_from from identity.users u where u.id = p_user
$$;

-- Refusals.
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', gen_random_uuid(), :'sam', '+254100000001'),
                       'RD403', 'actor_unknown', 'an unknown actor is refused');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'gone', :'sam', '+254100000001'),
                       'RD403', 'actor_disabled', 'a disabled actor is refused');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'owner', :'sam', '+254100000001'),
                       'RD403', 'not_staff', 'an owner user cannot set it');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'ops', :'sam', '+254100000001'),
                       'RD403', 'permission_denied', 'an actor without staff_manage cannot set it');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'super', :'owner', '+254100000001'),
                       'RD404', 'user_unknown', 'it never sets an owner user''s phone');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'super', gen_random_uuid(), '+254100000001'),
                       'RD404', 'user_unknown', 'an unknown user is refused');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'super', :'sam', '0712345678'),
                       'RD400', 'phone_invalid', 'a number not in +254 form is refused');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, null)', :'super', :'sam'),
                       'RD400', 'phone_invalid', 'null is refused, so it never clears a phone');
select tap.throws_hint(format('select identity.staff_phone_set(%L, %L, %L)', :'super', :'sam', tap.phone_of(:'owner')),
                       'RD409', 'phone_in_use', 'a number another user holds is refused');
select ok(pg_temp.audits(:'sam') = 0 and pg_temp.alerts(:'sam') = 0 and tap.phone_of(:'sam') is null,
          'a refusal changes nothing, writes no audit row and raises no alert');

-- The first set from null.
select identity.staff_phone_set(:'super', :'sam', '+254100000001');
select is(tap.phone_of(:'sam'), '+254100000001', 'the first set stores the number');
select is(pg_temp.trusted(:'sam'), now() - interval '100 hours', 'and keeps the user''s 72 hours');
select is(pg_temp.audit(:'sam'),
          jsonb_build_object('user_id', :'sam'::uuid, 'had_phone', false, 'changed', true, 'actor', :'super'::uuid),
          'the audit row names the actor and the user, and whether there was a phone before');
select is(concat_ws(' ', pg_temp.alerts(:'sam'), pg_temp.alert(:'sam') ->> 'severity', pg_temp.alert(:'sam') ->> 'actor',
                    pg_temp.alert(:'sam') ->> 'subject', pg_temp.alert(:'sam') ->> 'had_phone'),
          concat_ws(' ', 1, 'medium', :'super', :'sam', 'false'), 'one medium staff_trust_reset alert about the user');

-- The same number again.
select identity.staff_phone_set(:'super', :'sam', '+254100000001');
select ok(pg_temp.audits(:'sam') = 2 and pg_temp.audit(:'sam') ->> 'changed' = 'false' and pg_temp.alerts(:'sam') = 1
          and pg_temp.trusted(:'sam') = now() - interval '100 hours',
          'the same number again is audited but changes nothing and raises nothing');

-- A replace.
select identity.staff_phone_set(:'super', :'sam', '+254100000002');
select ok(tap.phone_of(:'sam') = '+254100000002' and pg_temp.trusted(:'sam') = now(),
          'a replace stores the new number and restarts the 72 hours');
select is(concat_ws(' ', pg_temp.alerts(:'sam'), pg_temp.alert(:'sam') ->> 'had_phone',
                    ((pg_temp.alert(:'sam') ->> 'trusted_from')::timestamptz = now())::text),
          '2 true true', 'and raises a second alert, with the restart');
select ok(not exists (select 1 from audit.log a where a.meta::text ~ '25410000000[12]')
          and not exists (select 1 from core.events e where e.payload::text ~ '25410000000[12]'),
          'the number is in no audit row and no event');

-- Who is texted, once a super has a phone; the old number is free again.
select identity.staff_phone_set(:'super', :'super', '+254100000001');
select is((select r.phone from identity.security_alert_recipients() r where r.user_id = :'super'), '+254100000001',
          'a super with a phone is texted security alerts, on a number freed by a replace');
select ok(has_function_privilege('rada_api', 'identity.staff_phone_set(uuid,uuid,text)', 'execute')
          and not has_function_privilege('rada_worker', 'identity.staff_phone_set(uuid,uuid,text)', 'execute')
          and not has_function_privilege('rada_listener', 'identity.staff_phone_set(uuid,uuid,text)', 'execute'),
          'only rada_api can call it');

select * from finish();
