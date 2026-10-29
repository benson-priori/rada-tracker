-- The billing reads members and staff call: the features on now, the account, invoices with their lines,
-- allocations and credit notes, the approval rules and requests, and what the jobs set aside. Who sees what, the
-- pages, the wrong tenant, the wrong permission and the wrong role.
select plan(68);

select billing.day_of(now()) - 50 as d0 \gset
select '10000' || billing.damm_digit('10000') as acct_a \gset
select tap.mk_tenant('Reads A') as a \gset
select tap.mk_tenant('Reads B') as b \gset
select tap.mk_tenant('Reads C') as c \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as member \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'member', 'member');
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 102A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDA 101A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 101B', null)).id as vb \gset

insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'a', :'acct_a', :'d0'),
       (:'b', '20000' || billing.damm_digit('20000'), :'d0'::date + 30);
insert into billing.periods(tenant_id, starts_on, ends_on, kind) values (:'a', :'d0', :'d0'::date + 10, 'trial');
update billing.accounts set next_starts_on = :'d0'::date + 10 where tenant_id = :'a';
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'a', :'d0'::date + 10, :'d0'::date + 40, 'billable', 'standard', 180000, 7, 30, 30, '{alerts,payments,reports}')
returning id as p1 \gset
update billing.accounts set next_starts_on = :'d0'::date + 40 where tenant_id = :'a';
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'a', :'d0'::date + 40, :'d0'::date + 70, 'billable', 'premium', 250000, 7, 30, 30, '{alerts,payments,reports}')
returning id as p2 \gset
update billing.accounts set next_starts_on = :'d0'::date + 70 where tenant_id = :'a';
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'b', :'d0'::date + 30, :'d0'::date + 120, 'billable', 'standard', 180000, 7, 90, 30, '{alerts,payments,reports}')
returning id as pb \gset
update billing.accounts set next_starts_on = :'d0'::date + 120, block_from = :'d0'::date + 30,
                            next_mark_on = :'d0'::date + 60
where tenant_id = :'b';
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'b', now(), 'premium', 'upgrade', :'d0'::date + 60, :'owner_b');

insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents, paid_cents,
                             status)
values (:'a', :'p1', :'d0'::date + 10, 'RD-2026-000001', billing.day_start(:'d0'::date + 10), :'d0'::date + 17,
        180000, 180000, 'paid')
returning id as i1 \gset
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents, credited_cents)
values (:'a', :'p2', :'d0'::date + 40, 'RD-2026-000002', billing.day_start(:'d0'::date + 40), :'d0'::date + 47,
        500000, 10000)
returning id as i2 \gset
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
values (:'b', :'pb', :'d0'::date + 30, 'RD-2026-000003', billing.day_start(:'d0'::date + 30), :'d0'::date + 37, 180000)
returning id as ib \gset
insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id, kind, package_code, from_on,
                                  to_on, amount_cents)
values (:'i1', :'a', :'v1', 'KDA 101A', :'p1', 'advance', 'standard', :'d0'::date + 10, :'d0'::date + 40, 180000),
       (:'i2', :'a', :'v2', 'KDA 102A', :'p2', 'advance', 'premium', :'d0'::date + 40, :'d0'::date + 70, 250000),
       (:'i2', :'a', :'v1', 'KDA 101A', :'p2', 'advance', 'premium', :'d0'::date + 40, :'d0'::date + 70, 250000),
       (:'ib', :'b', :'vb', 'KDB 101B', :'pb', 'advance', 'standard', :'d0'::date + 30, :'d0'::date + 120, 180000);
insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason, created_by)
values (:'i2', :'a', 10000, 'tracker offline 3 days', :'finance');
insert into billing.receipts(tenant_id, method, reference, amount_cents, allocated_cents, paid_at, state, recorded_by)
values (:'a', 'cash', 'SLIP-1', 300000, 180000, now() - interval '20 days', 'active', :'finance')
returning id as r1 \gset
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, hold_reason, recorded_by)
values (:'a', 'bank', 'BANK-1', 50000, now() - interval '2 days', 'held', 'staff_hold', :'finance')
returning id as r2 \gset
insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
values (:'r1', :'i1', :'a', 180000, 'settle');

insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, needed, state, requested_by)
values ('credit_note', true, :'a', 10000, 'invoice:' || :'i2', 0, 'applied', :'finance')
returning id as ap1 \gset
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, ref_id, needed, requested_by)
values ('refund', true, :'a', 5000, 'receipt:' || :'r1', :'r1', 1, :'finance')
returning id as ap2 \gset
insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, ref_id, needed, requested_by,
                              payload)
values ('receipt_assign', true, :'a', 50000, 'receipt:' || :'r2', :'r2', 1, :'finance', '{"version": 1}')
returning id as ap3 \gset
insert into billing.approvals(action, moves_money, subject, needed, requested_by, payload)
values ('approval_rule', false, 'rule:credit_note', 1, :'super', '{"action": "credit_note", "approvals_needed": 0}')
returning id as ap4 \gset
insert into billing.approval_votes(approval_id, staff_id, approve) values (:'ap2', :'super', true);
select least(:'ap2'::uuid, :'ap3'::uuid) as fin1, greatest(:'ap2'::uuid, :'ap3'::uuid) as fin2 \gset
select string_agg(x::text, ',' order by x) as all3 from unnest(array[:'ap2', :'ap3', :'ap4']::uuid[]) x \gset
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by)
values ('credit_note', true, now() + interval '1 day', 0, 500000, interval '0', :'super');

insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
values ('TZ1', 'daraja_billing', 1000, now(), current_date, '4123456', '999999', 'collection')
returning id as pay \gset
insert into billing.intake_errors(payment_id, sqlstate, hint, retry_at) values (:'pay', 'RD409', 'receipt_state', now());
insert into billing.account_errors(tenant_id, job, sqlstate, hint, retry_at)
values (:'a', 'issue', 'RD400', 'lines_invalid', now() + interval '5 minutes'),
       (:'a', 'remind', '57014', null, now() + interval '1 hour'),
       (:'b', 'remind', '57014', null, now() + interval '1 hour');
select least(:'a'::uuid, :'b'::uuid) as first_err, greatest(:'a'::uuid, :'b'::uuid) as second_err \gset

select ok(not has_function_privilege('rada_worker', 'billing.account_get(uuid,uuid)', 'execute')
          and not has_function_privilege('rada_listener', 'billing.invoices_list(uuid,uuid,date,integer)', 'execute'),
          'only rada_api may call the reads');
select ok(not has_function_privilege('rada_api', 'billing.assert_billing_reader(uuid,uuid)', 'execute')
          and not has_function_privilege('rada_api', 'billing.visible_invoice(uuid,uuid,uuid)', 'execute')
          and not has_function_privilege('rada_api', 'billing.approver_actions(uuid)', 'execute')
          and not has_function_privilege('rada_api', 'billing.approval_row(uuid)', 'execute'),
          'the gates and row builders have no grant');

set role rada_api;

select is(billing.features_for(:'member', :'a'),
          array['alerts', 'learned_places', 'payments', 'remote_commands', 'reports', 'reports_csv'],
          'features_for answers with feature_enabled for every key, sorted (every key is on before the gate body)');
select tap.throws_hint(format('select billing.features_for(%L, %L)', :'owner_b', :'a'), 'RD403', 'not_a_member',
                       'features_for: another tenant''s owner is refused');
reset role;
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature in ('alerts', 'payments') $$;
set role rada_api;
select is(billing.features_for(:'owner', :'a'), array['alerts', 'payments'], 'and follows the rule when it says no');

select is((select (account_no, trial_ends_on, period_id, period_kind, period_starts_on, period_ends_on)::text
           from billing.account_get(:'owner', :'a')),
          format('(%s,%s,%s,billable,%s,%s)', :'acct_a', :'d0'::date + 10, :'p2',
                 :'d0'::date + 40, :'d0'::date + 70),
          'account_get: the number, the trial''s end and the period now');
