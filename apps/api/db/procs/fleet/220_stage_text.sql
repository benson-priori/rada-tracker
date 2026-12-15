-- fleet.stage_text: the one text rule of a stage name, an alias and a note on a stage or a suggestion.
-- Callers: procedures only (the named stage and stage suggestion procedures).
-- Parameters: p_text (as given; null or blank is no text), p_max (the most characters allowed), p_hint (the RD400
-- code to raise: name_invalid, aliases_invalid or note_invalid).
-- Raises: RD400 p_hint.
-- Invariants: returns the text trimmed with runs of spaces made one, or null for none. Refuses a control, line-break or
-- bidi character (the tables' floor, so a bad text is a typed error and never a check violation) and a phone number
-- (alerts.phone_shaped, the rule of alert text), because a stage name reaches every fleet's screens, alerts and SMS,
-- and a note names who said it.
create or replace function fleet.stage_text(p_text text, p_max integer, p_hint text)
returns text
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
declare
    v_text text := nullif(btrim(p_text), '');
begin
    if v_text is null then
        return null;
    end if;
    if v_text ~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]' then
        raise exception 'plain text with no control or bidi characters' using errcode = 'RD400', hint = p_hint;
    end if;
    v_text := regexp_replace(v_text, ' {2,}', ' ', 'g');
    if char_length(v_text) > p_max or alerts.phone_shaped(v_text) then
        raise exception 'at most % characters of plain text with no phone number', p_max
            using errcode = 'RD400', hint = p_hint;
    end if;
    return v_text;
end $$;

-- fleet.named_stage_aliases: the other names of a stage as they are kept.
-- Callers: procedures only (named_stage_create, named_stage_update, stage_suggestion_approve, zone_names_set).
-- Parameters: p_name (the stage's name, already checked), p_aliases (up to 10, each 1 to 60 characters).
-- Raises: RD400 aliases_invalid.
-- Invariants: each alias passes fleet.stage_text; a blank alias is refused rather than dropped, so a form never loses
-- a name silently. An alias equal to the name or to an earlier alias, ignoring case, is dropped: it adds nothing a
-- search would not find. The order given is kept.
create or replace function fleet.named_stage_aliases(p_name text, p_aliases text[])
returns text[]
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
declare
    v_out text[] := '{}';
    v_alias text;
    v_raw text;
begin
    if cardinality(coalesce(p_aliases, '{}')) > 10 then
        raise exception 'a stage has at most 10 other names' using errcode = 'RD400', hint = 'aliases_invalid';
    end if;
    foreach v_raw in array coalesce(p_aliases, '{}') loop
        v_alias := fleet.stage_text(v_raw, 60, 'aliases_invalid');
        if v_alias is null then
            raise exception 'an other name is 1 to 60 characters' using errcode = 'RD400', hint = 'aliases_invalid';
        end if;
        if lower(v_alias) <> lower(p_name) and not lower(v_alias) = any (select lower(a) from unnest(v_out) a) then
            v_out := v_out || v_alias;
        end if;
    end loop;
    return v_out;
end $$;
