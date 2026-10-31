-- Password-only staff sign-in: the users_password_only_staff check, identity.staff_password_only (what the login path
-- reads) and identity.staff_password_only_set (refusals, audit, the staff_trust_reset alert, and no process role).
select plan(24);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as sam \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('technician') as tech \gset
update identity.users set password_hash = '$argon2id$v=19$m=65536,t=3,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA'
where id in (:'super', :'sam');

create function pg_temp.alerts(p_user uuid) returns integer language sql as $$
    select count(*)::integer from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
      and e.payload ->> 'what' = 'password_only'
$$;
create function pg_temp.alert(p_user uuid) returns jsonb language sql as $$
    select e.payload from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
      and e.payload ->> 'what' = 'password_only'
    order by e.id desc limit 1
$$;
create function pg_temp.audits(p_user uuid) returns integer language sql as $$
    select count(*)::integer from audit.log a
    where a.what = 'identity.staff_password_only_set' and a.meta ->> 'user_id' = p_user::text
$$;

-- The check: only staff can carry the flag, whatever path writes the row.
select throws_ok(format('update identity.users set password_only = true where id = %L', :'owner'), '23514', null,
                 'an owner user can never be password-only');
select throws_ok(format('update identity.users set password_only = true where id = %L', :'tech'), '23514', null,
                 'a technician can never be password-only');
select is((select password_only from identity.users where id = :'sam'), false, 'staff start with the TOTP step');

-- identity.staff_password_only, as the login path reads it.
select is(identity.staff_password_only(:'sam'), false, 'off by default');
select is(identity.staff_password_only(gen_random_uuid()), false, 'false, never null, for an unknown user');
select is(identity.staff_password_only(null), false, 'false, never null, for no user');

-- identity.staff_password_only_set: refusals.
select tap.throws_hint(format('select identity.staff_password_only_set(%L, %L, true)', :'ops', :'sam'),
                       'RD403', 'permission_denied', 'an actor without staff_manage cannot set it');
select tap.throws_hint(format('select identity.staff_password_only_set(%L, %L, true)', :'owner', :'sam'),
                       'RD403', 'not_staff', 'an owner user cannot set it');
select tap.throws_hint(format('select identity.staff_password_only_set(%L, %L, true)', :'super', :'owner'),
                       'RD404', 'user_unknown', 'it is never set on an owner user');
select tap.throws_hint(format('select identity.staff_password_only_set(%L, %L, true)', :'super', gen_random_uuid()),
                       'RD404', 'user_unknown', 'an unknown user is refused');
select tap.throws_hint(format('select identity.staff_password_only_set(%L, %L, true)', :'super', :'ops'),
                       'RD409', 'password_missing', 'it is never turned on for a user with no password');
select is(pg_temp.audits(:'sam') + pg_temp.audits(:'ops'), 0, 'a refusal writes no audit row');

-- Turning it on.
select identity.staff_password_only_set(:'super', :'sam', true);
select is(identity.staff_password_only(:'sam'), true, 'once on, a correct password is enough');
select is(pg_temp.audits(:'sam'), 1, 'the change is audited');
select is((select a.meta || jsonb_build_object('actor', a.actor) from audit.log a
           where a.what = 'identity.staff_password_only_set' order by a.id desc limit 1),
          jsonb_build_object('user_id', :'sam'::uuid, 'on', true, 'was', false, 'actor', :'super'::uuid),
          'the audit row names the actor, the user, and the before and after');
select is(pg_temp.alerts(:'sam'), 1, 'and raises one staff_trust_reset alert');
select is(concat_ws(' ', pg_temp.alert(:'sam') ->> 'severity', pg_temp.alert(:'sam') ->> 'actor',
                    pg_temp.alert(:'sam') ->> 'subject'),
          concat_ws(' ', 'high', :'super', :'sam'), 'a high alert about the user, by the actor');

select identity.staff_password_only_set(:'super', :'sam', true);
select ok(pg_temp.audits(:'sam') = 2 and pg_temp.alerts(:'sam') = 1, 'setting it again is audited but raises no alert');

-- What the login path never treats as password-only.
update identity.users set status = 'disabled' where id = :'sam';
select is(identity.staff_password_only(:'sam'), false, 'never for a disabled user');
update identity.users set status = 'active', password_hash = null where id = :'sam';
select is(identity.staff_password_only(:'sam'), false, 'never for a user whose password was cleared');
update identity.users set password_hash = '$argon2id$v=19$m=65536,t=3,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA'
where id = :'sam';

-- Turning it off.
select identity.staff_password_only_set(:'super', :'sam', false);
select ok(not identity.staff_password_only(:'sam') and pg_temp.alerts(:'sam') = 2,
          'turning it off brings the TOTP step back and raises a second alert');
select is(pg_temp.alert(:'sam') ->> 'severity', 'medium', 'turning it off is a medium alert');

-- Only the host's admin connection can call the setter.
select ok(not has_function_privilege('rada_api', 'identity.staff_password_only_set(uuid,uuid,boolean)', 'execute'),
          'rada_api cannot set it');
select ok(not has_function_privilege('rada_worker', 'identity.staff_password_only_set(uuid,uuid,boolean)', 'execute')
          and not has_function_privilege('rada_listener', 'identity.staff_password_only_set(uuid,uuid,boolean)', 'execute'),
          'nor can the worker or the listener');

select * from finish();
