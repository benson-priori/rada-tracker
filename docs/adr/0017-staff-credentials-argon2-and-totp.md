# ADR-0017: Staff credentials: Argon2id parameters, TOTP and secret storage

## Status

Accepted (track C, 2026-10-16).

## Context

Staff (super, ops, finance, support) sign in with email, password and a mandatory authenticator code. The
droplet has 2 vCPU and 4 GB shared with the listener and the worker; staff logins are rare (tens per day), so
the password hash can be expensive, but the hash must run off the event loop. Secrets at rest must survive a
database leak without revealing codes.

## Decision

1. **Argon2id** via `argon2-cffi` with `time_cost=3`, `memory_cost=65536` (64 MiB), `parallelism=1`,
   `hash_len=32`, `salt_len=16`. Measured target: 100 to 250 ms per hash on the droplet. `parallelism=1`
   so one login cannot occupy both cores; the hash runs in `asyncio.to_thread`. The parameters are encoded in
   the hash string; `check_needs_rehash` upgrades a hash on the next successful login when they change.
2. **Uniform login path.** When the email is unknown or the account is locked, the server still verifies the
   submitted password against a fixed dummy hash produced with the same parameters, then answers
   401 `invalid_credentials`. Timing and body are identical for unknown email, wrong password and locked
   account (a lock is reported only after the password is correct, as 429 `too_many_attempts`).
3. **Password policy.** 12 to 128 characters, no composition rules, normalised with NFKC, rejected when it
   contains the email local part or appears in the breached set reported by the `BreachedPasswordChecker` port
   (HIBP k-anonymity through the allowlisted host; the fake has a small list).
4. **Lockout.** Ten failed passwords for one account in 15 minutes lock it for 15 minutes; the per-IP class
   `login` (10 per minute) applies before that.
5. **TOTP.** RFC 6238, SHA-1, 6 digits, 30 second step (authenticator app compatibility), window of one step
   either side, replay rejected by storing the last accepted counter per user. Secrets are 20 random bytes,
   shown once as an `otpauth://` URI during enrolment, stored encrypted.
6. **Secret at rest.** AES-256-GCM under `RADA_TOTP_KEY` (32 bytes, base64 in the environment), a random
   12-byte nonce per record, the user id as associated data so a ciphertext cannot be moved between users,
   a leading version byte for key rotation. A database leak yields neither passwords nor TOTP secrets.
7. **Pending login.** After a correct password the server issues a 2-minute single-use `rada_lt_` token that
   the TOTP step consumes; a session exists only after both factors.
8. **At least one active super admin**, enforced by the database (`RD409 last_super`). The first version also
   allowed two at most; that limit was removed on 2026-12-15.

## Alternatives considered

- bcrypt: rejected, no memory hardness. scrypt from `hashlib`: workable, but Argon2id is the current
  recommendation and the library handles parameters and rehashing.
- TOTP secret in clear with database encryption at rest: rejected, a dump or a backup restored elsewhere
  exposes every second factor.
- WebAuthn for staff: better, deferred to after MVP; the pending-login step is designed so a second factor
  type can be added without changing the password step.

## Consequences

- Two new runtime secrets (`RADA_TOTP_KEY`, `RADA_OTP_PEPPER`) in `/etc/rada/env`, both required for the API
  to start, both covered by gitleaks rules. Rotating `RADA_TOTP_KEY` needs a re-encryption job (version byte).
- Argon2 verification at 64 MiB means at most a few concurrent logins; the `login` rate class keeps a swarm
  from using password verification as a CPU amplifier.

## Fool pass

Challenged: "a dummy verify is wasted CPU" (kept: the uniform path is worth 150 ms on a rare endpoint);
"replay inside the TOTP window is harmless" (rejected: a shoulder-surfed code is valid for 90 seconds, the
counter check closes it); "parallelism=4 is faster" (rejected: it would let one login starve the listener).
