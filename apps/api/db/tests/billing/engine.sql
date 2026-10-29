-- The approval engine's regression cases, written from specs/billing.md 5.7, 7.1 and 11 and security's review
-- sections 9, 10 and 12 to 15, not from the engine's code. Only callable procedures; movement_open is internal.
-- Part 1 needs only the money-in procedures; part 2 needs approval_decide, approval_withdraw, approval_rule_set and
-- approval_rules_list, so without them the run stops at part 2's first call.
reset role;
set constraints all immediate;
select plan(140);

select set_config('app.bypass_rls', 'on', true);
select tap.mk_user('staff', 'super') as s1 \gset
select tap.staff_trust(:'s1');
select core.collection_shortcode_add(:'s1', '4123456', 'paybill', 'Main');
update identity.users set status = 'disabled' where id = :'s1';
select tap.mk_user('staff', 'finance') as fa \gset
select tap.staff_trust(:'fa');
select tap.mk_user('staff', 'finance') as fb \gset
select tap.staff_trust(:'fb');
select tap.mk_user('staff', 'finance') as fc \gset
select tap.staff_trust(:'fc');
select tap.mk_user('staff', 'finance') as fd \gset
select tap.staff_trust(:'fd');
select tap.mk_user('staff', 'ops') as oa \gset
select tap.staff_trust(:'oa');
select tap.mk_user('staff', 'ops') as ob \gset
select tap.staff_trust(:'ob');
select tap.mk_user('staff', 'ops') as oc \gset
select tap.staff_trust(:'oc');
select tap.mk_user('owner_user') as own \gset

create function pg_temp.acct(p_name text) returns uuid language plpgsql as $$
declare
    v_tenant uuid := tap.mk_tenant(p_name);
    v_prefix text := (20000 + nextval('tap.fixture_seq') % 70000)::text;
begin
    insert into billing.accounts(tenant_id, account_no, next_starts_on)
    values (v_tenant, v_prefix || billing.damm_digit(v_prefix), billing.day_of(now()) + 1);
    return v_tenant;
end $$;
create function pg_temp.held(p_trans text, p_amount bigint) returns uuid language plpgsql as $$
declare
    v_in bigint;
begin
    v_in := payments.inbox_append('daraja_billing', '\x7b7d'::bytea);
    perform payments.inbox_mark_parsed(v_in, p_trans, jsonb_build_object('amount_cents', p_amount, 'trans_time',
        now() - interval '1 minute', 'shortcode', '4123456', 'account_ref', '123450', 'payer_masked', '2547***001'));
    perform payments.job_process_inbox(100);
    perform billing.job_apply_receipts(50);
    return (select r.id from billing.receipts r join payments.payments p on p.id = r.payment_id where p.trans_id = p_trans);
end $$;
create function pg_temp.rcp(p_reference text) returns uuid language sql stable as $$
    select r.id from billing.receipts r where upper(r.reference) = upper(p_reference)
$$;
create function pg_temp.rv(p_receipt uuid) returns integer language sql stable as $$
    select r.version from billing.receipts r where r.id = p_receipt
$$;
create function pg_temp.av(p_action text) returns integer language sql stable as $$
    select k.version from billing.approval_actions k where k.key = p_action
$$;
create function pg_temp.waiting(p_subject text) returns uuid language sql stable as $$
    select a.id from billing.approvals a where a.subject = p_subject and a.state = 'pending'
$$;
create function pg_temp.cash(p_actor uuid, p_tenant uuid, p_ref text, p_amount bigint) returns text
language plpgsql as $$
begin
    return (select case when r.approval_id is null then 'applied' else 'waits' end
            from billing.receipt_record(p_actor, p_tenant, 'cash', p_ref, p_amount, billing.day_of(now()), null) r);
end $$;
create function pg_temp.assign(p_actor uuid, p_receipt uuid, p_tenant uuid) returns text language plpgsql as $$
begin
    return (select case when r.approval_id is null then 'applied' else 'waits' end
            from billing.receipt_assign(p_actor, p_receipt, p_tenant, pg_temp.rv(p_receipt)) r);
end $$;
create function pg_temp.refund(p_actor uuid, p_receipt uuid, p_amount bigint, p_ref text) returns text
language plpgsql as $$
begin
    return (select case when r.approval_id is null then 'applied' else 'waits' end
            from billing.refund_record(p_actor, p_receipt, p_amount, p_ref) r);
