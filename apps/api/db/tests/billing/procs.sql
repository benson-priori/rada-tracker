reset role;
select plan(118);

select tap.mk_tenant('T') as t \gset
select is(current_setting('app.bypass_rls', true), '', 'the status trigger restores the caller''s bypass setting');
select set_config('app.bypass_rls', 'on', true);
select is(tenancy.status_at(:'t', now()), 'active', 'a new tenant is active from its creation');
select is(tenancy.status_at(:'t', now() - interval '1 second'), null, 'and has no status before it');

select billing.day_of(now()) + 1 as b1 \gset
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'t', '12345' || billing.damm_digit('12345'), :'b1');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'t', :'b1', date :'b1' + 30, 'billable', 'standard', 180000, 7, 30, 30, '{alerts,payments,reports}');
update billing.accounts set next_starts_on = date :'b1' + 30, block_from = :'b1' where tenant_id = :'t';

insert into fleet.vehicles(tenant_id, plate) values (:'t', 'KAA 001A') returning id as v1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'t', 'KAA 002A') returning id as v2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'t', 'KAA 003X') returning id as v3old \gset
insert into fleet.vehicles(tenant_id, plate) values (:'t', 'KAA 003A') returning id as v3 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'t', :'v1', '350000000000001', billing.day_start(date :'b1' - 40), null),
    (:'t', :'v2', '350000000000002', billing.day_start(date :'b1' + 10), null),
    (:'t', :'v3old', '350000000000003', billing.day_start(date :'b1' - 20), billing.day_start(date :'b1' - 1)),
    (:'t', :'v3', '350000000000003', billing.day_start(date :'b1' + 5), null);

select is((select count(*)::integer from billing.lines_for(:'t', date :'b1' + 30) where kind = 'advance'), 3,
          'lines_for: an advance line for each vehicle linked at the start');
select is((select sum(amount_cents)::bigint from billing.lines_for(:'t', date :'b1' + 30) where kind = 'advance'),
          300000::bigint, 'at the new period''s terms: basic, with no choice made');
select is((select array_agg(vehicle_id::text) from billing.lines_for(:'t', date :'b1' + 30) where kind = 'arrears'),
          array[:'v3'], 'arrears only for the vehicle whose device was on the fleet in the lookback');
select is((select amount_cents from billing.lines_for(:'t', date :'b1' + 30) where kind = 'arrears'), 180000::bigint,
          'priced from the block start at the tail''s frozen price');
select is((select count(*)::integer from billing.lines_for(:'t', date :'b1' + 29)), 0,
          'nothing for a day that is not the next boundary');
select is((select package_code || ':' || unit_price_cents from billing.period_terms(:'t', date :'b1' + 30)),
          'basic:100000', 'period_terms falls back to basic');

-- money: two invoices of M, three receipts, one held
select tap.mk_user('staff', 'finance') as fin \gset
select tap.staff_trust(:'fin');
select tap.mk_tenant('M') as m \gset
select tap.mk_tenant('N') as n \gset
select tap.mk_invoice(:'m') as i1 \gset
select tap.mk_invoice(:'m') as i2 \gset
select tap.mk_invoice(:'n') as in1 \gset
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, recorded_by) values
    (:'m', 'cash', 'C-1', 100000, '2026-09-02 10:00+03', 'active', :'fin'),
    (:'m', 'cash', 'C-2', 200000, '2026-09-03 10:00+03', 'active', :'fin');
insert into billing.receipts(tenant_id, method, reference, amount_cents, refunded_cents, paid_at, state, recorded_by)
values (:'m', 'cash', 'C-3', 50000, 50000, '2026-09-01 10:00+03', 'active', :'fin');
insert into billing.receipts(method, reference, amount_cents, paid_at, state, hold_reason, recorded_by)
values ('cash', 'C-4', 50000, '2026-09-01 10:00+03', 'held', 'staff_hold', :'fin') returning id as rh \gset
select id as r1 from billing.receipts where reference = 'C-1' \gset
select id as r2 from billing.receipts where reference = 'C-2' \gset
select id as r3 from billing.receipts where reference = 'C-3' \gset

