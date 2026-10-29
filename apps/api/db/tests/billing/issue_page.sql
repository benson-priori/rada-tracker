-- billing.job_issue_invoices, a full page (section 6.1, L7), for db/tests/billing/issue_page.sql. Its own file, so
-- the backend's subtransaction cache is read inside its own transaction. Each due account is decided in one
-- begin ... exception block, which takes one subtransaction id, and a backend caches 64 before it overflows and every
-- snapshot in the cluster must look further. So one pass of 50 issuing accounts must add exactly 50 and stay cached:
-- a callee that gains a handler turns this red, and the limit's cap of 50 (limit_invalid above it) keeps a page
-- inside the cache. 50 tenants, each linked since August with an owner, all at the same start, 2026-09-02, after a
-- one-day trial.
-- Run it on a database where 0034 is already committed, as db/tests runs after the migrations. As a draft, that means
-- a disposable copy with check_issue.sql's loader (its first 27 lines) committed in a transaction of its own first:
-- the loader's type blocks take 16 subtransaction ids, so inline they would leave the page only 47 before overflow.
-- For the same reason the file has no throws_* case: each takes an id before the page. plan() takes the one it reports.
select plan(7);
select set_config('app.bypass_rls', 'on', true) \gset

create function pg_temp.pass(p_at timestamptz, p_limit integer default 50) returns text
language sql as $$
    select (r.opened, r.decided, r.issued, r.set_aside)::text from billing.job_issue_invoices(p_limit, p_at) r
$$;
-- Backend status is snapshotted once per transaction, so the snapshot is cleared before each read.
create function pg_temp.subxact() returns table(n integer, overflowed boolean)
language plpgsql as $$
begin
    perform pg_stat_clear_snapshot();
    return query
    select s.subxact_count, s.subxact_overflowed
    from pg_stat_get_backend_idset() b(id)
    cross join lateral pg_stat_get_backend_subxact(b.id) s
    where pg_stat_get_backend_pid(b.id) = pg_backend_pid();
end $$;
create function pg_temp.fleet(p_tenants integer) returns void
language plpgsql as $$
declare
    v_t uuid;
    v_v uuid;
begin
    for i in 1..p_tenants loop
        v_t := tap.mk_tenant('page ' || i);
        insert into tenancy.tenant_status_log(tenant_id, from_at, status) values (v_t, '2026-01-01 00:00+03', 'active');
        perform tap.mk_member(v_t, tap.mk_user('owner_user'), 'owner');
        insert into fleet.vehicles(tenant_id, plate) values (v_t, 'KPG ' || lpad(i::text, 3, '0') || 'A')
        returning id into v_v;
        insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
        values (v_t, v_v, '352' || lpad(i::text, 12, '0'), '2026-08-12 09:00+03');
    end loop;
end $$;

select tap.mk_user('staff') as staff \gset
insert into core.collection_shortcodes(shortcode, kind, label, added_by) values ('400200', 'paybill', 'Rada', :'staff');
select tap.advertise('400200');
alter table billing.settings disable trigger settings_guard;
update billing.settings set billing_from = '2026-09-01 00:00+03', trial_days = 1 where id;
alter table billing.settings enable trigger settings_guard;
select pg_temp.fleet(50);

select is(pg_temp.pass('2026-09-01 00:20+03'), '(50,0,0,0)',
          'the opening pass opens all 50 and decides nothing: opening spends the limit, and takes no subtransaction');
select n as subxact_before from pg_temp.subxact() \gset
select diag('subtransaction ids before the page, from the test''s own setup: ' || :subxact_before);

select is(pg_temp.pass('2026-09-02 00:20+03'), '(0,50,50,0)', 'one pass decides all 50 starts, each issuing');
select is((select n - :subxact_before from pg_temp.subxact()), 50,
          'one subtransaction id per account: nothing the page calls takes one of its own');
select is((select overflowed from pg_temp.subxact()), false, 'so the backend''s cache of 64 does not overflow');
select is((select count(*)::integer from billing.invoices i join billing.invoice_lines l on l.invoice_id = i.id
           where i.boundary_on = '2026-09-02' and l.kind = 'advance'), 50, 'each invoice carries its advance line');
select is((select count(*)::integer from alerts.notifications n where n.template = 'billing.invoice_issued'), 50,
          'each sends its issued SMS');
select is((select count(*)::integer from billing.accounts a where a.next_action_at is not null), 50,
          'and each account is settled, with a next reminder step');

select * from finish();
