-- billing.job_invariants, the billing gauge: it always returns the same 36 names in the same order, a consistent
-- ledger counts 0 on every check, and each check counts the state it names and stops counting once that state is put
-- right or leaves its window. Rows are written directly, as the jobs and procedures would leave them, so each case
-- shows one check alone. Goes to db/tests/billing/invariants.sql.
select plan(123);

select set_config('app.bypass_rls', 'on', true);
select tap.mk_user('staff', 'finance') as staff \gset
select billing.day_of(now()) as today \gset

create function pg_temp.failing(p_check text) returns integer language sql as $$
    select i.failing from billing.job_invariants() i where i.check_name = p_check
$$;
create function pg_temp.all_failing() returns integer language sql as $$
    select sum(i.failing)::integer from billing.job_invariants() i
$$;
create function pg_temp.open(p_tenant uuid, p_next date) returns void language plpgsql as $$
declare
    v_base text := (10000 + nextval('tap.fixture_seq') % 90000)::text;
begin
    insert into billing.accounts(tenant_id, account_no, next_starts_on)
    values (p_tenant, v_base || billing.damm_digit(v_base), p_next);
end $$;
create function pg_temp.period(p_tenant uuid, p_kind text, p_days integer, p_mark integer default 30) returns uuid
language plpgsql as $$
declare
    v_start date;
    v_id uuid;
begin
    select a.next_starts_on into v_start from billing.accounts a where a.tenant_id = p_tenant;
    if p_kind = 'billable' then
        insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                                    period_days, mark_days, features)
        values (p_tenant, v_start, v_start + p_days, 'billable', 'standard', 180000, 7, p_days, p_mark,
                '{payments,alerts,reports}')
        returning id into v_id;
    else
        insert into billing.periods(tenant_id, starts_on, ends_on, kind, skip_reason)
        values (p_tenant, v_start, v_start + p_days, p_kind, case when p_kind = 'skipped' then 'tenant_suspended' end)
        returning id into v_id;
    end if;
    update billing.accounts
    set next_starts_on = v_start + p_days, block_from = case when p_kind = 'billable' then v_start end,
        next_mark_on = null
    where tenant_id = p_tenant;
    return v_id;
end $$;
create function pg_temp.invoice(p_period uuid, p_boundary date, p_total bigint, p_issued timestamptz default now(),
                                p_due date default null) returns uuid
language plpgsql as $$
declare
    v_id uuid;
begin
    insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
    select p.tenant_id, p.id, p_boundary, 'RD-2026-' || lpad(nextval('billing.invoice_numbers')::text, 6, '0'),
           p_issued, coalesce(p_due, p_boundary + 7), p_total
    from billing.periods p
    where p.id = p_period
    returning id into v_id;
    return v_id;
end $$;
create function pg_temp.line(p_invoice uuid, p_period uuid, p_vehicle uuid, p_kind text, p_from date, p_cents bigint)
returns void language sql as $$
    insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id, kind, package_code, from_on,
                                      to_on, amount_cents)
    select p_invoice, p.tenant_id, v.id, v.plate, p.id, p_kind, p.package_code, p_from, p.starts_on + p.period_days,
           p_cents
    from billing.periods p, fleet.vehicles v
    where p.id = p_period and v.id = p_vehicle
$$;
create function pg_temp.vehicle(p_tenant uuid, p_plate text, p_linked_from timestamptz default null) returns uuid
language plpgsql as $$
declare
    v_id uuid;
    v_imei text;
begin
    insert into fleet.vehicles(tenant_id, plate) values (p_tenant, p_plate) returning id into v_id;
    if p_linked_from is not null then
        v_imei := tap.mk_device(tap.luhn_imei('35' || lpad(nextval('tap.fixture_seq')::text, 12, '0')), p_tenant);
        insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
        values (p_tenant, v_id, v_imei, p_linked_from);
    end if;
    return v_id;
end $$;
create function pg_temp.collection(p_trans text, p_cents integer, p_at timestamptz,
                                   p_source text default 'daraja_billing')
returns uuid language plpgsql as $$
declare
    v_id uuid;
begin
    insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state,
                                  created_at)
    values (p_trans, p_source, p_cents, p_at, core.operating_day(p_at), '400200', 'collection', p_at)
    returning id into v_id;
    return v_id;
end $$;

-- Tenant A: a running 30-day period with its invoice through adapters' tap.mk_invoice, one linked vehicle on its
-- line, and a cash receipt.
select tap.mk_tenant('A') as a \gset
select pg_temp.open(:'a', :'today'::date - 5);
select tap.mk_invoice(:'a') as inv_a \gset
select period_id as per_a from billing.invoices where id = :'inv_a' \gset
select pg_temp.vehicle(:'a', 'KAA 001A', billing.day_start(:'today'::date - 30)) as va \gset
select pg_temp.line(:'inv_a', :'per_a', :'va', 'advance', :'today'::date - 5, 180000);
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, recorded_by)
values (:'a', 'cash', 'CASH-1', 100000, now() - interval '1 hour', 'active', :'staff')
returning id as r1 \gset

select results_eq($$ select check_name from billing.job_invariants() $$,
                  array['undecided_after_0600', 'period_chain_broken', 'paid_mismatch', 'net_mismatch',
                        'receipt_overallocated', 'allocation_misplaced', 'receipt_held_1d', 'collection_unreceipted_5m',
                        'collection_duplicate_mismatch', 'set_aside', 'pause_blocked_1h', 'action_overdue_1h',
                        'link_unbilled', 'receipt_unverified_1h', 'mpesa_unreconciled_48h', 'approval_pending_1d',
                        'solo_over_bound_1d', 'solo_over_bound_7d', 'cut_credit_mismatch', 'issued_past_due',
                        'skip_short_2d', 'price_below_terms_7d', 'price_below_terms_1h', 'invoice_extended_7d',
                        'invoice_extended_1h', 'paybill_advertised_7d', 'paybill_advertised_1h', 'terms_lowered_7d',
                        'terms_lowered_1h', 'features_added_7d', 'features_added_1h', 'statement_unmatched_1h',
                        'statement_conflict', 'statement_pull_late_30m', 'receipt_off_over_ceiling_7d',
                        'receipt_off_over_ceiling_1h'],
                  'the 36 names, in order: they are metric labels, so a rename goes to worker and ops in one batch');
