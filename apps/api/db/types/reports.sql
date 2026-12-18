-- reports composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- The money attributes (expected_cents, taken_cents, cash_cents, cents_per_km, payments) are null when the reader
-- may not see money, so a screen shows a gap and never a zero. km_source is odometer (IO 16), gps (the trips'
-- distance) or, for a fleet day, mixed; it is null when a day has neither.

-- reports.fleet_day_t: one operating day of a member's fleet (the vehicles in their scope).
do $$ begin
    create type reports.fleet_day_t as (
        day date,
        vehicles integer,
        trips integer,
        km_m bigint,
        km_source text,
        expected_cents bigint,
        taken_cents bigint,
        cash_cents bigint,
        cents_per_km bigint,
        trip_km_m bigint
    );
exception when duplicate_object then null; end $$;

-- reports.vehicle_day_t: one vehicle on one operating day.
do $$ begin
    create type reports.vehicle_day_t as (
        vehicle_id uuid,
        plate text,
        day date,
        trips integer,
        km_m bigint,
        km_source text,
        expected_cents bigint,
        taken_cents bigint,
        cash_cents bigint,
        cents_per_km bigint
    );
exception when duplicate_object then null; end $$;

-- reports.export_row_t: one trip of the CSV export. No phone number, payer or reference: those never leave
-- payments' own reads.
do $$ begin
    create type reports.export_row_t as (
        trip_id uuid,
        day date,
        plate text,
        started_at timestamptz,
        ended_at timestamptz,
        start_zone text,
        end_zone text,
        distance_m integer,
        duration_s integer,
        expected_cents integer,
        taken_cents integer,
        payments integer
    );
exception when duplicate_object then null; end $$;
