# ADR-0032: The outbox delivers in commit-safe order

## Status

Accepted, 2026-10-23. Covers `core.events` and its four worker procedures (migration 0021). Signatures unchanged.

## Context

`core.events` is the outbox every module writes to inside its own transaction, and the worker reads it with one
cursor per consumer. Billing starts from `install.job_activated`, owners are told about reversals from
`payments.reversed`, and alerts and learned places come from `trips.trip_closed`. The outbox promises at-least-once
delivery, and every consumer relies on that promise.

The cursor was the event `id`, an identity value taken when the row is inserted, not when its transaction commits.
The API and the worker both append, so two open writers at once are the normal case. If transaction A appends id
1 and is still open while B appends id 2 and commits, the worker claims 2 and acks it. When A commits, id 1 is
behind the cursor and is never delivered. App proved it with two connections
(`tests/core/test_outbox_pg.py::test_an_event_committed_late_is_not_skipped`). A lost `install.job_activated` is a
customer who is never billed.

## Decision

Each event records the transaction that wrote it: `xid xid8 default pg_current_xact_id()`. This is the top-level
transaction, even when the append happens inside a subtransaction. A claim reads the horizon,
`pg_snapshot_xmin(pg_current_snapshot())`: every transaction below it has finished, and every transaction that can
still commit is at or above it. The claim delivers only events below the horizon, in `(xid, id)` order. The cursor
is the pair `(last_xid, last_id)`. An ack moves the cursor to the acked event's pair, never backwards, and ignores
an id that a claim could not have delivered. The backlog and the prune job compare on the pair.

The horizon is read in its own statement before the query, so the query's snapshot is the newer of the two. A
transaction below the horizon had already finished when the query looked, so its events are visible to it.

Rows written before the migration take `xid = 0`, and so do existing cursors, with `last_id` unchanged. The
`alter table` waits for every open writer, so all those rows are committed. Ordered among themselves by `id`, they
keep exactly the old order: nothing already acked is delivered again, and nothing pending is skipped. App proposed
giving them the migration's own xid instead. That would skip one event: a transaction that took its xid before the
migration and appended after it would land behind every cursor. With 0, it lands ahead of them.

## Consequences

- An event can no longer be lost to commit order; an open writer only delays the events behind it. The delay is
  bounded by the role timeouts: statements get 2 s, 5 s and 60 s for the listener, api and worker, and an idle
  transaction 30 s for api and 300 s for worker. A migration holds delivery for as long as it runs. A backlog that
  grows while the worker runs means a long open writer; `events_backlog` now counts events that are committed but
  still waiting.
- Order within one transaction is exact. Across transactions it is the order in which they began writing, which
  is usually commit order but not always. Suppose A writes something, then waits on a row lock held by B, and B
  appends and commits before A appends: A's event is delivered first. No current consumer infers state from the
  order of events across transactions. Each one either acts on one event (billing per job, a notice per reversal,
  an alert per trip) or reads the current state. The contract now says so.
- An event appended in the claimer's own transaction is never delivered by that claim. The pgTAP file simulates
  committed writers with explicit old xids.

## Rejected

- **An xid filter with `id` order.** A transaction can take its xid before another one and its event id after it,
  so a filter alone still lets the cursor pass an id that commits later.
- **One lock around every append.** It would deliver in commit order exactly, but it is a process-wide lock on
  the request path.
- **Commit timestamps (`track_commit_timestamp`).** This needs a server setting we do not control on a managed
  cluster. Two commits can also share a timestamp, and a commit becomes visible after its timestamp is taken, so
  the same race comes back.
- **Logical decoding.** It gives exact commit order, but it is a replication slot to operate, and it holds WAL when
  the worker stops. It is out of proportion for the MVP.

## Fool pass

- "A long transaction stalls every notification." True, and that is the cost of never losing one. The role
  timeouts bound it. A stuck writer shows up as a growing backlog, not as a silent gap.
- "A read-only report that runs for minutes stalls delivery too." No. A transaction without an xid does not lower
  `pg_snapshot_xmin`; only writers count.
- "xid wraparound reorders events." No: `xid8` is the 64-bit epoch-extended id and never wraps.
- "A worker acks an id it guessed, ahead of an open writer." Ignored: the ack checks that the event is below the
  horizon.