select is(pg_temp.all_failing(), 0, 'a consistent ledger counts 0 on every check');
select is((select provolatile::text from pg_proc where oid = 'billing.job_invariants()'::regprocedure), 's',
          'it is stable: one snapshot, and it writes nothing');

-- undecided_after_0600
select tap.mk_tenant('C') as c \gset
select pg_temp.open(:'c', :'today'::date - 1);
select is(pg_temp.failing('undecided_after_0600'), 1, 'undecided_after_0600: a boundary past 06:00 on its day counts');
select pg_temp.period(:'c', 'trial', 30);
select is(pg_temp.failing('undecided_after_0600'), 0, 'undecided_after_0600: and stops once its period is decided');
alter table billing.settings disable trigger settings_guard;
update billing.settings set billing_from = now() - interval '7 hours' where id;
alter table billing.settings enable trigger settings_guard;
select tap.mk_tenant('D') as d \gset
select pg_temp.vehicle(:'d', 'KAA 004D', now() - interval '7 hours') as vd \gset
select is(pg_temp.failing('undecided_after_0600'), 1,
          'undecided_after_0600: a tenant linked for 6 hours since billing started, with no account, counts');
select pg_temp.open(:'d', :'today'::date + 1);
select is(pg_temp.failing('undecided_after_0600'), 0, 'undecided_after_0600: and stops once its account opens');

-- period_chain_broken
update billing.accounts set block_from = :'today'::date - 4 where tenant_id = :'a';
select is(pg_temp.failing('period_chain_broken'), 1,
          'period_chain_broken: a block start off its period''s marks counts');
update billing.accounts set block_from = :'today'::date - 5 where tenant_id = :'a';
select is(pg_temp.failing('period_chain_broken'), 0, 'period_chain_broken: and stops once it is the period''s start');
alter table billing.accounts disable trigger accounts_guard;
update billing.accounts set next_starts_on = next_starts_on + 1 where tenant_id = :'a';
alter table billing.accounts enable trigger accounts_guard;
select is(pg_temp.failing('period_chain_broken'), 1,
          'period_chain_broken: a next start that is not the last period''s end counts, past the guard');
update billing.accounts set next_starts_on = next_starts_on - 1 where tenant_id = :'a';
select is(pg_temp.failing('period_chain_broken'), 0, 'period_chain_broken: and stops once it is put back');
select tap.mk_tenant('E') as e \gset
insert into tenancy.tenant_status_log(tenant_id, from_at, status) values (:'e', now() - interval '400 days', 'active');
select pg_temp.open(:'e', :'today'::date - 40);
select pg_temp.period(:'e', 'billable', 90) as per_e \gset
update billing.accounts set next_mark_on = :'today'::date + 20 where tenant_id = :'e';
select is(pg_temp.failing('period_chain_broken'), 1,
          'period_chain_broken: a mark passed while the tenant was active, with the block not moved to it, counts');
update billing.accounts set block_from = :'today'::date - 10 where tenant_id = :'e';
select is(pg_temp.failing('period_chain_broken'), 0,
          'period_chain_broken: and stops once the block starts at that mark');

-- paid_mismatch and receipt_overallocated
update billing.invoices set paid_cents = 1000 where id = :'inv_a';
select is(pg_temp.failing('paid_mismatch'), 1, 'paid_mismatch: paid_cents with no allocation behind it counts');
insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
values (:'r1', :'inv_a', :'a', 1000, 'settle');
select is(pg_temp.failing('paid_mismatch'), 0, 'paid_mismatch: and stops once the allocation is there');
select is(pg_temp.failing('receipt_overallocated'), 1,
          'receipt_overallocated: an allocation the receipt''s allocated_cents does not carry counts');
update billing.receipts set allocated_cents = 1000 where id = :'r1';
select is(pg_temp.failing('receipt_overallocated'), 0, 'receipt_overallocated: and stops once it carries it');

-- net_mismatch
select tap.mk_tenant('G') as g \gset
select pg_temp.open(:'g', :'today'::date - 3);
select pg_temp.period(:'g', 'billable', 30) as per_g \gset
select pg_temp.invoice(:'per_g', :'today'::date - 3, 180000) as inv_g \gset
select is(pg_temp.failing('net_mismatch'), 1, 'net_mismatch: an invoice whose lines do not make its total counts');
select pg_temp.vehicle(:'g', 'KAA 007G') as vg \gset
select pg_temp.line(:'inv_g', :'per_g', :'vg', 'advance', :'today'::date - 3, 180000);
select is(pg_temp.failing('net_mismatch'), 0, 'net_mismatch: and stops once they do');

-- allocation_misplaced
insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
values (:'r1', :'inv_g', :'g', 500, 'settle');
update billing.invoices set paid_cents = 500 where id = :'inv_g';
update billing.receipts set allocated_cents = 1500 where id = :'r1';
select is(pg_temp.failing('allocation_misplaced'), 1,
          'allocation_misplaced: A''s receipt on G''s invoice counts, with every counter in step');
insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
values (:'r1', :'inv_g', :'g', -500, 'reassign');
update billing.invoices set paid_cents = 0 where id = :'inv_g';
update billing.receipts set allocated_cents = 1000 where id = :'r1';
select is(pg_temp.failing('allocation_misplaced'), 0, 'allocation_misplaced: and stops once it is released');

-- receipt_held_1d
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, received_at, state, hold_reason,
                             recorded_by)
