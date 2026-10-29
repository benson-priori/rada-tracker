-- SEC-42: a staff account counts as a person for a two-person rule only 72 hours after its creation, its last role
-- change, its last reactivation, or a password or TOTP set by someone else. identity.staff_trusted reads the clock.

alter table identity.users add column trusted_from timestamptz not null default now();
update identity.users set trusted_from = greatest(created_at, updated_at);

create function identity.users_trust_reset() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if new.staff_role is distinct from old.staff_role
       or (new.status = 'active' and old.status is distinct from 'active') then
        new.trusted_from := now();
    end if;
    return new;
end $$;
create trigger users_trust_reset before update of staff_role, status on identity.users
    for each row execute function identity.users_trust_reset();
