-- The billing changes owners and staff make: the package (subscription_change, the promise change_applies_on freezes
-- on the choice, which account_get shows and cut_due keeps), an invoice's due date (invoice_extend), and the preview
-- of the next boundaries (preview_next). Who may, the dates each answers, the pause an extension lifts, the pages,
-- and every refusal.
select plan(71);

select billing.day_of(now()) as today \gset
select tap.mk_tenant('Changes A') as a \gset
select tap.mk_tenant('Changes B') as b \gset
select tap.mk_tenant('Changes C') as c \gset
select tap.mk_tenant('Changes D') as d \gset
select tap.mk_tenant('Changes E') as e \gset
select tap.mk_tenant('Changes F') as f \gset
select tap.mk_tenant('Changes X') as x \gset
select tap.mk_tenant('Changes Y') as y \gset
select tap.mk_tenant('Preview 1') as p1 \gset
select tap.mk_tenant('Preview 2') as p2 \gset
select tap.mk_tenant('Preview 3') as p3 \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member');
select tap.mk_member(:'b', :'owner_b', 'owner');

create function pg_temp.mk_account(p_tenant uuid, p_no text, p_starts date) returns void language sql as $$
    insert into billing.accounts(tenant_id, account_no, next_starts_on)
    values (p_tenant, p_no || billing.damm_digit(p_no), p_starts)
$$;
create function pg_temp.mk_billable(p_tenant uuid, p_starts date, p_days integer) returns uuid language plpgsql as $$
declare
    v uuid;
begin
    insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                                period_days, mark_days, features)
    values (p_tenant, p_starts, p_starts + p_days, 'billable', 'standard', 180000, 7, p_days, 30, '{payments}')
    returning id into v;
    update billing.accounts set next_starts_on = p_starts + p_days, block_from = p_starts where tenant_id = p_tenant;
    return v;
end $$;

-- A: 30 days, no mark. B: 90 days, its day-30 mark decided, the day-60 mark next. D: 120 days, its mark today not yet
-- decided by the run. E: its next start today, not yet decided. C: in its trial. F: no account.
select pg_temp.mk_account(:'a', '31000', :'today'::date - 10);
select pg_temp.mk_billable(:'a', :'today'::date - 10, 30);
select pg_temp.mk_account(:'b', '31001', :'today'::date - 40);
select pg_temp.mk_billable(:'b', :'today'::date - 40, 90);
update billing.accounts set block_from = :'today'::date - 10, next_mark_on = :'today'::date + 20 where tenant_id = :'b';
select pg_temp.mk_account(:'d', '31002', :'today'::date - 60);
select pg_temp.mk_billable(:'d', :'today'::date - 60, 120);
update billing.accounts set block_from = :'today'::date - 30, next_mark_on = :'today' where tenant_id = :'d';
select pg_temp.mk_account(:'e', '31003', :'today'::date - 30);
select pg_temp.mk_billable(:'e', :'today'::date - 30, 30);
select pg_temp.mk_account(:'c', '31004', :'today'::date - 5);
insert into billing.periods(tenant_id, starts_on, ends_on, kind)
values (:'c', :'today'::date - 5, :'today'::date + 25, 'trial');
update billing.accounts set next_starts_on = :'today'::date + 25 where tenant_id = :'c';
insert into billing.packages(code, name, rank, sort_order, active)
values ('gold', 'Gold', 40, 40, false), ('silver', 'Silver', 50, 50, true);
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('silver', now() + interval '1 day', 1000, 30, 7, :'finance');

-- X: an open invoice due 20 days ago, its pause in force. Y: a paid one.
select pg_temp.mk_account(:'x', '31005', :'today'::date - 27);
select pg_temp.mk_billable(:'x', :'today'::date - 27, 30) as px \gset
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
values (:'x', :'px', :'today'::date - 27, 'RD-2026-900001', billing.day_start(:'today'::date - 27), :'today'::date - 20,
        180000)
