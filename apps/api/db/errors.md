# Error catalogue

Procedures raise with `errcode = '<SQLSTATE>'` and `hint = '<code>'`. The app maps the SQLSTATE to an
HTTP status (`rada/core/errors.py`) and surfaces the hint as the error code. Messages are for humans
and may change; SQLSTATE and hint are the contract. A hint appears here before any procedure raises it.

## SQLSTATE to HTTP

| SQLSTATE | Meaning | HTTP |
|---|---|---|
| `RD400` | invalid input or state the caller can fix | 400 |
| `RD401` | step-up (re-authentication) required | 403 `step_up_required` |
| `RD403` | authenticated but not allowed | 403 |
| `RD404` | not found, or exists but the actor may not know that | 404 |
| `RD409` | conflict with current state or a concurrent change | 409 |
| `RD429` | rate limited | 429 |
| `RD001` | a preview undoing itself; caught by the procedure that raises it | never reaches a caller |
| `23505` | unique violation that escaped a procedure (bug: wrap it) | 409 |
| `23503`, `23514`, `22P02` | FK, check or cast violation that escaped (bug) | 400 |
| `42501` | role has no EXECUTE on the procedure (misuse or missing grant) | 500 |

## Hints

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `audit_immutable` | RD403 | trigger on `audit.log` | update, delete or truncate attempted |
| `preview_undone` | RD001 | `fleet.zone_set_auto_preview` | always; it undoes the publish inside the procedure |
| `actor_unknown` | RD403 | `identity.assert_staff`, `tenancy.assert_member` | `p_actor` is null or not a user |
| `actor_disabled` | RD403 | same | user status is not `active` |
| `not_staff` | RD403 | `identity.assert_staff` | actor kind is not `staff` |
| `permission_denied` | RD403 | `identity.assert_staff`, `tenancy.assert_member` | role lacks the permission |
| `not_a_member` | RD403 | `tenancy.assert_member` | no active membership in the tenant, and neither an active support grant nor a staff super role opens it (an unknown tenant id too) |
| `tenant_inactive` | RD403 | `tenancy.assert_member`, `devices.assign_to_fleet`, `fleet.vehicle_reassign` | tenant status is not `active` |
| `imei_invalid` | RD400 | `devices.add_to_stock`, `devices.attest_sim`, `telemetry.ingest_batch` | not 15 digits |
| `imei_check_digit` | RD400 | `devices.add_to_stock` | Luhn check digit wrong |
| `iccid_invalid` | RD400 | `devices.add_to_stock`, `devices.attest_sim`, `devices.correct_records` | not 18 to 22 digits |
| `model_unknown` | RD400 | `devices.add_to_stock` | no profile for the model |
| `profile_not_found` | RD404 | `devices.get_profile` | no profile for the model |
| `device_unknown` | RD404 | devices and telemetry procedures; `install.job_scan`; `identity.session_create`, `identity.pin_device_approve`, `identity.pin_device_decline` | IMEI not in inventory (staff and machine paths); for `install.job_scan` also a unit another tenant holds, with the same message, so a scan cannot probe another fleet; or the mobile device is not an active device of the user |
| `device_not_found` | RD404 | `devices.enqueue_command`, `telemetry.visible_device` (so `latest_for_device` and `positions_for_device`) | IMEI not in inventory, not owned by `p_tenant`, or outside the member's vehicle scope (tenant path) |
| `device_retired` | RD409 | `telemetry.ingest_batch`, `devices.enqueue_command`, `devices.enqueue_identify`, `fleet.link_device`, `install.job_scan` | device status is `retired` |
| `device_not_in_stock` | RD409 | `devices.add_to_stock`, `devices.assign_to_fleet` | IMEI exists in a status other than `stock`, or (assign) is already in a fleet |
| `plate_invalid` | RD400 | `devices.add_to_stock`, `devices.correct_records` | plate not 2 to 16 letters, digits, spaces or dashes after normalisation; for `correct_records` also one that does not start with a letter or digit (`fleet.plate_ok`) |
| `iccid_in_use` | RD409 | `devices.add_to_stock`, `devices.clear_quarantine`, `devices.correct_records` | the SIM is already bound to another device; for `correct_records` a tracker outside the call holds a target SIM, or one SIM is given to two trackers |
| `attestation_changed` | RD409 | `devices.clear_quarantine` | accepting a SIM whose expected ICCID is not the one the tracker attested under the row lock (a newer attestation landed, or none) |
| `expected_iccid_required` | RD400 | `devices.clear_quarantine` | accepting the attested SIM without the ICCID the clerk was shown |
| `corrections_invalid` | RD400 | `devices.correct_records` | not an array of 1 to 10 objects; an entry without a string `imei`, without `sim_iccid` or `plate`, with a value key but not its `expected_` key (or the reverse), with an unknown key or a value that is not a string or null; or an IMEI given twice |
| `records_changed` | RD409 | `devices.correct_records` | under the row lock a tracker's SIM or plate is neither the expected value the clerk read nor already the target |
| `raw_immutable` | RD403 | trigger on `telemetry.raw_packets` | update or delete attempted (retention drops whole partitions instead) |
| `command_length` | RD400 | `devices.enqueue_command` | empty after trim or longer than 1000 chars |
| `command_not_ascii` | RD400 | `devices.enqueue_command` | characters outside printable ASCII |
| `command_not_allowed` | RD403 | `devices.enqueue_command` | tenant actor used a verb that is staff-only |
| `param_not_allowed` | RD403 | `devices.enqueue_command` | a tenant's getparam named a parameter not on `devices.tenant_readable_params`, or no parameter |
| `source_invalid` | RD400 | `devices.enqueue_command`, `payments.inbox_append`, `fleet.named_stage_create` | `p_source` empty or longer than 32 chars; or a payment source outside `daraja_c2b`, `daraja_status`, `sms`, `manual` |
| `command_in_flight` | RD409 | `devices.mark_command_sent` | another command for the IMEI is already `sent` |
| `command_not_found` | RD404 | `devices.cancel_command`, `devices.get_command`, `install.job_identify_get` | no such command, or the actor may not see it |
| `response_too_long` | RD400 | `devices.mark_command_answered` | response longer than 65536 chars |
| `filter_invalid` | RD400 | `devices.list_devices`, `alerts.list_for_tenant`, `fleet.learned_places_list`, `audit.list_all`, `fleet.staff_vehicles_list`, `fleet.staff_vehicles_count`, `fleet.named_stages_list`, `fleet.named_stages_count`, `fleet.named_stage_history`, `fleet.stage_suggestions_list`, `fleet.stage_suggestions_count`, `fleet.staff_stage_suggestions_list`, `fleet.staff_stage_suggestions_count` | unknown filter key or bad value type; for `alerts.list_for_tenant` also an unparseable value, half a cursor or a limit outside 1 to 500; for `fleet.learned_places_list` also a status, kind, `min_visits` or limit outside its values; for `audit.list_all` an action outside `^[a-z0-9_.]{1,64}$` or a limit outside 1 to 500 |
| `profile_invalid` | RD400 | `devices.set_profile` | params not an object of digit keys and string values |
| `records_invalid` | RD400 | `telemetry.ingest_batch` | `p_records` not an array of well-typed objects |
| `batch_too_large` | RD400 | `telemetry.ingest_batch` | more than 1000 records |
| `packet_too_large` | RD400 | `telemetry.ingest_batch` | `p_raw` longer than 70000 bytes |
| `retention_invalid` | RD400 | `telemetry.job_apply_retention`, `telemetry.job_prune_device_events` | keep months below 1 |
| `default_partition_not_empty` | RD409 | `telemetry.job_ensure_partitions` | rows for the month already sit in the default partition |

## Hints: identity, tenancy and abuse controls