end $$;
create function pg_temp.decide(p_actor uuid, p_approval uuid, p_approve boolean) returns text language plpgsql as $$
begin
    return (billing.approval_decide(p_actor, p_approval, p_approve, 'checked',
                                    (select a.version from billing.approvals a where a.id = p_approval))).state;
end $$;
create function pg_temp.withdraw(p_actor uuid, p_approval uuid) returns text language plpgsql as $$
begin
    return (billing.approval_withdraw(p_actor, p_approval, 'not needed',
                                      (select a.version from billing.approvals a where a.id = p_approval))).state;
end $$;
create function pg_temp.rule(p_actor uuid, p_action text, p_needed integer, p_above bigint, p_delay interval)
returns text language plpgsql as $$
begin
    return (select case when r.approval_id is null then 'applied' else 'waits' end
            from billing.approval_rule_set(p_actor, p_action, p_needed, p_above, p_delay, 'policy review',
                                           pg_temp.av(p_action)) r);
end $$;
create function pg_temp.listed(p_actor uuid, p_action text) returns text language plpgsql as $$
begin
    return (select format('%s %s next %s %s', r.approvals_needed, r.above_cents, r.next_approvals_needed,
                          r.next_above_cents)
            from billing.approval_rules_list(p_actor) r where r.action = p_action);
end $$;

-- part 1: the drafted procedures only

select pg_temp.acct('Day sum 1') as d1 \gset
select pg_temp.acct('Day sum 2') as d2 \gset
select is(pg_temp.cash(:'fa', :'d1', 'DS-1', 200000), 'applied', 'day sum: a first cash entry within the bound applies at once');
select is(pg_temp.cash(:'fa', :'d1', 'DS-2', 100000), 'waits',
          'day sum: the second entry of one requester, action, tenant and day waits once the two pass the bound');
select is(pg_temp.cash(:'fa', :'d1', 'DS-3', 10000), 'waits',
          'day sum: a pending entry counts, so 10,000 more waits though the applied sum is 200,000');
select is(pg_temp.cash(:'fb', :'d1', 'DS-4', 200000), 'applied', 'day sum: another requester has a sum of their own');
select is(pg_temp.cash(:'fa', :'d2', 'DS-5', 200000), 'applied', 'day sum: another tenant is a separate bucket');

select pg_temp.held('ENGH1', 150000) as h1 \gset
select pg_temp.held('ENGH2', 150000) as h2 \gset
select is((select r.state || ' ' || r.hold_reason || ' ' || coalesce(r.tenant_id::text, 'none')
           from billing.receipts r where r.id = :'h1'), 'held reference_invalid none',
          'fixture: an account text failing the check digit is held with no tenant');
select is(pg_temp.refund(:'fa', :'h1', 150000, 'RFH1'), 'applied',
          'SEC-34 day sum: a refund of a held receipt within the bound applies at once');
select is(pg_temp.refund(:'fa', :'h2', 150000, 'RFH2'), 'waits',
          'SEC-34 day sum: a refund of another held receipt by the same requester shares the null-tenant bucket and waits');

select tap.throws_hint(format($$select pg_temp.cash(%L, %L, 'BOOT-1', 1000)$$, identity.bootstrap_actor(), :'d2'),
                       'RD403', 'permission_denied', 'SEC-36: a movement requested by the bootstrap actor is refused');

select pg_temp.acct('Lone holder') as tl \gset
update identity.users set status = 'disabled' where id in (:'fb', :'fc', :'fd');
select tap.throws_hint(format($$select pg_temp.cash(%L, %L, 'LONE-1', 300000)$$, :'fa', :'tl'),
                       'RD409', 'approvers_unavailable',
                       'SEC-26 and SEC-36: with one finance member and the bootstrap super, a cash entry above the bound is approvers_unavailable');
select is(pg_temp.rcp('LONE-1'), null, 'SEC-26: and nothing is recorded');
update identity.users set status = 'active' where id in (:'fb', :'fc', :'fd');
select tap.staff_trust(:'fb'), tap.staff_trust(:'fc'), tap.staff_trust(:'fd');

select pg_temp.acct('Item 29') as t29 \gset
select pg_temp.held('ENGH3', 300000) as h3 \gset
select pg_temp.held('ENGH4', 100000) as h4 \gset
select is(pg_temp.assign(:'fa', :'h3', :'t29'), 'waits', 'item 29: an assignment of a held receipt above the bound waits');
select pg_temp.waiting('receipt:' || :'h3') as q29 \gset
select tap.throws_hint(format($$select pg_temp.refund(%L, %L, 1000, 'RF29A')$$, :'fb', :'h3'), 'RD409', 'approval_state',
                       'item 29: while the assignment waits, a refund of the same receipt below the bound is approval_state');
