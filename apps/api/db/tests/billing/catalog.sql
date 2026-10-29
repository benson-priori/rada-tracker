-- The billing catalogue and settings as staff edit them: packages, their terms and features, tenant prices, the
-- enforcement numbers, M-Pesa verification and billing's start. The seed, every refusal, the retries, versions and
-- the audit, and who may call what.
select plan(75);

select tap.mk_tenant('Catalogue A') as a \gset
select tap.mk_tenant('Catalogue B') as b \gset
select billing.day_of(now()) - 20 as d0 \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_user('technician') as tech \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset

select ok(has_function_privilege('rada_api',
                                 'billing.package_upsert(uuid,text,text,integer,integer,boolean,integer)',
                                 'execute')
          and has_function_privilege('rada_api', 'billing.settings_set(uuid,integer,integer[],integer,time,integer,bigint,integer,integer)',
                                     'execute'),
          'rada_api may call the staff procedures');
select ok(not has_function_privilege('rada_worker', 'billing.packages_list(uuid)', 'execute')
          and not has_function_privilege('rada_listener', 'billing.settings_get(uuid)', 'execute'),
          'no other process role may');
select ok(not has_function_privilege('rada_api', 'billing.package_row(text)', 'execute')
          and not has_function_privilege('rada_api', 'billing.approval_row(uuid)', 'execute'),
          'the internal helpers have no grant');

set role rada_api;

select is((select string_agg(code || ':' || price_cents || '/' || period_days || '/' || due_days, ',' order by rank)
           from billing.packages_list(:'owner')),
          'basic:100000/30/7,standard:180000/30/7,premium:250000/30/7', 'an owner sees the seeded packages by rank');
select is((select terms_from from billing.packages_list(:'owner') where code = 'basic'),
          timestamptz '2026-01-01 00:00+03', 'the seed terms start at the origin');
select is((select features from billing.packages_list(:'owner') where code = 'premium'),
          array['alerts', 'learned_places', 'payments', 'remote_commands', 'reports', 'reports_csv'],
          'a package lists its features, sorted');
select is((select cardinality(features) from billing.packages_list(:'owner') where code = 'basic'), 0,
          'basic has no feature keys');
select is((select count(*)::integer from billing.packages_list(:'tech')), 3, 'any signed-in user may list them');

select is((billing.package_upsert(:'super', 'fleet_plus', 'Fleet Plus', 40, 15, true)).version, 1,
          'staff create a package at version 1');
select is((select count(*)::integer from billing.packages_list(:'owner')), 3,
          'a package with no terms is not offered to owners (PM-3)');
select is((select terms_from from billing.packages_list(:'super') where code = 'fleet_plus'), null,
          'staff with packages_view see it, with no terms');
select is(array(select code from billing.packages_list(:'super')),
          array['basic', 'fleet_plus', 'standard', 'premium'], 'the list follows sort_order, not rank');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 50, 50, true)', :'super', 'fleet_plus', 'Again'),
                       'RD409', 'version_conflict', 'creating a code that exists is a version conflict');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 20, 50, true)', :'super', 'other', 'Other'),
                       'RD409', 'rank_in_use', 'a rank another package holds is refused');
select is((select (u.name, u.sort_order)::text
           from billing.package_upsert(:'super', 'fleet_plus', 'Fleet Plus+', 40, 25, true, 1) u),
          '("Fleet Plus+",25)', 'a full update with the version read moves the display order');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 41, 25, true, 2)', :'super', 'fleet_plus', 'Fleet Plus+'),
                       'RD403', 'billing_immutable', 'the rank is fixed once created (SEC-41)');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 40, 25, true, 1)', :'super', 'fleet_plus', 'X'),
                       'RD409', 'version_conflict', 'a stale version is refused');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 60, 60, true, 1)', :'super', 'nothing', 'X'),
                       'RD404', 'package_not_found', 'an update of an unknown code is package_not_found');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 20, 20, false, 1)', :'super', 'standard',
                              'Standard'),
                       'RD409', 'package_required', 'standard cannot be withdrawn');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 10, 10, false, 1)', :'super', 'basic', 'Basic'),
                       'RD409', 'package_required', 'nor can basic');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 70, true)', :'super', 'Bad', 'Bad'),
                       'RD400', 'code_invalid', 'a code is lower-case');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 70, true)', :'super', 'fine',
                              'Bad' || chr(8238) || 'name'),
                       'RD400', 'name_invalid', 'a name has no bidi override');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 100, 70, true)', :'super', 'fine', 'Fine'),
                       'RD400', 'rank_invalid', 'a rank is 1..99');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 1000, true)', :'super', 'fine', 'Fine'),
                       'RD400', 'sort_order_invalid', 'a display order is 1..999');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 70, null)', :'super', 'fine', 'Fine'),
                       'RD400', 'active_invalid', 'active is always stated');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 70, true)', :'finance', 'fine', 'Fine'),
                       'RD403', 'permission_denied', 'finance may not edit packages');
