-- billing's tables: the seed, the guards that keep each table's history, the checks on their columns, and
-- append-only and truncate on the ledger tables.
select plan(137);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('staff', 'finance') as s1 \gset
select tap.mk_user('staff', 'finance') as s2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KBT 001A') returning id as v1 \gset

-- the seed
select is((select count(*)::integer from billing.features), 6, 'seed: six features');
select is((select count(*)::integer from billing.packages), 3, 'seed: three packages');
select is((select count(*)::integer from billing.package_terms where set_by is null), 3,
          'seed: one term per package, with no author');
select is((select count(*)::integer from billing.package_features), 9,
          'seed: Standard has three features, Premium six');
select is((select count(*)::integer from billing.settings), 1, 'seed: one settings row');
select is((select count(*)::integer from billing.approval_actions), 8, 'seed: eight approvable actions');
select is((select string_agg(key, ',') from billing.approval_actions where not ends_run), 'refund',
          'seed: only a refund leaves its subject''s run open');
select is((select count(*)::integer from billing.approval_rules r
           join billing.approval_actions k on k.key = r.action and k.moves_money = r.moves_money
           where r.set_by is null), 8, 'seed: one rule per action, with its action''s money flag');

-- accounts
select '12345' || billing.damm_digit('12345') as acc_a \gset
insert into billing.accounts(tenant_id, account_no, next_starts_on) values (:'a', :'acc_a', '2026-09-01');
select throws_ok(format($$ insert into billing.accounts(tenant_id, account_no, next_starts_on)
                          values (%L, '12345' || (billing.damm_digit('12345') + 1) %% 10, '2026-09-01') $$, :'b'),
                 '23514', null, 'an account number that fails its check digit is refused');
select throws_ok(format($$ insert into billing.accounts(tenant_id, account_no, next_starts_on)
                          values (%L, '01234' || billing.damm_digit('01234'), '2026-09-01') $$, :'b'),
                 '23514', null, 'an account number never starts with 0');
select tap.mk_invoice(:'a', 100000) as ia1 \gset
select is((select next_starts_on from billing.accounts where tenant_id = :'a'), date '2026-10-01',
          'mk_invoice: the account''s next start moves to the period''s end');
select throws_ok(format($$ update billing.accounts set next_starts_on = '2026-10-15' where tenant_id = %L $$, :'a'),
                 'RD403', 'an account''s next start is where its last period ends',
                 'an account''s next start moves only to its last period''s end');
select throws_ok(format($$ update billing.accounts set account_no = '23456' || billing.damm_digit('23456')
                          where tenant_id = %L $$, :'a'), 'RD403', null, 'an account keeps its number');
select throws_ok(format($$ update billing.accounts set opened_at = opened_at - interval '1 day'
                          where tenant_id = %L $$, :'a'), 'RD403', null, 'an account keeps its opening');
select throws_ok(format($$ delete from billing.accounts where tenant_id = %L $$, :'a'),
                 'RD403', null, 'an account is never deleted');
select throws_ok(format($$ update billing.accounts set block_from = '2026-10-01' where tenant_id = %L $$, :'a'),
                 '23514', null, 'a block starts before the next start');
select throws_ok(format($$ update billing.accounts set block_from = null, next_mark_on = '2026-09-20'
                          where tenant_id = %L $$, :'a'),
                 '23514', null, 'a mark needs a block');
select throws_ok(format($$ update billing.accounts set block_from = '2026-09-01', next_mark_on = '2026-09-01'
                          where tenant_id = %L $$, :'a'), '23514', null, 'a mark falls after its block''s start');
select throws_ok(format($$ update billing.accounts set block_from = '2026-09-01', next_mark_on = '2026-10-01'
                          where tenant_id = %L $$, :'a'), '23514', null, 'a mark falls before the next start');
select lives_ok(format($$ update billing.accounts set block_from = '2026-09-01', next_mark_on = '2026-09-11'
                         where tenant_id = %L $$, :'a'), 'a block with a mark inside it is kept');
select throws_ok(format($$ update billing.accounts set restricted_since = now() where tenant_id = %L $$, :'a'),
                 '23514', null, 'a restriction names its invoice');
update billing.accounts set block_from = null, next_mark_on = null where tenant_id = :'a';

