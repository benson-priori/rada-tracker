-- Row level security for fleet. Every table is tenant-owned, so one policy shape covers them all: a row is
-- visible when the transaction bypasses RLS (staff and worker procedures set app.bypass_rls = on at entry) or
-- when it belongs to the tenant in app.tenant_id (set by tenancy.assert_member). Policies apply to rada_owner
-- too (force row level security).
drop policy if exists tenant_rows on fleet.vehicles;
create policy tenant_rows on fleet.vehicles as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.vehicle_payment_targets;
create policy tenant_rows on fleet.vehicle_payment_targets as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.vehicle_devices;
create policy tenant_rows on fleet.vehicle_devices as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.zone_sets;
create policy tenant_rows on fleet.zone_sets as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.zones;
create policy tenant_rows on fleet.zones as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.learned_places;
create policy tenant_rows on fleet.learned_places as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.learned_place_visits;
create policy tenant_rows on fleet.learned_place_visits as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));


drop policy if exists tenant_rows on fleet.auto_zones;
create policy tenant_rows on fleet.auto_zones as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.zone_overrides;
create policy tenant_rows on fleet.zone_overrides as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.auto_night_spots;
create policy tenant_rows on fleet.auto_night_spots as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.zone_routes;
create policy tenant_rows on fleet.zone_routes as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.zone_route_checkpoints;
create policy tenant_rows on fleet.zone_route_checkpoints as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on fleet.stage_suggestions;
create policy tenant_rows on fleet.stage_suggestions as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
