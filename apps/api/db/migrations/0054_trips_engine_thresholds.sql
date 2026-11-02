-- The state machine's (engine version 2) tunable thresholds, one row per version. A change is a new version, never an
-- edit, so every trip can be explained by the thresholds in force when it was built and a bad change is undone by
-- setting the old values again. Only a staff super with engine_thresholds changes them (trips.thresholds_set), and
-- the worker reads the newest (trips.thresholds_active). Each column carries a wide sanity range; the tuning itself
-- is the staff's call. max_hdop null means the HDOP check is off. Version 1 holds the study's starting values.
-- Engine version 1 ignores this table.
insert into identity.permission_matrix(kind, role, perm) values ('staff', 'super', 'engine_thresholds');

create table trips.engine_thresholds(
    version integer primary key check (version >= 1),
    zone_debounce_pings integer not null check (zone_debounce_pings between 1 and 10),
    stopped_below_kmh integer not null check (stopped_below_kmh between 1 and 30),
    first_checkpoint_window_s integer not null check (first_checkpoint_window_s between 60 and 7200),
    confirm_travel_m numeric not null check (confirm_travel_m between 100 and 20000),
    timeout_fallback_s integer not null check (timeout_fallback_s between 1800 and 86400),
    min_sats integer not null check (min_sats between 0 and 30),
    max_hdop numeric check (max_hdop between 0.5 and 50),
    jump_kmh numeric not null check (jump_kmh between 60 and 400),
    jump_min_m numeric not null check (jump_min_m between 0 and 5000),
    max_gap_s integer not null check (max_gap_s between 300 and 21600),
    stop_min_s integer not null check (stop_min_s between 0 and 3600),
    checkpoint_radius_m integer not null check (checkpoint_radius_m between 10 and 1000),
    checkpoint_ratio_completed numeric not null check (checkpoint_ratio_completed > 0 and checkpoint_ratio_completed <= 1),
    duration_low_factor numeric not null check (duration_low_factor > 0 and duration_low_factor < 1),
    duration_high_factor numeric not null check (duration_high_factor > 1 and duration_high_factor <= 10),
    km_range_fraction numeric not null check (km_range_fraction > 0 and km_range_fraction < 1),
    timeout_factor numeric not null check (timeout_factor between 1 and 10),
    note text check (char_length(note) between 1 and 500),
    created_by uuid references identity.users(id),
    created_at timestamptz not null default now(),
    constraint engine_thresholds_timeout_after_long check (timeout_factor >= duration_high_factor)
);

create function trips.thresholds_block_change() returns trigger language plpgsql as $$
begin
    raise exception 'trips.engine_thresholds is append-only: set a new version'
        using errcode = 'RD403', hint = 'thresholds_immutable';
end $$;
create trigger engine_thresholds_immutable before update or delete on trips.engine_thresholds
    for each row execute function trips.thresholds_block_change();
create trigger engine_thresholds_no_truncate before truncate on trips.engine_thresholds
    for each statement execute function trips.thresholds_block_change();

insert into trips.engine_thresholds(
    version, zone_debounce_pings, stopped_below_kmh, first_checkpoint_window_s, confirm_travel_m, timeout_fallback_s,
    min_sats, max_hdop, jump_kmh, jump_min_m, max_gap_s, stop_min_s, checkpoint_radius_m, checkpoint_ratio_completed,
    duration_low_factor, duration_high_factor, km_range_fraction, timeout_factor, note)
values (1, 2, 5, 600, 1000, 10800, 4, null, 180, 200, 1800, 20, 100, 0.80, 0.6, 2.0, 0.20, 2.0,
        'starting values from the state-machine study');