values (:'a', 'cash', 'CASH-HELD', 20000, now() - interval '2 days', now() - interval '2 days', 'held', 'staff_hold',
        :'staff')
returning id as r_held \gset
select is(pg_temp.failing('receipt_held_1d'), 1, 'receipt_held_1d: a receipt held since two days ago counts');
update billing.receipts set state = 'active', hold_reason = null where id = :'r_held';
select is(pg_temp.failing('receipt_held_1d'), 0, 'receipt_held_1d: and stops once it is assigned');

-- collection_unreceipted_5m
select pg_temp.collection('QCU1', 50000, now() - interval '10 minutes') as p_cu \gset
select is(pg_temp.failing('collection_unreceipted_5m'), 1,
          'collection_unreceipted_5m: a collection payment with no receipt after 10 minutes counts');
insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, state)
values (:'a', 'mpesa', :'p_cu', 'QCU1', 50000, now() - interval '10 minutes', 'unverified');
-- A receipt written directly marks its payment receipted, as billing.receipt_take does.
update payments.payments set receipted_at = now() where id = :'p_cu';
select is(pg_temp.failing('collection_unreceipted_5m'), 0, 'collection_unreceipted_5m: and stops once it has one');

-- collection_duplicate_mismatch
select pg_temp.collection('QDM1', 500000, now() - interval '9 days', 'manual') as p_dm \gset
insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, state, recorded_by)
values (:'a', 'mpesa', :'p_dm', 'QDM1', 500000, now() - interval '9 days', 'pending', :'staff')
returning id as r_dm \gset
update payments.payments set receipted_at = now() where id = :'p_dm';
insert into billing.reconciliations(day, receipts, amount_cents, statement_receipts, statement_amount_cents, by_user)
values (billing.day_of(now() - interval '9 days'), 1, 500000, 1, 500000, :'staff');
insert into payments.inbox(source, raw, received_at, status, trans_id, parsed, payment_id)
values ('daraja_billing', '\x7b7d', now() - interval '8 days', 'accepted', 'QDM1',
        '{"amount_cents": 50000, "shortcode": "400200"}', :'p_dm');
select is(pg_temp.failing('collection_duplicate_mismatch'), 1,
          'collection_duplicate_mismatch: a staff entry of 5,000 against a confirmation of 500 counts while it waits');
update billing.receipts set state = 'active', verified_by = 'off', verified_at = now() where id = :'r_dm';
select is(pg_temp.failing('collection_duplicate_mismatch'), 0,
          'collection_duplicate_mismatch: and stops once the receipt is usable and the confirmation is 7 days old');
insert into payments.inbox(source, raw, status, trans_id, parsed, payment_id)
values ('daraja_billing', '\x7b7d', 'accepted', 'QDM1', '{"amount_cents": 500000, "shortcode": "400200"}', :'p_dm');
select is(pg_temp.failing('collection_duplicate_mismatch'), 0,
          'collection_duplicate_mismatch: a retry that agrees with the payment counts 0');

-- set_aside
insert into billing.account_errors(tenant_id, job, sqlstate, hint, retry_at)
values (:'a', 'issue', 'XX000', 'internal', now() + interval '1 hour');
select is(pg_temp.failing('set_aside'), 1, 'set_aside: a set-aside account counts');
delete from billing.account_errors where tenant_id = :'a';
select is(pg_temp.failing('set_aside'), 0, 'set_aside: and stops once it is processed');

-- pause_blocked_1h
select tap.mk_tenant('H') as h \gset
select pg_temp.open(:'h', :'today'::date - 22);
select pg_temp.period(:'h', 'billable', 30) as per_h \gset
select pg_temp.invoice(:'per_h', :'today'::date - 22, 180000,
                       billing.day_start(:'today'::date - 22) + interval '1 hour')
    as inv_h \gset
select pg_temp.vehicle(:'h', 'KAA 008H') as vh \gset
select pg_temp.line(:'inv_h', :'per_h', :'vh', 'advance', :'today'::date - 22, 180000);
insert into payments.inbox(source, raw, received_at, status)
values ('daraja_billing', '\x7b7d', billing.day_start(:'today'::date - 1), 'new')
returning id as stuck \gset
select is(pg_temp.failing('pause_blocked_1h'), 1,
          'pause_blocked_1h: a pause due yesterday at 08:00, behind a billing confirmation still new, counts');
update payments.inbox set status = 'unparseable' where id = :'stuck';
select is(pg_temp.failing('pause_blocked_1h'), 0, 'pause_blocked_1h: and stops once intake has caught up');

-- action_overdue_1h
update billing.accounts set next_action_at = now() - interval '2 hours' where tenant_id = :'a';
select is(pg_temp.failing('action_overdue_1h'), 1, 'action_overdue_1h: a next action two hours past counts');
update billing.accounts set next_action_at = now() + interval '1 hour' where tenant_id = :'a';
select is(pg_temp.failing('action_overdue_1h'), 0, 'action_overdue_1h: and stops once it is done and moved on');

-- link_unbilled
select pg_temp.vehicle(:'a', 'KAA 002A', billing.day_start(:'today'::date - 6)) as vb \gset
select is(pg_temp.failing('link_unbilled'), 1,
          'link_unbilled: a vehicle linked at the period''s start with no line counts');
update fleet.vehicle_devices set effective_from = billing.day_start(:'today'::date - 5) + interval '1 hour'
where vehicle_id = :'vb';
select is(pg_temp.failing('link_unbilled'), 0, 'link_unbilled: a link opened after the start counts 0');
select pg_temp.vehicle(:'e', 'KAA 005E', billing.day_start(:'today'::date - 15)) as ve \gset
select is(pg_temp.failing('link_unbilled'), 1,
          'link_unbilled: a vehicle linked at a mark that decided, with no line for its period, counts');
select pg_temp.invoice(:'per_e', :'today'::date - 10, 120000,
                       billing.day_start(:'today'::date - 10) + interval '1 hour')
    as inv_e \gset
