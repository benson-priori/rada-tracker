-- alerts.member_muted, alerts.muted_kinds, alerts.member_switches: a member's own alert switches (internal).
-- Callers: procedures only. member_muted: alerts.notify_members, when it chooses the recipients, and
-- alerts.notification_claim_batch, when it sends to them, so the two apply one rule and a notice queued before the
-- member turned its kind off is not sent. muted_kinds: alerts.list_for_tenant. member_switches: the preferences
-- procedures.
-- Parameters: p_tenant and p_user (the membership); p_kind (an alert kind, null for a notice about no alert).
-- Raises: nothing.
-- Invariants: read-only, under the caller's RLS context. A kind is muted only by a row in alerts.member_muted, and
-- only kinds in alerts.switchable_kinds can have one, so a money, security, install or billing notice is never
-- muted. A null kind is never muted.
create or replace function alerts.member_muted(p_tenant uuid, p_user uuid, p_kind text)
returns boolean
language sql stable
set search_path = pg_catalog
as $$
    select exists (select 1 from alerts.member_muted m
                   where m.tenant_id = p_tenant and m.user_id = p_user and m.kind = p_kind)
$$;

create or replace function alerts.muted_kinds(p_tenant uuid, p_user uuid)
returns text[]
language sql stable
set search_path = pg_catalog
as $$
    select coalesce(array_agg(m.kind order by m.kind), '{}'::text[]) from alerts.member_muted m
    where m.tenant_id = p_tenant and m.user_id = p_user
$$;

create or replace function alerts.member_switches(p_tenant uuid, p_user uuid)
returns table(kind text, enabled boolean)
language sql stable
set search_path = pg_catalog
as $$
    select k.kind, not alerts.member_muted(p_tenant, p_user, k.kind)
    from alerts.switchable_kinds k
    order by k.sort
$$;

-- alerts.distance_m: the great-circle distance in metres between two points (internal), the haversine fleet.zone_at
-- computes inline. Null when any coordinate is null.
create or replace function alerts.distance_m(p_lat1 double precision, p_lon1 double precision,
                                             p_lat2 double precision, p_lon2 double precision)
returns double precision
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select 6371000 * 2 * asin(least(1.0, sqrt(
        sin(radians(p_lat2 - p_lat1) / 2) ^ 2
        + cos(radians(p_lat1)) * cos(radians(p_lat2)) * sin(radians(p_lon2 - p_lon1) / 2) ^ 2)))
$$;
