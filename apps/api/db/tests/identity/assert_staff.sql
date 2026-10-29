-- identity.assert_staff: staff kind, permission matrix, disabled and unknown actors, and the context it sets.
select plan(9);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
update identity.users set status = 'disabled' where id = :'ops';

select is(identity.assert_staff(:'super', 'inventory_edit'), 'super', 'super holds inventory_edit');
select is(identity.assert_staff(:'support', 'inventory_view'), 'support', 'support holds inventory_view');
select tap.throws_hint(format('select identity.assert_staff(%L, %L)', :'support', 'inventory_edit'), 'RD403', 'permission_denied', 'support lacks inventory_edit');
select tap.throws_hint(format('select identity.assert_staff(%L, %L)', :'owner', 'inventory_view'), 'RD403', 'not_staff', 'an owner user is not staff');
select tap.throws_hint(format('select identity.assert_staff(%L, %L)', :'ops', 'inventory_view'), 'RD403', 'actor_disabled', 'a disabled staff user is refused');
select tap.throws_hint(format('select identity.assert_staff(%L, %L)', gen_random_uuid(), 'inventory_view'), 'RD403', 'actor_unknown', 'an unknown actor is refused');
select tap.throws_hint('select identity.assert_staff(null, ''inventory_view'')', 'RD403', 'actor_unknown', 'a null actor is refused');
select is(current_setting('app.bypass_rls', true), 'on', 'a successful assert lifts tenant RLS for the transaction');
select is((select staff_role from identity.users where id = '00000000-0000-4000-8000-000000000001'), 'super', 'the radactl bootstrap actor exists as super');

select * from finish();