select is((select count(*)::integer from billing.refunds f where f.receipt_id = :'h3'), 0,
          'item 29: and no refund is written');
select is((select r.refunded_cents from billing.receipts r where r.id = :'h3'), 0::bigint,
          'item 29: and nothing is reserved');
select tap.throws_hint(format($$select pg_temp.assign(%L, %L, %L)$$, :'fb', :'h3', :'t29'), 'RD409', 'approval_state',
                       'SEC-24: a second pending request on a subject is approval_state');
select tap.throws_hint(format($$select * from billing.receipt_assign(%L, %L, %L, %s)$$, :'fb', :'h4', :'t29',
                              pg_temp.rv(:'h4') + 1),
                       'RD409', 'version_conflict', 'SEC-24: a future receipt version is version_conflict at request');
select tap.throws_hint(format($$select * from billing.receipt_assign(%L, %L, %L, %s)$$, :'fb', :'h4', :'t29',
                              pg_temp.rv(:'h4') - 1),
                       'RD409', 'version_conflict', 'SEC-24: an earlier receipt version is version_conflict at request');

-- part 2: needs approval_decide, approval_withdraw, approval_rule_set and approval_rules_list

select is(pg_temp.decide(:'fb', :'q29', true), 'applied', 'item 29: the assignment is approved');
select is(pg_temp.refund(:'fb', :'h3', 1000, 'RF29B'), 'applied',
          'item 29: the same refund applies at once after the assignment is decided');

select pg_temp.waiting('receipt:' || :'h2') as q34 \gset
select is(pg_temp.decide(:'fb', :'q34', false), 'rejected', 'spec 11: a refund is rejected by one vote');
select is((select f.state from billing.refunds f where f.receipt_id = :'h2'), 'rejected', 'spec 11: a rejected refund is rejected');
select is((select r.refunded_cents from billing.receipts r where r.id = :'h2'), 0::bigint,
          'SEC-24: and its reserve is given back');

select pg_temp.acct('SEC-14') as t14 \gset
select is(pg_temp.cash(:'fa', :'t14', 'S14-1', 300000), 'waits', 'SEC-14: a cash entry above the bound waits');
select pg_temp.waiting('receipt:' || pg_temp.rcp('S14-1')) as q14 \gset
select is((select a.needed from billing.approvals a where a.id = :'q14'), 1, 'SEC-14: needing one other person');
select tap.throws_hint(format('select pg_temp.decide(%L, %L, true)', :'fa', :'q14'), 'RD403', 'same_approver',
                       'SEC-14: the requester never counts: approving their own request is same_approver');
select tap.throws_hint(format('select pg_temp.decide(%L, %L, true)', identity.bootstrap_actor(), :'q14'), 'RD403',
                       'permission_denied', 'SEC-36: the bootstrap actor''s vote is refused');
select is(pg_temp.decide(:'fb', :'q14', true), 'applied', 'SEC-14: another approver applies it');
select is((select r.state from billing.receipts r where r.id = pg_temp.rcp('S14-1')), 'active', 'SEC-14: the receipt is active');
select tap.throws_hint(format('select pg_temp.decide(%L, %L, true)', :'fc', :'q14'), 'RD409', 'approval_state',
                       'SEC-14: a vote on a decided request is approval_state');

select pg_temp.acct('SEC-14 collections') as t14c \gset
select a.account_no as n14c from billing.accounts a where a.tenant_id = :'t14c' \gset
select is((select r.approval_id is not null
           from billing.collection_record(:'fa', '4123456', 'ENGC1', 300000, now() - interval '1 minute', :'n14c',
                                          'statement line') r), true,
          'SEC-14: a staff M-Pesa entry above the bound waits');
select a.id as qc1 from billing.approvals a where a.action = 'collection_record' and a.state = 'pending' \gset
select pg_temp.av('collection_record') as avc \gset
select is(pg_temp.rule(:'oa', 'collection_record', 2, 250000, interval '1 day'), 'waits',
          'SEC-15: a raise is itself a request, and waits under the seed');
