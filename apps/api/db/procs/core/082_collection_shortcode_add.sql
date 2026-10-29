-- core.collection_shortcode_add: list one of Rada's own paybills or tills, so money paid to it is billing's.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_shortcode (5..7 digits), p_kind (paybill | till), p_label (1..80 characters of plain text).
-- Raises: RD403 from identity.assert_staff; RD400 shortcode_invalid, kind_invalid, label_invalid; RD409
-- shortcode_listed (listed before with another kind or label, or retired), shortcode_in_use.
-- Invariants: a number any vehicle has ever been pointed at, open or closed, is refused, and
-- fleet.vehicle_set_payment_target refuses a listed one, both under core.collection_shortcode_lock, so a number is
-- never Rada's and a tenant's at once whichever is written first. The row starts unadvertised. Billing-door
-- confirmations that arrived before the number was listed (inbox mismatch, not_a_collection_shortcode) go back to
-- parsed in the same transaction, so payments.job_process_inbox routes them again; only their status changes, as
-- the inbox's trigger allows. The same call again returns the row and writes nothing. Audited.
create or replace function core.collection_shortcode_add(p_actor uuid, p_shortcode text, p_kind text, p_label text)
returns core.collection_shortcode_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_label text := btrim(p_label);
    v_old core.collection_shortcodes;
    v_rerouted integer;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_shortcode is null or p_shortcode !~ '^[0-9]{5,7}$' then
        raise exception 'a shortcode is 5..7 digits' using errcode = 'RD400', hint = 'shortcode_invalid';
    end if;
    if p_kind is null or p_kind not in ('paybill', 'till') then
        raise exception 'kind must be paybill or till' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if v_label is null or not billing.text_ok(v_label, 80) then
        raise exception 'a label is 1..80 characters of plain text' using errcode = 'RD400', hint = 'label_invalid';
    end if;
    perform core.collection_shortcode_lock(p_shortcode);
    select * into v_old from core.collection_shortcodes c where c.shortcode = p_shortcode;
    if v_old.shortcode is not null then
        if v_old.kind = p_kind and v_old.label = v_label and v_old.retired_at is null then
            return core.collection_shortcode_row(p_shortcode);
        end if;
        raise exception 'that shortcode is already listed' using errcode = 'RD409', hint = 'shortcode_listed';
    end if;
    if exists (select 1 from fleet.vehicle_payment_targets t
               where (t.kind = 'till' and t.till = p_shortcode)
                  or (t.kind = 'paybill' and t.paybill = p_shortcode)) then
        raise exception 'a vehicle has been paid through that shortcode' using errcode = 'RD409',
            hint = 'shortcode_in_use';
    end if;
    insert into core.collection_shortcodes(shortcode, kind, label, added_by)
    values (p_shortcode, p_kind, v_label, p_actor);
    update payments.inbox i set status = 'parsed', error = null, processed_at = null
    where i.source = 'daraja_billing' and i.status = 'mismatch' and i.error = 'not_a_collection_shortcode'
      and i.parsed ->> 'shortcode' = p_shortcode;
    get diagnostics v_rerouted = row_count;
    perform audit.record(p_actor, null, 'core.collection_shortcode_added',
                         jsonb_build_object('shortcode', p_shortcode, 'kind', p_kind, 'label', v_label,
                                            'rerouted', v_rerouted));
    return core.collection_shortcode_row(p_shortcode);
end $$;
