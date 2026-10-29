-- identity.rate_limit_hit, identity.budget_hit, core.security_alert and the pruning jobs: the sliding window is
-- exact, the counters are atomic, the hot paths can use their indexes, and an alert lands on the outbox.
select plan(16);

select is((select r.allowed from identity.rate_limit_hit('tap:a', 60, 2) r), true, 'the first hit is allowed');
select is((select r.count from identity.rate_limit_hit('tap:a', 60, 2) r), 2, 'the second hit is counted');
select is((select r.allowed from identity.rate_limit_hit('tap:a', 60, 2) r), false, 'the third hit in the window is refused');
select ok((select r.retry_after from identity.rate_limit_hit('tap:a', 60, 2) r) between 1 and 61,
          'retry_after is the wait in whole seconds');
select is((select r.allowed from identity.rate_limit_hit('tap:b', 60, 2) r), true, 'another key has its own window');
update identity.rate_limit_hits set at = now() - interval '2 minutes' where key = 'tap:a';
select is((select r.allowed from identity.rate_limit_hit('tap:a', 60, 2) r), true, 'hits outside the window are forgotten');
select is((select count(*) from identity.rate_limit_hits where key = 'tap:a'), 1::bigint,
          'and deleted, so the table stays bounded');
select is((select p.hits from identity.job_prune_rate_limits() p), 0, 'the prune job leaves live windows alone');

select tap.throws_hint('select * from identity.rate_limit_hit(''tap:c'', 0, 5)', 'RD400', 'window_invalid', 'a zero window is refused');
select tap.throws_hint('select * from identity.rate_limit_hit('''', 60, 5)', 'RD400', 'key_invalid', 'an empty key is refused');

set local enable_seqscan = off;
select tap.explain_text('select * from identity.rate_limit_hits h where h.key = ''tap:a'' and h.at > now()') as rl_plan \gset
select ok(:'rl_plan' like '%rate_limit_hits_by_key%', 'the sliding window reads its index: ' || replace(:'rl_plan', chr(10), ' | '));
select tap.explain_text(format('select * from identity.sessions s where s.token_hash = %L', tap.hash('x'))) as s_plan \gset
select ok(:'s_plan' like '%sessions_token_hash_key%', 'the per-request session lookup reads its unique index: ' || replace(:'s_plan', chr(10), ' | '));
reset enable_seqscan;

select tap.mk_user('owner_user') as owner \gset
select is((select b.count from identity.budget_hit(:'owner', current_date, 2) b), 1, 'the first action of the day counts one');
select is((select b.allowed from identity.budget_hit(:'owner', current_date, 2) b), true, 'the second is still allowed');
select is((select b.allowed from identity.budget_hit(:'owner', current_date, 2) b), false, 'the third exhausts the budget');

select core.security_alert('refresh_reuse', 'high', :'owner', '{"session_id": "x"}') as alert_id \gset
select is((select count(*) from core.events e
           where e.id = :'alert_id' and e.type = 'security.alert' and e.aggregate = 'security:refresh_reuse'
             and e.payload ->> 'severity' = 'high'),
          1::bigint, 'an alert is an outbox event the worker can claim');

select * from finish();