select is((select (package_now, price_cents, package_next, next_price_cents, applies_on)::text
           from billing.account_get(:'owner', :'a')),
          format('(premium,250000,basic,100000,%s)', :'d0'::date + 70),
          'the frozen price now, and the next period''s package and price (period_terms: no choice is basic), from the next start for a downgrade');
select is((select (credit_cents, next_mark_on, restricted_since, version)::text from billing.account_get(:'owner', :'a')),
          '(120000,,,1)', 'the credit is what active receipts hold unapplied; a held receipt is not credit');
select is((select (package_now, package_next, applies_on, price_cents, trial_ends_on)::text
           from billing.account_get(:'finance', :'b')),
          format('(standard,premium,%s,180000,)', :'d0'::date + 60),
          'an upgrade inside a period with marks left applies at the next mark; staff with customers_view read it');
select tap.throws_hint(format('select billing.account_get(%L, %L)', :'super', :'c'), 'RD404', 'account_not_found',
                       'no account before it opens');
select tap.throws_hint(format('select billing.account_get(%L, %L)', :'member', :'a'), 'RD403', 'permission_denied',
                       'a member without billing_manage is refused');
select tap.throws_hint(format('select billing.account_get(%L, %L)', :'owner_b', :'a'), 'RD403', 'not_a_member',
                       'another tenant''s owner is refused');

select is((select string_agg(number, ',') from billing.invoices_list(:'owner', :'a')),
          'RD-2026-000002,RD-2026-000001', 'invoices_list: newest boundary first');
select is((select string_agg(number, ',') from billing.invoices_list(:'owner', :'a', null, 1)), 'RD-2026-000002',
          'the first page');
select is((select string_agg(number, ',') from billing.invoices_list(:'owner', :'a', :'d0'::date + 40, 1)),
          'RD-2026-000001', 'the next page starts strictly before the cursor');
select is((select string_agg(number, ',') from billing.invoices_list(:'support', :'b')), 'RD-2026-000003',
          'staff read one tenant''s invoices only');
select is((select (status, clock_on, reminded_step, total_cents - credited_cents - paid_cents)::text
           from billing.invoices_list(:'owner', :'a') where number = 'RD-2026-000002'),
          format('(open,%s,-32,490000)', :'d0'::date + 47), 'an open invoice, its clock, no reminder yet, what is owed');
select tap.throws_hint(format('select * from billing.invoices_list(%L, %L, null, 25)', :'owner', :'a'), 'RD400',
                       'limit_invalid', 'at most 24 a page');
select tap.throws_hint(format('select * from billing.invoices_list(%L, %L)', :'member', :'a'), 'RD403',
                       'permission_denied', 'a member without billing_manage is refused');

select is((billing.invoice_get(:'owner', :'a', :'i2')).number, 'RD-2026-000002', 'invoice_get');
select is((billing.invoice_get(:'owner', :'a', :'i2')).last_extended_at, null::timestamptz,
          'an invoice never extended says so');
reset role;
update billing.invoices set due_on = due_on + 3 where id = :'i2';
set role rada_api;
select is((billing.invoice_get(:'owner', :'a', :'i2')).last_extended_at, now(),
          'once its due date moves, the owner sees when');
select is((select last_extended_at from billing.invoices_list(:'finance', :'a') where number = 'RD-2026-000002'), now(),
          'and staff see it in the list');
select tap.throws_hint(format('select billing.invoice_get(%L, %L, %L)', :'owner', :'a', :'ib'), 'RD404',
                       'invoice_not_found', 'another tenant''s invoice is not found');
select tap.throws_hint(format('select billing.invoice_get(%L, %L, %L)', :'finance', :'a', :'ib'), 'RD404',
                       'invoice_not_found', 'staff are held to the tenant they name');
select tap.throws_hint(format('select billing.invoice_get(%L, %L, %L)', :'owner_b', :'a', :'i2'), 'RD403',
                       'not_a_member', 'another tenant''s owner is refused before any lookup');
