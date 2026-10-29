-- Outbox after a dump restored into a new cluster: stored xids above anything this cluster has assigned mark the
-- restore; the rebase loses no pending event, keeps nothing new behind a cursor, and is a no-op otherwise.
-- Old-cluster rows are simulated with xids far above this cluster's counter; the restored order is the review's
-- case: a consumer at (X+100, a) with (X+101, b) pending and b < a.
select plan(20);

delete from core.event_cursors;
delete from core.events;
insert into core.events(aggregate, type, xid) values ('r', 'r.normal', '10');
insert into core.event_cursors(consumer, last_xid, last_id) values ('r0', '10', 0);
select is(core.events_rebase(), 0::bigint, 'nothing from another cluster: the rebase is a no-op');
select is((select last_xid::text || ':' || last_id from core.event_cursors where consumer = 'r0'), '10:0',
          '... and moves no cursor');
delete from core.event_cursors;
delete from core.events;

insert into core.events(aggregate, type, xid) values ('r', 'r.old_acked', '1000000000050');
insert into core.events(aggregate, type, xid) values ('r', 'r.pending', '1000000000101');
insert into core.events(aggregate, type, xid) values ('r', 'r.acked', '1000000000100') returning id as a \gset
insert into core.events(aggregate, type, xid) values ('r', 'r.after_restore', '30');
insert into core.event_cursors(consumer, last_xid, last_id) values ('r1', '1000000000100', :a);
insert into core.event_cursors(consumer, last_xid, last_id)
select 'r2', '1000000000101', id from core.events where type = 'r.pending';
select ok(core.events_from_another_cluster(), 'xids above this cluster''s counter mark a restore');

set role rada_worker;
select is(array(select type from core.events_claim('r1', 10)), array['r.pending', 'r.acked', 'r.after_restore'],
          'the pending event and the one written after the restore are delivered; the acked one between comes again');
select is(array(select type from core.events_claim('r2', 10)), array['r.acked', 'r.after_restore'],
          'a cursor past every restored event gets what was written after the restore, and the acked one again');
select is((select backlog from core.events_backlog() where consumer = 'r1'), 3::bigint,
          'the backlog counts them');
select throws_ok($$select core.events_rebase()$$, '42501', null, 'the worker cannot call the rebase directly');
reset role;
select ok(not core.events_from_another_cluster(), 'after the rebase nothing marks a restore');
select is((select string_agg(type || ':' || xid::text, ',' order by id) from core.events),
          'r.old_acked:0,r.pending:0,r.acked:0,r.after_restore:30',
          'every restored event took xid 0, and the one written in this cluster kept its own');
select is((select string_agg(consumer || '=' || last_xid::text, ',' order by consumer) from core.event_cursors),
          'r1=0,r2=0', 'every cursor took xid 0');
select is((select count(*) from core.events where type = 'r.old_acked'), 1::bigint, 'nothing was deleted');
select is(core.events_rebase(), 0::bigint, 'a second rebase is a no-op');

update core.event_cursors set last_xid = '1000000000300', claimed_xid = '1000000000300', claimed_id = last_id;
insert into core.events(aggregate, type, xid) values ('r', 'r.after_second_restore', '40');
update core.events set created_at = now() - interval '30 days';
set role rada_worker;
select is(core.job_prune_events(interval '7 days'), 1::bigint,
          'the prune job rebases first: only the event both cursors had passed goes, not those written since');

reset role;
select is((select count(*) from core.event_cursors where claimed_xid is not null), 0::bigint,
          'the rebase forgets what a claim delivered in the other cluster, so an ack needs a new claim');

delete from core.event_cursors;
delete from core.events;
insert into core.events(aggregate, type, xid) select 'r', 'r.bulk', '1000000000500' from generate_series(1, 10010);
insert into core.event_cursors(consumer, last_xid, last_id) values ('r3', '1000000000400', 0);
insert into core.event_cursors(consumer, claimed_xid, claimed_id) values ('r4', '1000000000400', 0);
select is(core.events_rebase(5), 5::bigint, 'a rebase with a limit rewrites that many events');
select is((select last_xid::text || ':' || last_id || ':' || coalesce(claimed_xid::text, 'none')
           from core.event_cursors where consumer = 'r4'), '0:0:none',
          'a cursor that only claimed in the other cluster keeps its place and forgets the claim');
select ok(core.events_from_another_cluster(), 'and the restore stays marked until the rest are rewritten');
select is((select last_xid::text || ':' || last_id from core.event_cursors where consumer = 'r3'), '0:0',
          'the restored cursor moved in the first call, while the events still had their old xids');
set role rada_worker;
select is((select count(*) from core.events_claim('r3', 10)), 0::bigint,
          'a claim rewrites the next batch and delivers nothing while restored events remain');
select is((select count(*) from core.events_claim('r3', 10)), 10::bigint, 'the claim after the last batch delivers');
reset role;

select * from finish();
