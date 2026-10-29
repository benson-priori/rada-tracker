-- Outbox: delivery in (writing transaction, id) order and only below the horizon of open writers; unacked events
-- are redelivered; the cursor is the pair and never moves backwards; backlog and pruning compare on the pair.
-- Committed events are simulated with explicit transaction ids far below the horizon. An event appended through
-- core.events_append belongs to this test's own open transaction, the in-flight writer the horizon must hold back.
select plan(17);

insert into core.events(aggregate, type, xid) values ('v:1', 'tap.late', '20') returning id as late \gset
insert into core.events(aggregate, type, xid) values ('v:1', 'tap.early', '10') returning id as early \gset
set role rada_owner;
select core.events_append('v:1', 'tap.open') as open_id \gset
reset role;
select ok(:early > :late, 'the earlier transaction wrote the higher id');

set role rada_worker;
select core.events_register('tap', 'head');
select is(array(select type from core.events_claim('tap', 10)), array['tap.early', 'tap.late'],
          'delivered in writing-transaction order, and the open transaction''s event is held back');
select is(array(select type from core.events_claim('tap', 10)), array['tap.early', 'tap.late'],
          'redelivered until acked');
select is((select backlog from core.events_backlog() where consumer = 'tap'), 3::bigint,
          'backlog counts every event past the cursor, deliverable or not');

select core.events_ack('tap', :open_id);
select is((select last_id from core.events_backlog() where consumer = 'tap'), 0::bigint,
          'an ack of an event whose transaction is still open is ignored');
select core.events_ack('tap', 9223372036854775807);
select is((select last_id from core.events_backlog() where consumer = 'tap'), 0::bigint,
          'an ack of an unknown id is ignored');
select core.events_ack('tap', :late);
select is((select count(*) from core.events_claim('tap', 10)), 0::bigint, 'nothing deliverable after the ack');
select is((select backlog from core.events_backlog() where consumer = 'tap'), 1::bigint,
          'the open transaction''s event is still pending');
select core.events_ack('tap', :early);
select is((select last_id from core.events_backlog() where consumer = 'tap'), :late::bigint,
          'the cursor does not move back to an earlier transaction, though its id is higher');
reset role;
select is((select last_xid::text || ':' || last_id from core.event_cursors where consumer = 'tap'), '20:' || :late,
          'the cursor is the pair of the acked event');

insert into core.events(aggregate, type, xid) values ('v:0', 'tap.acked', '0') returning id as acked \gset
insert into core.events(aggregate, type, xid) values ('v:0', 'tap.legacy', '0');
insert into core.event_cursors(consumer, last_id) values ('tap-old', :acked);
set role rada_worker;
select is(array(select type from core.events_claim('tap-old', 10)), array['tap.legacy', 'tap.early', 'tap.late'],
          'a cursor from before the xid column keeps its place: older rows (xid 0) first, nothing acked comes back');
reset role;
delete from core.event_cursors where consumer = 'tap-old';

update core.events set created_at = now() - interval '30 days' where type like 'tap.%';
set role rada_owner;
select core.events_append('v:2', 'tap.three');
reset role;
insert into core.event_cursors(consumer) values ('tap-slow');
set role rada_worker;
select is(core.job_prune_events(interval '7 days'), 0::bigint, 'nothing pruned while a consumer has not acked');
reset role;
delete from core.event_cursors where consumer = 'tap-slow';
set role rada_worker;
select tap.throws_hint($$select core.job_prune_events(interval '7 days', 0)$$, 'RD400', 'limit_invalid',
                       'the batch is 1..100000');
select is(core.job_prune_events(interval '7 days', 3), 3::bigint,
          'events at or before the slowest cursor and older than keep are pruned, at most the limit per call');
select is(core.job_prune_events(interval '7 days', 3), 1::bigint,
          '... and the next call takes the rest, so a short batch means done');
reset role;
select is(array(select type from core.events where type like 'tap.%' order by id), array['tap.open', 'tap.three'],
          'events past the cursor survive, however old');
delete from core.event_cursors;
set role rada_worker;
select is(core.job_prune_events(interval '0'), 0::bigint, 'no consumer registered means nothing is pruned');

reset role;
select * from finish();
