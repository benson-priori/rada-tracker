-- SEC-42: a staff account counts as a person for a two-person rule only 72 hours after its creation, its last role
-- change or reactivation, or a password or TOTP set by someone else. The clock (identity.users.trusted_from), the
-- trigger that restarts it, identity.staff_trusted, the staff_trust_reset alert in the five identity procedures, and
-- both seats of the approval engine. Goes to db/tests/billing/staff_trust.sql.
select plan(50);

select tap.mk_tenant('Trust T') as t \gset
select tap.staff_trust(tap.mk_user('staff', 'super')) as sup \gset
select tap.staff_trust(tap.mk_user('staff', 'finance')) as fin1 \gset
select tap.staff_trust(tap.mk_user('staff', 'finance')) as fin2 \gset
select tap.mk_user('staff', 'finance') as fnew \gset
select tap.staff_trust(tap.mk_user('staff', 'ops')) as ops1 \gset
select tap.staff_trust(tap.mk_user('staff', 'ops')) as ops2 \gset
select tap.mk_user('staff', 'ops') as onew \gset
select tap.staff_trust(tap.mk_user('staff', 'support')) as rolly \gset
select tap.staff_trust(tap.mk_user('staff', 'support')) as dis \gset
select tap.mk_user('technician') as tech \gset
select tap.mk_invoice(:'t', 900000) as inv \gset

create function pg_temp.clock(p_user uuid) returns timestamptz language sql as $$
    select u.trusted_from from identity.users u where u.id = p_user
$$;
create function pg_temp.alerts(p_user uuid) returns integer language sql as $$
    select count(*)::integer from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
$$;
create function pg_temp.alert(p_user uuid) returns jsonb language sql as $$
    select e.payload from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset' and e.payload ->> 'user' = p_user::text
    order by e.id desc limit 1
$$;
create function pg_temp.all_alerts() returns integer language sql as $$
    select count(*)::integer from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'staff_trust_reset'
$$;

-- The clock and identity.staff_trusted.
select is(pg_temp.clock(:'fnew'), now(), 'a new account starts its clock now');
select ok(not identity.staff_trusted(:'fnew', 'customer_billing_edit'), 'staff_trusted: not in its first 72 hours');
select ok(identity.staff_trusted(:'fin1', 'customer_billing_edit'), 'staff_trusted: 72 hours on, a person');
update identity.users set trusted_from = now() - interval '72 hours' where id = :'fnew';
select ok(identity.staff_trusted(:'fnew', 'customer_billing_edit'), 'staff_trusted: at exactly 72 hours');
update identity.users set trusted_from = now() - interval '72 hours' + interval '1 minute' where id = :'fnew';
select ok(not identity.staff_trusted(:'fnew', 'customer_billing_edit'), 'staff_trusted: not a minute short of it');
select ok(not identity.staff_trusted(:'fin1', 'platform_settings'), 'staff_trusted: never without the permission');
update identity.users set trusted_from = now() - interval '1 year' where id = identity.bootstrap_actor();
select ok(not identity.staff_trusted(identity.bootstrap_actor(), 'platform_settings'),
          'staff_trusted: never the bootstrap actor, however old');
select is(identity.staff_trusted(null, 'customer_billing_edit'), false, 'staff_trusted: false, never null, for no user');
select is(identity.staff_trusted(:'fin1', null), false, 'staff_trusted: false, never null, for no permission');
update identity.users set status = 'disabled' where id = :'fin2';
select ok(not identity.staff_trusted(:'fin2', 'customer_billing_edit'), 'staff_trusted: never a disabled account');
select is(pg_temp.clock(:'fin2'), now() - interval '73 hours', 'disabling restarts nothing');

-- The trigger, whatever path writes the row.
update identity.users set status = 'active' where id = :'fin2';
select is(pg_temp.clock(:'fin2'), now(), 'a reactivation restarts the clock, on any path');
select tap.staff_trust(:'fin2');
update identity.users set staff_role = 'support' where id = :'fin2';
select is(pg_temp.clock(:'fin2'), now(), 'a role change restarts the clock, on any path');
select tap.staff_trust(:'fin2');
update identity.users set staff_role = 'finance', trusted_from = now() - interval '1 year' where id = :'fin2';
select is(pg_temp.clock(:'fin2'), now(), 'a role change cannot backdate the clock in the same statement');
select tap.staff_trust(:'fin2');
update identity.users set name = 'Renamed' where id = :'fin2';
select is(pg_temp.clock(:'fin2'), now() - interval '73 hours', 'other changes restart nothing');

