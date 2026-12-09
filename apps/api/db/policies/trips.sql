-- Row level security for trips. Every table is tenant-owned. The worker reads and writes under bypass, because
-- the engine works vehicle by vehicle across tenants and the tenant comes from the vehicle, not from a caller.
drop policy if exists tenant_rows on trips.engine_states;
create policy tenant_rows on trips.engine_states as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.trips;
create policy tenant_rows on trips.trips as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.expected_takings;
create policy tenant_rows on trips.expected_takings as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

-- vehicle_days holds closed trips only: the readers add a vehicle's live trip from trips.trips, through trips_live.
drop policy if exists tenant_rows on trips.odometer_days;
create policy tenant_rows on trips.odometer_days as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.vehicle_days;
create policy tenant_rows on trips.vehicle_days as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.trip_events;
create policy tenant_rows on trips.trip_events as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.trip_checkpoints;
create policy tenant_rows on trips.trip_checkpoints as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.excursions;
create policy tenant_rows on trips.excursions as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.tenant_engine;
create policy tenant_rows on trips.tenant_engine as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.route_norms;
create policy tenant_rows on trips.route_norms as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.noise_visibility;
create policy tenant_rows on trips.noise_visibility as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.rules_previews;
create policy tenant_rows on trips.rules_previews as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.rules_proposal_termini;
create policy tenant_rows on trips.rules_proposal_termini as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.rules_preview_trips;
create policy tenant_rows on trips.rules_preview_trips as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on trips.rules_adoptions;
create policy tenant_rows on trips.rules_adoptions as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