select pg_temp.waiting('rule:collection_record') as qr14 \gset
select is(pg_temp.decide(:'ob', :'qr14', true), 'applied', 'SEC-14: a raise to two approvers is approved');
select is(pg_temp.listed(:'oa', 'collection_record'), '2 250000 next  ', 'SEC-25: a raise is in force at once');
select tap.throws_hint(format('select * from billing.approval_rule_set(%L, %L, 1, 250000, %L, %L, %s)', :'oc',
                              'collection_record', '1 day', 'policy review', :'avc'),
                       'RD409', 'version_conflict', 'D2: the action version read before a change applied is version_conflict');
select is((select a.needed from billing.approvals a where a.id = :'qc1'), 1, 'SEC-14: the waiting request keeps needed 1');
select is(pg_temp.decide(:'fb', :'qc1', true), 'applied', 'SEC-14: so one approver still applies it after the raise');
select is((select r.approval_id is not null
           from billing.collection_record(:'fa', '4123456', 'ENGC2', 1000, now() - interval '1 minute', :'n14c',
                                          'statement line') r), true,
          'SEC-14: a later entry over the day bound waits');
select a.id as qc2 from billing.approvals a where a.action = 'collection_record' and a.state = 'pending' \gset
select is((select a.needed from billing.approvals a where a.id = :'qc2'), 2, 'SEC-14: with needed frozen at 2');
select is(pg_temp.decide(:'fb', :'qc2', true), 'pending', 'SEC-14: one approval of two leaves it waiting');
select tap.throws_hint(format('select pg_temp.decide(%L, %L, true)', :'fb', :'qc2'), 'RD409', 'approval_state',
                       'SEC-14: a second vote by the same approver is approval_state');
select is(pg_temp.decide(:'fc', :'qc2', true), 'applied', 'SEC-14: the second approver applies it');
select is((select count(*)::integer from billing.approval_votes v where v.approval_id = :'qc2'), 2,
          'SEC-14: on exactly two votes');
select is((select r.state from billing.receipts r
           where r.id = split_part((select a.subject from billing.approvals a where a.id = :'qc2'), ':', 2)::uuid),
          'unverified', 'SEC-14: and the entry is taken once, unverified until the statement check');
select tap.throws_hint(format('select pg_temp.decide(%L, %L, true)', :'fd', :'qc2'), 'RD409', 'approval_state',
                       'SEC-14: a third vote after it applied is approval_state');

select pg_temp.acct('SEC-24 from') as t24x \gset
select pg_temp.acct('SEC-24 to') as t24y \gset
select a.account_no as n24x from billing.accounts a where a.tenant_id = :'t24x' \gset
update billing.settings set verify_mpesa = false;
select r.approval_id as qr24 from billing.collection_record(:'fb', '4123456', 'ENGR1', 300000, now() - interval '1 minute',
                                                            :'n24x', 'statement line') r \gset
select is(pg_temp.decide(:'fc', :'qr24', true), 'pending', 'fixture: an M-Pesa entry needing two');
select is(pg_temp.decide(:'fd', :'qr24', true), 'applied', 'fixture: applies on the second vote');
select r.id as r24 from billing.receipts r join payments.payments p on p.id = r.payment_id where p.trans_id = 'ENGR1' \gset
select is((select r.approval_id is not null
           from billing.receipt_reassign(:'fa', :'r24', :'t24y', 'paid to the wrong tenant', pg_temp.rv(:'r24')) r),
          true, 'SEC-24: a reassignment above the bound waits');
select pg_temp.waiting('receipt:' || :'r24') as q24 \gset
select tap.throws_hint(format('select pg_temp.withdraw(%L, %L)', :'fb', :'q24'), 'RD403', 'not_requester',
                       'SEC-24: anyone but the requester withdrawing is not_requester');
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, %L, %s)', :'fb', :'q24', 'checked',
                              (select a.version + 1 from billing.approvals a where a.id = :'q24')),
                       'RD409', 'version_conflict', 'SEC-24: a decision on a future version is version_conflict');
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, %L, %s)', :'fb', :'q24', 'checked',
                              (select a.version - 1 from billing.approvals a where a.id = :'q24')),
                       'RD409', 'version_conflict', 'SEC-24: a decision on an earlier version is version_conflict');
select payments.mark_reversed(:'fa', (select p.id from payments.payments p where p.trans_id = 'ENGR1'), 'chargeback');
select billing.job_apply_receipts(50);
select is(pg_temp.decide(:'fb', :'q24', true), 'stale',
          'SEC-24: a reversal while a reassignment waits ends the reassignment stale at decide');