-- periods
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind)
                          values (%L, '2026-10-05', '2026-10-06', 'trial') $$, :'a'),
                 'RD403', null, 'a period starts only at its account''s next start');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code,
                              unit_price_cents, due_days, period_days, mark_days)
                          values (%L, '2026-10-01', '2026-10-31', 'billable', 'standard', 1, 7, 30, 30) $$, :'a'),
                 '23514', null, 'a billable period freezes all its terms, its keys included');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code)
                          values (%L, '2026-10-01', '2026-10-31', 'trial', 'standard') $$, :'a'),
                 '23514', null, 'a trial freezes no terms');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind)
                          values (%L, '2026-10-01', '2026-10-31', 'skipped') $$, :'a'),
                 '23514', null, 'a skip says why');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, skip_reason)
                          values (%L, '2026-10-01', '2026-10-31', 'trial', 'tenant_closed') $$, :'a'),
                 '23514', null, 'only a skip has a skip reason');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code,
                              unit_price_cents, due_days, period_days, mark_days, features)
                          values (%L, '2026-10-01', '2026-10-08', 'billable', 'standard', 1, 10, 7, 7, '{}') $$,
                        :'a'), '23514', null, 'the due days fit in the period');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code,
                              unit_price_cents, due_days, period_days, mark_days, features)
                          values (%L, '2026-10-01', '2026-10-21', 'billable', 'standard', 1, 7, 30, 10, '{}') $$,
                        :'a'), '23514', null, 'an uncut billable period runs its whole length');
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code,
                              unit_price_cents, due_days, period_days, mark_days, features, cut_reason)
                          values (%L, '2026-10-01', '2026-10-21', 'billable', 'standard', 1, 7, 30, 10, '{}',
                                  'downgrade') $$, :'a'), '23514', null, 'only an upgrade cuts a period');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, skip_reason)
values (:'a', '2026-10-01', '2026-10-03', 'skipped', 'tenant_suspended') returning id as skip1 \gset
update billing.accounts set next_starts_on = '2026-10-03' where tenant_id = :'a';
select lives_ok(format($$ update billing.periods set ends_on = '2026-10-06' where id = %L $$, :'skip1'),
                'a skip on the tail grows while it lasts');
update billing.accounts set next_starts_on = '2026-10-06' where tenant_id = :'a';
select throws_ok(format($$ update billing.periods set ends_on = '2026-10-05' where id = %L $$, :'skip1'),
                 'RD403', null, 'a skip never shrinks');
select throws_ok(format($$ update billing.periods set skip_reason = 'tenant_closed' where id = %L $$, :'skip1'),
                 'RD403', null, 'a skip keeps its reason');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                            period_days, mark_days, features)
values (:'a', '2026-10-06', '2026-11-05', 'billable', 'premium', 250000, 7, 30, 7, '{payments}')
returning id as p3 \gset
update billing.accounts set next_starts_on = '2026-11-05' where tenant_id = :'a';
select throws_ok(format($$ update billing.periods set ends_on = '2026-10-08' where id = %L $$, :'skip1'),
                 'RD403', null, 'only the tail changes');
select throws_ok(format($$ update billing.periods set ends_on = '2026-10-27' where id = %L $$, :'p3'),
                 'RD403', null, 'a billable period is cut only by an upgrade');
select throws_ok(format($$ update billing.periods set ends_on = '2026-10-23', cut_reason = 'upgrade'
                          where id = %L $$, :'p3'), '23514', null, 'a cut falls on one of the period''s marks');
select throws_ok(format($$ update billing.periods set ends_on = '2026-11-03', cut_reason = 'upgrade'
                          where id = %L $$, :'p3'), '23514', null, 'a cut falls at least one mark before the end');
select lives_ok(format($$ update billing.periods set ends_on = '2026-10-27', cut_reason = 'upgrade'
                         where id = %L $$, :'p3'), 'an upgrade cuts the tail back to a mark');
select throws_ok(format($$ update billing.periods set ends_on = '2026-10-20' where id = %L $$, :'p3'),
                 'RD403', null, 'a period is cut once');
select throws_ok(format($$ update billing.periods set package_code = 'basic'
                          where id = (select period_id from billing.invoices where id = %L) $$, :'ia1'),
                 'RD403', null, 'a period keeps its terms');
select throws_ok(format($$ update billing.periods set package_code = 'basic' where id = %L $$, :'p3'),
                 'RD403', null, 'a cut period keeps its terms');
select throws_ok(format($$ delete from billing.periods where id = %L $$, :'p3'),
                 'RD403', null, 'a period is never deleted');