Outcome strings are not errors. `otp_issue`, `otp_verify`, `session_refresh`, `stepup_code_verify`,
`phone_change_*` and `pin_device_register` answer with a short machine string in a column (`sent`, `wrong`,
`locked`, `reused`, `pending`, ...) and raise only for malformed input or a permission problem. The app maps
those strings itself; they are listed per procedure in `db/CONTRACT.md`, not here.

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `phone_invalid` | RD400 | `identity.otp_*`, `identity.user_create`, `identity.phone_change_begin`, `identity.staff_phone_set`, `tenancy.invite_create`, `tenancy.ownership_transfer_start_by_phone` | not `+254` followed by 9 digits (`staff_phone_set`: or null) |
| `email_invalid` | RD400 | `identity.user_create`, `identity.email_otp_issue`, `identity.email_otp_verify` | not a lower-case address with one `@` and a dot in the domain |
| `email_missing` | RD400 | `identity.stepup_email_issue` | the user has no valid email address on file for email step-up |
| `hash_invalid` | RD400 | every procedure taking a token, code, refresh or device-secret hash | not 64 lower-case hex characters (the app sends hex SHA-256) |
| `secret_invalid` | RD400 | `identity.staff_totp_set` | encrypted secret not 16 to 256 bytes |
| `lifetime_invalid` | RD400 | `identity.session_create`, `stepup_grant`, `staff_login_pending_create`, `staff_password_link_issue` (more than 72 hours), the code issuers | an expiry in the past, an idle timeout outside 60 s to 90 days, or a code ttl outside 1 minute to 1 hour |
| `kind_invalid` | RD400 | `identity.session_create`, `identity.user_create`, `tenancy.tenant_create`, `fleet.learned_place_observe` | unknown session kind, user kind or tenant kind, or a kind that does not fit the user; a learned place that is not a `turn` or a `stop` |
| `role_invalid` | RD400 | `identity.user_create`, `identity.staff_role_set`, `tenancy.member_set_role`, `tenancy.invite_create` | role unknown for the kind, or a role nobody may be given directly (`owner`) |
| `same_user` | RD400 | `identity.user_merge` | the two rows to merge are the same row, or one of them is null |
| `email_not_held` | RD400 | `identity.user_merge` | the address asked for belongs to neither of the two rows, so a merge cannot set it |
| `phone_not_held` | RD400 | `identity.user_merge` | the number asked for belongs to neither of the two rows, so a merge cannot set it |
| `vehicle_scope_empty` | RD400 | `tenancy.member_set_role`, `tenancy.invite_create` | a vehicle scope with no plate in it; null means every vehicle |
| `status_invalid` | RD400 | `identity.user_set_status`, `tenancy.tenant_set_status`, `fleet.named_stage_set_status` | status outside the table's vocabulary |
| `name_invalid` | RD400 | `identity.user_create`, `identity.pin_device_register`, `tenancy.tenant_create`, `tenancy.customer_update`, `fleet.learned_place_observe`, `fleet.learned_place_rename`, `fleet.learned_place_promote`, `fleet.zone_names_set`, `fleet.named_stage_create`, `fleet.named_stage_update`, `fleet.stage_suggest`, `fleet.stage_suggestion_approve` | empty after trimming or over the column limit; a learned place's name over 80 characters, with a control, line-break or bidi character or a phone number, a blank rename, or promoting an unnamed place |
| `platform_invalid` | RD400 | `identity.pin_device_register` | platform not `android` or `ios` |
| `self_transfer` | RD400 | `tenancy.ownership_transfer_start` | the target is the current owner |
| `until_invalid` | RD400 | `tenancy.support_grant_create`, `identity.phone_auto_approve_set` | grant end not inside the next 24 hours; auto-approval end not in the future |
| `key_invalid` | RD400 | `identity.rate_limit_hit`, `alerts.sms_budget_reserve`, `alerts.sms_budget_settle` | rate limit: key empty or longer than 200 characters; SMS budget: key not 1 to 128 characters of `[A-Za-z0-9:_.-]` |
| `window_invalid` | RD400 | `identity.rate_limit_hit`, `trips.job_refresh_expected_takings`, `trips.job_close_stale_trips`, `alerts.job_release_stale_sms_reservations`, `alerts.job_trip_payment_alerts`, `alerts.job_tracker_silent`, `alerts.job_prune`, `fleet.job_prune_learned_visits`, `identity.job_prune_rate_limits`, `identity.job_prune_login_events`, `trips.rerun_apply`, `trips.job_engine_behind` | a window or sample size outside the bounds the procedure documents |
| `limit_invalid` | RD400 | `identity.budget_hit`, `trips.list_for_day`, `payments.job_process_inbox`, `payments.inbox_stuck_list`, `alerts.notification_claim_batch`, `alerts.notifications_list`, `core.job_prune_events`, `fleet.job_prune_place_cache`, `trips.engine_work_list`, `alerts.job_prune`, `alerts.job_idle_at_terminus`, `telemetry.job_prune_device_events`, `trips.job_refresh_expected_takings`, `devices.job_prune_rejected`, `fleet.job_prune_learned_visits`, `reports.vehicle_days`, `reports.export_rows`, `billing.job_verify_receipts`, `billing.statement_lines_for_day`, `identity.job_prune_rate_limits`, `identity.job_prune_login_events`, `alerts.job_tracker_silent`, `trips.rerun_work_list`, `trips.thresholds_list`, `fleet.route_learning_tenants`, `trips.route_learning_trips`, `trips.route_norm_trips`, `trips.job_engine_behind`, `identity.pin_devices_pending`, `trips.rules_preview_tenants` | missing principal or day, or a limit outside the bounds the procedure documents |
| `parked_invalid` | RD400 | `alerts.job_tracker_silent` | a parked window shorter than the silent window, over 24 hours, or missing |
| `settle_invalid` | RD400 | `payments.job_process_inbox`, `trips.rerun_work_list` | a settle interval shorter than the stage window or longer than 6 hours (`rerun_work_list`: null, or outside 0 to 1 hour) |
| `days_invalid` | RD400 | `trips.rerun_back_fill` | a day count missing or outside 1 to 60 |
| `stage_invalid` | RD400 | `payments.job_process_inbox`, `trips.rerun_apply` | a stage window outside 1 minute to 2 hours (`payments.stage_window_max()`) |
| `estimate_invalid` | RD400 | `alerts.sms_budget_reserve`, `alerts.sms_budget_settle` | an estimate (or an actual cost that is not null) outside 0 to 100000 cents |
| `class_invalid` | RD400 | `alerts.sms_budget_reserve` | class not `otp` or `notice` |
| `outcome_invalid` | RD400 | `alerts.sms_budget_settle`, `alerts.notification_mark` | settle: outcome not `accepted`, `rejected`, `temporary`, `permanent` or `indeterminate`; mark: not `sent`, `retry`, `failed`, `unknown` or `parked` |
| `budget_invalid` | RD400 | `alerts.sms_budget_set`, `alerts.sms_budget_set_v2` | a limit null or out of range: budget 1 to 100000000 cents, caps 1 to 1000000, notice share 10 to 90, OTP share 50 to 90, security reserve 1 to 20 and below the notice share |
| `rule_invalid` | RD400 | `core.security_alert`, `billing.approval_rule_set` | rule not 1 to 60 characters of `[a-z0-9_]`; an approval rule is the action's floor (`approval_actions.min_needed`) to 3 approvers, a bound only on an action that moves money, and 0 to 7 days |
| `severity_invalid` | RD400 | `core.security_alert` | severity not `low`, `medium`, `high` or `critical` |
| `not_mobile_user` | RD403 | `identity.pin_device_register`, `identity.phone_change_begin` | the actor is staff; only owner users and technicians hold a phone or a device |
| `invite_phone_mismatch` | RD403 | `tenancy.invite_accept` | the invite was sent to another number than the actor's |
| `user_unknown` | RD404 | `identity.*` user and credential procedures, `tenancy.tenant_create`, `tenancy.ownership_transfer_start`, `tenancy.ownership_transfer_start_by_phone` | no such user, not active, or not of the kind the procedure needs |
| `session_unknown` | RD404 | `identity.stepup_grant`, `identity.stepup_code_issue` | the session does not exist, is revoked or is past its absolute lifetime. `identity.stepup_code_verify` does **not** raise it: a session that died between issuing a code and verifying it answers the outcome `expired` |
| `tenant_not_found` | RD404 | `tenancy.tenant_get`, `tenancy.tenant_set_status`, `tenancy.customer_update`, `alerts.raise_alert`, `alerts.notify_members`, `alerts.notification_enqueue`, `alerts.tenant_cap_set`, `devices.assign_to_fleet`, `fleet.vehicle_reassign`, `fleet.zone_set_auto_publish`, `fleet.zone_routes_auto_publish`, `trips.engine_version_set`, `trips.rules_adopt`, `trips.rules_adopt_back`, `trips.noise_visibility_detail`, `trips.noise_visibility_fleet_set` | no such tenant (staff and machine paths); the two automatic zone publishes also refuse a tenant that is not active, so a tenant suspended after the worker listed it gets no new set |
| `member_not_found` | RD404 | `tenancy.member_set_role` | no active membership for that user in the tenant |
| `invite_not_found` | RD404 | `tenancy.invite_accept`, `tenancy.invite_revoke` | unknown, expired, revoked or already used token |
| `grant_not_found` | RD404 | `tenancy.support_view_record` | no active support grant with that id |
| `transfer_not_found` | RD404 | `tenancy.ownership_transfer_*` | unknown transfer, or one the actor is not a party to (`accept` needs the target, `cancel` either party or staff `customers_edit`); the two are indistinguishable so a transfer id cannot be probed |
| `phone_in_use` | RD409 | `identity.user_create`, `identity.staff_phone_set`, `tenancy.invite_create`, `tenancy.ownership_transfer_start_by_phone` | the number belongs to another user (or to a staff or technician user) |
| `email_in_use` | RD409 | `identity.user_create`, `tenancy.customer_update` | the address belongs to another user |
| `role_held` | RD409 | `identity.user_role_grant` | the user already holds that kind, so there is nothing to grant |
| `super_admin_cap` | RD409 | `identity.user_create`, `identity.staff_role_set`, `identity.user_set_status` | a third active super admin would exist (created, promoted or enabled again) |
| `last_super` | RD409 | `identity.user_set_status`, `identity.staff_role_set` | disabling or demoting the target would leave no active super admin |
| `self_disable` | RD409 | `identity.user_set_status` | a staff actor tried to disable itself |
| `password_missing` | RD409 | `identity.staff_password_only_set` | password-only sign-in turned on for a staff user with no password |
| `password_set` | RD409 | `identity.staff_password_link_issue` | a first-password link asked for a staff user who already has a password |
| `link_invalid` | RD404 | `identity.staff_password_link_peek`, `identity.staff_password_link_redeem` | the first-password link is unknown, used, voided or expired, or its user is no longer an active staff user without a password; one answer for all |
| `device_exists` | RD409 | `identity.pin_device_register` | the device id is already registered |
| `device_not_pending` | RD409 | `identity.pin_device_approve`, `identity.pin_device_decline` | approve: the device is `locked` (a PIN lockout, a decline, or another device was approved); decline: the device is `active`. Only a pending device is approved or declined |
| `user_disabled` | RD409 | `identity.pin_device_approve`, `identity.phone_auto_approve_set` | the device's user (or the technician to auto-approve) is disabled; enable them first (declining a device still works) |
| `already_member` | RD409 | `tenancy.invite_create` | the invited phone is already an active member |
| `owner_immutable` | RD409 | `tenancy.member_set_role`, `tenancy.member_remove` | the owner changes only through an ownership transfer |
| `not_the_owner` | RD409 | `tenancy.ownership_transfer_start`, `tenancy.ownership_transfer_start_by_phone` | the actor holds the permission but is not the current owner |
| `transfer_open` | RD409 | `tenancy.ownership_transfer_start`, `tenancy.ownership_transfer_start_by_phone` | a transfer for this tenant is already open |
| `transfer_state` | RD409 | `tenancy.ownership_transfer_accept`, `_confirm` | the transfer is cancelled, completed, or already past that step |
| `transfer_expired` | RD409 | `tenancy.ownership_transfer_accept`, `_confirm` | the transfer is older than 7 days |
| `deletion_request_not_found` | RD404 | `identity.deletion_request_complete`, `identity.deletion_request_decline` | no such account deletion request |
| `deletion_request_state` | RD409 | `identity.deletion_request_complete`, `identity.deletion_request_decline` | the request is already completed or declined |
| `sole_owner` | RD409 | `identity.deletion_request_complete` | the person still owns a tenant with other active members; transfer the ownership or remove the members first |
| `token_invalid` | RD400 | `identity.push_token_set` | the token is null or not an Expo push token |
| `not_mobile_session` | RD403 | `identity.push_token_set`, `identity.push_token_clear` | the session is not an unrevoked, unexpired mobile session of the actor on one of their active devices |
| `users_required` | RD400 | `tenancy.vehicle_members_set` | the members a vehicle belongs to were not given; an empty list means none |
| `member_unknown` | RD400 | `tenancy.vehicle_members_set` | an id named is not an active member of this tenant |

