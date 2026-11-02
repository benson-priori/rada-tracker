-- payments: a fare that expired unmatched because its tracker had not reported is placed once the data comes.
-- payments.job_process_inbox looks such fares up by vehicle and time, as it does pending ones (payments_pending).
create index payments_expired_loose on payments.payments(vehicle_id, trans_time)
    where state = 'unmatched' and trip_id is null and reason = 'no trip data for that time';