select throws_ok(format($$ select billing.allocation_add(%L, %L, %L, 1000, 'settle') $$, :'rh', :'i1', :'m'),
                 'RD409', null, 'allocation_add: never from a held receipt');
select throws_ok(format($$ select billing.allocation_add(%L, %L, %L, 1000, 'settle') $$, :'r1', :'in1', :'m'),
                 'RD409', null, 'nor to another tenant''s invoice');
select throws_ok(format($$ select billing.allocation_add(%L, %L, %L, 150000, 'settle') $$, :'r1', :'i1', :'m'),
                 '23514', null, 'nor more than the receipt holds');

select billing.account_settle(:'m');
select is((select array_agg(receipt_id::text || '>' || invoice_id::text || ':' || amount_cents order by id)
           from billing.allocations where tenant_id = :'m'),
          array[:'r1' || '>' || :'i1' || ':100000', :'r2' || '>' || :'i1' || ':80000',
                :'r2' || '>' || :'i2' || ':120000'],
          'account_settle: the oldest payment first, to the oldest invoice first, partly when short');
select is((select status from billing.invoices where id = :'i1'), 'paid', 'an invoice covered in full is paid');
select is((select status || ':' || paid_cents from billing.invoices where id = :'i2'), 'open:120000',
          'one covered in part stays open');
select is((select allocated_cents from billing.receipts where id = :'r3'), 0::bigint,
          'money reserved for a refund is never applied');
select is((select next_action_at from billing.accounts where tenant_id = :'m'),
          (select billing.day_start(due_on - 2) + interval '8 hours' from billing.invoices where id = :'i2'),
          'next_action_at: the reminded invoice''s next step');
update billing.invoices set reminded_step = 7 where id = :'i2';
select billing.account_settle(:'m');
select is((select next_action_at from billing.accounts where tenant_id = :'m'),
          (select billing.pause_at(clock_on) + interval '30 minutes' from billing.invoices where id = :'i2'),
          'with no step left, when its pause falls due');
update billing.accounts set restricted_since = now(), restricted_for = :'i2' where tenant_id = :'m';
select billing.account_settle(:'m');
select is((select restricted_for from billing.accounts where tenant_id = :'m'), null,
          'a pause lifts once no open invoice is past its pause instant');
select is((select count(*)::integer from audit.log where tenant = :'m' and what = 'billing.pause_lifted'), 1,
          'and the lift is audited');
select billing.account_settle(:'m');
select is((select count(*)::integer from billing.allocations where tenant_id = :'m'), 3,
          'settling again moves nothing');

-- the pause: P has two invoices issued long ago, both past their pause instant
select tap.mk_tenant('P') as p \gset
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'p', '23456' || billing.damm_digit('23456'), '2026-09-01');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'p', '2026-09-01', '2026-10-01', 'billable', 'standard', 180000, 7, 30, 30, '{alerts,payments,reports}')
returning id as pp1 \gset
update billing.accounts set next_starts_on = '2026-10-01' where tenant_id = :'p';
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'p', '2026-10-01', '2026-10-31', 'billable', 'standard', 180000, 7, 30, 30, '{alerts,payments,reports}')
returning id as pp2 \gset
update billing.accounts set next_starts_on = '2026-10-31' where tenant_id = :'p';
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents, reminded_step)
values (:'p', :'pp1', '2026-09-01', 'RD-2026-' || lpad(nextval('billing.invoice_numbers')::text, 6, '0'),
        '2026-09-01 10:00+03', '2026-09-08', 180000, 7)
returning id as pa \gset
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
values (:'p', :'pp2', '2026-10-01', 'RD-2026-' || lpad(nextval('billing.invoice_numbers')::text, 6, '0'),
        '2026-10-01 10:00+03', '2026-10-08', 180000)
returning id as pb \gset
update billing.accounts set restricted_since = '2026-10-22 08:30+03', restricted_for = :'pb' where tenant_id = :'p';
select billing.account_settle(:'p');
select is((select restricted_for from billing.accounts where tenant_id = :'p'), :'pb'::uuid,
          'a pause stays while its invoice is past its pause instant');
select is((select next_action_at from billing.accounts where tenant_id = :'p'), null,
          'while paused, only a reminder step wakes the job');
