# ADR-0026: Identity and tenancy inside the data layer

## Status

Accepted, 2026-10-16. Companion to ADR-0013 (stored procedures only), ADR-0016 (opaque sessions), ADR-0017
(staff credentials) and ADR-0018 (rate-limit classes). Those three describe what the application does; this one
pins what the database owns, and why the split falls where it does.

## Context

Track C builds `rada.identity` against a port (`IdentityStore`) with a memory implementation for tests and a
Postgres implementation that calls procedures. The data layer has one hard rule: no process role holds table
privileges, so every read and write of a credential, session, membership, invite or grant is a procedure. The
question this record answers is which decisions sit in SQL and which stay in Python, because both sides could
hold them and a duplicate rule is a rule that will drift.

## Decision

1. **The database never sees a secret.** Codes, access and refresh tokens, device secrets and staff passwords
   arrive as hex SHA-256 computed by the application (`identity.hash_ok` rejects anything that is not 64 hex
   characters). The TOTP secret arrives already encrypted as `bytea`. A database dump therefore yields no
   credential that can be replayed, and the procedures need no crypto.
2. **Credential outcomes are values, not errors.** `otp_issue`, `otp_verify`, `session_refresh`,
   `stepup_code_verify`, `phone_change_*` and `pin_device_register` return a short machine string
   (`sent`, `wrong`, `locked`, `reused`, `rotated`, `pending`, ...). A wrong credential is an expected answer, and
   it must be recorded: raising would roll back the attempt counter, the lock and the login event in the same
   transaction, which is exactly how brute-force counting gets lost. Only malformed input and permission
   problems raise, with the `RD4xx` codes of `db/errors.md`.
3. **One seeded permission matrix.** `identity.permission_matrix(kind, role, perm)` replaces the week-1
   `identity.staff_permissions` and `tenancy.role_permissions`, carries the names of
   `docs/security/interfaces.md` section 2, and is read by `identity.assert_staff` and `tenancy.assert_member`.
   `identity.list_role_permissions()` exposes it so the application's matrix test can assert the two agree.
   The matrix is data, changed only by migration, so a review of a permission change is a review of one insert.
   One name was added beyond the application's list: `customers_edit` (super, ops), because creating a customer,
   a tenant or confirming a transfer is an edit and `customers_view` must not imply it.
4. **Support grants go through the normal membership check.** A staff actor holding `fleet_view_granted` passes
   `tenancy.assert_member` for the three read permissions of kind `support_grant` while the tenant has an active
   grant, with role `support_grant` and no vehicle scope. Every tenant read procedure therefore works under a
   grant with no second code path, and `tenancy.support_view_record` writes one audit row per request so the
   owner sees what support saw.
5. **Sliding windows live in SQL.** `identity.rate_limit_hit` keeps a timestamp log per key, deletes the hits
   that left the window on every call, and takes a transaction-scoped advisory lock on the key so check and
   count are atomic. `identity.budget_hit` locks its counter row. The alternative (count without a lock) admits
   more than the limit under exactly the concurrency the limit exists to stop. Keys are opaque strings the
   application builds from hashed phones and emails, so the table carries no personal data.
6. **Sessions are resolved by one procedure.** `identity.session_get_actor` checks revocation, access expiry,
   idle timeout, absolute lifetime and user status, bumps `last_seen`, and returns the actor with its
   memberships as `jsonb`, its step-up end and its cooling end. It is one index probe on a unique
   `token_hash` plus two small lookups, because it runs on every request.
7. **What stays in Python.** Token generation and hashing, Argon2 and TOTP verification, the dummy verify that
   keeps login timing uniform, the breached-password check, SMS delivery, the mapping from outcome strings to
   HTTP status codes, and the rate-limit class table (which key for which route). The database holds no policy
   about how a code is sent or how a failure is presented.
8. **Signing out is a database operation.** Disabling a user, changing a staff password, locking a device,
   removing the last membership of a user and detecting refresh reuse all revoke sessions inside the same
   transaction as the change that caused them (`identity.revoke_sessions_of`), so there is no window in which a
   revoked principal still resolves.

## Alternatives considered

- **Credentials in the application, only ids in the database.** Rejected: the counters, locks and single-use
  consumption are the security control, and they need the same transaction as the attempt.
- **Raising on a wrong code.** Rejected, see decision 2. The memory store and the procedures would also have
  disagreed, and the port's `Literal` outcomes already model it as a value.