returning id as ix \gset
update billing.accounts set restricted_since = now() - interval '6 days', restricted_for = :'ix' where tenant_id = :'x';
select pg_temp.mk_account(:'y', '31006', :'today'::date - 27);
select pg_temp.mk_billable(:'y', :'today'::date - 27, 30) as py \gset
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents, paid_cents,
                             status)
values (:'y', :'py', :'today'::date - 27, 'RD-2026-900002', billing.day_start(:'today'::date - 27), :'today'::date - 20,
        100000, 100000, 'paid')
returning id as iy \gset

-- P1 and P2 each have a vehicle linked; P3, between them, has none.
select pg_temp.mk_account(:'p1', '31007', :'today'::date - 27);
select pg_temp.mk_billable(:'p1', :'today'::date - 27, 30);
select pg_temp.mk_account(:'p3', '31008', :'today'::date - 26);
select pg_temp.mk_billable(:'p3', :'today'::date - 26, 30);
select pg_temp.mk_account(:'p2', '31009', :'today'::date - 25);
select pg_temp.mk_billable(:'p2', :'today'::date - 25, 30);
insert into fleet.vehicles(tenant_id, plate) values (:'p1', 'KPA 001A') returning id as vp1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'p2', 'KPB 001B') returning id as vp2 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'p1', :'vp1', '350000000000101', billing.day_start(:'today'::date - 40), null),
    (:'p2', :'vp2', '350000000000102', billing.day_start(:'today'::date - 40), null);

-- Grants.
select ok(has_function_privilege('rada_api', 'billing.subscription_change(uuid,uuid,text,integer)', 'execute')
          and has_function_privilege('rada_api', 'billing.invoice_extend(uuid,uuid,date,text,integer)', 'execute')
          and has_function_privilege('rada_api', 'billing.preview_next(uuid,date,date,date,uuid,integer)', 'execute')
          and not has_function_privilege('rada_worker', 'billing.subscription_change(uuid,uuid,text,integer)',
                                         'execute'),
          'the three are rada_api''s alone');
select ok(not has_function_privilege('rada_api', 'billing.change_applies_on(uuid,text,timestamptz)', 'execute')
          and not has_function_privilege('rada_api', 'billing.invoice_row(billing.invoices)', 'execute'),
          'the helpers are internal');

-- change_applies_on. Silver outranks Standard but costs less a day, so it is no upgrade (SEC-41 (3)).
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'a', 'premium', now()) x),
          row('other', :'today'::date + 20)::text,
          'change_applies_on: an upgrade in a period with no mark waits for the next start');
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'b', 'premium', now()) x),
          row('upgrade', :'today'::date + 20)::text, 'change_applies_on: an upgrade takes the next mark (L2)');
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'b', 'basic', now()) x),
          row('other', :'today'::date + 50)::text,
          'change_applies_on: a downgrade waits for the next start, past the marks (L3)');
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'b', 'silver', now()) x),
          row('other', :'today'::date + 50)::text,
          'change_applies_on: a higher rank at a lower daily price waits for the next start');
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'c', 'premium', now()) x),
          row('other', :'today'::date)::text, 'change_applies_on: in the trial, today (Q14)');
select is((select count(*)::integer from billing.change_applies_on(:'f', 'premium', now())), 0,
          'change_applies_on: no account, no promise');
select tap.throws_hint(format('select * from billing.change_applies_on(%L, %L, now())', :'d', 'premium'), 'RD409',
                       'boundary_pending', 'change_applies_on: never from a mark the run has yet to decide');
select tap.throws_hint(format('select * from billing.change_applies_on(%L, %L, now())', :'e', 'premium'), 'RD409',
                       'boundary_pending', 'change_applies_on: never from a start the run has yet to decide');
-- An instant older than a boundary the run already decided, as when a choice begun just before midnight waits on the
-- account lock while the run decides the next day (N16): C's trial began after it, and B's block began after it.
select tap.throws_hint(format('select * from billing.change_applies_on(%L, %L, now() - interval ''6 days'')', :'c',
                              'premium'), 'RD409', 'boundary_pending',
                       'change_applies_on: never from before a period the run already began (N16)');
