-- The billing jobs' lock cap, for db/tests/billing/job_locks.sql: each job waits at most 1s on a lock, through its
-- function's own SET clause, so the cap ends with the call and never reaches the caller's transaction. That a held
-- lock skips the item is shown with two sessions in tests/billing/test_job_lock_skips_pg.py.
select plan(3);

select is(
    (select string_agg(p.proname, ', ' order by p.proname)
     from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'billing' and 'lock_timeout=1s' = any(p.proconfig)),
    'job_apply_receipts, job_invoice_reminders, job_issue_invoices, job_verify_receipts',
    'the four billing jobs, and only they, cap their lock waits at 1s');

set local lock_timeout = '7s';
select lives_ok(
    $$select 1 from billing.job_apply_receipts(1), billing.job_verify_receipts(1), billing.job_invoice_reminders(1),
                    billing.job_issue_invoices(1)$$,
    'each job runs on an empty queue under the cap');
select is(current_setting('lock_timeout'), '7s', 'the caller''s own lock_timeout is back once the jobs return');

select * from finish();