- **A permission matrix in Python only, with the database trusting a permission argument.** Rejected: a route
  that forgets a check would then be a silent privilege escalation. The matrix is cheap to keep in both places
  because `list_role_permissions()` makes the agreement a test.
- **Keeping the week-1 permission names and translating.** Rejected: two vocabularies for one concept is the
  drift this ADR exists to avoid. The rename lands in one migration with the week-1 procedures following it.
- **A separate `support_grant` read path (its own procedures).** Rejected: twice the procedures and twice the
  chance that one of them forgets the scope. Folding it into `assert_member` means the grant cannot widen what
  a tenant procedure returns.
- **Redis for the sliding window.** Rejected for the MVP (ADR-0018 agrees): one more service on one droplet,
  and the procedure gives the same semantics with a worker job to prune.
- **`pending` as a raised error for a technician's second device.** Rejected: a raise rolls the pending row
  back, so staff would have nothing to approve. The procedure returns `pending` and the application answers
  `device_approval_required`.

## Consequences

- `identity.session_get_actor` is on every authenticated request; its cost is the budget for the whole
  authorization layer. The EXPLAIN assertion in `db/tests/identity/abuse_controls.sql` only proves the unique
  index is usable, so the real figure must come from a load run once the API exists.
- `identity.login_events` and `identity.rate_limit_hits` grow with traffic and are pruned by two worker jobs
  (`job_prune_login_events`, `job_prune_rate_limits`), which must be scheduled with the other daily jobs.
- Staff lockout counts the wrong attempts in `login_events` since the last success. Pruning below seven days
  would weaken it, so the job clamps there.
- The bootstrap actor from migration 0004 stays until a real super admin exists; disabling it is now a normal
  `identity.user_set_status` call.
- Migration 0009 drops the two week-1 permission tables, so it must be applied together with the rewritten
  `assert_staff` and `assert_member`. The repeatable files are applied in the same transaction as the
  migrations, so a deploy cannot land one without the other.
- Two super admins is a database invariant (`RD409 super_admin_cap`), checked under an advisory lock. The
  application's `policy.can_add_super_admin` is a courtesy check, not the arbiter.

## Fool pass

- "A wrong OTP raises, so your attempt counter rolls back and the lockout never fires." Conceded before the
  first procedure was written; this is decision 2 and the reason outcomes are values. The pgTAP case that
  locks a phone on the fifth wrong code is the regression test.
- "Two sessions refreshing at once both rotate, and one of them keeps a valid refresh token." Changed: the
  refresh row is taken `for update`, so the second call sees the rotated state and lands on `reused`, which
  revokes the session. The honest client re-authenticates; that is the intended cost of reuse detection.
- "Your rate limiter counts, then inserts. Fifty concurrent OTP requests all read a count below the limit."
  Changed: a transaction-scoped advisory lock on the key makes the window exact under concurrency, which is
  the only load that matters for a limiter.
- "`otp_issue` tells an attacker which phone numbers exist, because an unknown number is cheaper." Changed:
  both budgets are consumed before the user lookup, so an unknown number costs the same three-per-hour as a
  known one, and the outcome is a value the application never surfaces.
- "A support grant lets Rada staff write." Checked: the `support_grant` kind holds three read permissions, the
  pgTAP case asserts `cash_record` is refused under a grant, and the grant cannot grow because the matrix is
  seeded data.
- "Staff disable an owner and the owner's phone keeps a live session for thirty days." Changed:
  `user_set_status` revokes every session, grant and pending login in the same transaction (decision 8); the
  test asserts the token stops resolving.
- "Removing a member from one tenant signs them out of their other tenant." Checked: sessions are revoked only
  when no active membership is left.
- "The transfer completes with two owners, or with none, because the unique index fires mid-way." Changed:
  `transfer_complete` demotes the old owner before promoting the new one, inside the transaction that marks the
  transfer completed, and the partial unique index `memberships_one_owner` is the arbiter.
- "A transfer needs only staff confirmation, so a social engineer who reaches support takes the tenant."
  Checked: both sides are required, in either order, and either side can cancel until it completes.
- "An invite to a number that has no user cannot be accepted, because OTP refuses unknown numbers." Changed:
  `invite_create` creates the customer row for the number, so the OTP path can reach it; the invite is still
  bound to that phone and single use.
- "A procedure reads a partition directly and bypasses RLS." True and deliberate in the partition jobs
  (`positions_default`, `raw_packets_default` carry no policies of their own). It is now written down: nothing
  outside the partition jobs and `partition_status` may name a partition, and those three are the only files
  that do.
