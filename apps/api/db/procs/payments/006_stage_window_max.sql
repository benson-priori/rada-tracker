-- payments.stage_window_max: the longest a fare may be paid before its trip departs and still belong to it
-- (internal).
-- Callers: payments.job_process_inbox (the ceiling of p_stage) and payments.assign_unmatched (how far before a
-- trip a person may attach a fare), so anything the matcher may place, a person may place too.
create or replace function payments.stage_window_max()
returns interval
language sql immutable
set search_path = pg_catalog
as $$
    select interval '2 hours'
$$;