select pg_temp.line(:'inv_e', :'per_e', :'ve', 'addition', :'today'::date - 10, 120000);
select is(pg_temp.failing('link_unbilled'), 0, 'link_unbilled: and stops once the addition is billed');

-- receipt_unverified_1h
select pg_temp.collection('QUV1', 30000, now() - interval '2 hours') as p_uv \gset
insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, received_at, state)
values (:'a', 'mpesa', :'p_uv', 'QUV1', 30000, now() - interval '2 hours', now() - interval '2 hours', 'unverified')
returning id as r_uv \gset
update payments.payments set receipted_at = now() - interval '2 hours' where id = :'p_uv';
select is(pg_temp.failing('receipt_unverified_1h'), 1,
          'receipt_unverified_1h: a receipt unverified for 2 hours counts');
update billing.receipts set state = 'active', verified_by = 'pull', verified_at = now() where id = :'r_uv';
select is(pg_temp.failing('receipt_unverified_1h'), 0, 'receipt_unverified_1h: and stops once it is verified');

-- mpesa_unreconciled_48h
select pg_temp.collection('QMR1', 40000, billing.day_start(:'today'::date - 4) + interval '10 hours') as p_mr \gset
insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, state, verified_by,
                             verified_at)
values (:'a', 'mpesa', :'p_mr', 'QMR1', 40000, billing.day_start(:'today'::date - 4) + interval '10 hours', 'active',
        'off', now());
update payments.payments set receipted_at = now() where id = :'p_mr';
select is(pg_temp.failing('mpesa_unreconciled_48h'), 1,
          'mpesa_unreconciled_48h: a day with M-Pesa receipts, ended 3 days ago, with no reconciliation counts');
insert into billing.reconciliations(day, receipts, amount_cents, statement_receipts, statement_amount_cents, by_user)
values (:'today'::date - 4, 1, 40000, 1, 40000, :'staff');
select is(pg_temp.failing('mpesa_unreconciled_48h'), 0, 'mpesa_unreconciled_48h: and stops once it is reconciled');

-- approval_pending_1d, solo_over_bound_1d and solo_over_bound_7d: the approvals guard stamps requested_at with now(),
-- so the older requests are written with it off, as the days before would have left them.
-- approval_pending_1d
alter table billing.approvals disable trigger approvals_guard;
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, requested_at, needed)
values ('receipt_record', true, :'a', 300000, 'receipt:' || gen_random_uuid(), :'staff', now() - interval '2 days', 1)
returning id as ap \gset
alter table billing.approvals enable trigger approvals_guard;
select is(pg_temp.failing('approval_pending_1d'), 1, 'approval_pending_1d: a request waiting 2 days counts');
update billing.approvals set state = 'withdrawn' where id = :'ap';
select is(pg_temp.failing('approval_pending_1d'), 0, 'approval_pending_1d: and stops once it ends');

-- solo_over_bound_1d and solo_over_bound_7d: seven daily solo credits of KSh 2,400 to one tenant
alter table billing.approvals disable trigger approvals_guard;
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, requested_at, needed,
                              state, decided_at)
select 'credit_note', true, :'g', 240000, 'invoice:' || :'inv_g', :'staff', t.at, 0, 'applied', t.at
from generate_series(3, 6) n
cross join lateral (select billing.day_start(:'today'::date - n) + interval '12 hours' as at) t;
alter table billing.approvals enable trigger approvals_guard;
select is(pg_temp.failing('solo_over_bound_7d'), 0, 'solo_over_bound_7d: four of them, KSh 9,600 in 7 days, count 0');
alter table billing.approvals disable trigger approvals_guard;
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, requested_at, needed,
                              state, decided_at)
select 'credit_note', true, :'g', 240000, 'invoice:' || :'inv_g', :'staff', t.at, 0, 'applied', t.at
from generate_series(0, 2) n
cross join lateral (select least(now(), billing.day_start(:'today'::date - n) + interval '12 hours') as at) t;
alter table billing.approvals enable trigger approvals_guard;
select is(pg_temp.failing('solo_over_bound_7d'), 1, 'solo_over_bound_7d: seven, KSh 16,800, count');
select is(pg_temp.failing('solo_over_bound_1d'), 0, 'solo_over_bound_1d: none of the seven days is above KSh 2,500');
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, requested_at, needed,
                              state)
values ('credit_note', true, :'g', 20000, 'invoice:' || :'inv_g', :'staff', now(), 0, 'applied');
select is(pg_temp.failing('solo_over_bound_1d'), 1, 'solo_over_bound_1d: KSh 200 more today takes it to KSh 2,600');

-- cut_credit_mismatch: a 90-day period cut by an upgrade at its first mark, 60 of its 90 days unused
select tap.mk_tenant('K') as k \gset
select pg_temp.open(:'k', :'today'::date - 50);
select pg_temp.period(:'k', 'billable', 90) as per_k \gset
select pg_temp.invoice(:'per_k', :'today'::date - 50, 540000,
                       billing.day_start(:'today'::date - 50) + interval '1 hour')
    as inv_k \gset
select pg_temp.vehicle(:'k', 'KAA 011K') as vk \gset
select pg_temp.line(:'inv_k', :'per_k', :'vk', 'advance', :'today'::date - 50, 540000);
update billing.periods set ends_on = :'today'::date - 20, cut_reason = 'upgrade' where id = :'per_k';
update billing.accounts set next_starts_on = :'today'::date - 20 where tenant_id = :'k';
select pg_temp.period(:'k', 'billable', 30);
select is(pg_temp.failing('cut_credit_mismatch'), 1, 'cut_credit_mismatch: a cut with no period_cut note counts');
insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason)
values (:'inv_k', :'k', 360000, 'period_cut');
update billing.invoices set credited_cents = 360000 where id = :'inv_k';
select is(pg_temp.failing('cut_credit_mismatch'), 0,
          'cut_credit_mismatch: and stops once the note is floor(540,000 x 60 / 90), 360,000');