update billing.invoices set credited_cents = 180000, status = 'paid' where id = :'pb';
select billing.account_settle(:'p');
select is((select restricted_for::text || ':' || restricted_since from billing.accounts where tenant_id = :'p'),
          :'pa' || ':' || timestamptz '2026-10-22 08:30+03',
          'when the paused invoice is settled, the pause moves to the oldest still past, from the same instant');

-- the rule in force, and the package at an instant
select is((billing.rule_at('refund', now())).approvals_needed, 1, 'rule_at: the seed''s rule when nothing else began');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by) values
    ('refund', true, now(), 2, 100000, '1 day', :'fin'),
    ('refund', true, now() + interval '1 minute', 3, 100000, '1 day', :'fin');
select is((billing.rule_at('refund', now())).approvals_needed, 2, 'the newest written among those begun');
select is((billing.rule_at('refund', now() + interval '2 minutes')).approvals_needed, 3,
          'rows written together: the later start');
select is(billing.package_at(:'p', '2026-10-15 12:00+03'), 'standard', 'package_at: a billable period''s own package');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'p', now(), 'premium', 'other', billing.day_of(now()), :'fin');
select is(billing.package_at(:'p', '2099-01-01 00:00+03'), 'premium', 'outside one, the newest choice');
select is(billing.package_at(:'m', '2099-01-01 00:00+03'), 'standard', 'and standard with no choice (Q14)');

-- the upgrade cut: C is on a 90-day Standard at 2,000 a day, marks every 30 days from b1
select tap.mk_tenant('C') as c \gset
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'c', '34567' || billing.damm_digit('34567'), :'b1');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'c', :'b1', date :'b1' + 90, 'billable', 'standard', 180000, 7, 90, 30, '{alerts,payments,reports}');
update billing.accounts set next_starts_on = date :'b1' + 90, next_mark_on = date :'b1' + 30, block_from = :'b1'
where tenant_id = :'c';
select ok(billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'premium',
                             date :'b1' + 30), 'is_upgrade: a higher rank at a daily price at least the tail''s');
select ok(not billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'basic',
                                 date :'b1' + 30), 'a lower rank never is');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'cut_due: no choice, no cut');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'c', now(), 'premium', 'upgrade', date :'b1' + 30, :'fin');
select ok(billing.cut_due(:'c', date :'b1' + 30), 'a choice promised as an upgrade at the mark cuts there');
select ok(billing.cut_due(:'c', date :'b1' + 60), 'and at a later mark, when held over one');
select ok(not billing.cut_due(:'c', date :'b1' + 90), 'never at the period''s end, which is a start');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'c', 'premium', now() + interval '1 second', 0, 'Free trial of Premium', :'fin');
select ok(not billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'premium',
                                 date :'b1' + 30), 'a tenant price below the tail''s daily price is not an upgrade');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'so the promised cut waits for the start, with no credit');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'c', 'premium', now() + interval '2 seconds', null, 'Trial over', :'fin');
select ok(billing.cut_due(:'c', date :'b1' + 30), 'cleared, the package''s own price cuts again');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '3 seconds', 250000, 180, 7, :'fin');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'terms lowered by a longer period make the cut wait too');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '4 seconds', 250000, 30, 7, :'fin');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'c', now() + interval '5 seconds', 'premium', 'other', date :'b1' + 90, :'fin');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'a choice promised for the start never cuts, whatever its rank');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'c', now() + interval '5500 milliseconds', 'premium', 'other', date :'b1' + 30, :'fin');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'nor does any choice not promised as an upgrade, even dated at the mark');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'c', now() + interval '6 seconds', 'premium', 'upgrade', :'b1', :'fin');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'nor one applied by the start of the tail');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'c', now() + interval '7 seconds', 'premium', 'upgrade', date :'b1' + 60, :'fin');
select ok(not billing.cut_due(:'c', date :'b1' + 30), 'nor one promised for a later mark, before it');
select ok(billing.cut_due(:'c', date :'b1' + 60), 'which cuts at its own mark');
select ok(not billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'standard',
                                 date :'b1' + 30), 'the tail''s own package is never an upgrade over itself');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '8 seconds', 360000, 180, 7, :'fin');
