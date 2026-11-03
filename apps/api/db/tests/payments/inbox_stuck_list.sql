-- The stuck-inbox read: only rows still new past payments.inbox_stuck_after(), oldest first, with their raw bytes,
-- for the worker's sweeper, which judges them through the webhook's own marks. A second mark is refused, so a
-- body is judged once. A row the sweeper could not judge is set aside to the back, so rows that never get a verdict
-- go round in turn behind the newer ones. Skip locked needs two sessions and is checked from Python.
select plan(17);

insert into payments.inbox(source, raw, received_at) values ('daraja_c2b', '\x7b2261223a317d', now() - interval '20 minutes')
returning id as a \gset
insert into payments.inbox(source, raw, received_at) values ('daraja_c2b', '\x7b7d', now() - interval '30 minutes')
returning id as b \gset
insert into payments.inbox(source, raw, received_at) values ('daraja_c2b', '\x7b7d', now() - interval '5 minutes')
returning id as fresh \gset
insert into payments.inbox(source, raw, received_at, status) values ('sms', '\x7b7d', now() - interval '40 minutes', 'unparseable')
returning id as judged \gset
select row(source, raw, received_at)::text as a_evidence from payments.inbox where id = :a \gset

set role rada_worker;
select is(array(select id from payments.inbox_stuck_list(10) where id in (:a, :b, :fresh, :judged)),
          array[:b, :a]::bigint[], 'stuck rows oldest first; a row the webhook may still judge and a judged row are left out');
select is(array(select id from payments.inbox_stuck_list(1)), array[:b]::bigint[], 'the limit is honoured');
select is((select raw from payments.inbox_stuck_list(10) where id = :a), '\x7b2261223a317d'::bytea,
          'the raw bytes come back as they arrived');
select tap.throws_hint($$select count(*) from payments.inbox_stuck_list(0)$$, 'RD400', 'limit_invalid',
                       'a limit below 1 is refused');
select tap.throws_hint($$select count(*) from payments.inbox_stuck_list(501)$$, 'RD400', 'limit_invalid',
                       'a limit above 500 is refused');
select lives_ok(format('select payments.inbox_sweep_failed(%s)', :b), 'the sweeper sets aside a row it could not judge');
select is(array(select id from payments.inbox_stuck_list(10) where id in (:a, :b)), array[:a, :b]::bigint[],
          'which then lists after the newer stuck row');
select payments.inbox_sweep_failed(:a);
select is(array(select id from payments.inbox_stuck_list(10) where id in (:a, :b)), array[:b, :a]::bigint[],
          'the rows set aside go round in the order they were set aside');
select payments.inbox_sweep_failed(:b);
select is(array(select id from payments.inbox_stuck_list(10) where id in (:a, :b)), array[:a, :b]::bigint[],
          'and a row set aside again goes to the back again');
select is((select row(source, raw, received_at)::text from payments.inbox_stuck_list(10) where id = :a), :'a_evidence',
          'the set-aside leaves the source, raw bytes and arrival time as they were');
select lives_ok(format('select payments.inbox_sweep_failed(x) from unnest(array[%s, 0]::bigint[]) x', :judged),
                'a judged or unknown row raises nothing');
select lives_ok(format('select payments.inbox_mark_unparseable(%s, %L)', :b, 'no trans id'),
                'the worker judges a stuck body through the webhook''s own mark');
select is(array(select id from payments.inbox_stuck_list(10) where id in (:a, :b)), array[:a]::bigint[],
          'a judged row is no longer stuck');
select tap.throws_hint(format('select payments.inbox_mark_parsed(%s, %L, %L::jsonb)', :b, 'QWE123',
                              '{"amount_cents": 100, "trans_time": "2026-10-23T08:00:00Z"}'),
                       'RD409', 'inbox_state', 'a second verdict on the same body is refused');
set role rada_api;
select throws_ok($$select count(*) from payments.inbox_stuck_list(10)$$, '42501', null,
                 'the api role cannot read stuck bodies');
select throws_ok(format('select payments.inbox_sweep_failed(%s)', :a), '42501', null, 'nor set one aside');

reset role;
select is((select swept_at from payments.inbox where id = :judged), null, 'and the judged row is left as it was');
select * from finish();