- "Rows from before the migration are delivered twice, or skipped." Neither: they take xid 0, cursors take xid 0,
  and their order stays `id`. `db/tests/core/events.sql` asserts it with a pre-existing cursor.
- "The test that proves the loss passes by accident." It ran as a strict xfail and failed before this change. It
  passes now with the marker removed, so it would fail again if the loss came back.

## Amendment 2026-10-23: restores into a new cluster, and the horizon is cluster-wide

App's review of 0021 found two gaps.

**A dump restored into a new cluster.** `pg_dump` keeps the stored `xid8` values, but a new cluster counts its own
xids from about a thousand. Every event written after such a restore would sort behind every cursor: never
claimed, missing from the backlog, and pruned after 7 days. Managed point-in-time recovery is physical and keeps
the xid counter, so it is safe. A dump restored after losing the account, the region or a droplet with local
Postgres is not.

Decision: `core.events_rebase()`. In the cluster that wrote them, no committed xid can be at or above the
snapshot's `xmax`. Only this transaction's own rows can, and they are left out. So a stored event or cursor xid at
or above it marks a restore (`core.events_from_another_cluster()`), and nothing else triggers the rebase.

When it fires, the rebase:
1. takes the table lock, which waits for open writers and keeps new ones out, and checks again under it;
2. moves each cursor to just before the first event still pending for it, and never past its own `last_id`;
3. gives every event and every cursor xid 0.

Every pending event, and every event written since the restore (its id is above every restored id), lands after
the cursor. The price is redelivery of the few acked events between a cursor's first pending id and its
`last_id`, which at-least-once already allows. The rebase is called:
- from `db/post_migrate.sql`, because every restore path ends with a migrate;
- at the start of `events_claim`, so a worker that starts before the migrate heals the outbox instead of losing
  events;
- at the start of `job_prune_events`, so an event written since the restore is never pruned as acked.

When nothing came from another cluster, the check costs two index reads. It logs a warning with the counts.

Rejected: app's epoch column ahead of the pair. It is exact and redelivers nothing, but it adds a column and a
lookup to every append and a third key to every comparison, for an event that happens once in a disaster.
Renumbering without moving the cursors back loses events, as app showed: a consumer at `(100, 5)` with `(101, 3)`
pending loses it when both drop to xid 0. Moving the cursor back to the first pending id is what makes the
renumbering safe.

**The horizon is cluster-wide.** `pg_snapshot_xmin` counts open writers in every database on the cluster, not
only ours. So an operator's `begin;` left open in psql, a migration, or the restore drill's `pg_restore` into
`rada_drill_*` on the same cluster holds delivery for its duration. This is a delay, not a loss, and
`oldest_pending` shows it. The role timeouts above bound only the process roles. The database now sets
`idle_in_transaction_session_timeout = 5min` for every other session on it (`radactl db init`). Sessions in
other databases are outside our reach; ops runs the drill with this in mind. A per-database horizon read from
`pg_stat_activity.backend_xid` was considered and rejected. Where a managed cluster hides other users' rows, the
horizon would be too high, and that fails by losing events.

A consequence for tests: an event is not claimable the instant its transaction commits if any older writer is
open anywhere on the cluster, for example another session's test run. A test that appends and then claims must
wait for delivery, not assume it.

Fool pass:
- "The rebase fires in a healthy cluster and redelivers." It cannot. A committed xid at or above `xmax` does not
  exist in the cluster that wrote it, and this transaction's own events are excluded. `db/tests/core/events.sql`
  appends and claims in one transaction without triggering it.
- "Two workers rebase at once." The second waits for the table lock, checks again, and finds nothing to do.
- "A worker acks, after the rebase, a batch it claimed before it." That needs a batch claimed in the old cluster
  and acked in the new one, across a dump restore that takes many minutes and drops every connection. Accepted,
  and noted.
- "The restore drill on the production cluster holds delivery for minutes." It does. Ops schedules and documents
  the drill accordingly.

## Amendment 2026-10-23 (second): the rebase at volume (db review DB-02)

The first rebase rewrote every event in one statement under an `exclusive` lock, from inside the claim. Measured by
the db reviewer: at 1M events the claim took 59.6 s and every ingest failed at 2 s; at 2M both the claim (60 s) and
the migrate (120 s) timed out and rolled back, so the outbox never healed and each retry blocked appends again.