select is((select a.stale_reason || ' ' || (a.decided_at is not null)::text from billing.approvals a where a.id = :'q24'),
          'receipt_state true', 'SEC-24 and SEC-32: with receipt_state, and a stale end sets decided_at');
select is((select r.tenant_id from billing.receipts r where r.id = :'r24'), :'t24x'::uuid,
          'SEC-24: and the receipt never moved');

select pg_temp.acct('SEC-24 refund') as t24r \gset
select a.account_no as n24r from billing.accounts a where a.tenant_id = :'t24r' \gset
select r.approval_id as qr24r from billing.collection_record(:'fb', '4123456', 'ENGR2', 300000, now() - interval '1 minute',
                                                             :'n24r', 'statement line') r \gset
select pg_temp.decide(:'fc', :'qr24r', true);
select pg_temp.decide(:'fd', :'qr24r', true);
select r.id as r24r from billing.receipts r join payments.payments p on p.id = r.payment_id where p.trans_id = 'ENGR2' \gset
select is((select r.state from billing.receipts r where r.id = :'r24r'), 'active', 'fixture: an active M-Pesa receipt');
select is(pg_temp.refund(:'fa', :'r24r', 260000, 'RF24R'), 'waits', 'SEC-24: a refund of it above the bound waits');
select pg_temp.waiting('receipt:' || :'r24r') as q24r \gset
select is((select r.refunded_cents from billing.receipts r where r.id = :'r24r'), 260000::bigint,
          'SEC-24: and its amount is reserved while it waits');
select payments.mark_reversed(:'fa', (select p.id from payments.payments p where p.trans_id = 'ENGR2'), 'chargeback');
select billing.job_apply_receipts(50);
select is(pg_temp.decide(:'fb', :'q24r', true), 'stale', 'SEC-24: a refund whose receipt was reversed meanwhile ends stale');
select is((select a.stale_reason || ' ' || f.state from billing.approvals a join billing.refunds f on f.id = a.ref_id
           where a.id = :'q24r'), 'receipt_state rejected', 'SEC-24: with receipt_state, and the refund rejected');
select is((select r.state || ' ' || r.refunded_cents from billing.receipts r where r.id = :'r24r'), 'reversed 0',
          'SEC-24: and its reserve given back');
update billing.settings set verify_mpesa = true;

select pg_temp.acct('SEC-31') as t31 \gset
select is(pg_temp.cash(:'fa', :'t31', 'S31-1', 200000), 'applied', 'SEC-31: A records KSh 2,000 cash, which applies');
select is(pg_temp.cash(:'fa', :'t31', 'S31-2', 200000), 'waits', 'SEC-31: then another KSh 2,000, which waits');
select pg_temp.rcp('S31-2') as r31 \gset
select is(pg_temp.decide(:'fb', pg_temp.waiting('receipt:' || :'r31'), false), 'rejected', 'SEC-31: B rejects it');
select is((select r.state || ' ' || r.hold_reason from billing.receipts r where r.id = :'r31'), 'held approval_rejected',
          'spec 11: a rejected cash receipt is held approval_rejected');
select tap.throws_hint(format('select pg_temp.assign(%L, %L, %L)', :'fa', :'r31', :'t31'), 'RD403', 'same_approver',
                       'SEC-31: A assigning the held receipt B rejected is same_approver');
select tap.throws_hint(format('select pg_temp.refund(%L, %L, 1000, %L)', :'fa', :'r31', 'RF31A'), 'RD403', 'same_approver',
                       'SEC-31: and so is A''s refund of it, on every action on the subject');
select is(pg_temp.assign(:'fc', :'r31', :'t31'), 'waits', 'SEC-31: C assigning it waits, though below the bound');
select is(pg_temp.decide(:'fa', pg_temp.waiting('receipt:' || :'r31'), true), 'applied',
          'SEC-31: A may approve C''s request, which is still two people');
select is(pg_temp.refund(:'fa', :'r31', 1000, 'RF31B'), 'applied',
          'SEC-31: after the assignment applies, A''s refund follows the rule as usual');

select pg_temp.acct('SEC-32 withdrawn') as t32 \gset
select is(pg_temp.cash(:'fa', :'t32', 'S32-1', 200000), 'applied', 'SEC-32: A records KSh 2,000, which applies');
select is(pg_temp.cash(:'fa', :'t32', 'S32-2', 200000), 'waits', 'SEC-32: then another, which waits');
select pg_temp.rcp('S32-2') as r32 \gset
select pg_temp.waiting('receipt:' || :'r32') as q32 \gset
select is(pg_temp.withdraw(:'fa', :'q32'), 'withdrawn', 'SEC-24: the requester withdraws it');
select is((select a.decided_at is not null from billing.approvals a where a.id = :'q32'), true,
          'SEC-32: a withdrawal sets decided_at');
