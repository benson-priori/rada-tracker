-- audit: append-only. Nobody, including rada_owner, can update or delete rows.
create table audit.log(
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    actor uuid,
    tenant uuid,
    what text not null,
    meta jsonb not null default '{}'::jsonb
);
create index audit_log_by_tenant on audit.log(tenant, id);
create index audit_log_by_actor on audit.log(actor, id);

create function audit.block_change() returns trigger language plpgsql as $$
begin
    raise exception 'audit.log is append-only' using errcode = 'RD403', hint = 'audit_immutable';
end $$;
create trigger audit_log_immutable before update or delete on audit.log
    for each row execute function audit.block_change();
create trigger audit_log_no_truncate before truncate on audit.log
    for each statement execute function audit.block_change();