select tap.throws_hint(format('select * from billing.change_applies_on(%L, %L, now() - interval ''15 days'')', :'b',
                              'premium'), 'RD409', 'boundary_pending',
                       'change_applies_on: never from before a block the run already began (N16)');
-- The run decides D's mark today (no cut), so its next mark is 30 days on.
update billing.accounts set block_from = :'today', next_mark_on = :'today'::date + 30 where tenant_id = :'d';
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'d', 'premium', now()) x),
          row('upgrade', :'today'::date + 30)::text, 'change_applies_on: once decided, the mark after it');

-- subscription_change.
set local role rada_api;
select s.applies_on as a_applies, s.version as a_version
from billing.subscription_change(:'owner_a', :'a', 'premium', 1) s \gset
select s.applies_on as b_applies from billing.subscription_change(:'finance', :'b', 'premium', 1) s \gset
select s.applies_on as c_applies from billing.subscription_change(:'finance', :'c', 'premium', 1) s \gset
select s.applies_on as d_applies from billing.subscription_change(:'finance', :'d', 'premium', 1) s \gset
select (billing.account_get(:'owner_a', :'a')).applies_on as a_get_applies \gset
select (billing.account_get(:'finance', :'b')).applies_on as b_get_applies \gset
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 1)', :'owner_a', :'a', 'basic'),
                       'RD409', 'version_conflict', 'subscription_change: a choice from a stale read is refused');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'member_a', :'a', 'basic'),
                       'RD403', 'permission_denied', 'subscription_change: a member without billing_manage is refused');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'owner_b', :'a', 'basic'),
                       'RD403', 'not_a_member', 'subscription_change: another tenant''s owner is refused');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'ops', :'b', 'basic'),
                       'RD403', 'permission_denied', 'subscription_change: staff without customer_package_edit');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'support', :'b', 'basic'),
                       'RD403', 'permission_denied', 'subscription_change: support may not change a package');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', gen_random_uuid(), :'b', 'basic'),
                       'RD403', 'actor_unknown', 'subscription_change: an unknown actor is refused');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'finance', :'b', 'nope'),
                       'RD404', 'package_not_found', 'subscription_change: an unknown package');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'finance', :'b', 'gold'),
                       'RD404', 'package_not_found', 'subscription_change: an inactive package is not offered');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 2)', :'finance', :'b', 'silver'),
                       'RD409', 'package_not_ready', 'subscription_change: a package whose terms start later (PM-3)');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 1)', :'finance', :'f', 'premium'),
                       'RD404', 'account_not_found', 'subscription_change: no account before it opens');
select tap.throws_hint(format('select billing.subscription_change(%L, %L, %L, 1)', :'finance', :'e', 'premium'),
                       'RD409', 'boundary_pending', 'subscription_change: refused while the run decides the boundary');
reset role;

select is(:'a_applies'::date, :'today'::date + 20,
          'subscription_change: an owner''s upgrade with no mark, the next start');
select is(:'a_version'::integer, 2, 'subscription_change: returns the account''s new version');
select is((select s.set_by from billing.subscriptions s where s.tenant_id = :'a'), :'owner_a'::uuid,
          'subscription_change: the choice is the owner''s, from now');
select is((select billing.subscription_at(:'a', now())), 'premium', 'subscription_change: the newest choice is billed');
select is((select l.meta from audit.log l where l.tenant = :'a' and l.what = 'billing.subscription_change'),
          jsonb_build_object('was', null::text, 'package', 'premium', 'kind', 'other',
                             'applies_on', :'today'::date + 20),
          'subscription_change: audited with the previous choice, the new one, its kind and applies_on');
select is(:'b_applies'::date, :'today'::date + 20, 'subscription_change: staff''s upgrade takes the next mark (L2)');
select is((select row(s.kind, s.applies_on)::text from billing.subscriptions s where s.tenant_id = :'b'),
          row('upgrade', :'today'::date + 20)::text, 'subscription_change: the promise is frozen on the choice');
