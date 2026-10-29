-- Billing's tenant policies themselves, as the procedures meet them: every security-definer procedure runs as
-- rada_owner with RLS forced, so with app.bypass_rls off and app.tenant_id set to A, only A's rows are there, a row
-- with no tenant is not, and nothing is written for B. And no application role reads or writes a billing table.
-- Goes to db/tests/billing/policies.sql.
select plan(22);

select tap.mk_user('staff', 'finance') as staff \gset
select tap.mk_tenant() as a \gset
select tap.mk_tenant() as b \gset
select tap.mk_invoice(:'a') as ia \gset
select tap.mk_invoice(:'b') as ib \gset
insert into core.collection_shortcodes(shortcode, kind, label, added_by) values ('4123459', 'paybill', 'Main', :'staff');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
values ('TXPOL1', 'daraja_c2b', 5000, now(), current_date, '4123459', 'NOBODY', 'collection')
returning id as pay \gset
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, recorded_by)
values (:'a', 'cash', 'POL-A', 100000, now() - interval '1 hour', 'active', :'staff') returning id as ra \gset
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, recorded_by)
values (:'b', 'cash', 'POL-B', 100000, now() - interval '1 hour', 'active', :'staff') returning id as rb \gset
insert into billing.receipts(method, payment_id, reference, account_ref, amount_cents, paid_at, state, hold_reason)
values ('mpesa', :'pay', 'TXPOL1', 'NOBODY', 5000, now(), 'held', 'wrong_door');
insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
values (:'ra', :'ia', :'a', 1000, 'settle'), (:'rb', :'ib', :'b', 1000, 'settle');

create function pg_temp.others(p_table text, p_tenant uuid) returns bigint language plpgsql as $$
declare
    n bigint;
begin
    execute format('select count(*) from billing.%I where tenant_id is distinct from %L', p_table, p_tenant) into n;
    return n;
end $$;
create function pg_temp.all_rows(p_table text) returns bigint language plpgsql as $$
declare
    n bigint;
begin
    execute format('select count(*) from billing.%I', p_table) into n;
    return n;
end $$;
create temp table policed as
select c.relname::text as tbl
from pg_policy p join pg_class c on c.oid = p.polrelid join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'billing' and p.polname = 'tenant_rows';
grant select on policed to rada_owner;

select ok((select count(*) from policed) >= 11, 'billing has its tenant tables under tenant_rows');
select is((select string_agg(c.relname::text, ',' order by c.relname)
           from pg_class c join pg_namespace n on n.oid = c.relnamespace
           where n.nspname = 'billing' and c.relkind in ('r', 'p') and c.relname in (select tbl from policed)
             and not (c.relrowsecurity and c.relforcerowsecurity)), null,
          'every one has RLS on and forced, so the owner meets the policy too');
select is((select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
           cross join (values ('rada_api'), ('rada_worker'), ('rada_listener')) r(role)
           cross join (values ('select'), ('insert'), ('update'), ('delete'), ('truncate')) p(priv)
           where n.nspname = 'billing' and c.relkind in ('r', 'p', 'v')
             and has_table_privilege(r.role, c.oid, p.priv)), 0::bigint,
          'no application role holds any privilege on any billing table');
select is((select count(*) from billing.receipts where tenant_id is null), 1::bigint,
          'fixture: one held receipt with no tenant');

set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select string_agg(reference, ',' order by reference) from billing.receipts), 'POL-A',
          'tenant A sees its receipt, not B''s, and not the held one with no tenant');
select is((select string_agg(invoice_id::text, ',') from billing.allocations), :'ia',
          'tenant A sees only its allocation');
select is((select string_agg(id::text, ',') from billing.invoices), :'ia', 'tenant A sees only its invoice');
select is((select string_agg(tenant_id::text, ',') from billing.accounts), :'a', 'tenant A sees only its account');
select is((select string_agg(tenant_id::text, ',') from billing.periods), :'a', 'tenant A sees only its period');
select is((select string_agg(tbl || '=' || pg_temp.others(tbl, :'a'), ',' order by tbl)
           from policed where pg_temp.others(tbl, :'a') > 0), null,
          'no policed table shows a row of another tenant or of none');
with u as (update billing.receipts set amount_cents = amount_cents where id = :'rb' returning 1)
select is((select count(*) from u), 0::bigint, 'B''s receipt cannot be updated under A');
with d as (delete from billing.allocations where tenant_id = :'b' returning 1)
select is((select count(*) from d), 0::bigint, 'nor B''s allocation deleted');
select throws_ok(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state,
                          recorded_by) values (%L, 'cash', 'POL-B2', 1000, now() - interval '1 hour', 'active', %L)$q$,
                        :'b', :'staff'), '42501', null, 'a receipt for B is refused under A');
select lives_ok(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state,
                         recorded_by) values (%L, 'cash', 'POL-A2', 1000, now() - interval '1 hour', 'active', %L)$q$,
                       :'a', :'staff'), 'the same receipt for A is written');
select throws_ok(format($q$update billing.receipts set tenant_id = %L where id = %L$q$, :'b', :'ra'), '42501', null,
                 'A''s receipt cannot be moved to B under A');
select throws_ok(format($q$insert into billing.receipts(method, reference, account_ref, amount_cents, paid_at, state,
                          hold_reason, payment_id) values ('mpesa', 'TXPOL1', 'NOBODY', 5000, now(), 'held',
                          'wrong_door', %L)$q$, :'pay'), '42501', null,
                 'a receipt with no tenant is refused under A (only the bypass writes one)');

select set_config('app.tenant_id', :'b', true);
select is((select string_agg(reference, ',' order by reference) from billing.receipts), 'POL-B',
          'tenant B sees only its receipt');

select set_config('app.tenant_id', '', true);
select is((select string_agg(tbl || '=' || pg_temp.all_rows(tbl), ',' order by tbl)
           from policed where pg_temp.all_rows(tbl) > 0), null, 'with no tenant set, no policed table shows a row');
select set_config('app.tenant_id', 'not-a-uuid', true);
select throws_ok('select count(*) from billing.receipts', '22P02', null,
                 'a malformed tenant id fails closed, it does not widen');
select set_config('app.tenant_id', '', true);

select set_config('app.bypass_rls', 'on', true);
select is((select count(*) from billing.receipts where reference in ('POL-A', 'POL-B', 'TXPOL1')), 3::bigint,
          'with the bypass on, the jobs see every receipt');
select set_config('app.bypass_rls', 'off', true);
reset role;

set local role rada_api;
select throws_ok('select count(*) from billing.receipts', '42501', null, 'rada_api cannot read receipts');
reset role;
set local role rada_worker;
select throws_ok('select count(*) from billing.allocations', '42501', null, 'nor rada_worker allocations');
reset role;

select * from finish();
