-- The only privileges process roles hold. Reviewed with db/REVIEW.md.
-- db/tests/core/grants.sql holds an independent copy of this list and fails on any difference, on any table
-- privilege, and on any function executable by PUBLIC.
revoke all on all functions in schema core, audit, identity, tenancy, devices, install, fleet, telemetry, trips,
    payments, alerts, billing, reports
    from public, rada_listener, rada_api, rada_worker;

-- rada_listener: tracker sessions, command queue, ingest. No actor, no tenant.
grant execute on function core.operating_day(timestamptz) to rada_listener;
grant execute on function devices.boot_reset() to rada_listener;
grant execute on function devices.session_started(text, text) to rada_listener;
grant execute on function devices.session_ended(text, text) to rada_listener;
grant execute on function devices.note_rejected(text, text) to rada_listener;
grant execute on function devices.next_queued_command(text) to rada_listener;
grant execute on function devices.mark_command_sent(bigint) to rada_listener;
grant execute on function devices.mark_command_answered(bigint, text) to rada_listener;
grant execute on function devices.mark_command_timeout(bigint) to rada_listener;
grant execute on function devices.expire_queued(timestamptz) to rada_listener;
grant execute on function devices.attest_sim(text, text) to rada_listener;
grant execute on function telemetry.ingest_batch(text, text, bytea, jsonb) to rada_listener;

-- rada_api: actor-driven procedures.
grant execute on function core.operating_day(timestamptz) to rada_api;
grant execute on function core.operating_day_bounds(date) to rada_api;
grant execute on function core.security_alert(text, text, text, jsonb) to rada_api;
grant execute on function audit.list_for_tenant(uuid, uuid, integer) to rada_api;
grant execute on function audit.list_all(uuid, uuid, uuid, text, bigint, integer) to rada_api;
grant execute on function devices.add_to_stock(uuid, text, text, text, text) to rada_api;
grant execute on function devices.mark_commissioned(uuid, text) to rada_api;
grant execute on function devices.enqueue_command(uuid, uuid, text, text, text) to rada_api;
grant execute on function devices.cancel_command(uuid, bigint) to rada_api;
grant execute on function devices.get_command(uuid, bigint) to rada_api;
grant execute on function devices.list_commands(uuid, text, integer) to rada_api;
grant execute on function devices.list_devices(uuid, jsonb) to rada_api;
grant execute on function devices.devices_count(uuid, jsonb) to rada_api;
grant execute on function devices.list_rejected(uuid) to rada_api;
grant execute on function devices.get_profile(text) to rada_api;
grant execute on function devices.set_profile(uuid, text, text, jsonb) to rada_api;
grant execute on function devices.clear_quarantine(uuid, text, boolean, text) to rada_api;
grant execute on function devices.assign_to_fleet(uuid, text, uuid) to rada_api;
grant execute on function telemetry.latest_for_tenant(uuid, uuid) to rada_api;
grant execute on function telemetry.latest_for_device(uuid, text) to rada_api;
grant execute on function telemetry.positions_for_device(uuid, text, timestamptz, integer) to rada_api;

-- rada_api, the legacy history import (radactl, a super with legacy_import).
grant execute on function telemetry.legacy_seam(uuid, text) to rada_api;
grant execute on function telemetry.legacy_import_batch(uuid, text, jsonb) to rada_api;
grant execute on function telemetry.legacy_day_counts(uuid, text) to rada_api;
grant execute on function fleet.legacy_backdate_link(uuid, uuid, text, timestamptz, timestamptz, timestamptz) to rada_api;
grant execute on function trips.history_plan(uuid, uuid) to rada_api;
grant execute on function trips.history_positions(uuid, uuid, timestamptz, integer) to rada_api;
grant execute on function trips.history_apply(uuid, uuid, integer, jsonb, jsonb) to rada_api;
grant execute on function trips.thresholds_set(uuid, integer, jsonb, text) to rada_api;
grant execute on function trips.thresholds_list(uuid, integer, integer) to rada_api;
grant execute on function trips.rerun_back_fill(uuid, integer) to rada_api;

-- rada_api, the stage catalogue the automatic zones start from and their SMS hold (radactl, staff with
-- stage_catalogue or platform_settings).
grant execute on function fleet.stage_catalogue_load(uuid, text, jsonb, jsonb, jsonb) to rada_api;
grant execute on function fleet.stage_catalogues_list() to rada_api;
grant execute on function alerts.auto_zones_hold_set(uuid, integer) to rada_api;