## Hints: fleet

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `plate_invalid` | RD400 | `fleet.vehicle_create`, `install.request_create` | not 2 to 16 letters, digits, spaces or dashes after normalisation |
| `plate_in_use` | RD409 | `fleet.vehicle_create` | that plate already names a vehicle, anywhere in the system |
| `model_invalid` | RD400 | `fleet.vehicle_create`, `fleet.vehicle_update` | model empty after trimming or over 60 characters |
| `seats_invalid` | RD400 | `fleet.vehicle_update` | seats outside 1 to 80 |
| `clear_invalid` | RD400 | `fleet.vehicle_update` | `p_clear` is null, holds a null or a name other than `model` and `seats`, or names a field the same call sets |
| `vehicle_not_found` | RD404 | every vehicle-scoped procedure, `trips.engine_attempt_failed`, `install.job_activate`, `alerts.raise_alert`, `alerts.notify_members`, `fleet.zone_set_auto_publish` | unknown vehicle, one of another tenant, one outside the member's vehicle scope, (in `job_activate`) a plate that is not a vehicle yet, or (in `zone_set_auto_publish`) a night spot's vehicle that is not the tenant's |
| `target_invalid` | RD400 | `fleet.vehicle_set_payment_target` | a till that is not 5 to 9 digits, a paybill without an account reference, or both kinds at once |
| `target_in_use` | RD409 | `fleet.vehicle_set_payment_target` | that till, or that paybill plus account reference, is in force for another vehicle |
| `effective_from_invalid` | RD400 | `fleet.vehicle_set_payment_target`, `fleet.link_device` | an effective date in the past; history is never rewritten |
| `cooling_period` | RD403 | `fleet.vehicle_set_payment_target`, `identity.phone_change_begin` | the actor changed phone or device less than 24 hours ago |
| `device_in_use` | RD409 | `fleet.link_device` (so both link paths) | that device is on another vehicle |
| `zone_invalid` | RD400 | `fleet.zone_upsert`, `fleet.zone_publish_one` | name, latitude, longitude or a radius outside 20 to 20000 m |
| `zone_not_found` | RD404 | `fleet.zone_upsert`, `fleet.zone_names_set`, `fleet.stage_suggest`, `fleet.stage_candidates` | no such zone in the tenant's draft, or (in `zone_names_set`) none published, or one whose place left the published set |
| `zone_set_published` | RD409 | `fleet.zone_upsert`, `fleet.zone_delete` | that zone belongs to a published set, which is immutable |
| `zone_set_empty` | RD409 | `fleet.zone_set_publish`, `fleet.zone_set_auto_publish` | there is no draft, or the draft holds no zones; for the automatic publish, nothing was learned and nothing was drawn |
| `zone_name_taken` | RD409 | `fleet.zone_publish_one`, `fleet.zone_names_set` | another zone of the published set or the open draft goes by that name, as its name or an other name, in any case; the message names it |
| `zone_names_changed` | RD409 | `fleet.zone_names_set` | the names of the zone changed since it was shown; read it again |
| `zone_set_too_large` | RD409 | `fleet.zone_set_publish`, `fleet.zone_publish_one`, `fleet.zone_names_set`, `fleet.zone_upsert` | more than 200 zones in one set |
| `main_zone_required` | RD409 | `fleet.zone_set_publish`, `fleet.zone_publish_one`, `fleet.zone_names_set`, `fleet.zone_set_auto_publish` | a set must have at least one main zone (a terminus), where an arriving trip closes as done; a learned terminus where a vehicle parks for the night does not count |
| `catalogue_invalid` | RD400 | `fleet.stage_catalogue_load` | a key not 1 to 40 of `[a-z0-9-]`, or meta without title 1..120, licence 1..40 and attribution 1..500, a source_url over 300, a data_date not `YYYY-MM-DD`, or an active that is not a boolean |
| `stages_invalid` | RD400 | `fleet.stage_catalogue_load` | not 1 to 6000 stages, an id not 1 to 40 printable ASCII without a space, a repeated id, a name not 1..200, a point off the earth or at 0,0, or a radius not a whole 15..150 m |
| `routes_invalid` | RD400 | `fleet.stage_catalogue_load` | over 1000 routes, a repeated or malformed id, a bad name, short name, direction or headsign, a route with not 2 to 300 stages, a stage that is not in the same load, or over 100000 stage references in all |
| `zone_routes_invalid` | RD400 | `fleet.zone_routes_auto_publish` | over 100 routes; a route without a uuid origin and destination, a confidence 0..1, whole counts 0..1000000 or 2 to 8 `{lat, lon}` checkpoints; or ends that are not two different main zones of the version given |
| `zones_invalid` | RD400 | `fleet.zone_set_auto_publish` | over 200 zones, a key outside `stop:<catalogue>:<stop id>` or `cell:<n>:<lat>:<lon>`, a repeated key, a name not 1..60, a point off the earth, a radius not 20..20000 m, a main that is not a boolean, over 1000 retired keys or one also in the zones, or a stop key naming no active stage of an active catalogue |
| `night_invalid` | RD400 | `fleet.zone_set_auto_publish` | over 500 vehicles, a vehicle listed twice, over 5 spots for one, or a spot not {lat, lon, radius_m 20..2000} |
| `place_invalid` | RD400 | `fleet.place_cache_put`, `fleet.named_stage_create`, `fleet.named_stage_update`, `fleet.stage_suggestion_approve`, `fleet.staff_stage_candidates` | a provider or source outside `^[a-z][a-z0-9_]{0,31}$`, a cell size outside 1..1000000, a point off the earth (NaN included), a name over 80 characters or with a control, line-break or bidi character (null is refused; no name is `''`), an unknown kind, or a ttl outside 1..31536000 seconds |
| `purge_invalid` | RD400 | `fleet.place_cache_purge` | no provider; neither or both of a whole cell and a name piece; a name piece under 3 or over 80 characters; a block outside 0..365 days; `p_apply` null |
| `cell_invalid` | RD400 | `fleet.learned_place_observe` | a cell size outside 1..1000000, or cell indices of no point on earth at that size |
| `point_invalid` | RD400 | `fleet.learned_place_observe` | a point off the earth (NaN included) or outside its cell by more than a micro-degree, or an end more than 5 minutes ahead of the database's clock |
| `place_not_found` | RD404 | `fleet.learned_place_rename`, `fleet.learned_place_dismiss`, `fleet.learned_place_promote` | unknown learned place, one of another tenant, or an actor with a vehicle scope |
| `place_promoted` | RD409 | `fleet.learned_place_dismiss` | the place was promoted and its zone exists |
| `same_tenant` | RD400 | `fleet.vehicle_reassign` | the vehicle is already in the destination fleet |
| `trip_live` | RD409 | `fleet.vehicle_reassign` | the vehicle has a live trip; close it first |
| `aliases_invalid` | RD400 | `fleet.named_stage_create`, `fleet.named_stage_update`, `fleet.stage_suggestion_approve`, `fleet.zone_names_set` | more than 10 other names, or one that is blank, over 60 characters, holds a control or bidi character, or a phone number |
| `stop_unknown` | RD400 | `fleet.named_stage_create` | a catalogue stop that does not exist, or only one of catalogue and stop id given |
| `stage_exists` | RD409 | `fleet.named_stage_create`, `fleet.named_stage_update`, `fleet.named_stage_set_status`, `fleet.stage_suggestion_approve` | an active stage of the same name, ignoring case, already covers this place; edit that stage, or approve onto it |
| `stage_not_found` | RD404 | `fleet.named_stage_update`, `fleet.named_stage_set_status`, `fleet.named_stage_get`, `fleet.named_stage_history`, `fleet.stage_suggestion_approve` | no such named stage |
| `stage_retired` | RD409 | `fleet.named_stage_update`, `fleet.stage_suggestion_approve` | the stage is retired; restore it first |
| `suggestion_open` | RD409 | `fleet.stage_suggest` | the fleet already has an open suggestion within 50 m of this zone, with another name or note; withdraw it first |
| `suggestions_full` | RD409 | `fleet.stage_suggest` | the fleet has 50 open suggestions |
| `suggestion_not_found` | RD404 | `fleet.stage_suggestion_withdraw`, `fleet.stage_suggestion_approve`, `fleet.stage_suggestion_reject` | no such suggestion, another fleet's, or an actor with a vehicle scope |
| `suggestion_state` | RD409 | `fleet.stage_suggestion_withdraw`, `fleet.stage_suggestion_approve`, `fleet.stage_suggestion_reject` | the suggestion is already decided or withdrawn |

