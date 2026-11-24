-- The super admin guard: identity.user_set_status and identity.staff_role_set keep at least one active super and at
-- most two, under the advisory lock user_create takes too. staff_manage is super-only, so ops is given it here to act
-- on the last super; the matrix row goes with the rollback. The two-session race is proven outside pgTAP.
select plan(23);

create function pg_temp.super_cap_held() returns boolean language sql as $$
    select exists (select 1 from pg_locks l where l.locktype = 'advisory' and l.pid = pg_backend_pid() and l.granted
                   and ((l.classid::bigint << 32) | l.objid::bigint) = hashtext('identity:super_cap')::bigint)
$$;
insert into identity.permission_matrix(kind, role, perm) values ('staff', 'ops', 'staff_manage');
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('staff', 'super') as super1 \gset
select identity.bootstrap_actor() as bootstrap \gset

savepoint probe;
select identity.user_set_status(:'ops', :'owner', 'disabled');
select pg_temp.super_cap_held() as on_disable \gset
rollback to savepoint probe;
select pg_temp.super_cap_held() as after_probe \gset
update identity.users set status = 'disabled' where id = :'owner';
savepoint probe;
select identity.user_set_status(:'ops', :'owner', 'active');
select pg_temp.super_cap_held() as on_enable \gset
rollback to savepoint probe;
savepoint probe;
alter function identity.assert_staff(uuid, text) rename to assert_staff_probed;
create function identity.assert_staff(p_actor uuid, p_perm text) returns text language plpgsql as $$
begin
    perform set_config('tap.super_cap_at_assert', (exists (
        select 1 from pg_locks l where l.locktype = 'advisory' and l.pid = pg_backend_pid() and l.granted
        and ((l.classid::bigint << 32) | l.objid::bigint) = hashtext('identity:super_cap')::bigint))::text, false);
    return identity.assert_staff_probed(p_actor, p_perm);
end $$;
savepoint call;
select identity.staff_role_set(:'ops', :'finance', 'support');
select current_setting('tap.super_cap_at_assert') as role_lock_first \gset
rollback to savepoint call;
select identity.user_set_status(:'ops', :'owner', 'active');
select current_setting('tap.super_cap_at_assert') as status_lock_first \gset
rollback to savepoint probe;
select ok(:'on_disable'::boolean, 'disabling any user takes the super cap lock');
select ok(not :'after_probe'::boolean, 'which the probe gives back');
select ok(:'on_enable'::boolean, 'and so does enabling one');
select ok(:'role_lock_first'::boolean, 'a role change reads the actor''s permission under the lock');
select ok(:'status_lock_first'::boolean, 'and so does a status change');

update identity.users set status = 'disabled' where id = :'bootstrap';
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'super1', 'disabled'),
                       'RD409', 'last_super', 'the last active super cannot be disabled');
select tap.throws_hint(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super1', 'ops'),
                       'RD409', 'last_super', 'nor demoted');
select is((select (status, staff_role)::text from identity.users where id = :'super1'), '(active,super)',
          'and stays an active super');
select is((select count(*) from audit.log where actor = :'ops' and meta ->> 'user_id' = :'super1'), 0::bigint,
          'with nothing audited');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'super1', :'super1', 'disabled'),
                       'RD409', 'self_disable', 'a lone super disabling itself still reads self_disable');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'finance', :'super1', 'disabled'),
                       'RD403', 'permission_denied', 'without staff_manage the refusal comes before the guard');

select tap.mk_user('staff', 'super') as super2 \gset
select lives_ok(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'super1', 'disabled'),
                'with a second active super, one can be disabled');
select tap.throws_hint(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super2', 'finance'),
                       'RD409', 'last_super', 'a disabled super does not count as the other one');
select lives_ok(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super1', 'support'),
                'a disabled super can be demoted');
select lives_ok(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super1', 'super'),
                'and promoted back while disabled');

select lives_ok(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'bootstrap', 'active'),
                'a second super can be enabled again');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'super1', 'active'),
                       'RD409', 'super_admin_cap', 'a third super cannot be');
select is((select status from identity.users where id = :'super1'), 'disabled', 'and stays disabled');
update identity.users set status = 'active' where id = :'super1';
select lives_ok(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'super2', 'active'),
                'an active super set active again is never a third, even beside three from before the guard');
update identity.users set status = 'disabled' where id = :'super1';

select lives_ok(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super2', 'finance'),
                'one of two active supers can be demoted');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, %L)', :'ops', :'bootstrap', 'disabled'),
                       'RD409', 'last_super', 'the bootstrap actor counts as a super while it is active');
select is((select count(*) from identity.users where kind = 'staff' and staff_role = 'super' and status = 'active'),
          1::bigint, 'one active super is left');
update identity.users set status = 'disabled' where id = :'bootstrap';
select lives_ok(format('select identity.staff_role_set(%L, %L, %L)', :'ops', :'super1', 'support'),
                'demoting a disabled super is never last_super, even with no active super left');

select * from finish();
