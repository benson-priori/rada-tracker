-- fleet.place_cache_purge: staff remove a bad cached place name (F3), by cell or by a piece of the name.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor; p_provider (the geocoder's name); either one cell (p_cell_size, p_cell_lat, p_cell_lon,
-- with p_name_contains null) or p_name_contains (3..80 characters, matched case-insensitively as plain text, with
-- the three cell parameters null); p_block_days (0 deletes the rows, so the provider is asked again on the next
-- miss; 1..365 replaces each with a blocked "no name" until then, which no put replaces); p_apply (false counts
-- the rows it would change and changes nothing; true changes them).
-- Returns: the number of rows matched, or that would be; a block by cell is always one.
-- Raises: RD403 from identity.assert_staff; RD400 purge_invalid (also a cell outside the table's ranges).
-- Invariants: a purged name stops reaching every tenant's messages at once, since the cache is global. A delete
-- alone is undone by the next miss when the provider still has the name, which is what the block is for. A block
-- by cell holds whether or not the cell is cached at that moment: with no row, the blocked row is inserted, its
-- point the cell's centre clamped to the earth (the point is for diagnosis only), so a cell that expired or was
-- pruned cannot take the bad name back on its next miss. A name match can only act on what is cached. A name
-- match is plain text, never a pattern, so a stray % or _ cannot widen it, and at least three characters keep
-- one keystroke from matching everything. A dry run first states how many cells a purge would change. An applied
-- purge is audited with its selector and count. Blocked rows expire and are pruned like any other.
create or replace function fleet.place_cache_purge(p_actor uuid, p_provider text, p_cell_size integer,
                                                   p_cell_lat integer, p_cell_lon integer, p_name_contains text,
                                                   p_block_days integer, p_apply boolean)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_by_cell boolean := p_cell_size is not null and p_cell_lat is not null and p_cell_lon is not null;
    v_text text := lower(btrim(p_name_contains));
    v_n integer;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_provider is null or p_provider !~ '^[a-z][a-z0-9_]{0,31}$'
       or p_block_days is null or p_block_days not between 0 and 365 or p_apply is null
       or v_by_cell = (p_name_contains is not null)
       or (not v_by_cell and (p_cell_size is not null or p_cell_lat is not null or p_cell_lon is not null))
       or (not v_by_cell and char_length(v_text) not between 3 and 80)
       or (v_by_cell and (p_cell_size not between 1 and 1000000 or p_cell_lat not between -90000000 and 90000000
                          or p_cell_lon not between -180000000 and 180000000)) then
        raise exception 'name a provider and either one cell or 3..80 characters of a name; block 0..365 days; '
                        'say whether to apply'
            using errcode = 'RD400', hint = 'purge_invalid';
    end if;
    if not p_apply and v_by_cell and p_block_days > 0 then
        return 1;
    end if;
    if not p_apply then
        select count(*) into v_n from fleet.place_cache c
        where c.provider = p_provider
          and (case when v_by_cell
                    then (c.cell_size, c.cell_lat, c.cell_lon) = (p_cell_size, p_cell_lat, p_cell_lon)
                    else strpos(lower(c.name), v_text) > 0 end);
        return v_n;
    end if;
    if p_block_days = 0 then
        delete from fleet.place_cache c
        where c.provider = p_provider
          and (case when v_by_cell
                    then (c.cell_size, c.cell_lat, c.cell_lon) = (p_cell_size, p_cell_lat, p_cell_lon)
                    else strpos(lower(c.name), v_text) > 0 end);
    elsif v_by_cell then
        insert into fleet.place_cache as c (provider, cell_size, cell_lat, cell_lon, lat, lon, name, kind, source,
                                            blocked, expires_at)
        values (p_provider, p_cell_size, p_cell_lat, p_cell_lon,
                least(90, greatest(-90, (p_cell_lat + 0.5) * p_cell_size / 1000000.0))::double precision,
                least(180, greatest(-180, (p_cell_lon + 0.5) * p_cell_size / 1000000.0))::double precision,
                '', 'unknown', 'purge', true, now() + make_interval(days => p_block_days))
        on conflict on constraint place_cache_pkey do update
            set name = '', kind = 'unknown', blocked = true, expires_at = excluded.expires_at, updated_at = now();
    else
        update fleet.place_cache c
        set name = '', kind = 'unknown', blocked = true, expires_at = now() + make_interval(days => p_block_days),
            updated_at = now()
        where c.provider = p_provider
          and (case when v_by_cell
                    then (c.cell_size, c.cell_lat, c.cell_lon) = (p_cell_size, p_cell_lat, p_cell_lon)
                    else strpos(lower(c.name), v_text) > 0 end);
    end if;
    get diagnostics v_n = row_count;
    perform audit.record(p_actor, null, 'fleet.place_cache_purged',
                         jsonb_build_object('provider', p_provider,
                                            'cell', case when v_by_cell
                                                         then jsonb_build_array(p_cell_size, p_cell_lat, p_cell_lon)
                                                    end,
                                            'name_contains', case when not v_by_cell then v_text end,
                                            'block_days', p_block_days, 'rows', v_n));
    return v_n;
end $$;
