-- Other names of a zone: a place has the one name every screen, trip and alert shows, and up to ten others people call
-- it, so a name can be corrected from the phone without losing the one it had. They belong to the fleet, apart from
-- fleet.named_stages, which is platform data. A zone override keeps them too, so an automatic zone the owner renamed
-- carries them into every later set.
alter table fleet.zones
    add column aliases text[] not null default '{}' check (cardinality(aliases) <= 10
        and array_to_string(aliases, '|') !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]');
alter table fleet.zone_overrides
    add column aliases text[] not null default '{}' check (cardinality(aliases) <= 10
        and array_to_string(aliases, '|') !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]');