-- issued_past_due
select tap.mk_tenant('L') as l \gset
select pg_temp.open(:'l', :'today'::date - 6);
select pg_temp.period(:'l', 'billable', 30) as per_l \gset
select pg_temp.invoice(:'per_l', :'today'::date - 6, 180000, billing.day_start(:'today'::date - 6) + interval '1 hour')
    as inv_l \gset
select pg_temp.vehicle(:'l', 'KAA 012L') as vl \gset
select pg_temp.line(:'inv_l', :'per_l', :'vl', 'advance', :'today'::date - 6, 180000);
select is(pg_temp.failing('issued_past_due'), 0, 'issued_past_due: an invoice issued on its start day counts 0');
select tap.mk_tenant('M') as m \gset
select pg_temp.open(:'m', :'today'::date - 10);
select pg_temp.period(:'m', 'billable', 30) as per_m \gset
select pg_temp.invoice(:'per_m', :'today'::date - 10, 180000) as inv_m \gset
select pg_temp.vehicle(:'m', 'KAA 013M') as vm \gset
select pg_temp.line(:'inv_m', :'per_m', :'vm', 'advance', :'today'::date - 10, 180000);
select is(pg_temp.failing('issued_past_due'), 1,
          'issued_past_due: one issued today, 3 days after its due date, counts');

-- skip_short_2d
select tap.mk_tenant('N') as n \gset
select pg_temp.open(:'n', :'today'::date - 36);
select pg_temp.period(:'n', 'billable', 30);
select pg_temp.period(:'n', 'skipped', 3);
select pg_temp.period(:'n', 'billable', 30);
select is(pg_temp.failing('skip_short_2d'), 0, 'skip_short_2d: a 3-day skip after a billable period counts 0');
select tap.mk_tenant('P') as p \gset
select pg_temp.open(:'p', :'today'::date - 35);
select pg_temp.period(:'p', 'billable', 30);
select pg_temp.period(:'p', 'skipped', 2);
select pg_temp.period(:'p', 'billable', 30);
select is(pg_temp.failing('skip_short_2d'), 1, 'skip_short_2d: a 2-day skip after one, ended 3 days ago, counts');

-- price_below_terms_7d: set_at is stamped with now(), so the old cut is written with the stamp off
alter table billing.tenant_prices disable trigger tenant_prices_stamp;
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by, set_at)
values (:'a', 'standard', now() - interval '8 days', 0, 'an old cut', :'staff', now() - interval '8 days');
alter table billing.tenant_prices enable trigger tenant_prices_stamp;
select is(pg_temp.failing('price_below_terms_7d'), 0, 'price_below_terms_7d: a cut set 8 days ago counts 0');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'a', 'standard', now() + interval '1 minute', 200000, 'a raise', :'staff'),
       (:'a', 'standard', now() + interval '2 minutes', null, 'a clear', :'staff');
select is(pg_temp.failing('price_below_terms_7d'), 0, 'price_below_terms_7d: a raise and a clear count 0');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'a', 'standard', now() + interval '3 minutes', 0, 'a cut', :'staff');
select is(pg_temp.failing('price_below_terms_7d'), 1, 'price_below_terms_7d: a cut of Standard to 0 counts');
select is(pg_temp.failing('price_below_terms_1h'), 1, 'price_below_terms_1h: the cut counts within the hour');
alter table billing.tenant_prices disable trigger tenant_prices_append_only;
update billing.tenant_prices set set_at = now() - interval '61 minutes' where reason = 'a cut';
alter table billing.tenant_prices enable trigger tenant_prices_append_only;
select is(pg_temp.failing('price_below_terms_1h'), 0,
          'price_below_terms_1h: a cut 61 minutes old counts 0, while the 7-day count still shows it');

-- invoice_extended_7d: the invoices guard stamps last_extended_at, so the old extension is written with it off
select is(pg_temp.failing('invoice_extended_7d'), 0, 'invoice_extended_7d: an invoice never extended counts 0');
update billing.invoices set due_on = due_on + 7 where id = :'inv_l';
select is(pg_temp.failing('invoice_extended_7d'), 1, 'invoice_extended_7d: a due date moved later counts');
select is(pg_temp.failing('invoice_extended_1h'), 1, 'invoice_extended_1h: the move counts within the hour');
alter table billing.invoices disable trigger invoices_guard;
update billing.invoices set last_extended_at = now() - interval '61 minutes' where id = :'inv_l';
alter table billing.invoices enable trigger invoices_guard;
select is(pg_temp.failing('invoice_extended_1h'), 0, 'invoice_extended_1h: a move 61 minutes old counts 0');
update billing.invoices set due_on = due_on + 3 where id = :'inv_l';
select is(pg_temp.failing('invoice_extended_7d'), 1, 'invoice_extended_7d: and a second move in 7 days counts once');
alter table billing.invoices disable trigger invoices_guard;
update billing.invoices set last_extended_at = now() - interval '8 days' where id = :'inv_l';
alter table billing.invoices enable trigger invoices_guard;
select is(pg_temp.failing('invoice_extended_7d'), 0, 'invoice_extended_7d: an extension 8 days old counts 0');

-- paybill_advertised_7d: audit.log is append-only, so the events are aged with its guard off
insert into audit.log(actor, what, meta)
values (:'staff', 'core.collection_shortcode_added', '{"shortcode": "400300"}'),
       (:'staff', 'core.collection_shortcode_advertise_asked', '{"shortcode": "400300"}');
select is(pg_temp.failing('paybill_advertised_7d'), 0, 'paybill_advertised_7d: an add or an ask counts 0');
insert into audit.log(actor, what, meta)
values (:'staff', 'core.collection_shortcode_advertised',
        '{"shortcode": "400300", "advertised": true, "withdrawn": "400200"}');
