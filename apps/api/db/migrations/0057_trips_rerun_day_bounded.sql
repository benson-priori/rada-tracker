-- The back-fill (trips.rerun_enqueue_days) queues whole operating days for the re-run. A day-bounded row's window ends
-- with its day (trips.rerun_window), so 28 queued days rebuild a day each rather than 28 windows each running to now;
-- a late record makes its row unbounded again, so that rebuild still runs to now.
alter table trips.rerun_queue add column day_bounded boolean not null default false;