select tap.throws_hint(format('select pg_temp.withdraw(%L, %L)', :'fa', :'q32'), 'RD409', 'approval_state',
                       'SEC-24: a second withdrawal is approval_state');
select is((select r.state || ' ' || r.hold_reason from billing.receipts r where r.id = :'r32'), 'held approval_rejected',
          'spec 5.7: a withdrawn cash entry is held as a rejected one is');
select is(pg_temp.assign(:'fa', :'r32', :'t32'), 'waits', 'SEC-32: after a withdrawal, A''s assignment of it waits');
select is(pg_temp.withdraw(:'fa', pg_temp.waiting('receipt:' || :'r32')), 'withdrawn', 'fixture: A withdraws that too');
select is(pg_temp.assign(:'fc', :'r32', :'t32'), 'waits', 'SEC-32: and C''s assignment of it waits as well');

select pg_temp.acct('SEC-32 two refusals') as t32b \gset
select is(pg_temp.cash(:'fa', :'t32b', 'S32B-1', 300000), 'waits', 'SEC-32: A records an entry that waits');
select pg_temp.rcp('S32B-1') as r32b \gset
select is(pg_temp.decide(:'fb', pg_temp.waiting('receipt:' || :'r32b'), false), 'rejected', 'SEC-32: B rejects it');
select is(pg_temp.assign(:'fc', :'r32b', :'t32b'), 'waits', 'SEC-32: C asks to assign it');
select is(pg_temp.decide(:'fd', pg_temp.waiting('receipt:' || :'r32b'), false), 'rejected', 'SEC-32: D rejects C');
select tap.throws_hint(format('select pg_temp.assign(%L, %L, %L)', :'fa', :'r32b', :'t32b'), 'RD403', 'same_approver',
                       'SEC-32: a later rejection of someone else leaves A same_approver');
select is(pg_temp.assign(:'fb', :'r32b', :'t32b'), 'waits', 'SEC-32: B''s assignment waits');
select is(pg_temp.decide(:'fd', pg_temp.waiting('receipt:' || :'r32b'), true), 'applied', 'SEC-32: and D applies it');
select is(pg_temp.refund(:'fa', :'r32b', 1000, 'RF32B'), 'applied',
          'SEC-32: after an applied request on the subject, both the refusal and the wait end');

select pg_temp.acct('SEC-33') as t33 \gset
select is(pg_temp.cash(:'fa', :'t33', 'S33-1', 300000), 'waits', 'SEC-33: A records an entry that waits');
select pg_temp.rcp('S33-1') as r33 \gset
select is(pg_temp.decide(:'fb', pg_temp.waiting('receipt:' || :'r33'), false), 'rejected', 'SEC-33: B rejects it');
select is(pg_temp.refund(:'fc', :'r33', 10000, 'RF33A'), 'waits', 'SEC-33: C''s KSh 100 refund of it waits');
select is(pg_temp.decide(:'fd', pg_temp.waiting('receipt:' || :'r33'), true), 'applied', 'SEC-33: and applies with D''s approval');
select tap.throws_hint(format('select pg_temp.assign(%L, %L, %L)', :'fa', :'r33', :'t33'), 'RD403', 'same_approver',
                       'SEC-33: an applied refund does not end the run: A assigning the rest is same_approver');
select is(pg_temp.assign(:'fc', :'r33', :'t33'), 'waits', 'SEC-33: and C''s assignment waits');
select is(pg_temp.decide(:'fd', pg_temp.waiting('receipt:' || :'r33'), true), 'applied', 'SEC-33: D approves it');
select is(pg_temp.refund(:'fa', :'r33', 1000, 'RF33B'), 'applied', 'SEC-33: the applied assignment ends the run');

select is(pg_temp.rule(:'oa', 'receipt_reassign', 0, 250000, interval '1 day'), 'waits',
          'SEC-15 and SEC-22: under the seed, one staff member''s rule change waits');
select is(pg_temp.listed(:'oa', 'receipt_reassign'), '1 250000 next  ', 'SEC-22: and changes no rule');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 0, 250000, %L)', :'ob', 'receipt_reassign', '1 day'),
                       'RD409', 'approval_state', 'SEC-24 and D2: a second change to one action''s rule is approval_state');