select is(pg_temp.failing('paybill_advertised_7d'), 1, 'paybill_advertised_7d: a new advertised paybill counts');
insert into audit.log(actor, what, meta)
values (:'staff', 'core.collection_shortcode_advertised', '{"shortcode": "400300", "advertised": false}');
select is(pg_temp.failing('paybill_advertised_7d'), 2, 'paybill_advertised_7d: and a withdrawal counts as well');
select is(pg_temp.failing('paybill_advertised_1h'), 2, 'paybill_advertised_1h: both changes of this hour count');
alter table audit.log disable trigger audit_log_immutable;
update audit.log set at = now() - interval '2 hours' where what = 'core.collection_shortcode_advertised';
alter table audit.log enable trigger audit_log_immutable;
select is(pg_temp.failing('paybill_advertised_1h'), 0,
          'paybill_advertised_1h: changes 2 hours old count 0, while the 7-day count still shows them');
alter table audit.log disable trigger audit_log_immutable;
update audit.log set at = now() - interval '8 days' where what = 'core.collection_shortcode_advertised';
alter table audit.log enable trigger audit_log_immutable;
select is(pg_temp.failing('paybill_advertised_7d'), 0, 'paybill_advertised_7d: changes 8 days old count 0');

-- terms_lowered_7d and _1h: on Premium and two new packages, which no other case uses; package_terms is append-only,
-- so terms are aged with its guard off. The seed's own terms, set as 0034 ran, are in the consistent ledger above.
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '1 day', 300000, 30, 7, :'staff');
select is(pg_temp.failing('terms_lowered_7d'), 0, 'terms_lowered_7d: a raise counts 0');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '2 days', 200000, 30, 7, :'staff');
select is(pg_temp.failing('terms_lowered_7d'), 1, 'terms_lowered_7d: a cut below the raise counts');
alter table billing.package_terms disable trigger package_terms_append_only;
update billing.package_terms set set_at = now() - interval '8 days'
where package_code = 'premium' and from_at = now() + interval '2 days';
alter table billing.package_terms enable trigger package_terms_append_only;
select is(pg_temp.failing('terms_lowered_7d'), 0, 'terms_lowered_7d: a cut set 8 days ago counts 0');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '3 days', 200000, 60, 7, :'staff');
select is(pg_temp.failing('terms_lowered_7d'), 1,
          'terms_lowered_7d: the same price over a longer period is a lower daily price and counts');
insert into billing.packages(code, name, rank, sort_order)
values ('free_ride', 'Free ride', 90, 90), ('fleet_max', 'Fleet max', 91, 91);
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('free_ride', now() + interval '1 day', 0, 30, 7, :'staff');
select is(pg_temp.failing('terms_lowered_7d'), 2, 'terms_lowered_7d: a new package''s first terms at KSh 0 count');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('fleet_max', now() + interval '1 day', 900000, 30, 7, :'staff');
select is(pg_temp.failing('terms_lowered_7d'), 3,
          'terms_lowered_7d: and so do a new package''s first terms dearer than every other, as it can carry any keys');
select is(pg_temp.failing('terms_lowered_1h'), 3, 'terms_lowered_1h: the three of this hour count');
alter table billing.package_terms disable trigger package_terms_append_only;
update billing.package_terms set set_at = now() - interval '61 minutes' where set_by = :'staff' and set_at = now();
alter table billing.package_terms enable trigger package_terms_append_only;
select is(pg_temp.failing('terms_lowered_1h'), 0,
          'terms_lowered_1h: terms 61 minutes old count 0, while the 7-day count still shows them');

-- features_added_7d and _1h: from the audit events billing.package_feature_set writes, aged with the guard off
select ok(exists (select 1 from billing.package_features) and pg_temp.failing('features_added_7d') = 0,
          'features_added_7d: the seed''s keys, inserted with no event, count 0');
insert into audit.log(actor, what, meta)
values (:'staff', 'billing.package_feature_set', '{"code": "basic", "feature": "remote_commands", "on": false}');
select is(pg_temp.failing('features_added_7d'), 0, 'features_added_7d: a removal counts 0');
insert into audit.log(actor, what, meta)
values (:'staff', 'billing.package_feature_set', '{"code": "basic", "feature": "remote_commands", "on": true}');
select is(pg_temp.failing('features_added_7d'), 1, 'features_added_7d: an addition counts');
select is(pg_temp.failing('features_added_1h'), 1, 'features_added_1h: and counts within the hour');
alter table audit.log disable trigger audit_log_immutable;
update audit.log set at = now() - interval '61 minutes' where what = 'billing.package_feature_set';
alter table audit.log enable trigger audit_log_immutable;
select is(pg_temp.failing('features_added_1h'), 0, 'features_added_1h: an addition 61 minutes old counts 0');
select is(pg_temp.failing('features_added_7d'), 1, 'features_added_7d: while the 7-day count still shows it');
alter table audit.log disable trigger audit_log_immutable;
update audit.log set at = now() - interval '8 days' where what = 'billing.package_feature_set';
alter table audit.log enable trigger audit_log_immutable;
select is(pg_temp.failing('features_added_7d'), 0, 'features_added_7d: an addition 8 days old counts 0');

select is(pg_temp.failing('statement_unmatched_1h') + pg_temp.failing('statement_conflict'), 0,
          'with no statement lines, the two path P checks count 0 (0036''s cases are in invariants_0036.sql)');

select ok(has_function_privilege('rada_worker', 'billing.job_invariants()', 'execute'), 'rada_worker runs it');
select ok(not has_function_privilege('rada_api', 'billing.job_invariants()', 'execute'), 'rada_api does not');
select is(pg_temp.all_failing(), 8,
          'what is left counts once each: two solo checks, the late invoice, the short skip, the cut price and three '
          'lowered terms');