update billing.accounts set next_starts_on = '2026-10-27' where tenant_id = :'a';
alter table billing.periods disable trigger periods_guard;
select throws_ok(format($$ insert into billing.periods(tenant_id, starts_on, ends_on, kind)
                          values (%L, '2026-10-20', '2026-10-30', 'trial') $$, :'a'),
                 '23P01', null, 'no two periods of a tenant overlap, even past the guard');
alter table billing.periods enable trigger periods_guard;

-- invoices
select is((select reminded_step from billing.invoices where id = :'ia1'), -32, 'an invoice starts before every step');
savepoint forged;
insert into billing.invoices(tenant_id, period_id, boundary_on, number, due_on, total_cents, last_extended_at)
select tenant_id, period_id, boundary_on + 1, 'RD-2026-999997', due_on + 1, 5000, now()
from billing.invoices where id = :'ia1'
returning last_extended_at is null as forged_null \gset
rollback to savepoint forged;
select ok(:'forged_null', 'an invoice is inserted never extended, whatever the insert says');
select is((select clock_on from billing.invoices where id = :'ia1'), billing.day_of(now()),
          'an invoice issued after its due date counts from its issue day');
select throws_ok(format($$ update billing.invoices set total_cents = 90000 where id = %L $$, :'ia1'),
                 'RD403', null, 'an invoice keeps its total');
select throws_ok(format($$ update billing.invoices set number = 'RD-2026-999999' where id = %L $$, :'ia1'),
                 'RD403', null, 'an invoice keeps its number');
select throws_ok(format($$ update billing.invoices set issued_at = now() - interval '1 day' where id = %L $$,
                        :'ia1'), 'RD403', null, 'an invoice keeps its issue');
select throws_ok(format($$ update billing.invoices set due_on = due_on - 1 where id = %L $$, :'ia1'),
                 'RD403', null, 'a due date never moves earlier');
update billing.invoices set last_extended_at = now() where id = :'ia1';
select is((select last_extended_at from billing.invoices where id = :'ia1'), null,
          'nobody stamps an extension by hand');
select lives_ok(format($$ update billing.invoices set due_on = due_on + 3 where id = %L $$, :'ia1'),
                'a due date moves later');
select is((select last_extended_at from billing.invoices where id = :'ia1'), now(),
          'moving the due date stamps the extension');
select lives_ok(format($$ update billing.invoices set reminded_step = 3 where id = %L $$, :'ia1'),
                'reminders move forward');
update billing.invoices set last_extended_at = '2026-01-01' where id = :'ia1';
select is((select last_extended_at from billing.invoices where id = :'ia1'), now(),
          'an extension''s stamp stays put');
select throws_ok(format($$ update billing.invoices set reminded_step = 0 where id = %L $$, :'ia1'),
                 'RD403', null, 'reminders never move back');
select throws_ok(format($$ update billing.invoices set paid_cents = 100000 where id = %L $$, :'ia1'),
                 '23514', null, 'an invoice paid in full says so');
select throws_ok(format($$ delete from billing.invoices where id = %L $$, :'ia1'),
                 'RD403', null, 'an invoice is never deleted');
select throws_ok(format($$ insert into billing.invoices(tenant_id, period_id, boundary_on, number, due_on, total_cents)
                          select tenant_id, period_id, boundary_on, 'RD-2026-999998', due_on, 5000
                          from billing.invoices where id = %L $$, :'ia1'),
                 '23505', null, 'one invoice per boundary');

-- lines and credit notes
insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id, kind, package_code, from_on,
                                  to_on, amount_cents)
select i.id, i.tenant_id, :'v1', 'KBT 001A', i.period_id, 'advance', 'standard', '2026-09-01', '2026-10-01', 100000
from billing.invoices i where i.id = :'ia1';
select throws_ok(format($$ insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id,
                              kind, package_code, from_on, to_on, amount_cents)
                          select i.id, i.tenant_id, %L, 'KBT 001A', i.period_id, 'addition', 'standard',
                                 '2026-09-11', '2026-10-01', 500
                          from billing.invoices i where i.id = %L $$, :'v1', :'ia1'),
                 '23505', null, 'a vehicle pays for a period once');
select throws_ok(format($$ insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id,
                              kind, package_code, from_on, to_on, amount_cents)
                          select i.id, i.tenant_id, %L, 'KBT 001A', %L, 'advance', 'premium',
                                 '2026-10-06', '2026-10-27', 0
                          from billing.invoices i where i.id = %L $$, :'v1', :'p3', :'ia1'),
                 '23514', null, 'a line is written only for a positive amount');