## Hints: install

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `notes_invalid` | RD400 | `install.request_create` | notes longer than 500 characters |
| `request_open` | RD409 | `install.request_create` | an install request for that plate is already open |
| `request_not_found` | RD404 | `install.job_create` | no such request |
| `request_closed` | RD409 | `install.job_create` | the request is done or cancelled |
| `job_in_progress` | RD409 | `install.request_cancel` | the technician has already started; cancel the job first |
| `employer_invalid` | RD400 | `install.technician_upsert` | employer empty after trimming or over 60 characters |
| `fleets_invalid` | RD400 | `install.technician_upsert` | an empty fleet list or one with a null; null means every tenant, and a technician who may work nowhere is inactive |
| `active_invalid` | RD400 | `install.technician_upsert` | `p_active` null: the flag is always stated |
| `technician_unknown` | RD404 | `install.job_create`, `identity.phone_auto_approve_set` | no `install.technicians` row for that user; for auto-approval, no technician user with that id |
| `technician_unavailable` | RD409 | `install.job_create` | the technician is inactive or has no registered mobile device |
| `fleet_not_allowed` | RD403 | `install.job_create` | the technician's `fleets_allowed` does not include this tenant |
| `scheduled_for_invalid` | RD400 | `install.job_create` | not within the next 90 days |
| `job_open` | RD409 | `install.job_create` | a job for that request is already open |
| `job_not_found` | RD404 | every job procedure | unknown job, a technician's job that is not theirs, or staff without `technicians_view`; the three are indistinguishable so a job id cannot be probed |
| `job_state` | RD409 | every job procedure | the step does not apply in the job's current status, and the message names it |
| `job_no_device` | RD409 | `install.job_identify`, `install.job_identify_get`, `install.job_activate`, `install.job_device_status`, `install.job_positions` | nothing has been scanned yet |
| `device_faulty` | RD409 | `install.job_scan` | the tracker is quarantined or in status `tamper` |
| `device_installed` | RD409 | `install.job_scan`, `install.job_identify`, `install.job_identify_get`, `install.job_check_begin`, `install.job_device_status`, `install.job_positions` | the tracker is already fitted to a vehicle |
| `device_on_other_job` | RD409 | `install.job_scan`, `fleet.link_device` (so `fleet.vehicle_link_device`) | the tracker is scanned on another job that is running |
| `check_kind_invalid` | RD400 | `install.job_record_check`, `install.job_check_begin` | not one of power, ignition, gps, sim, tamper, mounting; for `job_check_begin`, not one of the four with a window (power, ignition, gps, sim) |
| `restart_invalid` | RD400 | `install.job_check_begin` | `p_restart` null: whether the window restarts is always stated |
| `check_not_begun` | RD409 | `install.job_record_check` | a `pass` of power, ignition, gps or sim with no window begun for the job's current unit (`install.job_check_begin`) |
| `check_unproven` | RD409 | `install.job_record_check` | a `pass` of power, ignition, gps or sim that telemetry since the window's start does not prove (`install.check_evidence`); the message names the reason |
| `check_result_invalid` | RD400 | `install.job_record_check` | result not `pass` or `fail` |
| `check_value_invalid` | RD400 | `install.job_record_check` | value not a json object, or over 2000 characters |
| `photo_invalid` | RD400 | `install.job_photo_record` | missing or bad kind, key, digest, size or content type; only jpeg and png |
| `photo_reused` | RD409 | `install.job_photo_record` | the same image is already another kind of photo of this job |
| `checks_incomplete` | RD409 | `install.job_activate` | power, ignition, gps or sim has no `pass`; the message names the missing ones |
| `checks_unproven` | RD409 | `install.job_activate` | a recorded `pass` that telemetry does not prove (`install.check_evidence`), such as one stored before the rule, or a unit quarantined since; the message names each kind and its reason |
| `photos_missing` | RD409 | `install.job_activate` | a `before` and an `after` photo are required |
| `reason_invalid` | RD400 | `install.job_return`, `install.job_cancel`, `billing.receipt_verify`, `devices.correct_records`, `identity.deletion_request_decline`, `fleet.vehicle_reassign` | reason empty or over 200 characters |