select tap.throws_hint(format('select billing.package_upsert(%L, %L, %L, 70, 70, true)', :'owner', 'fine', 'Fine'),
                       'RD403', 'not_staff', 'nor may an owner');

select is(billing.package_terms_set(:'super', 'fleet_plus', 200000, 30, 7), now(), 'terms from now by default');
select is((select price_cents from billing.packages_list(:'owner') where code = 'fleet_plus'), 200000,
          'with terms in force it is offered');
select is(billing.package_terms_set(:'super', 'premium', 300000, 90, 31, now() + interval '10 days'),
          now() + interval '10 days', 'terms scheduled for later');
select is((select (price_cents, next_price_cents, next_period_days, next_due_days)::text
           from billing.packages_list(:'owner') where code = 'premium'),
          '(250000,300000,90,31)', 'the list shows the terms now and the next ones');
select is(billing.package_terms_set(:'super', 'premium', 300000, 90, 31, now() + interval '10 days'),
          now() + interval '10 days', 'the same terms again are a retry');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 1, 30, 7, %L)', :'super', 'premium',
                              now() + interval '10 days'),
                       'RD409', 'from_taken', 'other terms at the same instant are refused');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 1, 30, 7, %L)', :'super', 'premium',
                              now() - interval '1 second'),
                       'RD400', 'from_invalid', 'terms never start in the past');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 10000001, 30, 7)', :'super', 'premium'),
                       'RD400', 'amount_invalid', 'the price is at most 10000000 cents');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 1, 367, 7)', :'super', 'premium'),
                       'RD400', 'period_invalid', 'a period is at most 366 days (L7)');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 1, 30, 31)', :'super', 'premium'),
                       'RD400', 'period_invalid', 'due days are within the period (L6)');
select tap.throws_hint(format('select billing.package_terms_set(%L, %L, 1, 30, 7)', :'super', 'nothing'),
                       'RD404', 'package_not_found', 'terms for an unknown package');

select lives_ok(format('select billing.package_feature_set(%L, %L, %L, true)', :'super', 'fleet_plus', 'reports'),
                'staff switch a feature on');
select lives_ok(format('select billing.package_feature_set(%L, %L, %L, true)', :'super', 'fleet_plus', 'reports'),
                'and again, as a retry');
select is((select features from billing.packages_list(:'owner') where code = 'fleet_plus'), array['reports'],
          'the package has it');
select lives_ok(format('select billing.package_feature_set(%L, %L, %L, false)', :'super', 'fleet_plus', 'reports'),
                'and off');
select tap.throws_hint(format('select billing.package_feature_set(%L, %L, %L, true)', :'super', 'fleet_plus', 'fuel'),
                       'RD400', 'feature_unknown', 'an unknown key is refused');
select tap.throws_hint(format('select billing.package_feature_set(%L, %L, %L, null)', :'super', 'fleet_plus',
                              'reports'),
                       'RD400', 'active_invalid', 'on or off is always stated');

select is(billing.tenant_price_set(:'finance', :'a', 'standard', 150000, 'launch discount'), now(),
          'finance set a tenant price from now');
select is(billing.tenant_price_set(:'finance', :'a', 'standard', null, 'discount ends', now() + interval '5 days'),
          now() + interval '5 days', 'and clear it from later');
select is((select string_agg(coalesce(price_cents::text, 'cleared') || ':' || in_force, ',' order by from_at)
           from billing.tenant_prices_list(:'support', :'a')),
          '150000:true,cleared:false', 'the list shows the price in force and the later clear');
select is(billing.tenant_price_set(:'finance', :'a', 'standard', null, 'discount ends', now() + interval '5 days'),
          now() + interval '5 days', 'the same price again is a retry');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L, %L)', :'finance', :'a', 'standard',
                              'other', now() + interval '5 days'),
                       'RD409', 'from_taken', 'another price at the same instant is refused');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L)', :'finance', :'a', 'standard', ''),
                       'RD400', 'reason_invalid', 'a price carries a reason');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L, %L)', :'finance', :'a', 'standard',
                              'r', now() - interval '1 second'),
                       'RD400', 'from_invalid', 'a price never starts in the past');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, -1, %L)', :'finance', :'a', 'standard', 'r'),
                       'RD400', 'amount_invalid', 'a price is 0 or more');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L)', :'finance', gen_random_uuid(),
                              'standard', 'r'),
                       'RD404', 'tenant_not_found', 'an unknown tenant');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L)', :'finance', :'a', 'nothing', 'r'),
                       'RD404', 'package_not_found', 'an unknown package');
select tap.throws_hint(format('select billing.tenant_price_set(%L, %L, %L, 1, %L)', :'ops', :'a', 'standard', 'r'),
                       'RD403', 'permission_denied', 'ops may not set prices');
select tap.throws_hint(format('select * from billing.tenant_prices_list(%L, %L)', :'owner', :'a'),
                       'RD403', 'not_staff', 'an owner may not list staff prices');