select tap.throws_hint(format('select * from billing.approval_rule_set(%L, %L, 1, 250000, %L, %L, %s)', :'ob', 'refund',
                              '1 day', 'policy review', pg_temp.av('refund') + 1),
                       'RD409', 'version_conflict', 'SEC-24 and D2: a future action version is version_conflict');
select is(pg_temp.withdraw(:'oa', pg_temp.waiting('rule:receipt_reassign')), 'withdrawn',
          'SEC-24: the requester withdraws a rule change');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 2, 250000, %L)', :'fa', 'refund', '1 day'), 'RD403',
                       'permission_denied', 'SEC-15: a finance user may not change a rule');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 2, 250000, %L)', :'own', 'refund', '1 day'), 'RD403',
                       'not_staff', 'SEC-15: an owner is refused');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 2, 250000, %L)', identity.bootstrap_actor(), 'refund', '1 day'),
                       'RD403', 'permission_denied', 'SEC-36: a rule change requested by the bootstrap actor is refused');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 1, 100, %L)', :'oa', 'approval_rule', '1 day'), 'RD400',
                       'rule_invalid', 'SEC-22: a non-zero bound on approval_rule is rule_invalid');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, %L, %L, %L)', :'oa', 'refund', v.n, v.c, v.d), 'RD400',
                       'rule_invalid', 'SEC-22: ' || v.label || ' is rule_invalid')
from (values (-1, 250000, '1 day', 'a negative count'), (4, 250000, '1 day', 'a count of 4'),
             (1, -1, '1 day', 'a negative bound'), (1, 10000000001, '1 day', 'a bound above 10,000,000,000'),
             (1, 250000, '-1 day', 'a negative delay'), (1, 250000, '8 days', 'a delay above 7 days'),
             (null, 250000, '1 day', 'a null count'), (1, null, '1 day', 'a null bound'),
             (1, 250000, null, 'a null delay')) v(n, c, d, label);
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 3, 0, %L)', :'oa', 'approval_rule', '1 day'), 'RD409',
                       'approvers_unavailable',
                       'SEC-15 and SEC-36: a count above the two other holders (the bootstrap super never counts) is approvers_unavailable');
update identity.users set status = 'disabled' where id in (:'ob', :'oc');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 2, 250000, %L)', :'oa', 'refund', '1 day'), 'RD409',
                       'approvers_unavailable', 'SEC-26: with one eligible holder, a rule change is approvers_unavailable');
update identity.users set status = 'active' where id in (:'ob', :'oc');
select tap.staff_trust(:'ob'), tap.staff_trust(:'oc');

select is(pg_temp.rule(:'oa', 'refund', 2, 500000, interval '0'), 'waits',
          'N3: a change to more approvers and a higher bound is requested');
select is(pg_temp.decide(:'ob', pg_temp.waiting('rule:refund'), true), 'applied', 'N3: and approved');
select is(pg_temp.listed(:'oa', 'refund'), '1 250000 next 2 500000',
          'N3: a mixed change is a lowering: the old rule stays in force and the change waits');
select is((select r.next_from_at >= now() + interval '1 day' from billing.approval_rules_list(:'oa') r
           where r.action = 'refund'), true,
          'SEC-26: the lowering waits the lowered rule''s 1-day delay, though p_delay was 0');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 1, 400000, %L)', :'oc', 'refund', '1 day'), 'RD409',
                       'approval_state', 'spec 5.7: another lowering of an action while one waits is approval_state');

select is(pg_temp.rule(:'ob', 'receipt_assign', 0, 250000, interval '1 day'), 'waits',
          'SEC-31 rules: B asks to change receipt_assign''s rule');
select is(pg_temp.decide(:'oa', pg_temp.waiting('rule:receipt_assign'), false), 'rejected', 'SEC-31 rules: A rejects it');
select tap.throws_hint(format('select pg_temp.rule(%L, %L, 2, 250000, %L)', :'ob', 'receipt_assign', '1 day'), 'RD403',
                       'same_approver', 'SEC-31 rules: the rejected change bars B''s next change to that action');
select is(pg_temp.rule(:'oc', 'receipt_assign', 2, 250000, interval '1 day'), 'waits', 'SEC-31 rules: C''s raise waits');
select is(pg_temp.decide(:'oa', pg_temp.waiting('rule:receipt_assign'), true), 'applied', 'SEC-31 rules: A applies it');
select is(pg_temp.rule(:'ob', 'receipt_assign', 3, 250000, interval '1 day'), 'waits',
          'SEC-31 rules: C''s applied change ends the bar on B');

