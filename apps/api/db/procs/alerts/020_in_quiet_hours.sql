-- alerts.in_quiet_hours: whether p_at falls in the quiet hours of alerts.settings, read as Nairobi wall-clock times.
-- Internal: the one place the window is read, so the claim and its tests agree.
-- Invariants: equal start and end mean no quiet hours; a window may cross midnight (21:00 to 06:30 is the seeded
-- one); the start is inside the window and the end is not.
create or replace function alerts.in_quiet_hours(p_at timestamptz) returns boolean
language sql stable strict
security definer set search_path = pg_catalog, alerts
as $$
    select case when s.quiet_start = s.quiet_end then false
                when s.quiet_start < s.quiet_end then l.t >= s.quiet_start and l.t < s.quiet_end
                else l.t >= s.quiet_start or l.t < s.quiet_end end
    from alerts.settings s
    cross join (select (p_at at time zone 'Africa/Nairobi')::time as t) l
$$;
