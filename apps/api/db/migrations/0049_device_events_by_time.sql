-- A BRIN on telemetry.device_events(time), so the daily prune (telemetry.job_prune_device_events) stops reading every
-- event when nothing is old: its page is `time < cut`, and no index covered time. Events arrive close to time order
-- (a tracker flushing an offline buffer sends its oldest first, days late at most), so block ranges stay narrow: at
-- 500k events it is 24 kB against a btree's 11 MB, with the nothing-old prune within a few ms of the btree's. A range
-- is summarised at the autovacuum after it fills; until then it counts as matching and is read in full, and those are
-- only the newest ranges.
-- Left out on purpose: a partial btree on finished notifications' updated_at. Every send step writes updated_at, so
-- it would turn each into a non-HOT update for a scan that runs once a day.
create index device_events_by_time on telemetry.device_events using brin (time) with (autosummarize = on);