select ok(billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'premium',
                             date :'b1' + 30), 'the same daily price over another period is enough');
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '9 seconds', 359999, 180, 7, :'fin');
select ok(not billing.is_upgrade(:'c', (select p from billing.periods p where p.tenant_id = :'c'), 'premium',
                                 date :'b1' + 30), 'and a cent below it is not');

-- the engine: movement_open
select tap.mk_user('staff', 'finance') as fin2 \gset
select tap.staff_trust(:'fin2');
select tap.mk_user('staff', 'finance') as fin3 \gset
select tap.staff_trust(:'fin3');
select tap.mk_user('staff', 'ops') as ops1 \gset
select tap.staff_trust(:'ops1');
select tap.mk_user('staff', 'ops') as ops2 \gset
select tap.staff_trust(:'ops2');
select 'receipt:' || gen_random_uuid() as s1, 'receipt:' || gen_random_uuid() as s2,
       'receipt:' || gen_random_uuid() as s3, 'receipt:' || gen_random_uuid() as s4 \gset
select is(billing.movement_open(:'fin', 'receipt_record', :'m', 100000, :'s1', null), null,
          'movement_open: within the day bound it applies now');
select is((select state || ':' || needed from billing.approvals where subject = :'s1'), 'applied:0',
          'and still writes its row, applied, needing nobody');
select ok(exists (select 1 from pg_locks l where l.locktype = 'advisory' and l.pid = pg_backend_pid()),
          'the day-sum bucket is held to the end of the transaction');
select billing.movement_open(:'fin', 'receipt_record', :'m', 200000, :'s2', null) as q2 \gset
select is((select state || ':' || needed from billing.approvals where id = :'q2'), 'pending:1',
          'past the bound for the day, counting what already applied, it waits');
select is(billing.movement_open(:'fin', 'receipt_record', :'n', 200000, :'s3', null), null,
          'another tenant is another bucket');
select throws_ok(format($$ select billing.movement_open(%L, 'refund', %L, 100, %L, null) $$, :'fin2', :'m', :'s2'),
                 'RD409', null, 'nothing moves on a subject while a request waits on it');
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'q2', :'fin2', false);
update billing.approvals set state = 'rejected' where id = :'q2';
select throws_ok(format($$ select billing.movement_open(%L, 'receipt_assign', %L, 100, %L, null) $$,
                        :'fin', :'m', :'s2'),
                 'RD403', null, 'a refused requester is refused on every action on the subject');
select billing.movement_open(:'fin2', 'refund', :'m', 100, :'s2', null) as q3 \gset
select is((select state || ':' || needed from billing.approvals where id = :'q3'), 'pending:2',
          'after a refusal even a small movement waits for the rule''s approvers');
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'q3', :'fin', true), (:'q3', :'fin3', true);
update billing.approvals set state = 'applied' where id = :'q3';
select throws_ok(format($$ select billing.movement_open(%L, 'receipt_assign', %L, 100, %L, null) $$,
                        :'fin', :'m', :'s2'),
                 'RD403', null, 'an applied refund leaves the run open (SEC-33)');
select billing.movement_open(:'fin2', 'receipt_assign', :'m', 100, :'s2', null) as q4 \gset
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'q4', :'fin', true);
update billing.approvals set state = 'applied' where id = :'q4';
select is(billing.movement_open(:'fin', 'receipt_assign', :'m', 100, :'s2', null), null,
          'an applied assignment ends the run, so its refused requester may act again');
select billing.movement_open(:'ops1', 'approval_rule', null, null, 'rule:refund', null) as q5 \gset
select is((select state || ':' || needed || ':' || moves_money from billing.approvals where id = :'q5'),
          'pending:1:false', 'a rule change always waits for its approvers');
select throws_ok(format($$ select billing.movement_open(%L, 'approval_rule', null, 5, 'rule:credit_note', null) $$,
                        :'ops2'), 'RD400', null, 'an action that moves no money names no amount');
