-- The operating day runs 03:00 to 03:00 Africa/Nairobi.
select plan(5);

select is(core.operating_day('2026-10-14 23:30+00'), date '2026-10-14', '02:30 EAT belongs to the previous day');
select is(core.operating_day('2026-10-15 00:00+00'), date '2026-10-15', '03:00 EAT starts the new day');
select is(core.operating_day('2026-10-15 20:59+00'), date '2026-10-15', '23:59 EAT is still the same day');
select is((select start_at from core.operating_day_bounds(date '2026-10-15')), timestamptz '2026-10-15 00:00+00', 'start is 03:00 EAT');
select is((select end_at from core.operating_day_bounds(date '2026-10-15')), timestamptz '2026-10-16 00:00+00', 'end is next 03:00 EAT');

select * from finish();
