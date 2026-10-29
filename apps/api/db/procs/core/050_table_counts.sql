-- core.table_counts: exact row count of every application table, for the backup manifest and the restore drill.
-- Callers: rada_owner only (the backup job and the restore drill connect as the owner); no process role.
-- Parameters: none.
-- Raises: nothing.
-- Invariants: one row per base table in the application schemas; a partitioned table appears once, as the parent,
-- with the sum of its partitions; counts are exact (count(*)), never pg_class estimates, because a restored copy
-- has no statistics yet. Includes core.schema_migrations and core.proc_versions so the drill can compare versions.
-- Dynamic SQL: identifiers come from pg_class and pg_namespace only, through format('%I.%I'); no parameter exists.
-- dynamic-sql-reviewed-by: Benson Kimathi
create or replace function core.table_counts()
returns table(schema_name text, relation text, rows bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    r record;
    v_rows bigint;
begin
    perform set_config('app.bypass_rls', 'on', true);
    for r in
        select n.nspname, c.relname
        from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where c.relkind in ('r', 'p') and not c.relispartition
          and n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry',
                            'trips', 'payments', 'alerts', 'billing', 'reports')
        order by n.nspname, c.relname
    loop
        execute format('select count(*) from %I.%I', r.nspname, r.relname) into v_rows;
        schema_name := r.nspname;
        relation := r.relname;
        rows := v_rows;
        return next;
    end loop;
end $$;