set local role rada_worker;
select set_config('app.bypass_rls', '', true);
select is((select sum(i.failing)::integer from billing.job_invariants() i), 8,
          'as rada_worker, with no tenant and no bypass of its own, it sees every tenant the same');
reset role;

-- 0036's five checks (adapters' drafts/billing-0036): path P's statement lines and pulled-through marks, and M-Pesa
-- money believed while verification is off. At the 0036 landing this block is appended to
-- db/tests/billing/invariants.sql after its closing cases, and that file changes in three more places: its plan
-- grows by 32, its names case and header say 36, and the names array ends with 'statement_pull_late_30m',
-- 'receipt_off_over_ceiling_7d', 'receipt_off_over_ceiling_1h'. Lines, payments, receipts and marks are written
-- directly, as statement_record, the inbox job, the receipt job and statement_pulled would leave them; a row is
-- aged with its guard off, as the other cases age append-only rows.
create function pg_temp.paid(p_trans text, p_state text, p_source text default 'daraja_billing') returns uuid
language sql as $$
    insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state,
                                  created_at)
    values (p_trans, p_source, 250000, now() - interval '2 hours', core.operating_day(now() - interval '2 hours'),
            '400200', p_state, now() - interval '2 hours')
    returning id;
$$;
create function pg_temp.pulled(p_trans text, p_ago interval, p_kind text default 'c2b-pay-bill-debit',
                               p_payment uuid default null, p_conflict_ago interval default null) returns void
language sql as $$
    insert into billing.statement_lines(trans_id, shortcode, amount_cents, trx_at, bill_ref, kind, pulled_at,
                                        conflict_at, payment_id)
    values (p_trans, '400200', 250000, now() - p_ago - interval '1 hour', '123459', p_kind, now() - p_ago,
            now() - p_conflict_ago, p_payment);
$$;
insert into core.collection_shortcodes(shortcode, kind, label, added_by) values ('400200', 'paybill', 'Rada', :'staff');

select pg_temp.pulled('SLU001', interval '59 minutes');
select is(pg_temp.failing('statement_unmatched_1h'), 0,
          'statement_unmatched_1h: a paying line pulled 59 minutes ago with no payment counts 0, as its confirmation '
          'may still come');
alter table billing.statement_lines disable trigger statement_lines_guard;
update billing.statement_lines set pulled_at = now() - interval '61 minutes' where trans_id = 'SLU001';
alter table billing.statement_lines enable trigger statement_lines_guard;
select is(pg_temp.failing('statement_unmatched_1h'), 1,
          'statement_unmatched_1h: at 61 minutes it counts 1, a confirmation that never arrived');
select pg_temp.paid('SLU001', 'collection');
select is(pg_temp.failing('statement_unmatched_1h'), 0,
          'statement_unmatched_1h: a confirmation that arrives after the page clears it, though the line is unmarked');

select pg_temp.pulled('SLU002', interval '3 hours', p_payment => pg_temp.paid('SLU002', 'collection'));
select is(pg_temp.failing('statement_unmatched_1h'), 0, 'statement_unmatched_1h: a line marked with its payment counts 0');
select pg_temp.paid('SLU003', 'reversed');
select pg_temp.pulled('SLU003', interval '3 hours');
select is(pg_temp.failing('statement_unmatched_1h'), 0,
          'statement_unmatched_1h: a line whose collection payment was reversed counts 0');
select pg_temp.pulled('SLU004', interval '3 hours', p_kind => 'reversal');
select is(pg_temp.failing('statement_unmatched_1h'), 0,
          'statement_unmatched_1h: a line of a type that never pays counts 0 (billing.statement_pays)');
select pg_temp.paid('SLU005', 'rejected');
select pg_temp.pulled('SLU005', interval '3 hours');
select is(pg_temp.failing('statement_unmatched_1h'), 1,
          'statement_unmatched_1h: a refused confirmation counts 1, as its money reached the paybill uncredited');
select pg_temp.pulled('SLU006', interval '3 hours');
select is(pg_temp.failing('statement_unmatched_1h'), 2,
          'statement_unmatched_1h: each paying line with no confirmation counts once');
select pg_temp.paid('SLU006', 'collection', 'manual');
select is(pg_temp.failing('statement_unmatched_1h'), 1,
          'statement_unmatched_1h: staff''s collection_record (a manual collection payment of the TransID) clears it');

select pg_temp.pulled('SLC001', interval '3 days', p_payment => pg_temp.paid('SLC001', 'collection'),
                      p_conflict_ago => interval '2 days');
select is(pg_temp.failing('statement_conflict'), 1, 'statement_conflict: a line a later pull disagreed with 2 days ago '
          'counts 1');
select pg_temp.pulled('SLC002', interval '9 days', p_payment => pg_temp.paid('SLC002', 'collection'),
                      p_conflict_ago => interval '8 days');
select is(pg_temp.failing('statement_conflict'), 1, 'statement_conflict: one 8 days ago counts 0');
alter table billing.statement_lines disable trigger statement_lines_guard;
update billing.statement_lines set pulled_at = now() - interval '9 days', conflict_at = now() - interval '8 days'
where trans_id = 'SLC001';
alter table billing.statement_lines enable trigger statement_lines_guard;
select is(pg_temp.failing('statement_conflict'), 0,
          'statement_conflict: a conflict leaves the count once it is 7 days old, as it can never be resolved');
select pg_temp.pulled('SLC003', interval '8 days', p_conflict_ago => interval '6 days');
select is(pg_temp.failing('statement_conflict'), 1,
          'statement_conflict: the window reads when the conflict was found, not when the line was first pulled');
select is(pg_temp.failing('statement_unmatched_1h'), 2,
          'statement_unmatched_1h: a conflicted paying line with no payment counts there too');

select is(pg_temp.failing('statement_pull_late_30m'), 0,
          'statement_pull_late_30m: a paybill listed just now and not yet pulled counts 0');