select throws_ok(format($$ insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason, created_by)
                          values (%L, %L, 100, 'period_cut', %L) $$, :'ia1', :'a', :'s1'),
                 '23514', null, 'no person writes a period_cut note');
select throws_ok(format($$ insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason)
                          values (%L, %L, 100, 'Goodwill') $$, :'ia1', :'a'),
                 '23514', null, 'every other note has an author');
select lives_ok(format($$ insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason)
                         values (%L, %L, 100, 'period_cut') $$, :'ia1', :'a'), 'the system writes a period_cut note');

-- the approval engine's actions and rules
select throws_ok($$ update billing.approval_actions set ends_run = true where key = 'refund' $$,
                 'RD403', null, 'an action keeps whether it ends a run');
select throws_ok($$ update billing.approval_actions set permission = 'platform_settings' where key = 'refund' $$,
                 'RD403', null, 'an action keeps its permission');
select throws_ok($$ update billing.approval_actions set moves_money = false where key = 'refund' $$,
                 'RD403', null, 'an action keeps whether it moves money');
select throws_ok($$ delete from billing.approval_actions where key = 'refund' $$,
                 'RD403', null, 'an action is never deleted');
select lives_ok($$ update billing.approval_actions set label = 'Refund' where key = 'refund' $$,
                'an action''s label changes');
select throws_ok($$ insert into billing.approval_actions(key, label, moves_money, permission)
                    values ('x_action', 'X', true, 'customer_billing_edit') $$,
                 '23502', null, 'a new action must choose whether it ends a run');
select throws_ok(format($$ insert into billing.approval_rules(action, moves_money, from_at, approvals_needed,
                              above_cents, delay, set_by)
                          values ('approval_rule', false, now() + interval '1 day', 1, 100, '1 day', %L) $$, :'s1'),
                 '23514', null, 'an action that moves no money has no day bound');
select throws_ok(format($$ insert into billing.approval_rules(action, moves_money, from_at, approvals_needed,
                              above_cents, delay, set_by)
                          values ('approval_rule', true, now() + interval '1 day', 1, 100, '1 day', %L) $$, :'s1'),
                 '23503', null, 'a rule carries its action''s own money flag');
select throws_ok(format($$ insert into billing.approval_rules(action, moves_money, from_at, approvals_needed,
                              above_cents, delay, set_by)
                          values ('refund', true, now() - interval '1 day', 1, 100, '1 day', %L) $$, :'s1'),
                 '23514', null, 'a staff rule never starts before it was written');
select throws_ok(format($$ insert into billing.approval_rules(action, moves_money, from_at, approvals_needed,
                              above_cents, delay, set_by, set_at)
                          values ('refund', true, now() - interval '1 hour', 1, 100, '1 day', %L,
                                  now() - interval '2 hours') $$, :'s1'),
                 '23514', null, 'a rule''s writing time is the clock''s, not its writer''s');
select throws_ok($$ insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents,
                       delay) values ('refund', true, now() + interval '1 day', 0, 100, '1 day') $$,
                 '23514', null, 'a rule with no author starts only at the origin');
select throws_ok($$ insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days)
                    values ('basic', now() + interval '1 day', 0, 30, 7) $$,
                 '23514', null, 'terms with no author start only at the origin');

-- the approval engine's requests
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, needed, state,
                              requested_at, decided_at)
