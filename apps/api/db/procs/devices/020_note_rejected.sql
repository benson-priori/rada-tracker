-- devices.note_rejected: count a refused tracker connection.
-- Callers: rada_listener; devices.session_started.
-- Parameters: p_imei (as received; only 1 to 20 digits are kept, anything else is counted under '!malformed'),
-- p_peer (ip:port, truncated to 64 chars).
-- Raises: nothing.
-- Invariants: the table stays bounded to plausible IMEIs plus one bucket; devices.job_prune_rejected ages rows out.
create or replace function devices.note_rejected(p_imei text, p_peer text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_imei text;
begin
    v_imei := case when p_imei ~ '^[0-9]{1,20}$' then p_imei else '!malformed' end;
    insert into devices.rejected_connections as r (imei, peer)
    values (v_imei, left(p_peer, 64))
    on conflict (imei) do update
        set attempts = r.attempts + 1, last_seen = now(), peer = excluded.peer;
end $$;
