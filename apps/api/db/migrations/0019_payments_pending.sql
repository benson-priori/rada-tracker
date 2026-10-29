-- payments: a fare is placed on a trip only once the trips around it are final.
-- A fare paid at the stage arrives before the engine has written the trip it pays for, so a payment whose vehicle
-- is known waits as pending until the vehicle's engine cursor has passed it, and only then is matched.
alter table payments.payments drop constraint payments_state_check;
alter table payments.payments add constraint payments_state_check
    check (state in ('pending', 'matched', 'unmatched', 'assigned', 'rejected', 'reversed'));
alter table payments.payments add constraint payments_pending_has_vehicle
    check (state <> 'pending' or (vehicle_id is not null and tenant_id is not null and trip_id is null));
create index payments_pending on payments.payments(vehicle_id, trans_time) where state = 'pending';