select is(:'c_applies'::date, :'today'::date, 'subscription_change: during the trial it applies today (Q14)');
select is(billing.package_at(:'c', now()), 'premium', 'subscription_change: the trial''s features follow at once');
select is(:'d_applies'::date, :'today'::date + 30, 'subscription_change: after the run decides a mark, the next one');
select ok(:'a_get_applies'::date = :'a_applies'::date and :'b_get_applies'::date = :'b_applies'::date,
          'account_get shows the applies_on subscription_change answered');
select is((select a.version from billing.accounts a where a.tenant_id = :'b'), 2,
          'subscription_change: only the account changed moves its version');
select ok(billing.cut_due(:'b', :'today'::date + 20), 'cut_due: the run keeps the promised upgrade at the mark');
-- B's tail bills 2,000 a day (180,000 for 90 days); these terms bill less.
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
values ('premium', now() + interval '1 day', 50000, 30, 7, :'finance');
select ok(not billing.cut_due(:'b', :'today'::date + 20),
          'cut_due: terms lowered between the choice and the mark make the cut wait for the start');
insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
values (:'d', 'premium', now() + interval '1 day', 0, 'Free for a pilot', :'finance');
select is((select row(x.kind, x.applies_on)::text from billing.change_applies_on(:'d', 'premium', now()) x),
          row('other', :'today'::date + 60)::text,
          'change_applies_on: a KSh 0 tenant price on a higher rank is no upgrade, so the next start (SEC-41)');

-- invoice_extend.
set local role rada_api;
select * from billing.invoice_extend(:'finance', :'ix', (:'today'::date + 5), 'agreed with the owner', 1) \gset ext_
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 1)', :'finance', :'ix',
                              :'today'::date + 9, 'again'),
                       'RD409', 'version_conflict', 'invoice_extend: a second extend from the same read is refused');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'finance', :'ix',
                              :'today'::date + 1, 'earlier'),
                       'RD400', 'day_invalid', 'invoice_extend: an earlier date is refused');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'finance', :'ix',
                              :'today'::date + 5, 'same'),
                       'RD400', 'day_invalid', 'invoice_extend: the same date is refused');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'finance', :'ix',
                              :'today'::date + 340, 'a typo'),
                       'RD400', 'day_invalid', 'invoice_extend: more than 366 days after the boundary is refused');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, null, %L, 2)', :'finance', :'ix', 'none'),
                       'RD400', 'day_invalid', 'invoice_extend: a null date is refused');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 1)', :'finance', :'iy',
                              :'today'::date + 5, 'paid'),
                       'RD409', 'invoice_paid', 'invoice_extend: a paid invoice has nothing left to fall due');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 1)', :'finance', gen_random_uuid(),
                              :'today'::date + 5, 'nothing'),
                       'RD404', 'invoice_not_found', 'invoice_extend: an unknown invoice');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'ops', :'ix',
                              :'today'::date + 9, 'ops'),
                       'RD403', 'permission_denied', 'invoice_extend: staff without customer_billing_edit');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'owner_a', :'ix',
                              :'today'::date + 9, 'owner'),
                       'RD403', 'not_staff', 'invoice_extend: an owner may not extend');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'finance', :'ix',
                              :'today'::date + 9, 'bell' || chr(7)),
                       'RD400', 'reason_invalid', 'invoice_extend: a reason with a control character');
select tap.throws_hint(format('select billing.invoice_extend(%L, %L, %L, %L, 2)', :'finance', :'ix',
                              :'today'::date + 9, '   '),
                       'RD400', 'reason_invalid', 'invoice_extend: a blank reason');
reset role;

select is(:'ext_due_on'::date, :'today'::date + 5, 'invoice_extend: the new due date');
select ok(:'ext_version'::integer = 2
          and (select i.last_extended_at = now() from billing.invoices i where i.id = :'ix'),
          'invoice_extend: moves the invoice''s version, and its guard stamps last_extended_at');