select is((select string_agg(plate || ':' || kind || ':' || amount_cents, ',')
           from billing.invoice_lines(:'owner', :'a', :'i2')),
          'KDA 101A:advance:250000,KDA 102A:advance:250000', 'invoice_lines: by plate');
select tap.throws_hint(format('select * from billing.invoice_lines(%L, %L, %L)', :'finance', :'b', :'i2'), 'RD404',
                       'invoice_not_found', 'lines of another tenant''s invoice are not found');
select is((select string_agg(receipt_id || ':' || amount_cents || ':' || reason, ',')
           from billing.invoice_allocations(:'owner', :'a', :'i1')),
          :'r1' || ':180000:settle', 'invoice_allocations');
select is((select count(*)::integer from billing.invoice_allocations(:'owner', :'a', :'i2')), 0,
          'none on an unpaid invoice');
select is((select string_agg(amount_cents || ':' || reason || ':' || created_by, ',')
           from billing.invoice_credit_notes(:'owner', :'a', :'i2')),
          '10000:tracker offline 3 days:' || :'finance', 'invoice_credit_notes');
select tap.throws_hint(format('select * from billing.invoice_credit_notes(%L, %L, %L)', :'member', :'a', :'i2'),
                       'RD403', 'permission_denied', 'a member without billing_manage is refused');

select is((select string_agg(action, ',') from billing.approval_rules_list(:'finance')),
          'collection_record,credit_note,receipt_assign,receipt_reassign,receipt_record,receipt_verify,refund',
          'approval_rules_list: finance see the actions they request and decide');
select is((select count(*)::integer from billing.approval_rules_list(:'ops')), 8,
          'the holders of the rule permission see every rule');
select is((select (approvals_needed, above_cents, delay, from_at, set_by, version)::text
           from billing.approval_rules_list(:'super') where action = 'refund'),
          '(1,250000,"1 day","2026-01-01 00:00:00+03",,1)', 'the seed rule in force');
select is((select (approvals_needed, next_approvals_needed, next_above_cents, next_delay)::text
           from billing.approval_rules_list(:'super') where action = 'credit_note'),
          '(0,0,500000,00:00:00)', 'a lowering waiting to take effect shows beside the rule in force');
select is((select next_from_at from billing.approval_rules_list(:'super') where action = 'refund'), null,
          'no lowering waits on the others');
select tap.throws_hint(format('select * from billing.approval_rules_list(%L)', :'support'), 'RD403',
                       'permission_denied', 'support hold no action''s permission');
select tap.throws_hint(format('select * from billing.approval_rules_list(%L)', :'owner'), 'RD403', 'not_staff',
                       'an owner is refused');

select is((select string_agg(id::text, ',') from billing.approvals_list(:'finance')), :'fin1' || ',' || :'fin2',
          'approvals_list: finance see the pending money requests, oldest first (one instant here: by id), and not the rule change');
select is((select string_agg(id::text, ',') from billing.approvals_list(:'ops')), :'ap4',
          'platform_settings holders see the rule change');
select is((select string_agg(id::text, ',') from billing.approvals_list(:'super')), :'all3', 'a holder of both sees both');
select is((select (approvals, needed, state, payload)::text from billing.approvals_list(:'finance') where id = :'ap2'),
          '(1,1,pending,{})', 'a request counts its approving votes');
select is((select string_agg(id::text, ',') from billing.approvals_list(:'finance', 'pending', null, null, 1)), :'fin1',
          'the first page');
select is((select string_agg(id::text, ',')
           from billing.approvals_list(:'finance', 'pending',
                                       (select requested_at from billing.approvals_list(:'finance') where id = :'fin1'),
                                       :'fin1', 1)),
          :'fin2', 'the next page starts strictly after the cursor');
select is((select (id, needed, state)::text from billing.approvals_list(:'finance', 'applied')),
          format('(%s,0,applied)', :'ap1'), 'a movement applied at once is listed as applied, with needed 0');
