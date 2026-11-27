-- A person's identity is no longer their role: identity.user_roles holds every kind a user holds, so one account can
-- be staff and a fleet owner at once. users.kind and users.staff_role stay as the legacy primary role and no longer
-- gate anything through constraints.
create table identity.user_roles(
    user_id uuid not null references identity.users(id) on delete cascade,
    kind text not null check (kind in ('owner_user', 'technician', 'staff')),
    role text,
    primary key (user_id, kind),
    constraint user_roles_role_by_kind check (
        (kind = 'staff' and role in ('super', 'ops', 'finance', 'support'))
        or (kind = 'technician' and role in ('in_house', 'contractor'))
        or (kind = 'owner_user' and role is null))
);

insert into identity.user_roles(user_id, kind, role)
select u.id, u.kind, u.staff_role from identity.users u;

alter table identity.users drop constraint users_role_by_kind;
alter table identity.users drop constraint users_password_only_staff;

create or replace function identity.users_sync_role()
returns trigger
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    insert into identity.user_roles(user_id, kind, role) values (new.id, new.kind, case when new.kind = 'owner_user' then null else new.staff_role end)
    on conflict (user_id, kind) do update set role = excluded.role;
    return null;
end $$;

create trigger users_sync_role after insert or update of kind, staff_role on identity.users
    for each row execute function identity.users_sync_role();

drop function if exists identity.user_contact(uuid);