-- 160 and 165: a credential set by someone else restarts the clock and is announced; your own does neither.
select identity.staff_password_set(:'sup', :'fin2', repeat('h', 40));
select is(pg_temp.clock(:'fin2'), now(), '160: a password set by someone else restarts the clock');
select is(pg_temp.alerts(:'fin2'), 1, '160: and raises one staff_trust_reset alert');
select is((select array_agg(k order by k) from jsonb_object_keys(pg_temp.alert(:'fin2')) k),
          array['actor', 'rule', 'severity', 'subject', 'trusted_from', 'user', 'what'],
          '160: the alert names the actor, the user, what changed and the new clock');
select is(concat_ws(' ', pg_temp.alert(:'fin2') ->> 'what', pg_temp.alert(:'fin2') ->> 'actor',
                    pg_temp.alert(:'fin2') ->> 'severity', pg_temp.alert(:'fin2') ->> 'subject'),
          concat_ws(' ', 'password', :'sup', 'medium', :'fin2'), '160: a medium alert about the user, by the actor');
select ok(position('hhhh' in pg_temp.alert(:'fin2')::text) = 0, '160: and never the hash');
select identity.staff_password_set(:'fin1', :'fin1', repeat('i', 40));
select ok(pg_temp.clock(:'fin1') = now() - interval '73 hours' and pg_temp.alerts(:'fin1') = 0,
          '160: the user''s own password change does neither');
select tap.staff_trust(:'fin2');
select identity.staff_totp_set(:'sup', :'fin2', decode(repeat('ab', 20), 'hex'));
select is(pg_temp.clock(:'fin2'), now(), '165: a TOTP set by someone else restarts the clock');
select is(concat_ws(' ', pg_temp.alerts(:'fin2'), pg_temp.alert(:'fin2') ->> 'what'), '2 totp', '165: and is announced');
select identity.staff_totp_set(:'fin1', :'fin1', decode(repeat('cd', 20), 'hex'));
select ok(pg_temp.clock(:'fin1') = now() - interval '73 hours' and pg_temp.alerts(:'fin1') = 0,
          '165: the user''s own TOTP change does neither');

-- 170: any role change, announced with the role and what it was; the same role again does neither.
select identity.staff_role_set(:'sup', :'rolly', 'finance');
select is(pg_temp.clock(:'rolly'), now(), '170: a role change restarts the clock');
select is(concat_ws(' ', pg_temp.alert(:'rolly') ->> 'what', pg_temp.alert(:'rolly') ->> 'role',
                    pg_temp.alert(:'rolly') ->> 'was'), 'role finance support', '170: announced with the role and was');
select tap.staff_trust(:'rolly');
select identity.staff_role_set(:'sup', :'rolly', 'finance');
select ok(pg_temp.clock(:'rolly') = now() - interval '73 hours' and pg_temp.alerts(:'rolly') = 1,
          '170: the same role again does neither');

-- 225: set active from disabled restarts the clock and is announced; nothing else is.
select identity.user_set_status(:'sup', :'dis', 'disabled');
select ok(pg_temp.clock(:'dis') = now() - interval '73 hours' and pg_temp.alerts(:'dis') = 0,
          '225: disabling restarts and announces nothing');
select identity.user_set_status(:'sup', :'dis', 'active');
select is(pg_temp.clock(:'dis'), now(), '225: set active again restarts the clock');
select is(concat_ws(' ', pg_temp.alerts(:'dis'), pg_temp.alert(:'dis') ->> 'what'), '1 activated', '225: and is announced');
select tap.staff_trust(:'dis');
select identity.user_set_status(:'sup', :'dis', 'active');
select ok(pg_temp.clock(:'dis') = now() - interval '73 hours' and pg_temp.alerts(:'dis') = 1,
          '225: an active account set active again does neither');
select identity.user_set_status(:'sup', :'tech', 'disabled');
select identity.user_set_status(:'sup', :'tech', 'active');
select is(pg_temp.alerts(:'tech'), 0, '225: a technician set active again is not announced');

-- 210: a staff account created is announced; an owner user or a technician is not.
select identity.user_create(:'sup', 'staff', null, 'new.staff@example.test', 'New Staff', 'finance') as made \gset
select is(concat_ws(' ', (pg_temp.clock(:'made') = now())::text, pg_temp.alert(:'made') ->> 'what'), 'true created',
          '210: a staff account starts its clock now and is announced');