select is(:'ext_clock_on'::date, :'today'::date + 5, 'invoice_extend: the clock follows the due date (SEC-21)');
select ok((select a.restricted_since is null and a.restricted_for is null from billing.accounts a
           where a.tenant_id = :'x'),
          'invoice_extend: settling lifts the pause once nothing is past its pause instant');
select is((select count(*)::integer from audit.log where tenant = :'x' and what = 'billing.pause_lifted'), 1,
          'invoice_extend: the lifted pause is audited');
select is((select a.version from billing.accounts a where a.tenant_id = :'x'), 1,
          'invoice_extend: the account''s version is untouched');
select is((select l.meta from audit.log l where l.tenant = :'x' and l.what = 'billing.invoice_extended'),
          jsonb_build_object('invoice', :'ix'::uuid, 'from', :'today'::date - 20, 'to', :'today'::date + 5,
                             'reason', 'agreed with the owner'),
          'invoice_extend: audited with the old and new dates and the reason');

-- preview_next.
select count(*)::integer as invoices_before from billing.invoices \gset
set local role rada_api;
select count(*)::integer as page_lines, count(distinct tenant_id)::integer as page_accounts
from billing.preview_next(:'ops', (:'today'::date + 1), (:'today'::date + 6)) \gset
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L)', :'ops', :'today'::date + 6,
                              :'today'::date + 6),
                       'RD400', 'range_invalid', 'preview_next: an empty range is refused');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L)', :'ops', :'today', :'today'::date + 32),
                       'RD400', 'range_invalid', 'preview_next: more than 31 days is refused');
select tap.throws_hint(format('select billing.preview_next(%L, null, %L)', :'ops', :'today'),
                       'RD400', 'range_invalid', 'preview_next: a null end of the range is refused');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L, %L)', :'ops', :'today', :'today'::date + 6,
                              :'today'),
                       'RD400', 'cursor_invalid', 'preview_next: half a cursor is refused');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L, null, null, 0)', :'ops', :'today',
                              :'today'::date + 6),
                       'RD400', 'limit_invalid', 'preview_next: a limit of 0 is refused');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L, null, null, 101)', :'ops', :'today',
                              :'today'::date + 6),
                       'RD400', 'limit_invalid', 'preview_next: a limit over 100 is refused');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L)', :'support', :'today', :'today'::date + 6),
                       'RD403', 'permission_denied', 'preview_next: staff without packages_view');
select tap.throws_hint(format('select billing.preview_next(%L, %L, %L)', :'owner_a', :'today', :'today'::date + 6),
                       'RD403', 'not_staff', 'preview_next: an owner may not preview');
reset role;

select is(:'page_accounts'::integer, 2, 'preview_next: the two accounts with lines in the range');
select results_eq(
    format('select * from billing.preview_next(%L, %L, %L)', :'ops', :'today'::date + 1, :'today'::date + 6),
    format('select * from billing.lines_for(%L, %L) union all select * from billing.lines_for(%L, %L)',
           :'p1', :'today'::date + 3, :'p2', :'today'::date + 5),
    'preview_next: exactly lines_for''s lines, by boundary, then tenant');
select is((select array_agg(distinct x.tenant_id)
           from billing.preview_next(:'ops', (:'today'::date + 1), (:'today'::date + 6), null, null, 1) x),
          array[:'p1'::uuid], 'preview_next: a limit of 1 takes the first account with lines');
select is((select array_agg(distinct x.tenant_id)
           from billing.preview_next(:'ops', (:'today'::date + 1), (:'today'::date + 6), (:'today'::date + 3),
                                     :'p1', 1) x),
          array[:'p2'::uuid], 'preview_next: the next page passes over an account with no lines');
select is((select count(*)::integer
           from billing.preview_next(:'ops', (:'today'::date + 4), (:'today'::date + 5))), 0,
          'preview_next: an account with nothing linked has no lines');
select is((select count(*)::integer from billing.invoices), :'invoices_before'::integer,
          'preview_next: writes nothing');

select * from finish();