## Hints: trips

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `state_invalid` | RD400 | `trips.engine_apply` | the engine state is not a json object, or is over 64 KiB |
| `trips_invalid` | RD400 | `trips.engine_apply`, `trips.history_apply`, `trips.rerun_apply` (all three through `trips.trip_details_apply`) | not an array of at most 500 objects, or a trip without `started_at`, with an unknown status, with a route key outside `[a-z0-9-]`, or closed without a reason the engine knows; for `rerun_apply` also a trip that is not closed (`done` or `short`), or an `id` that is not a uuid; for all three also a malformed optional detail, event or checkpoint (see `trips.engine_apply`) |
| `trip_times_invalid` | RD400 | `trips.engine_apply`, `trips.rerun_apply` | a time that is not a timestamp, a finished trip with no `ended_at`, or `ended_at` at or before `started_at` |
| `rerun_none` | RD404 | `trips.rerun_window` | nothing is queued for that vehicle and day (another worker's apply took it, or it was never late) |
| `rerun_not_ready` | RD409 | `trips.rerun_window` | the live engine has not yet passed the late record at a quiet point; `trips.rerun_work_list` never lists such a row |
| `rerun_stale` | RD409 | `trips.rerun_apply` | the queue row's revision is not the one passed (a later late batch or another apply came first), the kept and gone ids are not exactly the window's stored closed trips, or a rebuilt trip's start, kept or new, is already another trip's (a gone one's included); read the window again |
| `engine_moved` | RD409 | `trips.rerun_apply` | the live engine holds part of the window: it has no state, its cursor is more than 1 microsecond before `until`, or a live trip starts before `until` |
| `outside_window` | RD409 | `trips.rerun_apply` | a rebuilt trip starts at or before `from_at`, at or after `until`, or ends after `until`; or an excursion leaves at or before `from_at`, or returns (or, never back, leaves) after `until` |
| `events_invalid` | RD400 | `trips.engine_apply` | not an array of at most 100 objects, an event without a dotted type or with a payload that is not an object, or a `trips.trip_closed` whose `started_at` names no closed trip of the vehicle |
| `excursions_invalid` | RD400 | `trips.engine_apply`, `trips.history_apply`, `trips.rerun_apply` (all three through `trips.excursions_apply`) | `p_excursions` is not an array of at most 100 objects (500 for `history_apply` and `rerun_apply`), or an excursion without a string `zone` of 1 to 60 characters, a string `exited_at` that is a time, a `returned_at` that is null or a time after `exited_at`, or a whole `distance_m` of 0 or more; or two excursions in one call with the same `exited_at` |
| `cursor_backwards` | RD409 | `trips.engine_apply` | the batch would retreat a cursor the engine already acknowledged |
| `live_trip_conflict` | RD409 | `trips.engine_apply` | the batch opens a second live trip while another is still live for that vehicle |
| `thresholds_stale` | RD409 | `trips.thresholds_set` | the thresholds moved past the version the change was made against; reload them and set again |
| `routes_stale` | RD409 | `fleet.zone_routes_auto_publish` | the version the routes were learned from is not the newest published one; learn again from the new version |
| `thresholds_invalid` | RD400 | `trips.thresholds_set` | changes is not an object of threshold name to number (null only for `max_hdop`), a whole-number threshold got a fraction, a value is outside its range, `timeout_factor` is below `duration_high_factor`, `norm_band_hours` is not an array of 1 to 8 ascending hours 0..23, or the note is not 1 to 500 characters |
| `thresholds_immutable` | RD403 | trigger on `trips.engine_thresholds` | update, delete or truncate attempted; a change is a new version |
| `norms_invalid` | RD400 | `trips.route_norms_apply` | rows is not an array of at most 5000 objects with exactly route_key, band, trips, three duration and three distance percentiles and distance_source; a value is out of range or out of order; two rows share a route and band; or the tenant does not exist |
| `route_key_invalid` | RD400 | `trips.route_norms_for` | a route key is 1 to 60 lowercase letters, digits and hyphens |
| `engine_version_invalid` | RD400 | `trips.engine_version_set` | the engine version is not 2 or 3 |
| `rules_live_from_invalid` | RD400 | `trips.rules_adopt`, `trips.rules_adopt_back` | the day the rules change is missing or not the start of an operating day (00:00 UTC); for `rules_adopt` already started, for `rules_adopt_back` still to come or more than 89 days before today's |
| `rules_proposal_unknown` | RD404 | `trips.rules_adopt`, `trips.rules_adopt_back` | no proposal has that version |
| `rules_engine_mismatch` | RD409 | `trips.rules_adopt`, `trips.rules_adopt_back` | the proposal is for another engine than the one building the fleet's trips; switch the engine first |
| `visibility_invalid` | RD400 | `trips.noise_visibility_set`, `trips.noise_visibility_platform_set`, `trips.noise_visibility_fleet_set` | changes is not an object of `loop`, `garage`, `car_wash` or `fuel` to true or false (null too for an owner's or a fleet's value, which clears it) |
| `preview_invalid` | RD400 | `trips.rules_preview_save` | no tenant or vehicles, trips that are not an array of at most 20000 objects, a vehicle of another fleet, a proposed trip of a vehicle not replayed or starting outside the window, a window that is not 1 microsecond to 8 days, or a value that breaks a column's rule (unknown thresholds or proposal version, an engine other than 2 or 3, an end before the start, a negative distance) |
| `trip_not_found` | RD404 | `trips.trip_get`, `trips.trip_checkpoints_get`, `alerts.raise_alert`, `payments.assign_unmatched`, `fleet.learned_place_observe` | unknown trip, one of another tenant, or one on a vehicle outside the actor's scope; for `raise_alert`, a trip that is not the given vehicle's; for `learned_place_observe`, also a trip still live, or one not closed with the kind's reason (`turned_back` for a turn, `long_stop` for a stop) |

## Hints: payments

Money has one more rule than the rest of the catalogue: a procedure here never raises because a payment is
awkward. An unparseable body, a duplicate confirmation, money for an unknown shortcode and a reversed
transaction are all recorded, not refused. These codes are for malformed calls and for states the caller must
not be allowed to confuse.

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `raw_too_large` | RD400 | `payments.inbox_append` | the body is empty or over 64 KiB |
| `headers_invalid` | RD400 | `payments.inbox_append` | headers not a json object, or over 8 KiB |
| `door_invalid` | RD400 | `payments.inbox_append` | `p_door_shortcode` not 5 to 7 digits, or given on a source other than `daraja_c2b` or `daraja_billing` |
| `inbox_immutable` | RD403 | trigger on `payments.inbox` | an attempt to change `raw`, `source` or `received_at`, or to delete a row; the body is evidence |
| `inbox_not_found` | RD404 | `payments.inbox_mark_*` | no inbox row with that id |
| `inbox_state` | RD409 | `payments.inbox_mark_*` | the row was already judged; a verdict is not overwritten |
| `trans_id_invalid` | RD400 | `payments.inbox_mark_parsed` | not 1 to 40 alphanumeric characters |
| `parsed_invalid` | RD400 | `payments.inbox_mark_parsed` | not a json object under 8 KiB, or missing `amount_cents` or `trans_time` |
| `raw_invalid` | RD400 | `payments.status_result_append` | not a json object under 16 KiB |
| `payment_not_found` | RD404 | `payments.assign_unmatched`, `payments.mark_reversed` | no such payment, one that does not belong to the tenant, or one of a plate outside the member's vehicle scope |
| `payment_state` | RD409 | same | the payment is not in a state that step applies to (already assigned, already reversed, or still pending for `assign_unmatched`) |
| `payment_time_outside_trip` | RD409 | `payments.assign_unmatched` | the vehicle was not on that trip at the payment's time: more than 2 hours before it started (`payments.stage_window_max()`) or more than 30 minutes after it ended |
| `cash_handin_version` | RD409 | `payments.cash_handin_set` | the hand-in changed since it was read: the stated version is not the stored one, or a hand-in exists where none was stated; read it again with `payments.cash_handin_get` |
| `amount_invalid` | RD400 | `payments.cash_handin_set` | outside 0 to 10000000 cents |
| `day_invalid` | RD400 | `payments.cash_handin_set`, `billing.mpesa_receipts_for_day`, `billing.statement_lines_for_day` | in the future, or more than 31 days ago; a day of Rada's M-Pesa money or of its paybill statement is today or up to 366 days ago |
| `note_invalid` | RD400 | `payments.cash_handin_set`, `alerts.resolve`, `fleet.named_stage_create`, `fleet.named_stage_update`, `fleet.named_stage_set_status`, `fleet.stage_suggest`, `fleet.stage_suggestion_approve`, `fleet.stage_suggestion_reject` | a note over 200 characters |

## Hints: alerts

The worker's machine paths (`raise_alert`, `notify_members`, `notification_enqueue`, the claim and the marks) raise
these for malformed calls only. A full budget, a full tenant cap, a missing phone or a recipient who left is never an
error: the row is parked or failed with a `last_error` code (`tenant_cap`, `no_contact`, `alert_resolved`, `alert_acknowledged`, `recipient_inactive`,
`recipient_muted`, `claim_expired`, `expired`) and the worker reads that, not an exception. In the same way, a provider ref that
another notification already holds is not an error: the row is `sent` with no ref and `last_error`
`provider_ref_taken`.

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `kind_invalid` | RD400 | `alerts.raise_alert` | kind not 1 to 34 characters of `[a-z_.]` (34, so `alert.<kind>` is a template) |
| `severity_invalid` | RD400 | `alerts.raise_alert`, `alerts.notify_members`, `alerts.notification_enqueue` | not `info`, `warning` or `critical` |
| `dedupe_key_invalid` | RD400 | same | empty, null or over 200 characters |
| `text_invalid` | RD400 | `alerts.raise_alert`, `core.sms_wording_set` (see SMS wordings) | title not 1 to 120 characters, body over 500, or either carrying a phone number |
| `payload_invalid` | RD400 | `alerts.raise_alert` | payload not a json object under 8 KiB |
| `expiry_invalid` | RD400 | `alerts.raise_alert`, `alerts.notify_members`, `alerts.notification_enqueue` | expiry outside 5 minutes to 7 days |
| `template_invalid` | RD400 | `alerts.notify_members`, `alerts.notification_enqueue` | template not 1 to 40 characters of `[a-z_.]`; for `notification_enqueue` also any `alert.<kind>` template, which only `raise_alert` queues, with its alert |
| `params_invalid` | RD400 | same | params not a json object under 4 KiB, or carrying a phone number (`alerts.phone_shaped`) |
| `permission_invalid` | RD400 | `alerts.notify_members` | not a tenant permission in `identity.permission_matrix` |
| `channel_invalid` | RD400 | `alerts.notification_enqueue` | channel not `sms` |
| `user_not_found` | RD404 | `alerts.notification_enqueue` | the user is not an active member of the tenant, or is disabled |
| `alert_not_found` | RD404 | `alerts.alert_get`, `alerts.acknowledge`, `alerts.resolve` (through `alerts.visible_alert`), `alerts.notify_members` | unknown alert, another tenant's, or (member paths) one outside the actor's vehicle scope, which includes every fleet-wide alert for a scoped member |
| `alert_state` | RD409 | `alerts.acknowledge` | the alert is resolved |
| `worker_invalid` | RD400 | `alerts.notification_claim_batch` | worker name not 1 to 64 characters of `[A-Za-z0-9:_.-]` |
| `lease_invalid` | RD400 | `alerts.notification_claim_batch` | lease outside 30 to 900 seconds |
| `notification_not_found` | RD404 | `alerts.notification_begin_send`, `alerts.notification_mark`, `alerts.notification_release` | no notification with that id |
| `notification_state` | RD409 | same | the caller does not hold a live claim on the row (another worker, a lease that ran out before `begin_send`, a row already marked with a different outcome), or a send outcome without `begin_send`, or a release after `begin_send`; the worker skips the row |
| `error_invalid` | RD400 | `alerts.notification_mark` | `p_error` not a snake_case code `^[a-z][a-z0-9_]{0,63}$` |
| `retry_after_invalid` | RD400 | `alerts.notification_mark` | `p_retry_after` outside 1 to 86400 seconds |
| `provider_ref_invalid` | RD400 | `alerts.notification_mark` | `p_provider` and `p_provider_ref` not both null or both set, set with an outcome other than `sent`, or outside `^[a-z][a-z0-9_]{0,31}$` and `^[A-Za-z0-9_.:-]{1,100}$` |
| `report_invalid` | RD400 | `alerts.delivery_report_record` | provider or ref null or outside the same grammar, state not `delivered`, `failed` or `unknown`, or a failure reason with another state or outside `^[a-z][a-z0-9_]{0,63}$` |
| `ratio_invalid` | RD400 | `alerts.job_trip_payment_alerts` | low ratio outside 0.1 to 0.9 |
| `quiet_hours_invalid` | RD400 | `alerts.quiet_hours_set` | a null start or end (equal times switch quiet hours off) |
| `cap_invalid` | RD400 | `alerts.tenant_cap_set` | a cap outside 0 to 100000 (null removes the override) |
| `hold_invalid` | RD400 | `alerts.auto_zones_hold_set` | a hold outside 0 to 30 days (0 lets the first automatic zones notify at once) |
| `rules_invalid` | RD400 | `alerts.rules_set` | the rules are not an object naming each of the eight thresholds exactly once, a whole number is text, a fraction or past an integer, a time is not a time of day, or a value is outside its range (silent 10 to 1440 minutes, parked from silent to 1440, factor 100 to 1000 percent, floor 5 to 600 minutes, samples 3 to 1000, look-back 7 to 90 days, day start before day end) |
| `rules_stale` | RD409 | `alerts.rules_set` | the rules moved past the version the change was made against; reload them and set again (the same values again are a retry, not a conflict) |
| `preferences_invalid` | RD400 | `alerts.preferences_set` | the switches are not a non-empty object of kinds in `alerts.switchable_kinds`, each `true` or `false` |

## Hints: outbox

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `consumer_invalid` | RD400 | `core.events_register` | a name not matching `^[a-z][a-z0-9_.:-]{0,63}$`, or null |
| `start_invalid` | RD400 | `core.events_register` | a start other than `head` or `tail`, or null |
| `attempts_invalid` | RD400 | `core.events_park` | attempts outside 1 to 1000, or null |
| `error_invalid` | RD400 | `core.events_park` | an error that is not a code matching `^[a-z][a-z0-9_]{0,63}$` |
| `consumer_unknown` | RD404 | `core.events_claim`, `core.events_ack`, `core.events_park`, `core.events_claim_unparked`, `core.events_parked_done`, `core.events_retire` | the consumer was never registered (or was retired) |
| `park_not_head` | RD409 | `core.events_park` | the event is not the consumer's next event, or no claim delivered it yet, and it is not parked already |
| `parked_not_found` | RD404 | `core.events_unpark` | the consumer has no park for that event |
| `park_not_retrying` | RD409 | `core.events_parked_done` | the park was never released with `events_unpark` |

## Hints: billing

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `feature_off` | RD403 | `billing.require_feature`, after the membership: `alerts.list_for_tenant`, `alert_get`, `acknowledge`, `resolve` (`alerts`); `fleet.learned_places_list`, `learned_place_rename`, `learned_place_dismiss`, `learned_place_promote` (`learned_places`); `devices.enqueue_command`, tenant path (`remote_commands`); `payments.assign_unmatched`, `cash_handin_get`, `cash_handin_set`, `list_for_day`, `hesabu`, `unmatched_list`, tenant path, and `trips.expected_for_route` (`payments`); `reports.fleet_days`, `vehicle_days` (`reports`); `reports.export_rows` (`reports_csv`) | the tenant's package does not give it that feature now; a paused tenant has Basic's features |
| `account_no_taken` | RD409 | `billing.job_issue_invoices` | no free account number |
| `account_not_found` | RD404 | `billing.account_get`, `billing.accounts_lock`, `billing.receipt_assign`, `billing.receipt_reassign`, `billing.receipt_record`, `billing.subscription_change` | no billing account yet; that tenant has no billing account |
| `action_unknown` | RD400 | `billing.approval_rule_set`, `billing.movement_open` | unknown action <value> |
| `advertise_asked` | RD409 | `core.collection_shortcode_set_advertised` | another staff member's ask is waiting |
| `advertise_not_asked` | RD409 | `core.collection_shortcode_advertise_approve` | no ask to advertise is waiting |
| `approval_not_found` | RD404 | `billing.approval_decide`, `billing.approval_rule_apply`, `billing.approval_withdraw`, `billing.credit_note_apply`, `billing.receipt_assign_apply`, `billing.receipt_entry_apply`, `billing.receipt_reassign_apply`, `billing.receipt_verify_apply`, `billing.refund_apply` | no such request; no such rule change; no such credit note request |
| `approval_state` | RD409 | `billing.approval_decide`, `billing.approval_rule_set`, `billing.approval_withdraw`, `billing.movement_open` | a request is waiting on <value>; that request is not waiting for you; that request is not waiting |
| `approvers_unavailable` | RD409 | `billing.approval_rule_set`, `billing.movement_open` | fewer than <value> other staff can decide <value>; fewer than <value> people besides a requester can decide <value> |
| `as_of_invalid` | RD400 | `billing.job_invoice_reminders`, `billing.job_issue_invoices`, `billing.job_verify_receipts`, `billing.pull_window`, `billing.statement_pulled` | the instant is later than now |
| `billing_immutable` | RD403 | `billing.account_guard`, `billing.allocation_check`, `billing.append_only`, `billing.approval_action_guard`, `billing.approval_guard`, `billing.approval_vote_guard`, `billing.invoice_guard`, `billing.package_guard`, `billing.period_guard`, `billing.receipt_guard`, `billing.receipt_why_guard`, `billing.refund_guard`, `billing.settings_guard`, `billing.statement_line_guard`, `billing.statement_pull_guard` | <value>.<value> is append-only; a package is never deleted and keeps its code and rank; billing.settings keeps its one row; a statement line is never deleted and keeps what was first pulled; a pull mark is never deleted and only moves forward; a receipt keeps why Pull failed it; an approvable action keeps its floor |
| `billing_started` | RD409 | `billing.settings_guard` | billing has started, so its start never moves |
| `boundary_pending` | RD409 | `billing.change_applies_on` | billing is issuing this account's invoice; try again in a few minutes |
| `code_invalid` | RD400 | `billing.package_upsert` | a package code is a lower-case letter then 1 to 30 of [a-z0-9_] |
| `credit_too_large` | RD409 | `billing.credit_add`, `billing.credit_note_create` | a credit is at most what the invoice has not yet been credited |
| `cursor_invalid` | RD400 | `billing.preview_next`, `reports.export_rows` | a cursor is the last account's boundary_on and tenant_id together; an export's is the last row's started_at and trip_id together |
| `feature_unknown` | RD400 | `billing.feature_enabled`, `billing.package_feature_set` | no such feature; unknown feature <value> |
| `from_invalid` | RD400 | `billing.billing_from_set`, `billing.package_terms_set`, `billing.settings_guard`, `billing.tenant_price_set` | terms start now or later; a price starts now or later; billing starts at least <value> from now |
| `from_taken` | RD409 | `billing.package_terms_set`, `billing.tenant_price_set` | other terms for <value> start at that instant; another price for <value> starts at that instant |
| `invoice_not_found` | RD404 | `billing.credit_note_create`, `billing.invoice_extend`, `billing.visible_invoice` | no such invoice |
| `invoice_paid` | RD409 | `billing.invoice_extend` | a paid invoice has nothing left to fall due |
| `label_invalid` | RD400 | `core.collection_shortcode_add` | a label is 1..80 characters of plain text |
| `lines_invalid` | RD400 | `billing.statement_record` | a page is a JSON array of at most 1000 lines, each {trans_id, amount_cents, trx_at, bill_ref, kind} as pulled, with trx_at within 7 days of now |
| `method_invalid` | RD400 | `billing.receipt_record` | the method is cash or bank |
| `not_requester` | RD403 | `billing.approval_withdraw` | only its requester withdraws a request |
| `package_not_found` | RD404 | `billing.package_feature_set`, `billing.package_terms_set`, `billing.package_upsert`, `billing.subscription_change`, `billing.tenant_price_set` | no active package <value>; no package <value> |
| `package_not_ready` | RD409 | `billing.subscription_change` | package <value> has no terms in force yet |
| `package_required` | RD409 | `billing.package_upsert` | basic and standard are always offered |
| `paybill_unset` | RD409 | `billing.job_invoice_reminders`, `billing.job_issue_invoices` | no paybill is advertised |
| `period_invalid` | RD400 | `billing.package_terms_set` | the period is 1..366 days, due 0..least(period, 31) days after its start |
| `range_invalid` | RD400 | `billing.preview_next`; `reports.fleet_days`, `vehicle_days`, `export_rows` (through `reports.day_range`); `trips.route_learning_trips`, `trips.route_norm_trips` | a preview covers 1 to 31 days of boundaries; a report covers 1 to 31 operating days, ending on a finite day no later than today; the route learning and the route norms read a span of 1 microsecond to 92 days, with its keyset both given or both null |
| `rank_in_use` | RD409 | `billing.package_upsert` | another package has rank <value> |
| `rank_invalid` | RD400 | `billing.package_upsert` | the rank is 1..99 |
| `receipt_exists` | RD409 | `billing.collection_record`, `billing.receipt_record` | that <value> reference is already recorded; that TransID is already recorded |
| `receipt_not_found` | RD404 | `billing.receipt_lock`, `billing.receipt_verify` | no such receipt |
| `receipt_state` | RD409 | `billing.allocation_add`, `billing.receipt_verify` | money moves only to an invoice of the receipt's tenant; money moves only from an active receipt of the invoice's tenant; a receipt staff verify is held unverified_failed for no_line or reference, with money left, its payment still a collection, and the statement as billing.receipt_verify_check reads it |
| `ref_invalid` | RD400 | `billing.set_aside_clear` | the ref is a uuid |
| `reference_invalid` | RD400 | `billing.collection_record`, `billing.receipt_record`, `billing.refund_record` | a reference is 1..60 characters of plain text; the account text is up to 40 characters of plain text; the M-Pesa reference is 1..40 letters and digits |
| `refund_exists` | RD409 | `billing.refund_record` | that M-Pesa reference is already recorded |
| `retire_asked` | RD409 | `core.collection_shortcode_retire` | a retirement is already asked |
| `retire_not_asked` | RD409 | `core.collection_shortcode_retire_approve` | no retirement is asked |
| `same_approver` | RD403 | `billing.approval_decide`, `billing.movement_open`, `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_retire_approve` | a colleague refused your request on <value>; a request is decided by someone else; the asker cannot decide the retirement |
| `settings_invalid` | RD400 | `billing.settings_set`, `fleet.stage_name_settings_set` | a setting is out of bounds or null (see billing.settings_set) |
| `shortcode_advertised` | RD409 | `core.collection_shortcode_retire` | advertise another paybill before retiring this one |
| `shortcode_immutable` | RD403 | `core.collection_shortcode_guard` | a collection shortcode is never deleted; a collection shortcode keeps its number, kind, label and history |
| `shortcode_in_use` | RD409 | `core.collection_shortcode_add` | a vehicle has been paid through that shortcode |
| `shortcode_invalid` | RD400 | `core.collection_shortcode_add` | a shortcode is 5..7 digits |
| `shortcode_listed` | RD409 | `core.collection_shortcode_add` | that shortcode is already listed |
| `shortcode_not_advertisable` | RD409 | `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_set_advertised` | only a paybill in force, with no retirement asked, may be advertised |
| `shortcode_not_found` | RD404 | `billing.statement_pulled`, `billing.statement_record`, `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_retire`, `core.collection_shortcode_retire_approve`, `core.collection_shortcode_set_advertised` | no such collection shortcode; a statement is pulled only for a listed paybill |
| `shortcode_reserved` | RD409 | `fleet.vehicle_set_payment_target` | that number is one of Rada's own |
| `shortcode_retired` | RD409 | `core.collection_shortcode_retire`, `core.collection_shortcode_retire_approve` | the shortcode is retired |
| `shortcode_unlisted` | RD409 | `billing.collection_record` | that shortcode is not one of Rada's at that time |
| `shortcode_unproven` | RD409 | `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_set_advertised` | no confirmation from Safaricom has reached this paybill yet |
| `sort_order_invalid` | RD400 | `billing.package_upsert` | the display order is 1..999 |
| `staff_untrusted` | RD403 | `billing.approval_decide`, `billing.movement_open`, `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_retire`, `core.collection_shortcode_retire_approve`, `core.collection_shortcode_set_advertised`, `core.sms_wording_set` (a guarded key) | a staff account takes part in a two-person rule 72 hours after it is created or reset |
| `time_invalid` | RD400 | `billing.collection_record` | the time is not in the future |
| `version_conflict` | RD409 | `billing.approval_decide`, `billing.approval_rule_set`, `billing.approval_withdraw`, `billing.billing_from_set`, `billing.invoice_extend`, `billing.package_upsert`, `billing.receipt_lock`, `billing.receipt_verify`, `billing.settings_set`, `billing.subscription_change`, `billing.verify_mpesa_set`, `core.collection_shortcode_advertise_approve`, `core.collection_shortcode_retire`, `core.collection_shortcode_retire_approve`, `core.collection_shortcode_set_advertised`, `fleet.named_stage_update`, `fleet.named_stage_set_status`, `fleet.stage_suggestion_approve` | the request changed since it was read; the rule changed since it was read; the account changed since it was read |

## Hints: SMS wordings

| Hint | SQLSTATE | Raised by | Meaning |
|---|---|---|---|
| `wording_not_found` | RD404 | `core.sms_wording_history`, `core.sms_wording_set` | no SMS wording has that key; keys come from migrations only |
| `placeholders_changed` | RD400 | `core.sms_wording_set` | the `{name}` set differs from the text in force, or a brace is left outside a bare placeholder |
| `stale_version` | RD409 | `core.sms_wording_set` | the wording changed since it was read; read it again |

`core.sms_wording_set` also raises `text_invalid` (RD400: null, empty or over 1000 characters) and `staff_untrusted`
(RD403: a guarded key, by an account in its first 72 hours or the setup account), as in their rows above.

## Hints: legacy history import

`imei_invalid`, `records_invalid`, `batch_too_large`, `device_unknown`, `vehicle_not_found`, `device_retired`,
`from_invalid`, `trips_invalid`, `trip_times_invalid` and `live_trip_conflict` mean here what they mean above.

| Hint | SQLSTATE | Raised by | When |
|---|---|---|---|
| `from_before_first_legacy` | RD400 | `fleet.legacy_backdate_link` | the link would start before the device's first legacy position, or the device has none |
| `from_after_seam` | RD400 | `fleet.legacy_backdate_link` | the start is at or after the device's first native position or now, or after the open link's own start |
| `to_invalid` | RD400 | `fleet.legacy_backdate_link` | a closed link's end is not after its start, or is after the first native position or now |
| `commissioned_invalid` | RD400 | `fleet.legacy_backdate_link` | the commissioning date is in the future |
| `tenant_mismatch` | RD409 | `fleet.legacy_backdate_link` | the device is not in the vehicle's fleet |
| `open_link_mismatch` | RD409 | `fleet.legacy_backdate_link` | moving an open link, and the vehicle's open link is not this device |
| `already_backdated` | RD409 | `fleet.legacy_backdate_link` | the link already starts there (a retry) |
| `link_overlap` | RD409 | `fleet.legacy_backdate_link` | another link of the vehicle or the device covers part of the time |
| `trips_exist` | RD409 | `fleet.legacy_backdate_link` | a trip of the vehicle already starts inside the history span |
| `history_exists` | RD409 | `fleet.legacy_backdate_link` | the vehicle's history span belongs to another tracker |
| `engine_behind` | RD409 | `fleet.legacy_backdate_link` | an earlier link of the vehicle still holds a position the live trip engine has not read |
| `history_none` | RD404 | `trips.history_plan`, `trips.history_positions`, `trips.history_apply` | the vehicle has no history span |
| `zones_unpublished` | RD409 | `trips.history_plan`, `trips.rerun_window` | the vehicle's tenant has no published zone set |
| `outside_history` | RD409 | `trips.history_apply` | a trip or an excursion starts before the span or ends after it |

## Adding a code

1. Add the row here in the same change as the procedure.
2. Add a pgTAP case that asserts both SQLSTATE and hint (`tap.throws_hint`).
3. Prefer an existing hint when the condition is the same from the caller's point of view.