select identity.user_create(:'sup', 'owner_user', '+254799999901', null, 'Trust Owner', null) as made_owner \gset
select identity.user_create(:'sup', 'technician', '+254799999902', null, 'Trust Tech', 'in_house') as made_tech \gset
select is(pg_temp.alerts(:'made_owner') + pg_temp.alerts(:'made_tech'), 0,
          '210: an owner user or a technician created is not announced');

-- A refused call writes no alert and restarts nothing.
select pg_temp.all_alerts() as n0 \gset
select tap.throws_hint(format('select identity.staff_role_set(%L, %L, %L)', :'sup', :'rolly', 'super'), 'RD409',
                       'super_admin_cap', '170: the super cap still refuses a third super');
select tap.throws_hint(format('select identity.staff_password_set(%L, %L, %L)', :'sup', gen_random_uuid(),
                              repeat('h', 40)), 'RD404', 'user_unknown', '160: an unknown user is refused');
select tap.throws_hint(format('select identity.staff_password_set(%L, %L, %L)', :'sup', :'fin1', 'short'), 'RD400',
                       'hash_invalid', '160: a bad hash is refused');
select ok(pg_temp.all_alerts() = :n0 and pg_temp.clock(:'rolly') = now() - interval '73 hours'
          and pg_temp.clock(:'fin1') = now() - interval '73 hours', 'refused calls write no alert and restart nothing');

-- The engine counts people: fin2 was reset above, so the holders of customer_billing_edit that count are sup, fin1
-- and rolly (finance since 170, trusted again); never fin2, fnew, made or the bootstrap actor.
select is(billing.approver_count('customer_billing_edit', null), 3, '029: approver_count counts only trusted staff');
select tap.staff_trust(:'fin2');
select is(billing.approver_count('customer_billing_edit', null), 4, '029: and an account once its 72 hours pass');

-- The request seat (040): an untrusted requester opens no movement, solo or not.
select tap.throws_hint(format($$select * from billing.credit_note_create(%L, %L, 1000, 'goodwill')$$, :'fnew', :'inv'),
                       'RD403', 'staff_untrusted', '040: a new account opens no movement, even one it could make alone');
select ok(not exists (select 1 from billing.approvals a where a.requested_by = :'fnew'), '040: and nothing is recorded');
select ok((select x.id is not null and x.approval_id is null
           from billing.credit_note_create(:'fin1', :'inv', 1000, 'goodwill') x), '040: a trusted account''s applies');
update identity.users set trusted_from = now() - interval '72 hours 1 minute' where id = :'fnew';
select ok((select x.id is not null from billing.credit_note_create(:'fnew', :'inv', 1000, 'goodwill') x),
          '040: the same account at 72 hours and a minute');
select tap.throws_hint(format($$select * from billing.approval_rule_set(%L, 'receipt_record', 1, 500000, '0', 'month end',
                                                                        1)$$, :'onew'),
                       'RD403', 'staff_untrusted', '040: a new account asks for nothing that needs a second person');

-- The decide seat (042), and the count behind approvers_unavailable.
select x.approval_id as q from billing.approval_rule_set(:'ops1', 'receipt_record', 1, 500000, '0', 'month end', 1) x
\gset
select ok(exists (select 1 from billing.approvals a where a.id = :'q' and a.state = 'pending'),
          '045: a trusted requester''s rule change waits for a second person');
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, null, 1)', :'onew', :'q'), 'RD403',
                       'staff_untrusted', '042: a new account decides nothing');
select is((select r.state from billing.approval_decide(:'ops2', :'q', true, null, 1) r), 'applied',
          '042: a trusted second person decides it');
update identity.users set trusted_from = now() where id in (:'sup', :'ops2');
select tap.throws_hint(format($$select * from billing.approval_rule_set(%L, 'refund', 1, 500000, '0', 'month end', 1)$$,
                              :'ops1'),
                       'RD409', 'approvers_unavailable', '040: with only new accounts to decide, approvers_unavailable');
select ok(not identity.staff_trusted(:'made', 'customer_billing_edit')
          and (select count(*) from billing.approvals_list(:'made', 'applied')) >= 2,
          '154: a new account still sees the queue; it decides nothing');

select * from finish();