values ('refund', true, :'a', 100, 'receipt:' || gen_random_uuid(), :'s1', 0, 'applied', '2000-01-01', '2000-01-01')
returning id as q0 \gset
select ok((select requested_at = now() and decided_at >= requested_at from billing.approvals where id = :'q0'),
          'a request is stamped by the clock, not by its writer');
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, needed, decided_at)
values ('refund', true, :'a', 100, 'receipt:' || gen_random_uuid(), :'s1', 1, now())
returning id as q1, subject as sub1 \gset
select is((select decided_at from billing.approvals where id = :'q1'), null, 'a pending request has no decision time');
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, needed)
values ('refund', true, :'a', 100, 'receipt:' || gen_random_uuid(), :'s1', 1) returning id as q2 \gset
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed) values ('refund', true, 100, %L, %L, 1) $$, :'sub1', :'s2'),
                 '23505', null, 'one request waits per subject');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed) values ('refund', true, 100, 'receipt:' || gen_random_uuid(), %L, 0) $$, :'s1'),
                 '23514', null, 'a waiting request needs someone');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed) values ('refund', true, 100, 'receipt:abc', %L, 1) $$, :'s1'),
                 '23514', null, 'a subject names a receipt, an invoice or a rule');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, subject, requested_by, needed)
                          values ('refund', true, 'receipt:' || gen_random_uuid(), %L, 1) $$, :'s1'),
                 '23514', null, 'a request that moves money names its amount');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed) values ('approval_rule', false, 100, 'rule:refund', %L, 1) $$, :'s1'),
                 '23514', null, 'a request that moves no money names no amount');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, subject, requested_by, needed)
                          values ('refund', false, 'receipt:' || gen_random_uuid(), %L, 1) $$, :'s1'),
                 '23503', null, 'a request carries its action''s own money flag');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed, state)
                          values ('refund', true, 100, 'receipt:' || gen_random_uuid(), %L, 1, 'rejected') $$, :'s1'),
                 'RD403', null, 'a request is never written ended unless it applied at once');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed, state)
                          values ('refund', true, 100, 'receipt:' || gen_random_uuid(), %L, 1, 'applied') $$, :'s1'),
                 'RD403', null, 'a request written applied needs nobody');
select throws_ok(format($$ update billing.approvals set amount_cents = 50 where id = %L $$, :'q1'),
                 'RD403', null, 'a request keeps what was asked');
select throws_ok(format($$ update billing.approvals set state = 'stale' where id = %L $$, :'q1'),
                 '23514', null, 'a stale end says why');
select throws_ok(format($$ insert into billing.approval_votes(approval_id, staff_id, approve) values (%L, %L, true) $$,
                        :'q1', :'s1'), 'RD403', null, 'a requester never votes on their own request');
select throws_ok(format($$ update billing.approvals set state = 'applied' where id = %L $$, :'q1'),
                 'RD403', null, 'a request applies only with its approving votes');
select throws_ok(format($$ update billing.approvals set state = 'rejected' where id = %L $$, :'q1'),
                 'RD403', null, 'a request is rejected only by a vote');
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'q1', :'s2', false);
update billing.approvals set state = 'withdrawn' where id = :'q2';
update billing.approvals set state = 'rejected' where id = :'q1';
select ok((select decided_at from billing.approvals where id = :'q2')
          < (select decided_at from billing.approvals where id = :'q1'),
          'the ends in one transaction keep their order');
select throws_ok(format($$ insert into billing.approval_votes(approval_id, staff_id, approve) values (%L, %L, true) $$,
                        :'q2', :'s2'), 'RD403', null, 'a vote is cast only while the request waits');
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, requested_by, needed)
values ('refund', true, :'a', 100, 'receipt:' || gen_random_uuid(), :'s1', 1) returning id as q3 \gset
select throws_ok(format($$ insert into billing.approval_votes(approval_id, staff_id, approve) values (%L, %L, true) $$,
                        :'q3', identity.bootstrap_actor()), 'RD403', null, 'the bootstrap actor never votes');
select throws_ok(format($$ insert into billing.approvals(action, moves_money, amount_cents, subject, requested_by,
                              needed) values ('refund', true, 100, 'receipt:' || gen_random_uuid(), %L, 1) $$,
                        identity.bootstrap_actor()), 'RD403', null, 'nor requests');
select tap.mk_user('staff', 'finance') as s3 \gset
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'q3', :'s2', true), (:'q3', :'s3', false);
select throws_ok(format($$ update billing.approvals set state = 'applied' where id = %L $$, :'q3'),
                 'RD403', null, 'one reject rejects, whatever the approvals');
select throws_ok(format($$ update billing.approvals set state = 'applied' where id = %L $$, :'q1'),
                 'RD403', null, 'a request ends once');
select throws_ok(format($$ update billing.approvals set decided_at = now() where id = %L $$, :'q1'),
                 'RD403', null, 'an end keeps its time');
select throws_ok(format($$ delete from billing.approvals where id = %L $$, :'q1'),
                 'RD403', null, 'a request is never deleted');

-- packages and settings
select throws_ok($$ update billing.packages set code = 'basic2' where code = 'basic' $$,
                 'RD403', null, 'a package keeps its code');
select throws_ok($$ update billing.packages set rank = 40 where code = 'premium' $$,
                 'RD403', null, 'and its rank, so a pending choice never changes direction');
select lives_ok($$ update billing.packages set sort_order = 5 where code = 'premium' $$,
                'the display order changes');
select throws_ok($$ delete from billing.packages where code = 'premium' $$,
                 'RD403', null, 'a package is never deleted');