Decision: the lock was never needed for order, only for "rebase once". New events have xids below this cluster's
xmax and the rewrite touches only xids at or above it, so the rewrite and the appends cannot meet. The rebase now
takes a transaction advisory lock instead, moves each restored cursor once (only a cursor whose own xid came from
another cluster moves, and after the move none does, so a second call cannot move it again over half-rewritten
rows), then rewrites at most `p_limit` restored events per call. Each claim and prune rewrites 10000 (about 0.6 s
at the measured rate), and the migrate rewrites all of them with no statement limit. Until the last one is
rewritten a claim returns no rows and the prune deletes nothing, because a delivery ordered across half-rewritten
xids could pass an event that has yet to move below the cursor. Events written in this cluster keep their xid.

Rejected: an epoch or a per-cluster floor compared in claim, ack, backlog and prune. It makes the cost independent
of N, but it puts a second ordering rule into four procedures for a path that runs once per restore; batching
keeps one rule. Rejected: `events_claim` raising until a migrate heals, because a worker started before the
migrate would stop delivering for good instead of healing slowly.

Consequences: a restore of 2M events heals over about 200 claims, during which nothing is delivered; ingest and
every append carry on. Run the migrate after a restore and it heals in one transaction.

## Amendment 2026-10-23 (third): registered consumers, an ack inside the claim, one claimer, and a durable park

App's A6 and the db review's DB-09, DB-12 and DB-13, agreed with app before any SQL (`requests-to-app.md`).

Observed:
- A6: a handler that always fails holds its consumer for ever, visible only as `oldest_pending`. App counts
  failures in process and flags `poisoned`, but a restart forgets the count and the event still blocks the stream.
- DB-09: a claim registered any name it was given. A typo, or an operator's peek under a new name, made a cursor
  at the head that pinned the prune until someone noticed.
- DB-12: an ack moved the cursor to any committed event below the horizon, even one no claim had delivered, so a
  stray id could skip events no handler saw.
- DB-13: a second claimer waited on the first one's cursor lock for up to the worker's 60 s statement limit.

Decision:
1. A cursor row is a registration. `events_register(consumer, start)` creates it at the head or the tail. The start
   has no default, at app's ask: a late business consumer on `tail` would skip events silently (billing on
   `install.job_activated` is the costly case), so the choice is made visibly at each call. Registering again is a
   no-op. Names follow one grammar, on the table. Retiring is owner-only. The claim first kept registering an
   unknown name at the head, so nothing turned red while the worker added its `register` calls; since step 3
   (2026-10-23, with worker) the claim, the ack and the end of a retry refuse an unregistered name
   (`consumer_unknown`), and `events_backlog` counts each consumer's parked events for the alert.
2. The cursor remembers the last event a claim delivered (`claimed_xid`, `claimed_id`; null when nothing past the
   cursor). An ack or a stream park beyond it is ignored or refused. A restore's rebase forgets a claimed pair
   from the other cluster, so the consumer claims again before it can ack.
3. The claim takes the cursor `for update skip locked`, so a second claimer gets no rows at once. One claimer per
   consumer stays the rule; the skip turns a breach of it into an empty batch instead of a 60 s stall.
4. A poisoned event is parked: `events_park` records it and moves the cursor past it in one transaction, but only
   for the consumer's next event and one a claim delivered, so a park cannot skip anything a handler never saw.
   The error is a code, never a message, which can carry payload data. An operator lists parks (no payload) and
   unparks one once the cause is fixed. A released event comes back on a separate retry channel
   (`events_claim_unparked`), and `events_parked_done` ends the park or `events_park` puts it back. The prune
   keeps parked events (a foreign key also stops it).

Rejected: re-delivering an unparked event by moving the cursor back. It would replay every event after it to the
consumer, out of the order the stream promised, and redo the work of each. Rejected: skip-and-log in the worker
with no record in the database, because a restart would lose which event was skipped. Rejected: parking any
event, not only the head. It lets a caller move past events a handler never saw.

Consequences: retried events arrive out of stream order, so a handler acts on one event or on current state, as
the Outbox already documents. A parked event survives the prune until its park ends or its consumer is retired,
so `events_parked_list` belongs on the operator's checks (`docs/runbooks/db-outbox.md`). A cursor that existed
before migration 0027 acks only after its next claim; at-least-once redelivers that batch once.