-- rada_api, identity: permissions, OTP, sessions, step-up, staff credentials, mobile devices, users, abuse controls.
grant execute on function identity.list_role_permissions() to rada_api;
grant execute on function identity.otp_issue(text, text, text, interval) to rada_api;
grant execute on function identity.otp_verify(text, text, text, text) to rada_api;
grant execute on function identity.session_create(uuid, text, text, text, timestamptz, integer, timestamptz, uuid,
    boolean, text, text) to rada_api;
grant execute on function identity.session_get_actor(text) to rada_api;
grant execute on function identity.session_refresh(text, text, text, timestamptz, text, text, text) to rada_api;
grant execute on function identity.session_revoke(uuid, uuid) to rada_api;
grant execute on function identity.sessions_revoke_all(uuid, uuid) to rada_api;
grant execute on function identity.sessions_list(uuid) to rada_api;
grant execute on function identity.stepup_grant(uuid, timestamptz) to rada_api;
grant execute on function identity.stepup_code_issue(uuid, text, interval) to rada_api;
grant execute on function identity.stepup_code_verify(uuid, text) to rada_api;
grant execute on function identity.staff_password_verify_begin(text, text) to rada_api;
grant execute on function identity.staff_password_verify_end(uuid, boolean, text, text) to rada_api;
grant execute on function identity.staff_login_pending_create(uuid, text, timestamptz) to rada_api;
grant execute on function identity.staff_login_pending_get(text) to rada_api;
grant execute on function identity.staff_login_pending_consume(text) to rada_api;
grant execute on function identity.staff_password_only(uuid) to rada_api;
grant execute on function identity.staff_totp_get(uuid) to rada_api;
grant execute on function identity.staff_totp_accept(uuid, bigint) to rada_api;
grant execute on function identity.staff_password_set(uuid, uuid, text, uuid) to rada_api;
grant execute on function identity.staff_totp_set(uuid, uuid, bytea) to rada_api;
grant execute on function identity.staff_role_set(uuid, uuid, text) to rada_api;
grant execute on function identity.staff_phone_set(uuid, uuid, text) to rada_api;
grant execute on function identity.pin_device_register(uuid, uuid, uuid, text, text, text) to rada_api;
grant execute on function identity.pin_device_verify(uuid, text) to rada_api;
grant execute on function identity.pin_device_lockout(uuid, text) to rada_api;
grant execute on function identity.pin_device_approve(uuid, uuid, uuid) to rada_api;
grant execute on function identity.pin_devices_list(uuid, uuid) to rada_api;
grant execute on function identity.pin_devices_pending(uuid) to rada_api;
grant execute on function identity.user_create(uuid, text, text, text, text, text) to rada_api;
grant execute on function identity.user_get(uuid, uuid) to rada_api;
grant execute on function identity.users_list(uuid, jsonb) to rada_api;
grant execute on function identity.users_count(uuid, jsonb) to rada_api;
grant execute on function identity.user_set_status(uuid, uuid, text) to rada_api;
grant execute on function identity.user_contact(uuid) to rada_api;
grant execute on function identity.phone_change_begin(uuid, text, text, interval) to rada_api;
grant execute on function identity.phone_change_complete(uuid, text) to rada_api;
grant execute on function identity.rate_limit_hit(text, integer, integer) to rada_api;
grant execute on function identity.budget_hit(uuid, date, integer) to rada_api;

