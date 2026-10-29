-- trips: the payment alert rule reads every tenant's trips that ended in the last few hours, every few minutes.
-- Without this index that is a scan of the whole trips table; with it, the read grows with the window.
create index trips_by_ended_at on trips.trips(ended_at) where ended_at is not null;