select tap.throws_hint(format('select * from billing.approvals_list(%L, %L)', :'finance', 'done'), 'RD400',
                       'filter_invalid', 'an unknown state');
select tap.throws_hint(format('select * from billing.approvals_list(%L, %L, null, null, 101)', :'finance', 'pending'),
                       'RD400', 'limit_invalid', 'at most 100 a page');
select tap.throws_hint(format('select * from billing.approvals_list(%L)', :'support'), 'RD403', 'permission_denied',
                       'support hold no action''s permission');

select is((select string_agg(kind || ':' || ref, ',') from billing.set_aside_list(:'support')),
          concat_ws(',', 'account_issue:' || :'a', 'account_remind:' || :'first_err',
                    'account_remind:' || :'second_err', 'payment:' || :'pay'),
          'set_aside_list: one row per job, accounts then payments, each by ref');
select is((select (sqlstate, hint, attempts)::text from billing.set_aside_list(:'support')
           where kind = 'account_issue' and ref = :'a'),
          '(RD400,lines_invalid,1)', 'with the code, the hint and the attempts');
select is((select string_agg(kind || ':' || ref, ',') from billing.set_aside_list(:'support', null, null, 2)),
          concat_ws(',', 'account_issue:' || :'a', 'account_remind:' || :'first_err'), 'the first page');
select is((select string_agg(kind || ':' || ref, ',')
           from billing.set_aside_list(:'support', 'account_remind', :'first_err', 2)),
          concat_ws(',', 'account_remind:' || :'second_err', 'payment:' || :'pay'),
          'the next page crosses from accounts to payments');
select is((select count(*)::integer from billing.set_aside_list(:'support', 'payment', :'pay')), 0, 'and ends');
select tap.throws_hint(format('select * from billing.set_aside_list(%L, %L, null)', :'support', 'account_issue'),
                       'RD400', 'filter_invalid', 'a cursor is a kind and a ref together');
select tap.throws_hint(format('select * from billing.set_aside_list(%L, %L, %L)', :'support', 'account_issue', 'x'),
                       'RD400', 'filter_invalid', 'a ref is a uuid');
select tap.throws_hint(format('select * from billing.set_aside_list(%L, %L, %L)', :'support', 'account', :'a'),
                       'RD400', 'filter_invalid', 'an account''s kind names its job');
select lives_ok(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'account_remind', :'a'),
                'set_aside_clear: finance retry an account now');
select is((select count(*)::integer from billing.set_aside_list(:'support') where ref = :'a'), 0,
          'both of its jobs'' rows go together');
select lives_ok(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'account_issue', :'a'),
                'clearing it again is a retry');
select lives_ok(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'payment', :'pay'),
                'and a payment');
select is((select string_agg(ref, ',') from billing.set_aside_list(:'support')), :'b', 'only the other account is left');
select tap.throws_hint(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'invoice', :'a'), 'RD400',
                       'kind_invalid', 'an unknown kind');
select tap.throws_hint(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'account', :'b'), 'RD400',
                       'kind_invalid', 'the kind is one set_aside_list shows');
select tap.throws_hint(format('select billing.set_aside_clear(%L, %L, %L)', :'finance', 'account_remind', 'x'),
                       'RD400', 'ref_invalid', 'a ref that is not a uuid');
select tap.throws_hint(format('select billing.set_aside_clear(%L, %L, %L)', :'support', 'account_remind', :'b'),
                       'RD403', 'permission_denied', 'support may list but not clear');
reset role;
select is((select string_agg(meta ->> 'kind', ',' order by id) from audit.log where what = 'billing.set_aside_clear'),
          'account_remind,payment', 'each clear is audited once');
select is((select string_agg(c ->> 'job', ',' order by c ->> 'job')
           from audit.log l cross join jsonb_array_elements(l.meta -> 'cleared') c
           where l.what = 'billing.set_aside_clear' and l.meta ->> 'kind' = 'account_remind'),
          'issue,remind', 'with every row it cleared');

select * from finish();