-- rada_api, tenancy: tenants, members, invites, support grants, ownership transfers.
grant execute on function tenancy.tenant_create(uuid, text, text, uuid) to rada_api;
grant execute on function tenancy.tenant_get(uuid, uuid) to rada_api;
grant execute on function tenancy.tenants_list(uuid, jsonb) to rada_api;
grant execute on function tenancy.tenants_count(uuid, jsonb) to rada_api;
grant execute on function tenancy.tenant_set_status(uuid, uuid, text) to rada_api;
grant execute on function tenancy.members_list(uuid, uuid) to rada_api;
grant execute on function tenancy.member_set_role(uuid, uuid, uuid, text, text[]) to rada_api;
grant execute on function tenancy.member_remove(uuid, uuid, uuid) to rada_api;
grant execute on function tenancy.invite_create(uuid, uuid, text, text, text[], text) to rada_api;
grant execute on function tenancy.invite_accept(uuid, text) to rada_api;
grant execute on function tenancy.invite_revoke(uuid, uuid, uuid) to rada_api;
grant execute on function tenancy.invites_list(uuid, uuid) to rada_api;
grant execute on function tenancy.support_grant_create(uuid, uuid, timestamptz) to rada_api;
grant execute on function tenancy.support_grant_end(uuid, uuid) to rada_api;
grant execute on function tenancy.support_grant_active(uuid, uuid) to rada_api;
grant execute on function tenancy.support_view_record(uuid, uuid, text) to rada_api;
grant execute on function tenancy.ownership_transfer_start(uuid, uuid, uuid) to rada_api;
grant execute on function tenancy.ownership_transfer_accept(uuid, uuid) to rada_api;
grant execute on function tenancy.ownership_transfer_confirm(uuid, uuid) to rada_api;
grant execute on function tenancy.ownership_transfer_cancel(uuid, uuid) to rada_api;
grant execute on function tenancy.ownership_transfers_list(uuid, uuid) to rada_api;

