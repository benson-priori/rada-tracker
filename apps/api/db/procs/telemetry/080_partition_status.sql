-- telemetry.partition_months: the monthly partitions of a telemetry table, derived from their names.
-- Callers: procedures only (partition jobs and status).
-- Parameters: p_parent ('positions' or 'raw_packets').
-- Raises: nothing.
-- Invariants: partitions are named <parent>_YYYYMM over UTC months; anything else under the parent is ignored.
create or replace function telemetry.partition_months(p_parent text)
returns table(relname text, month date)
language sql stable
security definer set search_path = pg_catalog
as $$
    select c.relname::text, to_date(substr(c.relname::text, length(p_parent) + 2, 6), 'YYYYMM')
    from pg_inherits i
    join pg_class c on c.oid = i.inhrelid
    join pg_class p on p.oid = i.inhparent
    join pg_namespace n on n.oid = p.relnamespace
    where n.nspname = 'telemetry' and p.relname = p_parent
      and c.relname::text ~ ('^' || p_parent || '_[0-9]{6}$')
$$;

-- telemetry.partition_status: headroom per partitioned telemetry table.
-- Callers: rada_worker (metrics, ops.health).
-- Parameters: none.
-- Raises: nothing.
-- Invariants: months_ahead counts partitions after the current UTC month; default_rows must stay 0 (rows there
-- mean the partition job did not run in time).
create or replace function telemetry.partition_status()
returns table(relation text, partitions integer, months_ahead integer, default_rows bigint)
language plpgsql stable
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_month date := date_trunc('month', now() at time zone 'UTC')::date;
begin
    return query
        select 'telemetry.positions'::text,
               (select count(*)::integer from telemetry.partition_months('positions')),
               (select count(*)::integer from telemetry.partition_months('positions') m where m.month > v_month),
               (select count(*) from telemetry.positions_default)
        union all
        select 'telemetry.raw_packets'::text,
               (select count(*)::integer from telemetry.partition_months('raw_packets')),
               (select count(*)::integer from telemetry.partition_months('raw_packets') m where m.month > v_month),
               (select count(*) from telemetry.raw_packets_default);
end $$;
