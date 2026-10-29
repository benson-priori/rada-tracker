-- core.events in commit-safe order. An identity id is taken before commit, so a cursor on id alone could pass an
-- event whose transaction was still open and never come back for it. Each event now records its writing
-- transaction, and a cursor is the pair (xid, id). Rows already here were all committed (this alter waits for every
-- writer) and take xid 0, as do existing cursors, so nothing acked is delivered again; a transaction that took its
-- xid before this migration and appends after it still lands ahead of every cursor.
alter table core.events add column xid xid8 not null default '0';
alter table core.events alter column xid set default pg_current_xact_id();
create index events_by_xid on core.events(xid, id);

alter table core.event_cursors add column last_xid xid8 not null default '0';