select is((select (trial_days, issue_settle, verify_mpesa, billing_from, version)::text
           from billing.settings_get(:'ops')),
          '(30,00:15:00,t,,1)', 'the seeded settings');
select is(billing.settings_set(:'super', 14, '{-3,0,5}', 21, '09:30', 30, 300000, 90, 1), 2,
          'a full update returns the new version');
select is((select (trial_days, reminder_days, reminder_at)::text from billing.settings_get(:'finance')),
          '(14,"{-3,0,5}",09:30:00)', 'and is read back');
select tap.throws_hint(format('select billing.settings_set(%L, 14, %L, 21, %L, 30, 300000, 90, 1)', :'super',
                              '{-3,0,5}', '09:30'),
                       'RD409', 'version_conflict', 'a stale version is refused');
select tap.throws_hint(format('select billing.settings_set(%L, 14, %L, 21, %L, 30, 300000, 90, 2)', :'super',
                              '{5,0}', '09:30'),
                       'RD400', 'settings_invalid', 'reminder steps increase');
select tap.throws_hint(format('select billing.settings_set(%L, 14, %L, 21, null, 30, 300000, 90, 2)', :'super',
                              '{0}'),
                       'RD400', 'settings_invalid', 'no field is null');
select tap.throws_hint(format('select billing.settings_set(%L, 14, %L, 21, %L, 30, 300000, 90, 2)', :'finance',
                              '{0}', '09:30'),
                       'RD403', 'permission_denied', 'finance may not set them');
select tap.throws_hint(format('select billing.settings_get(%L)', :'support'), 'RD403', 'permission_denied',
                       'support may not read them');

reset role;
insert into billing.accounts(tenant_id, account_no, next_starts_on, next_action_at)
values (:'a', '30000' || billing.damm_digit('30000'), :'d0', now() + interval '1 day'),
       (:'b', '40000' || billing.damm_digit('40000'), :'d0', now() + interval '1 day');
insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days, period_days,
                            mark_days, features)
values (:'a', :'d0', :'d0'::date + 30, 'billable', 'standard', 180000, 7, 30, 30, '{alerts,payments,reports}')
returning id as pa \gset
update billing.accounts set next_starts_on = :'d0'::date + 30 where tenant_id = :'a';
insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
values (:'a', :'pa', :'d0', 'RD-2026-000101', billing.day_start(:'d0'), :'d0'::date + 7, 180000);
set role rada_api;
select is(billing.settings_set(:'super', 14, '{-3,0,5}', 14, '09:30', 30, 300000, 90, 2), 3,
          'staff lower the pause');
reset role;
select ok((select next_action_at <= now() from billing.accounts where tenant_id = :'a'),
          'an account with an open invoice wakes, so its next action is recomputed under the new numbers');
select ok((select next_action_at > now() from billing.accounts where tenant_id = :'b'),
          'an account with nothing open sleeps on');
set role rada_api;

select is(billing.verify_mpesa_set(:'ops', false, 'Pull is not approved yet', 3), 4,
          'platform_settings switches verification');
select is((select verify_mpesa from billing.settings_get(:'super')), false, 'it is off');
select tap.throws_hint(format('select billing.verify_mpesa_set(%L, true, %L, 4)', :'finance', 'r'),
                       'RD403', 'permission_denied', 'billing rights are not enough (security''s remark)');
select tap.throws_hint(format('select billing.verify_mpesa_set(%L, true, %L, 3)', :'ops', 'r'),
                       'RD409', 'version_conflict', 'a stale version is refused');

select is(billing.billing_from_set(:'super', now() + interval '1 hour', 'go-live agreed', 4), 5,
          'staff set billing''s start');
select tap.throws_hint(format('select billing.billing_from_set(%L, %L, %L, 5)', :'super', now() + interval '5 minutes',
                              'r'),
                       'RD400', 'from_invalid', 'a start inside the settle window is refused');
reset role;
alter table billing.settings disable trigger settings_guard;
update billing.settings set billing_from = now() + interval '10 minutes' where id;
alter table billing.settings enable trigger settings_guard;
set role rada_api;
select tap.throws_hint(format('select billing.billing_from_set(%L, %L, %L, 5)', :'super', now() + interval '2 hours',
                              'r'),
                       'RD409', 'billing_started', 'once billing is about to start, its start never moves');
reset role;

select is((select string_agg(what, ',' order by id) from audit.log
           where what like 'billing.%' and actor in (:'super', :'finance', :'ops')),
          'billing.package_upsert,billing.package_upsert,billing.package_terms_set,billing.package_terms_set,'
          'billing.package_feature_set,billing.package_feature_set,billing.tenant_price_set,billing.tenant_price_set,'
          'billing.settings_set,billing.settings_set,billing.verify_mpesa_set,billing.billing_from_set',
          'each change is audited once, and no retry or refusal is');

select * from finish();
