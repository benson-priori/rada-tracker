-- devices.to_device_t / devices.to_command_t: map a table row to the published composite, in one place.
-- Callers: procedures only. Pure.
-- Parameters: the row.
-- Raises: nothing.
-- Invariants: the composite attribute order is the contract (db/types/devices.sql); rows never leak other columns;
-- a command's text and answer pass through devices.mask_secrets, so no reader sees a tracker's access secrets.
create or replace function devices.to_device_t(d devices.devices)
returns devices.device_t
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select (d.imei, d.model, d.sim_iccid, d.firmware, d.profile, d.status, d.tenant_id, d.plate, d.first_seen,
            d.last_seen, d.peer, d.online, d.quarantined, d.attested_iccid, d.attested_at, d.commissioned_at,
            d.created_at)::devices.device_t
$$;

create or replace function devices.to_command_t(c devices.commands)
returns devices.command_t
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select (c.id, c.imei, c.tenant_id, devices.mask_secrets(c.command), c.status, c.source, c.actor, c.created_at,
            c.sent_at, c.answered_at, devices.mask_secrets(c.response))::devices.command_t
$$;
