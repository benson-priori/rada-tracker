-- The late-records re-run (W1-app): a position stored at or before a vehicle's engine cursor is one the live engine
-- will never read, because it reads only after its cursor. telemetry.ingest_batch queues that vehicle's operating day
-- here, and the worker later rebuilds the window around it (trips.rerun_window, trips.rerun_apply).
-- One row per vehicle and operating day. late_from is the earliest late position seen; revision grows with every
-- late batch, so an apply built from an older read of the row is refused and the row is served again. queued_at is
-- when the row was first queued, so the oldest is served first; touched_at is the last late batch, so the worker
-- waits for a buffered flush to finish before it rebuilds. It carries no tenant, like trips.history_spans, and no
-- role reads it directly.
create table trips.rerun_queue(
    vehicle_id uuid not null references fleet.vehicles(id),
    day date not null,
    late_from timestamptz not null,
    revision integer not null default 1 check (revision >= 1),
    queued_at timestamptz not null default now(),
    touched_at timestamptz not null default now(),
    primary key (vehicle_id, day)
);
create index rerun_queue_by_age on trips.rerun_queue(queued_at);