select is(pg_temp.rule(:'oa', 'receipt_record', 2, 250000, interval '1 day'), 'waits', 'SEC-32 rules: a change waits');
select is(pg_temp.withdraw(:'oa', pg_temp.waiting('rule:receipt_record')), 'withdrawn', 'SEC-32 rules: and is withdrawn');

alter table billing.approval_rules disable trigger approval_rules_stamp;
alter table billing.approval_rules disable trigger approval_rules_append_only;
update billing.approval_rules set set_at = billing.origin()
where set_by is null and action in ('credit_note', 'approval_rule');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('credit_note', true, now() - interval '1 hour', 0, 900000, interval '1 day', :'oa', now() - interval '25 hours');
reset role;
select is(pg_temp.listed(:'oa', 'credit_note'), '0 900000 next  ',
          'fixture: a lowering approved yesterday with its 1-day delay is in force once the day has passed');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('credit_note', true, now() - interval '24 hours', 1, 250000, interval '1 day', :'ob', now() - interval '24 hours');
reset role;
select is(pg_temp.listed(:'oa', 'credit_note'), '1 250000 next  ',
          'SEC-25: a raise written after the lowering is still in force after its day, with no lowering waiting');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('credit_note', true, now() + interval '22 hours', 0, 900000, interval '1 day', :'oa', now() - interval '2 hours');
reset role;
select is(pg_temp.listed(:'oa', 'credit_note'), '1 250000 next 0 900000', 'fixture: a lowering approved two hours ago waits');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('credit_note', true, now() - interval '50 minutes', 1, 300000, interval '1 day', :'ob',
        now() - interval '50 minutes'),
       ('approval_rule', false, now() - interval '1 hour', 0, 0, interval '1 day', :'oa', now() - interval '25 hours');
alter table billing.approval_rules enable trigger approval_rules_append_only;
alter table billing.approval_rules enable trigger approval_rules_stamp;
reset role;
select is(pg_temp.listed(:'oa', 'credit_note'), '1 300000 next  ', 'SEC-25: a raise ends a lowering still waiting');
select is(pg_temp.listed(:'oa', 'approval_rule'), '0 0 next  ', 'fixture: approval_rule lowered to 0 is in force');
select is(pg_temp.rule(:'oa', 'receipt_record', 2, 250000, interval '1 day'), 'waits',
          'SEC-32 rules: a change withdrawn and proposed again waits, even with approval_rule at 0');
select is(pg_temp.rule(:'oa', 'credit_note', 2, 300000, interval '1 day'), 'applied',
          'SEC-32 rules: while a change on an untouched subject needs nobody');

alter table billing.approval_rules disable trigger approval_rules_stamp;
alter table billing.approval_rules disable trigger approval_rules_append_only;
update billing.approval_rules set set_at = billing.origin() where set_by is null and action = 'receipt_record';
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('receipt_record', true, now() - interval '1 hour', 2, 250000, interval '1 day', :'oa', now() - interval '1 hour');
reset role;
select is(pg_temp.listed(:'oa', 'receipt_record'), '2 250000 next  ', 'fixture: cash raised to two approvers an hour ago');
select pg_temp.acct('Frozen needed') as tfz \gset
select is(pg_temp.cash(:'fa', :'tfz', 'FZ-1', 300000), 'waits', 'spec 11: a cash entry above the bound waits');
select pg_temp.waiting('receipt:' || pg_temp.rcp('FZ-1')) as qfz \gset
select is((select a.needed from billing.approvals a where a.id = :'qfz'), 2, 'spec 11: needing two');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by, set_at)
values ('receipt_record', true, now() - interval '30 minutes', 1, 250000, interval '1 day', :'ob',
        now() - interval '30 minutes');
alter table billing.approval_rules enable trigger approval_rules_append_only;
alter table billing.approval_rules enable trigger approval_rules_stamp;
reset role;
select is(pg_temp.listed(:'oa', 'receipt_record'), '1 250000 next  ', 'fixture: a lowering to one approver is in force');
select is(pg_temp.decide(:'fb', :'qfz', true), 'pending',
          'spec 11: a pending approval keeps its frozen needed after the rule is lowered: one vote leaves it waiting');
select is(pg_temp.decide(:'fc', :'qfz', true), 'applied', 'spec 11: and the second vote applies it');

select * from finish();
