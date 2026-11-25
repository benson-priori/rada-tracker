# ADR-0036: Completing an account deletion erases the person and keeps the money records

## Status

Accepted, 2026-11-25, for migrations 0071 and 0072 and `identity.deletion_request_complete`
(`apps/api/db/procs/identity/316_deletion_request_complete.sql`). The App Store and Google Play require an app that
creates accounts to let its user delete the account from inside the app. The owner app and Rada Fundi both create
accounts, so both need this.

## Context

- A person asks from the owner app or Fundi (`POST /me/deletion-request`, behind a current step-up). That request
  signs them out everywhere at once and promises completion within 30 days (`due_by`). Staff then complete or
  decline it from the deletion queue, with `customers_edit`.
- A person's user id is referenced from many places: payments, billing, trips, audit rows, memberships and devices.
  Kenya's Data Protection Act 2019 gives a right to erasure, but data that another law requires may be kept, and
  tax law requires billing and payment records to be kept.
- Billing is an append-only ledger whose lines are never edited (ADR-0035, decision 1).
- A tenant has exactly one active owner (the unique index `memberships_one_owner`). The tenant's vehicles, trips,
  team and invoices belong to the tenant, not to the person who owns it.
- Before this change, `identity.users` required every row to have a phone or an email.

## Decision

1. **Completion erases the person, not the row.** In one transaction, `deletion_request_complete`:
   - sets `name`, `phone` and `email` to null and `status` to `disabled` on `identity.users`;
   - ends each of the person's active memberships (`status = 'removed'`);
   - revokes every session together with its step-up grants (`identity.revoke_sessions_of`);
   - deletes the push tokens of all the person's phones and locks those phones.

   Migration 0072 relaxes the users check to `phone is not null or email is not null or status = 'disabled'`. An
   erased row is valid, and everyone active still needs a way to sign in. The user id stays, so every foreign key
   still holds. The rows that point at it no longer lead to a name or a number.
2. **Payment and billing records are kept.** Payments, receipts, invoices, allocations and refunds keep the user id
   and carry no personal data of their own. Trips and the other fleet records stay with the tenant. Audit rows are
   kept.
3. **The request row is the record.** It stays as `completed`, along with the staff id and the time. The audit
   event `identity.deletion_completed` carries the request id, the user id and the counts of memberships and sessions
   ended. It never carries the erased details.
4. **A tenant's active owner with other members cannot be deleted.** Completion is refused with `RD409`, hint
   `sole_owner`, while the person is the active owner of a tenant that has other active members. Staff first sort
   that out with the people involved: ownership moves to another member, or the other members are removed. Then
   staff complete the request. An owner whose tenant has no other active members is completed like anyone else:
   the membership ends, and the tenant's records stay, with no active owner.
5. **Only an open request moves.** Completing or declining anything else is `RD409 deletion_request_state`. Staff
   accounts are not deleted from an app (`RD403 not_mobile_user` when the request is opened).

## Alternatives rejected

- **Delete the user row.** With cascades, it would destroy payment and billing records the law requires us to keep.
  Without cascades, the money tables' foreign keys would block it, so nobody who ever paid could be deleted.
- **Delete the row and null the user id in the money tables.** That edits the ledger, which ADR-0035 makes
  append-only. It would also lose whose payment was whose, which is needed in a dispute or a refund.
- **Replace the details with placeholders** ("Deleted user", a dummy phone number). A dummy number would have to
  pass the phone format and uniqueness rules, and it looks like real data in every list and export. Null is honest,
  and the relaxed check allows it only on a disabled account.
- **Disable the account and keep the details.** This removes access but erases nothing. It does not meet the store
  rules or the right to erasure.
- **Erase at once, when the person asks.** The person loses access at once anyway, because the request signs them
  out everywhere. The 30 days give staff time to resolve a sole owner and settle what the tenant owes, and to
  decline a request that should not go ahead.
- **For a sole owner: complete anyway.** The tenant would keep active managers and drivers with nobody who can pay,
  change the package or manage the team.
- **For a sole owner: hand ownership to another member automatically** (for example the longest-serving manager).
  That gives control of a fleet and its money to someone who never agreed to take it.
- **For a sole owner: close the tenant with the person.** That destroys the working data of the other members and
  hides an unpaid balance. Closing a tenant is a separate decision for staff and the owner.

## Consequences

- A completed person cannot sign in again. The account has no phone and no email, it is disabled, their phones are
  locked and their sessions are revoked. To come back, they sign up afresh as a new user.
- The staff deletion queue can show a `sole_owner` refusal. Staff resolve it with the people involved, then complete
  the request.
- A solo owner's tenant can be left with no active owner. Its records stay, and its billing goes on until staff
  close or suspend it.
- **Open:** completion does not yet delete the person's row in `identity.pins` (migration 0070), which holds the
  argon2id hash of their PIN. The apps tell the person their PIN is erased. The hash can no longer be used, because
  the account is disabled and has no phone, but the code and the promise should match: `deletion_request_complete`
  should delete that row too.
