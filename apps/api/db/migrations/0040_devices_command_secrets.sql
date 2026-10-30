-- A tracker's access secrets in its command history (security review 2026-10-29, T1 and T2): 3003 SMS login, 3004
-- SMS password and 802 Bluetooth PIN. A tenant's getparam may read only the parameters on
-- devices.tenant_readable_params, which staff policy may widen but never to those three. Once a command has left the
-- queue its text and the tracker's answer are stored masked by devices.mask_secrets, so the clear text lives only
-- while the listener has yet to send it; nothing resends a command once it is sent.
create table devices.tenant_readable_params(
    param_id integer primary key check (param_id between 0 and 65535 and param_id not in (3003, 3004, 802)),
    note text not null check (length(note) between 1 and 200)
);
insert into devices.tenant_readable_params(param_id, note) values
    (800, 'Bluetooth radio'), (1002, 'record sort order'), (2001, 'GPRS APN'), (2010, 'backup server mode');

create function devices.commands_mask() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    if new.status <> 'queued' then
        new.command := devices.mask_secrets(new.command);
        new.response := devices.mask_secrets(new.response);
    end if;
    return new;
end $$;
create trigger commands_mask before insert or update on devices.commands
    for each row execute function devices.commands_mask();