insert into core.collection_shortcodes(shortcode, kind, label, added_by, added_at)
values ('400201', 'paybill', 'Second', :'staff', now() - interval '2 hours');
select is(pg_temp.failing('statement_pull_late_30m'), 1,
          'statement_pull_late_30m: one listed 2 hours ago and never pulled counts 1');
insert into core.collection_shortcodes(shortcode, kind, label, added_by, added_at)
values ('512345', 'till', 'Till', :'staff', now() - interval '2 hours');
select is(pg_temp.failing('statement_pull_late_30m'), 1, 'statement_pull_late_30m: a till is never pulled, so never counts');
select billing.statement_pulled('400201', now() - interval '31 minutes');
select is(pg_temp.failing('statement_pull_late_30m'), 1, 'statement_pull_late_30m: a mark 31 minutes old counts');
select billing.statement_pulled('400201', now() - interval '29 minutes');
select is(pg_temp.failing('statement_pull_late_30m'), 0, 'statement_pull_late_30m: a mark 29 minutes old counts 0');
select tap.mk_user('staff', 'super') as staff2 \gset
insert into core.collection_shortcodes(shortcode, kind, label, added_by, added_at, retire_asked_by, retire_asked_at,
                                       retire_approved_by, retired_at)
values ('400202', 'paybill', 'Retired lately', :'staff', now() - interval '10 days', :'staff',
        now() - interval '48 hours', :'staff2', now() - interval '47 hours');
select is(pg_temp.failing('statement_pull_late_30m'), 1,
          'statement_pull_late_30m: a paybill retired 47 hours ago is still pulled, so it counts');
insert into core.collection_shortcodes(shortcode, kind, label, added_by, added_at, retire_asked_by, retire_asked_at,
                                       retire_approved_by, retired_at)
values ('400203', 'paybill', 'Retired long ago', :'staff', now() - interval '10 days', :'staff',
        now() - interval '50 hours', :'staff2', now() - interval '49 hours');
select is(pg_temp.failing('statement_pull_late_30m'), 1,
          'statement_pull_late_30m: one retired 49 hours ago is no longer pulled, so it counts 0');
update billing.settings set verify_mpesa = false where id;
select is(pg_temp.failing('statement_pull_late_30m'), 0,
          'statement_pull_late_30m: while verification is off nothing is pulled, so it counts 0');
update billing.settings set verify_mpesa = true where id;
insert into audit.log(actor, what, meta)
values (:'staff2', 'billing.verify_mpesa_set', '{"old": false, "new": true, "reason": "back on"}');
select is(pg_temp.failing('statement_pull_late_30m'), 0,
          'statement_pull_late_30m: just after verification is switched back on, a stale mark gets its 30 minutes');
alter table audit.log disable trigger audit_log_immutable;
update audit.log set at = now() - interval '31 minutes' where what = 'billing.verify_mpesa_set';
alter table audit.log enable trigger audit_log_immutable;
select is(pg_temp.failing('statement_pull_late_30m'), 1,
          'statement_pull_late_30m: and counts again once those 30 minutes pass with no pull');
insert into audit.log(actor, what, meta)
values (:'staff2', 'billing.verify_mpesa_set', '{"old": true, "new": true, "reason": "saved again"}');
select is(pg_temp.failing('statement_pull_late_30m'), 1,
          'statement_pull_late_30m: saving it on when it was already on gives no more time');

create function pg_temp.believed(p_trans text, p_cents integer, p_by text, p_ago interval, p_tenant uuid,
                                 p_staff uuid) returns void
language sql as $$
    with p as (
        insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state,
                                      created_at)
        values (p_trans, 'manual', p_cents, now() - p_ago - interval '1 hour',
                core.operating_day(now() - p_ago - interval '1 hour'), '400200', 'collection', now() - p_ago)
        returning id)
    insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, received_at, state,
                                 verified_by, verified_at, recorded_by)
    select p_tenant, 'mpesa', p.id, p_trans, p_cents, now() - p_ago - interval '1 hour', now() - p_ago, 'active', p_by,
           now() - p_ago, p_staff
    from p;
$$;
select pg_temp.believed('SLO001', 60000000, 'off', interval '10 minutes', :'a', :'staff');
select is(pg_temp.failing('receipt_off_over_ceiling_7d'), 1,
          'receipt_off_over_ceiling_7d: KSh 600,000 believed with verification off counts 1');
select is(pg_temp.failing('receipt_off_over_ceiling_1h'), 1, 'receipt_off_over_ceiling_1h: and within the hour, 1');
select pg_temp.believed('SLO002', 50000000, 'off', interval '10 minutes', :'a', :'staff');
select is(pg_temp.failing('receipt_off_over_ceiling_7d'), 1,
          'receipt_off_over_ceiling_7d: at the ceiling a confirmation could claim it, so it counts 0');
select pg_temp.believed('SLO003', 60000000, 'pull', interval '10 minutes', :'a', :'staff');
select is(pg_temp.failing('receipt_off_over_ceiling_7d'), 1,
          'receipt_off_over_ceiling_7d: the same amount proved by the statement counts 0');
alter table billing.receipts disable trigger receipts_guard;
update billing.receipts set verified_at = now() - interval '2 hours' where reference = 'SLO001';
alter table billing.receipts enable trigger receipts_guard;
select is(pg_temp.failing('receipt_off_over_ceiling_1h'), 0, 'receipt_off_over_ceiling_1h: 2 hours old counts 0');
select is(pg_temp.failing('receipt_off_over_ceiling_7d'), 1,
          'receipt_off_over_ceiling_7d: while the 7-day count still shows it');
alter table billing.receipts disable trigger receipts_guard;
update billing.receipts set verified_at = now() - interval '8 days' where reference = 'SLO001';
alter table billing.receipts enable trigger receipts_guard;
select is(pg_temp.failing('receipt_off_over_ceiling_7d'), 0, 'receipt_off_over_ceiling_7d: 8 days old counts 0');
