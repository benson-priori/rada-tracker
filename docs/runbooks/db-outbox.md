# Runbook: outbox consumers and parked events

Schema `core` (ADR-0032 and its amendments; procedures in `apps/api/db/CONTRACT.md`, role `rada_worker`). The
worker reads `core.events` through one cursor per consumer. A handler that keeps failing on one event parks it,
and the stream goes on without it. Nothing is lost: a parked event stays in the database until an operator acts.
For a worker that stopped or a backlog that grows, start with `worker-backlog.md`.

## Normal operation

- Each consumer registers at start-up (`core.events_register`), with `head` for every business consumer.
- `select * from core.events_backlog()` gives each consumer's cursor, backlog and `parked` count. `parked` above 0 pages;
  an event released to retry no longer counts.
- `select * from core.events_parked_list()` should be empty. Each row is an event one consumer could not handle
  `attempts` times; `error` is the failure's code, never its message.

## Symptom: an event is parked

1. List the parks, as the worker role:
   ```sql
   select * from core.events_parked_list(null, 100);
   ```
2. Find the cause from `error`, `type` and the worker's logs around `parked_at`. Typical causes: a handler bug
   (fix and deploy it), a dependency that was down for longer than the retries (wait until it is back), or data the
   handler cannot accept (fix the data through the owning module's procedures, never by editing `core.events`).
3. Once the cause is fixed, release the event:
   ```sql
   select core.events_unpark('<consumer>', <event_id>);
   ```
   The worker's retry pass hands it to the handler again, out of stream order. Success ends the park; another
   failure parks it again with the new attempts. Unparking the same event twice is harmless.
4. Never move a cursor by hand and never delete from `core.events_parked`. A parked event that must not be
   handled at all stays parked, and you record why in the incident note.

## Retiring a consumer

A consumer that no longer runs (a renamed handler, a removed feature) still holds back the prune, so
`core.events` grows. Retiring it is irreversible: its cursor and its parked events go, and registering the name
again starts a new cursor.

1. Check that no worker uses the name any more (the release notes, `rada/worker`), and read its parks:
   ```sql
   select * from core.events_backlog() where consumer = '<consumer>';
   select * from core.events_parked_list('<consumer>', 1000);
   ```
2. On the droplet, as the owner:
   ```sql
   set role rada_owner;
   select core.events_retire('<consumer>');
   reset role;
   ```
   `RD404 consumer_unknown` means the name is wrong; check the spelling against `events_backlog`.