-- rada_api, fleet: vehicles, payment targets, device links, zones, the live map.
grant execute on function fleet.vehicle_create(uuid, uuid, text, text) to rada_api;
grant execute on function fleet.vehicle_get(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.vehicles_list(uuid, uuid, jsonb) to rada_api;
grant execute on function fleet.vehicles_count(uuid, uuid, jsonb) to rada_api;
grant execute on function fleet.vehicle_update(uuid, uuid, uuid, text, integer, text[]) to rada_api;
grant execute on function fleet.vehicle_set_status(uuid, uuid, uuid, text) to rada_api;
grant execute on function fleet.vehicle_set_payment_target(uuid, uuid, uuid, text, text, text, text, timestamptz) to rada_api;
grant execute on function fleet.payment_target_current(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.payment_targets_list(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.vehicle_link_device(uuid, uuid, uuid, text, timestamptz) to rada_api;
grant execute on function fleet.vehicle_unlink_device(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.zone_set_create(uuid, uuid) to rada_api;
grant execute on function fleet.zone_upsert(uuid, uuid, uuid, text, double precision, double precision, integer, boolean) to rada_api;
grant execute on function fleet.zone_delete(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.zone_set_publish(uuid, uuid) to rada_api;
grant execute on function fleet.zone_set_current(uuid, uuid, boolean) to rada_api;
grant execute on function fleet.zones_list(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.latest_positions(uuid, uuid) to rada_api;
grant execute on function fleet.place_cache_get(text, integer, integer, integer) to rada_api;
grant execute on function fleet.place_cache_put(text, integer, integer, integer, double precision, double precision, text, text, text, integer) to rada_api;
grant execute on function fleet.place_cache_purge(uuid, text, integer, integer, integer, text, integer, boolean) to rada_api;
grant execute on function fleet.learned_places_list(uuid, uuid, jsonb) to rada_api;
grant execute on function fleet.learned_place_rename(uuid, uuid, uuid, text) to rada_api;
grant execute on function fleet.learned_place_dismiss(uuid, uuid, uuid) to rada_api;
grant execute on function fleet.learned_place_promote(uuid, uuid, uuid, integer) to rada_api;

-- rada_api, install: requests, technicians, and the job workflow a technician runs in the field.
grant execute on function install.request_create(uuid, uuid, text, text, text) to rada_api;
grant execute on function install.requests_list(uuid, uuid, jsonb) to rada_api;
grant execute on function install.request_cancel(uuid, uuid, uuid) to rada_api;
grant execute on function install.technician_upsert(uuid, uuid, text, uuid[], boolean) to rada_api;
grant execute on function install.technicians_list(uuid, boolean) to rada_api;
grant execute on function install.job_create(uuid, uuid, uuid, timestamptz) to rada_api;
grant execute on function install.job_cancel(uuid, uuid, text) to rada_api;
grant execute on function install.jobs_list(uuid, jsonb) to rada_api;
grant execute on function install.jobs_count(uuid, jsonb) to rada_api;
grant execute on function install.job_get(uuid, uuid) to rada_api;
grant execute on function install.job_scan(uuid, uuid, text) to rada_api;
grant execute on function install.job_identify(uuid, uuid) to rada_api;
grant execute on function install.job_identify_get(uuid, uuid, bigint) to rada_api;
grant execute on function install.job_check_begin(uuid, uuid, text, boolean) to rada_api;
grant execute on function install.job_record_check(uuid, uuid, text, text, jsonb) to rada_api;
grant execute on function install.job_photo_record(uuid, uuid, text, text, text, integer, text) to rada_api;
grant execute on function install.job_activate(uuid, uuid) to rada_api;
grant execute on function install.job_return(uuid, uuid, text) to rada_api;
grant execute on function install.job_checks_list(uuid, uuid) to rada_api;
grant execute on function install.job_photos_list(uuid, uuid) to rada_api;
grant execute on function install.job_device_status(uuid, uuid) to rada_api;
grant execute on function install.job_positions(uuid, uuid, timestamptz) to rada_api;

-- rada_api, trips: the owner's day screen and the live tile.
grant execute on function trips.list_for_day(uuid, uuid, date, uuid, uuid, integer) to rada_api;
grant execute on function trips.trip_get(uuid, uuid, uuid) to rada_api;
grant execute on function trips.trip_checkpoints_get(uuid, uuid, uuid) to rada_api;
grant execute on function trips.live_for_tenant(uuid, uuid) to rada_api;
grant execute on function trips.expected_for_route(uuid, uuid, text, timestamptz) to rada_api;
grant execute on function trips.noise_visibility_get(uuid, uuid) to rada_api;
grant execute on function trips.noise_visibility_set(uuid, uuid, jsonb) to rada_api;
grant execute on function trips.noise_visibility_detail(uuid, uuid) to rada_api;
grant execute on function trips.noise_visibility_platform_set(uuid, jsonb) to rada_api;
grant execute on function trips.noise_visibility_fleet_set(uuid, uuid, jsonb) to rada_api;
grant execute on function trips.noise_runs_for_day(uuid, uuid, uuid, date) to rada_api;
grant execute on function trips.engine_version_set(uuid, uuid, integer) to rada_api;

-- rada_api, payments: the webhook inbox, the owner's money screens and the manual corrections.
grant execute on function payments.inbox_append(text, bytea, jsonb, text, text) to rada_api;
grant execute on function payments.inbox_mark_parsed(bigint, text, jsonb) to rada_api;
grant execute on function payments.inbox_mark_unparseable(bigint, text) to rada_api;
grant execute on function payments.inbox_mark_mismatch(bigint, text) to rada_api;
grant execute on function payments.status_result_append(text, text, jsonb) to rada_api;
grant execute on function payments.list_for_day(uuid, uuid, date, uuid) to rada_api;
grant execute on function payments.unmatched_list(uuid, uuid, integer, integer, text) to rada_api;
grant execute on function payments.unmatched_count(uuid, uuid, text) to rada_api;
grant execute on function payments.hesabu(uuid, uuid, date, integer, integer, text) to rada_api;
grant execute on function payments.hesabu_count(uuid, uuid, date, text) to rada_api;
grant execute on function payments.assign_unmatched(uuid, uuid, uuid, uuid, text) to rada_api;
grant execute on function payments.mark_reversed(uuid, uuid, text) to rada_api;
grant execute on function payments.cash_handin_set(uuid, uuid, uuid, date, integer, text, integer) to rada_api;
grant execute on function payments.cash_handin_get(uuid, uuid, uuid, date) to rada_api;

-- rada_api, reports: the fleet and vehicle-day reads and the export rows.
grant execute on function reports.fleet_days(uuid, uuid, date, integer) to rada_api;
grant execute on function reports.vehicle_days(uuid, uuid, date, integer, text, integer) to rada_api;
grant execute on function reports.export_rows(uuid, uuid, date, integer, timestamptz, uuid, integer) to rada_api;

-- rada_api, alerts: the SMS budget (OTP and step-up sends meter here before they leave) and staff settings.
grant execute on function alerts.sms_budget_reserve(text, integer, text) to rada_api;
grant execute on function alerts.sms_budget_reserve_notice(text, integer) to rada_api;
grant execute on function alerts.sms_budget_settle(text, integer, text) to rada_api;
grant execute on function alerts.sms_budget_status(date) to rada_api;
grant execute on function alerts.sms_budget_set(uuid, bigint, integer, integer, integer, integer) to rada_api;
grant execute on function alerts.sms_budget_set_v2(uuid, bigint, integer, integer, integer, integer, integer) to rada_api;
grant execute on function alerts.list_for_tenant(uuid, uuid, jsonb) to rada_api;
grant execute on function alerts.alert_get(uuid, uuid, uuid) to rada_api;
grant execute on function alerts.acknowledge(uuid, uuid, uuid) to rada_api;
grant execute on function alerts.resolve(uuid, uuid, uuid, text) to rada_api;
grant execute on function alerts.notifications_list(uuid, uuid, timestamptz, integer, bigint) to rada_api;
grant execute on function alerts.delivery_report_record(text, text, text, text) to rada_api;
grant execute on function alerts.quiet_hours_set(uuid, time, time) to rada_api;
grant execute on function alerts.tenant_cap_set(uuid, uuid, integer) to rada_api;

-- rada_worker: outbox, jobs, engine reads, detection.
grant execute on function core.operating_day(timestamptz) to rada_worker;
grant execute on function core.operating_day_bounds(date) to rada_worker;
grant execute on function core.events_claim(text, integer) to rada_worker;
grant execute on function core.events_ack(text, bigint) to rada_worker;
grant execute on function core.events_backlog() to rada_worker;
grant execute on function core.job_prune_events(interval, integer) to rada_worker;
grant execute on function core.events_register(text, text) to rada_worker;
grant execute on function core.events_park(text, bigint, integer, text) to rada_worker;
grant execute on function core.events_parked_list(text, integer) to rada_worker;
grant execute on function core.events_unpark(text, bigint) to rada_worker;
grant execute on function core.events_claim_unparked(text, integer) to rada_worker;
grant execute on function core.events_parked_done(text, bigint) to rada_worker;
grant execute on function core.security_alert(text, text, text, jsonb) to rada_worker;
grant execute on function devices.get_profile(text) to rada_worker;
grant execute on function devices.job_prune_rejected(timestamptz, integer) to rada_worker;
grant execute on function identity.rate_limit_hit(text, integer, integer) to rada_worker;
grant execute on function identity.job_prune_rate_limits(interval, integer) to rada_worker;
grant execute on function identity.job_prune_login_events(interval, integer) to rada_worker;
grant execute on function identity.login_events_since(timestamptz, integer) to rada_worker;
grant execute on function identity.phone_change_notice(uuid) to rada_worker;
grant execute on function identity.security_alert_recipients(uuid[]) to rada_worker;
grant execute on function fleet.vehicle_for_imei(text, timestamptz) to rada_worker;
grant execute on function fleet.vehicle_by_payment_target(text, text, timestamptz) to rada_worker;
grant execute on function fleet.zone_set_for_engine(uuid) to rada_worker;
grant execute on function fleet.auto_zone_sources(uuid) to rada_worker;
grant execute on function fleet.auto_zones_list(uuid) to rada_worker;
grant execute on function fleet.zone_set_auto_publish(uuid, jsonb, text[], jsonb) to rada_worker;
grant execute on function fleet.stage_catalogues_list() to rada_worker;
grant execute on function fleet.stage_stops_list(text) to rada_worker;
grant execute on function fleet.stage_routes_list(text) to rada_worker;
grant execute on function fleet.route_learning_tenants(uuid, integer) to rada_worker;
grant execute on function fleet.zone_routes_auto_publish(uuid, integer, jsonb) to rada_worker;
grant execute on function fleet.place_cache_get(text, integer, integer, integer) to rada_worker;
grant execute on function fleet.place_cache_put(text, integer, integer, integer, double precision, double precision, text, text, text, integer) to rada_worker;
grant execute on function fleet.job_prune_place_cache(integer) to rada_worker;
grant execute on function fleet.learned_place_observe(uuid, uuid, uuid, text, integer, integer, integer, double precision, double precision, timestamptz, text) to rada_worker;
grant execute on function fleet.job_prune_learned_visits(interval, integer) to rada_worker;
grant execute on function trips.engine_state_get(uuid) to rada_worker;
grant execute on function trips.engine_work_list(integer) to rada_worker;
grant execute on function trips.engine_attempt_failed(uuid) to rada_worker;
grant execute on function trips.engine_apply(uuid, jsonb, timestamptz, bigint, integer, jsonb, jsonb, jsonb) to rada_worker;
grant execute on function trips.job_refresh_expected_takings(integer, integer, integer) to rada_worker;
grant execute on function trips.job_close_stale_trips(interval) to rada_worker;
grant execute on function trips.rerun_work_list(integer, interval) to rada_worker;
grant execute on function trips.rerun_window(uuid, date) to rada_worker;
grant execute on function trips.rerun_positions(uuid, timestamptz, timestamptz, integer) to rada_worker;
grant execute on function trips.rerun_apply(uuid, date, integer, timestamptz, timestamptz, integer, jsonb, uuid[], interval, jsonb) to rada_worker;
grant execute on function trips.rerun_attempt_failed(uuid, date) to rada_worker;
grant execute on function trips.thresholds_active() to rada_worker;
grant execute on function trips.engine_version_for(uuid) to rada_worker;
grant execute on function trips.route_learning_trips(uuid, timestamptz, timestamptz, timestamptz, uuid, integer) to rada_worker;
grant execute on function payments.job_process_inbox(integer, interval, interval) to rada_worker;
grant execute on function payments.job_invariants(date) to rada_worker;
grant execute on function payments.inbox_stuck_list(integer) to rada_worker;
grant execute on function payments.inbox_sweep_failed(bigint) to rada_worker;
grant execute on function payments.inbox_mark_parsed(bigint, text, jsonb) to rada_worker;
grant execute on function payments.inbox_mark_unparseable(bigint, text) to rada_worker;
grant execute on function payments.inbox_mark_mismatch(bigint, text) to rada_worker;
grant execute on function alerts.sms_budget_reserve_notice(text, integer) to rada_worker;
grant execute on function alerts.sms_budget_reserve_security(text, integer) to rada_worker;
grant execute on function alerts.sms_budget_settle(text, integer, text) to rada_worker;
grant execute on function alerts.sms_budget_status(date) to rada_worker;
grant execute on function alerts.job_release_stale_sms_reservations(interval) to rada_worker;
grant execute on function alerts.raise_alert(uuid, text, text, text, text, text, uuid, uuid, jsonb, boolean, interval) to rada_worker;
grant execute on function alerts.notify_members(uuid, uuid, text, text, jsonb, text, text, interval, uuid) to rada_worker;
grant execute on function alerts.notification_enqueue(uuid, uuid, text, jsonb, text, text, text, interval) to rada_worker;
grant execute on function alerts.notification_claim_batch(text, integer, integer) to rada_worker;
grant execute on function alerts.notification_begin_send(bigint, bigint) to rada_worker;
grant execute on function alerts.notification_release(bigint, bigint) to rada_worker;
grant execute on function alerts.notification_mark(bigint, bigint, text, text, integer, text, text) to rada_worker;
grant execute on function alerts.job_notifications_sweep() to rada_worker;
grant execute on function alerts.job_trip_payment_alerts(interval, interval, numeric) to rada_worker;
grant execute on function alerts.job_tracker_silent(interval, integer, interval) to rada_worker;
grant execute on function alerts.job_prune(interval, integer) to rada_worker;
grant execute on function telemetry.positions_since(text, timestamptz, integer) to rada_worker;
grant execute on function telemetry.job_ensure_partitions(integer) to rada_worker;
grant execute on function telemetry.job_apply_retention(integer, integer) to rada_worker;
grant execute on function telemetry.job_prune_device_events(integer, integer) to rada_worker;
grant execute on function telemetry.partition_status() to rada_worker;

grant execute on function core.collection_shortcode_add(uuid, text, text, text) to rada_api;
grant execute on function core.collection_shortcode_set_advertised(uuid, text, boolean, integer) to rada_api;
grant execute on function core.collection_shortcode_retire(uuid, text, boolean, text, integer) to rada_api;
grant execute on function core.collection_shortcode_retire_approve(uuid, text, boolean, text, integer) to rada_api;
grant execute on function core.collection_shortcode_advertise_approve(uuid, text, boolean, text, integer) to rada_api;
grant execute on function core.sms_wording_get(text) to rada_api;
grant execute on function core.sms_wording_get(text) to rada_worker;
grant execute on function core.sms_wordings_list(uuid) to rada_api;
grant execute on function core.sms_wording_history(uuid, text, integer, integer) to rada_api;
grant execute on function core.sms_wording_set(uuid, text, text, integer) to rada_api;
grant execute on function billing.approval_decide(uuid, uuid, boolean, text, integer) to rada_api;
grant execute on function billing.approval_withdraw(uuid, uuid, text, integer) to rada_api;
grant execute on function billing.approval_rule_set(uuid, text, integer, bigint, interval, text, integer) to rada_api;
grant execute on function billing.credit_note_create(uuid, uuid, bigint, text) to rada_api;
grant execute on function billing.receipt_record(uuid, uuid, text, text, bigint, date, text) to rada_api;
grant execute on function billing.collection_record(uuid, text, text, bigint, timestamptz, text, text) to rada_api;
grant execute on function billing.receipt_assign(uuid, uuid, uuid, integer) to rada_api;
grant execute on function billing.receipt_reassign(uuid, uuid, uuid, text, integer) to rada_api;
grant execute on function billing.refund_record(uuid, uuid, bigint, text) to rada_api;
grant execute on function billing.mpesa_receipts_for_day(uuid, date, text, integer) to rada_api;
grant execute on function billing.reconciliation_record(uuid, date, integer, bigint, text) to rada_api;
grant execute on function billing.receipts_held_list(uuid, timestamptz, uuid, integer) to rada_api;
grant execute on function billing.statement_lines_for_day(uuid, date, text, integer) to rada_api;
grant execute on function billing.receipt_verify(uuid, uuid, text, integer) to rada_api;

grant execute on function billing.job_issue_invoices(integer, timestamptz) to rada_worker;
grant execute on function billing.job_apply_receipts(integer) to rada_worker;
grant execute on function billing.job_invoice_reminders(integer, timestamptz) to rada_worker;
grant execute on function billing.job_invariants() to rada_worker;
grant execute on function billing.pull_window(timestamptz) to rada_worker;
grant execute on function billing.statement_record(text, jsonb) to rada_worker;
grant execute on function billing.statement_pulled(text, timestamptz) to rada_worker;
grant execute on function billing.job_verify_receipts(integer, timestamptz) to rada_worker;

grant execute on function billing.features_for(uuid, uuid) to rada_api;
grant execute on function billing.packages_list(uuid) to rada_api;
grant execute on function billing.account_get(uuid, uuid) to rada_api;
grant execute on function billing.invoices_list(uuid, uuid, date, integer) to rada_api;
grant execute on function billing.invoice_get(uuid, uuid, uuid) to rada_api;
grant execute on function billing.invoice_lines(uuid, uuid, uuid) to rada_api;
grant execute on function billing.invoice_allocations(uuid, uuid, uuid) to rada_api;
grant execute on function billing.invoice_credit_notes(uuid, uuid, uuid) to rada_api;
grant execute on function billing.tenant_prices_list(uuid, uuid) to rada_api;
grant execute on function billing.settings_get(uuid) to rada_api;
grant execute on function billing.approval_rules_list(uuid) to rada_api;
grant execute on function billing.approvals_list(uuid, text, timestamptz, uuid, integer) to rada_api;
grant execute on function billing.set_aside_list(uuid, text, text, integer) to rada_api;
grant execute on function billing.package_upsert(uuid, text, text, integer, integer, boolean, integer) to rada_api;
grant execute on function billing.package_terms_set(uuid, text, integer, integer, integer, timestamptz) to rada_api;
grant execute on function billing.package_feature_set(uuid, text, text, boolean) to rada_api;
grant execute on function billing.tenant_price_set(uuid, uuid, text, integer, text, timestamptz) to rada_api;
grant execute on function billing.settings_set(uuid, integer, integer[], integer, time, integer, bigint, integer, integer) to rada_api;
grant execute on function billing.verify_mpesa_set(uuid, boolean, text, integer) to rada_api;
grant execute on function billing.billing_from_set(uuid, timestamptz, text, integer) to rada_api;
grant execute on function billing.set_aside_clear(uuid, text, text) to rada_api;
grant execute on function billing.subscription_change(uuid, uuid, text, integer) to rada_api;
grant execute on function billing.invoice_extend(uuid, uuid, date, text, integer) to rada_api;
grant execute on function billing.preview_next(uuid, date, date, date, uuid, integer) to rada_api;
