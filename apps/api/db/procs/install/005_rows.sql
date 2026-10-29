-- install.request_row, install.job_row, install.technician_row: project a row onto its published composite type.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the id.
-- Raises: nothing (a null composite when the row is not visible).
-- Invariants: read-only. job_row carries the plate from the request, because a job may exist before the vehicle
-- does and a technician's screen shows the plate.
create or replace function install.request_row(p_request uuid)
returns install.request_t
language sql stable
security definer set search_path = pg_catalog, install
as $$
    select (r.id, r.tenant_id, r.vehicle_id, r.plate, r.contact_phone, r.notes, r.status,
            (select j.id from install.jobs j where j.request_id = r.id
             and j.status in ('scheduled', 'checks_running', 'live') order by j.created_at desc limit 1),
            r.created_by, r.created_at)::install.request_t
    from install.requests r where r.id = p_request
$$;

create or replace function install.job_row(p_job uuid)
returns install.job_t
language sql stable
security definer set search_path = pg_catalog, install
as $$
    select (j.id, j.tenant_id, j.request_id, j.vehicle_id, r.plate, j.technician_id, j.status, j.imei,
            j.scheduled_for, j.started_at, j.activated_at, j.returned_at, j.return_reason,
            j.created_at)::install.job_t
    from install.jobs j
    join install.requests r on r.id = j.request_id
    where j.id = p_job
$$;

create or replace function install.technician_row(p_user uuid)
returns install.technician_t
language sql stable
security definer set search_path = pg_catalog, install
as $$
    select (t.user_id, u.name, u.phone, u.staff_role, t.employer, t.fleets_allowed,
            exists (select 1 from identity.devices d where d.user_id = t.user_id and d.status = 'active'),
            t.active and u.status = 'active', t.created_at)::install.technician_t
    from install.technicians t
    join identity.users u on u.id = t.user_id
    where t.user_id = p_user
$$;
