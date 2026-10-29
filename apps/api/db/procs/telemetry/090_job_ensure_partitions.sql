-- telemetry.job_ensure_partitions: create the monthly partitions of positions and raw_packets that are missing,
-- from the current UTC month to p_months_ahead months ahead.
-- Callers: rada_worker (daily), db/post_migrate.sql.
-- Parameters: p_months_ahead (clamped to 0..36).
-- Raises: RD409 default_partition_not_empty when rows for a month to create already sit in the default
-- partition (docs/runbooks/db-partition-maintenance.md says how to move them).
-- Invariants: idempotent; the only dynamic SQL in db/ apart from retention: identifiers are built with
-- format('%I') from a fixed parent name and to_char(month, 'YYYYMM'), bounds with %L from computed dates;
-- no parameter reaches an identifier.
-- dynamic-sql-reviewed-by: Benson Kimathi
create or replace function telemetry.job_ensure_partitions(p_months_ahead integer default 3)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_first date := date_trunc('month', now() at time zone 'UTC')::date;
    v_month date;
    v_from timestamptz;
    v_to timestamptz;
    v_name text;
    v_parent text;
    v_stray bigint;
    v_created integer := 0;
begin
    for v_parent in select unnest(array['positions', 'raw_packets']) loop
        for v_month in
            select (v_first + (g * interval '1 month'))::date
            from generate_series(0, greatest(0, least(coalesce(p_months_ahead, 3), 36))) g
        loop
            v_name := v_parent || '_' || to_char(v_month, 'YYYYMM');
            if exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
                       where n.nspname = 'telemetry' and c.relname = v_name) then
                continue;
            end if;
            v_from := v_month::timestamp at time zone 'UTC';
            v_to := (v_month + interval '1 month')::timestamp at time zone 'UTC';
            if v_parent = 'positions' then
                select count(*) into v_stray from telemetry.positions_default d where d.time >= v_from and d.time < v_to;
            else
                select count(*) into v_stray from telemetry.raw_packets_default d where d.received_at >= v_from and d.received_at < v_to;
            end if;
            if v_stray > 0 then
                raise exception 'default partition holds % rows for %', v_stray, v_name
                    using errcode = 'RD409', hint = 'default_partition_not_empty';
            end if;
            execute format('create table telemetry.%I partition of telemetry.%I for values from (%L) to (%L)',
                           v_name, v_parent, v_from, v_to);
            v_created := v_created + 1;
        end loop;
    end loop;
    return v_created;
end $$;