select throws_ok(format($$ select billing.movement_open(%L, 'refund', %L, 100, %L, null) $$, :'ops2', :'m', :'s4'),
                 'RD403', null, 'the requester holds the action''s permission');
select throws_ok(format($$ select billing.movement_open(%L, 'receipt_record', %L, 100, %L, null) $$,
                        identity.bootstrap_actor(), :'m', :'s4'),
                 'RD403', null, 'the bootstrap actor never moves money');
select throws_ok(format($$ select billing.movement_open(%L, 'nothing', %L, 100, %L, null) $$, :'fin', :'m', :'s4'),
                 'RD400', null, 'an unknown action');
update identity.users set status = 'disabled' where id = :'ops2';
select throws_ok(format($$ select billing.movement_open(%L, 'approval_rule', null, null, 'rule:receipt_record', null) $$,
                        :'ops1'),
                 'RD409', null, 'a lone holder cannot open a request nobody could decide; the bootstrap actor never counts');
select set_config('app.bypass_rls', '', true);
select throws_ok(format($$ select billing.movement_open(%L, 'receipt_record', %L, 100, %L, null) $$,
                        :'fin', :'m', :'s4'),
                 'RD403', null, 'only in a staff context');
select set_config('app.bypass_rls', 'on', true);
update identity.users set status = 'active' where id = :'ops2';
select tap.staff_trust(:'ops2');

