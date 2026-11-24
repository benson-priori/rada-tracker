-- core.events_rebase after a restore: a call with a limit rewrites the lowest (xid, id) first, so the events of an
-- earlier xid go before a later xid's, even when the later xid's ids are lower. Index scans are off, so the order
-- comes from the procedure's order by and not from events_by_xid happening to return rows in order.
select plan(4);
set local enable_indexscan = off;
set local enable_indexonlyscan = off;
set local enable_bitmapscan = off;

delete from core.event_cursors;
delete from core.events;
insert into core.events(aggregate, type, xid) select 'o', 'o.later_xid', '1000000000600' from generate_series(1, 3);
insert into core.events(aggregate, type, xid) select 'o', 'o.earlier_xid', '1000000000500' from generate_series(1, 6);

select is(core.events_rebase(5), 5::bigint, 'one call rewrites at most the limit');
select is((select array_agg(id order by id) from core.events where xid = '0'),
          (select array_agg(id order by id)
           from (select id from core.events where type = 'o.earlier_xid' order by id limit 5) x),
          'the earlier xid goes first, by id within it, although the later xid has the lower ids');
select is(core.events_rebase(2), 2::bigint, 'the next call rewrites the next page');
select is((select array_agg(id order by id) from core.events where xid <> '0'),
          (select array_agg(id order by id)
           from (select id from core.events where type = 'o.later_xid' order by id desc limit 2) x),
          'the last of the earlier xid, then the later xid''s lowest id; its other two wait');

select * from finish();
