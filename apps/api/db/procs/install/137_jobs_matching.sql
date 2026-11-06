-- install.jobs_matching: the jobs a scoped filter reaches, soonest first, so the list and its count cannot disagree
-- (internal).
-- Callers: install.jobs_list and install.jobs_count, after install.jobs_scope.
-- Parameters: p_filter: status, technician_id, from, to, q (any part of the plate or the IMEI, any case, spaces
-- ignored); p_limit and p_offset, null and 0 for every match. They are applied here, not by the caller: the pinned
-- search_path stops the planner inlining this function, so a limit outside it would read every job to show one page.
-- Raises: nothing.
-- Invariants: read-only. q is compared as literal text, so a % or _ in it matches only itself. The id settles equal
-- scheduled times, so the order is total and no job appears on two pages of an unchanged list.
create or replace function install.jobs_matching(p_filter jsonb, p_limit integer default null,
                                                 p_offset integer default 0)
returns setof install.jobs
language sql stable
set search_path = pg_catalog
as $$
    with f as materialized (select core.search_term(p_filter ->> 'q') as q,
                                   (p_filter ->> 'technician_id')::uuid as technician,
                                   (p_filter ->> 'from')::timestamptz as since,
                                   (p_filter ->> 'to')::timestamptz as until)
    select j.*
    from install.jobs j
    cross join f
    where (p_filter ->> 'status' is null or j.status = p_filter ->> 'status')
      and (f.technician is null or j.technician_id = f.technician)
      and (f.since is null or j.scheduled_for >= f.since)
      and (f.until is null or j.scheduled_for < f.until)
      and (f.q is null
           or strpos(j.imei, f.q) > 0
           or exists (select 1 from install.requests r
                      where r.id = j.request_id and strpos(replace(r.plate, ' ', ''), f.q) > 0))
    order by j.scheduled_for, j.id
    limit p_limit offset p_offset
$$;