-- the engine: the dispatch, deciding and withdrawing
select is(array(select k.key from billing.approval_actions k
                where position('when ''' || k.key || ''' then' in
                               pg_get_functiondef('billing.approval_apply'::regproc)) = 0),
          '{}'::text[], 'approval_apply: every registered action has a branch');
select throws_ok($$ select billing.approval_apply(gen_random_uuid(), 'nothing', true) $$, '20000', null,
                 'an action with no branch fails closed');
select throws_ok(format($$ select billing.approval_decide(%L, %L, true, null, 1) $$, identity.bootstrap_actor(), :'q5'),
                 'RD403', 'the setup account never decides', 'approval_decide: never the bootstrap actor');
select throws_ok(format($$ select billing.approval_decide(%L, %L, true, null, 1) $$, :'ops1', :'q5'),
                 'RD403', 'a request is decided by someone else', 'never its requester');
select throws_ok(format($$ select billing.approval_decide(%L, %L, true, null, 1) $$, :'fin', :'q5'),
                 'RD403', 'deciding approval_rule needs its permission', 'only a holder of the action''s permission');
select throws_ok(format($$ select billing.approval_decide(%L, %L, false, ' ', 1) $$, :'ops2', :'q5'),
                 'RD400', null, 'a reject gives its reason');
select throws_ok(format($$ select billing.approval_decide(%L, %L, true, null, 0) $$, :'ops2', :'q5'),
                 'RD409', 'the request changed since it was read', 'a stale version');
select is((select r.state || ':' || r.stale_reason || ':' || r.version
           from billing.approval_decide(:'ops2', :'q5', true, null, 1) r),
          'stale:version_conflict:2', 'approved, a request whose apply re-check fails ends stale with its hint');
select throws_ok(format($$ select billing.approval_decide(%L, %L, true, null, 2) $$, :'ops2', :'q5'),
                 'RD409', 'that request is not waiting for you', 'a request ends once');
select is((select l.meta ->> 'state' from audit.log l
           where l.what = 'billing.approval_decided' and l.meta ->> 'approval' = :'q5'),
          'stale', 'a decision is audited');

-- the engine: rule changes
select is(billing.approver_count('customer_billing_edit', null), 3, 'approver_count: three finance holders');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'receipt_record', 1, 500000, '0', 'month end', 1) $$,
                        :'fin'), 'RD403', null, 'approval_rule_set: platform_settings only');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'approval_rule', 1, 100, '1 day', 'x', 1) $$,
                        :'ops1'), 'RD400', null, 'a bound on an action that moves no money is rule_invalid (SEC-22)');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'receipt_record', 1, 500000, '0', 'x', 9) $$,
                        :'ops1'), 'RD409', 'the rule changed since it was read', 'a stale version (D2)');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'receipt_record', 3, 0, '1 day', 'x', 1) $$,
                        :'ops1'), 'RD409', null, 'a count that leaves a requester short of deciders (SEC-15)');
select id is null and approval_id is not null as r1_waits, approval_id as r1
from billing.approval_rule_set(:'ops1', 'receipt_record', 1, 500000, '0', 'month end', 1) \gset
select ok(:'r1_waits', 'a lowering waits for its approver and changes no rule (SEC-22)');
select is((select count(*)::integer from audit.log l
           where l.what = 'billing.approval_rule_lowered' and l.meta ->> 'approval' = :'r1'), 1,
          'a lowering is announced at request');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'receipt_record', 2, 0, '1 day', 'x', 1) $$,
                        :'ops2'), 'RD409', null, 'one change per action waits at a time (D2)');
select is((select r.state from billing.approval_decide(:'ops2', :'r1', true, 'ok', 1) r), 'applied',
          'approved, it applies');
select is((billing.rule_at('receipt_record', now())).above_cents, 250000::bigint, 'a lowering does not begin at once');
select is((select (w).above_cents || ':' || ((w).from_at = now() + interval '1 day')
           from (select billing.rule_waiting('receipt_record', now()) w) x), '500000:true',
          'it waits the lowered rule''s delay, whatever its own says (SEC-26)');
select is((select version from billing.approval_actions where key = 'receipt_record'), 2, 'an applied rule moves the action''s version');
select throws_ok(format($$ select * from billing.approval_rule_set(%L, 'receipt_record', 1, 600000, '1 day', 'x', 2) $$,
                        :'ops1'), 'RD409', 'a lowering of receipt_record already waits to take effect',
                 'no second lowering while one waits');
alter table billing.approval_rules disable trigger approval_rules_append_only;
update billing.approval_rules
set set_at = now() - case when set_by is null then interval '2 hours' else interval '1 hour' end
where action = 'receipt_record';
alter table billing.approval_rules enable trigger approval_rules_append_only;
select approval_id as r2 from billing.approval_rule_set(:'ops1', 'receipt_record', 2, 250000, '1 day', 'tighten', 2) \gset
select is((select r.state from billing.approval_decide(:'ops2', :'r2', true, null, 1) r), 'applied', 'a raise is approved');
select is((billing.rule_at('receipt_record', now())).approvals_needed, 2, 'and begins at once');
select ok(billing.rule_waiting('receipt_record', now()) is null, 'it ends the lowering that waited');
select is((billing.rule_at('receipt_record', now() + interval '2 days')).approvals_needed, 2,
          'after the lowering''s day, the raise is still in force (SEC-25)');
select tap.mk_user('staff', 'ops') as ops3 \gset
select tap.staff_trust(:'ops3');
select approval_id as r3 from billing.approval_rule_set(:'ops1', 'approval_rule', 2, 0, '1 day', 'two for rules', 1) \gset
select is((select r.state from billing.approval_decide(:'ops3', :'r3', true, null, 1) r), 'applied',
          'approval_rule raised to two');
select approval_id as r4 from billing.approval_rule_set(:'ops1', 'collection_record', 2, 250000, '1 day', 'x', 1) \gset
select is((select r.state || ':' || r.approvals || ':' || r.version
           from billing.approval_decide(:'ops2', :'r4', true, null, 1) r), 'pending:1:1',
          'one vote of two leaves it waiting, its version unchanged');
select is((select r.state from billing.approval_decide(:'ops3', :'r4', true, null, 1) r), 'applied',
          'the second approver decides it');

-- withdrawing
select approval_id as r5 from billing.approval_rule_set(:'ops1', 'collection_record', 2, 100000, '1 day', 'x', 2) \gset
select throws_ok(format($$ select billing.approval_withdraw(%L, %L, 'mine', 1) $$, :'ops2', :'r5'),
                 'RD403', null, 'approval_withdraw: the requester only');
select throws_ok(format($$ select billing.approval_withdraw(%L, %L, null, 1) $$, :'ops1', :'r5'),
                 'RD400', null, 'with a reason');
select throws_ok(format($$ select billing.approval_withdraw(%L, %L, 'mine', 3) $$, :'ops1', :'r5'),
                 'RD409', null, 'a stale version');
select is((select r.state from billing.approval_withdraw(:'ops1', :'r5', 'asked too much', 1) r), 'withdrawn',
          'the requester takes it back');
select is((billing.rule_at('collection_record', now())).above_cents, 250000::bigint, 'and nothing changed');
select throws_ok(format($$ select billing.approval_withdraw(%L, %L, 'again', 2) $$, :'ops1', :'r5'),
                 'RD409', null, 'a request ends once');

-- credit notes: M's i1 is paid by r1 then r2, i2 in part by r2
select throws_ok(format($$ select * from billing.credit_note_create(%L, %L, 1000, 'goodwill') $$, :'ops1', :'i1'),
                 'RD403', null, 'credit_note_create: customer_billing_edit only');
select throws_ok(format($$ select * from billing.credit_note_create(%L, %L, 1000, 'period_cut') $$, :'fin', :'i1'),
                 'RD400', null, 'period_cut is the system''s reason');
select throws_ok(format($$ select * from billing.credit_note_create(%L, %L, 0, 'goodwill') $$, :'fin', :'i1'),
                 'RD400', null, 'a credit is a positive amount');
select throws_ok(format($$ select * from billing.credit_note_create(%L, %L, 1000, 'goodwill') $$, :'fin',
                        gen_random_uuid()), 'RD404', null, 'an unknown invoice');
select throws_ok(format($$ select * from billing.credit_note_create(%L, %L, 180001, 'goodwill') $$, :'fin', :'i1'),
                 'RD409', null, 'never more than the invoice''s total less its credits');
select max(id) as alloc_before from billing.allocations \gset
select id as rc2 from billing.receipts where reference = 'C-2' \gset
select id is not null and approval_id is null as c1_applied
from billing.credit_note_create(:'fin', :'i1', 50000, 'goodwill') \gset
select ok(:'c1_applied', 'under the seeded rule a credit applies at once');
select is((select status || ':' || credited_cents || ':' || paid_cents from billing.invoices where id = :'i1'),
          'paid:50000:130000', 'the surplus leaves the invoice, which stays paid');
select is((select array_agg(receipt_id::text || '>' || invoice_id::text || ':' || amount_cents || ':' || reason
                            order by id)
           from billing.allocations where id > :alloc_before),
          array[:'rc2' || '>' || :'i1' || ':-50000:credit_release', :'rc2' || '>' || :'i2' || ':50000:settle'],
          'it goes back from the newest allocation, and settle places it on the next open invoice');
select is((select status || ':' || paid_cents from billing.invoices where id = :'i2'), 'open:170000',
          'which is still short');
select is((select count(*)::integer from audit.log l where l.what = 'billing.credit_note_created' and l.tenant = :'m'), 1,
          'a credit note is audited');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by)
values ('credit_note', true, now(), 1, 0, '1 day', :'fin');
select approval_id as c2 from billing.credit_note_create(:'fin2', :'i2', 20000, 'wrong plate') \gset
select is((select credited_cents from billing.invoices where id = :'i2'), 0::bigint, 'waiting, nothing moves');
select is((select r.state from billing.approval_decide(:'fin', :'c2', true, null, 1) r), 'applied',
          'approved, it applies');
select is((select status || ':' || credited_cents || ':' || paid_cents from billing.invoices where id = :'i2'),
          'paid:20000:160000', 'its surplus goes back');
select is((select allocated_cents from billing.receipts where id = :'rc2'), 190000::bigint,
          'and stays as the tenant''s credit with nothing else open');
select is((select created_by from billing.credit_notes where invoice_id = :'i2'), :'fin2'::uuid,
          'the note is the requester''s');
select approval_id as c3 from billing.credit_note_create(:'fin2', :'in1', 150000, 'duplicate') \gset
select billing.credit_add(:'in1', :'n', 100000, 'period_cut', null);
select is((select r.state || ':' || r.stale_reason from billing.approval_decide(:'fin', :'c3', true, null, 1) r),
          'stale:credit_too_large', 'a credit with no room left at apply ends stale');
select is((select credited_cents from billing.invoices where id = :'in1'), 100000::bigint, 'and moves nothing');