select throws_ok($$ update billing.packages set active = false where code = 'basic' $$,
                 '23514', null, 'Basic stays active');
select throws_ok($$ update billing.packages set name = '   ' where code = 'premium' $$,
                 '23514', null, 'a name is more than spaces');
select throws_ok($$ update billing.packages set name = 'Pre' || chr(173) || 'mium' where code = 'premium' $$,
                 '23514', null, 'a name has no soft hyphen');
select throws_ok($$ update billing.packages set name = 'Premium' || chr(917569) where code = 'premium' $$,
                 '23514', null, 'a name has no tag character');
select throws_ok($$ insert into billing.settings default values $$, '23505', null, 'settings keep one row');
select throws_ok($$ delete from billing.settings $$, 'RD403', null, 'the settings row is never deleted');
select lives_ok($$ update billing.settings set billing_from = now() + interval '1 day' $$,
                'billing''s start is set ahead');
select throws_ok($$ update billing.settings set billing_from = now() + interval '5 minutes' $$,
                 'RD400', null, 'never less than issue_settle ahead');
select lives_ok($$ update billing.settings set billing_from = now() + interval '20 minutes' $$,
                'and moved while it is beyond issue_settle');
update billing.settings set issue_settle = interval '30 minutes';
select throws_ok($$ update billing.settings set billing_from = now() + interval '1 day' $$,
                 'RD409', 'billing has started, so its start never moves',
                 'once within issue_settle, billing''s start never moves');
select throws_ok($$ update billing.settings set billing_from = null $$,
                 'RD409', null, 'nor is it cleared');
select lives_ok($$ update billing.settings set verify_mpesa = false $$, 'the other settings still change');

-- append-only and truncate
insert into tenancy.tenant_status_log(tenant_id, from_at, status) values (:'a', clock_timestamp(), 'active');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'a', now() + interval '1 day', 'premium', 'other', billing.day_of(now() + interval '1 day'), :'s1');
select throws_ok(format($$ insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
                          values (%L, now() + interval '2 days', 'premium', 'other', billing.day_of(now()), %L) $$,
                        :'a', :'s1'),
                 '23514', null, 'a choice never applies before the day it is made');
select throws_ok(format($$ insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
                          values (%L, now() + interval '2 days', 'premium', 'later', billing.day_of(now() + interval '2 days'), %L) $$,
                        :'a', :'s1'),
                 '23514', null, 'a choice is an upgrade or other');
select throws_ok(format($$ insert into billing.subscriptions(tenant_id, from_at, package_code, set_by)
                          values (%L, now() + interval '2 days', 'premium', %L) $$, :'a', :'s1'),
                 '23502', null, 'and names both, with no default');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'a', 'premium', now() + interval '1 day', 200000, 'Fleet of forty', :'s1');
select throws_ok(format('delete from %s', t), 'RD403', null, t || ' is append-only')
from unnest(array['tenancy.tenant_status_log', 'billing.features', 'billing.package_terms', 'billing.subscriptions',
                  'billing.tenant_prices', 'billing.invoice_lines', 'billing.credit_notes', 'billing.approval_rules',
                  'billing.approval_votes']) t;
select throws_ok($$ update billing.invoice_lines set amount_cents = 1 $$, 'RD403',
                 'billing.invoice_lines is append-only', 'append-only names the schema and the table');
select throws_ok(format('truncate %s', t), 'RD403', null, t || ' is never truncated')
from unnest(array['tenancy.tenant_status_log', 'billing.package_terms', 'billing.settings', 'billing.subscriptions',
                  'billing.tenant_prices', 'billing.invoice_lines', 'billing.credit_notes', 'billing.approval_rules',
                  'billing.approval_votes']) t;
select is((select array_agg(c.relname::text order by c.relname) from pg_class c
           join pg_namespace n on n.oid = c.relnamespace
           where n.nspname = 'billing'
             and c.relname in ('features', 'packages', 'accounts', 'periods', 'invoices', 'approval_actions',
                               'approvals')
             and exists (select 1 from pg_trigger g where g.tgrelid = c.oid and g.tgtype & 32 <> 0
                         and g.tgtype & 2 <> 0 and g.tgenabled <> 'D')),
          array['accounts', 'approval_actions', 'approvals', 'features', 'invoices', 'packages', 'periods'],
          'a referenced ledger table has a truncate guard (its foreign keys refuse a plain truncate first)');

select * from finish();
