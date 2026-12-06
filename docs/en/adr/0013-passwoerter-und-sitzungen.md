# ADR-0013: Passwords with PBKDF2, sessions as server-side tokens

**Status:** accepted · **Date:** 2026-08-28 · **Package:** WP-031a · **Spec:** §57, §58

## Context

§58 demands "local authentication · secure secrets · API tokens · role model". §57
names four roles and says: "For single users initially optional."

Node tokens have existed since ADR-0008; their storage form is `sha256$salt$hash`, and the
docstring of `core/secrets.py` has said since then expressly that this method is **not suitable for
user passwords**: a token has 256 bits of randomness, a password a few
bits of entropy and therefore needs a deliberately slow hash.

Two things had to be decided: **with what** a password is hashed, and **how** a
logged-in session is represented.

## Decision 1: PBKDF2-HMAC-SHA256 with 600,000 rounds

From the standard library (`hashlib.pbkdf2_hmac`), **without a new dependency**.

**Measured, not estimated** (in this project's container, Apple Silicon):

| Rounds | Duration |
|--------|-------|
| 100,000 | 13 ms |
| 210,000 | 22 ms |
| 320,000 | 30 ms |
| **600,000** | **57 ms** |
| 1,000,000 | 96 ms |

600,000 is the number OWASP names for PBKDF2-HMAC-SHA256. On a Raspberry Pi 4 expect
five to eight times that, so 0.3–0.5 s per login, bearable for a login, and the target hardware is
still open anyway (F-004).

**The round count is in the stored value** (`pbkdf2_sha256$600000$salt$hash`). It can
be raised later without invalidating existing passwords: on the next successful
login it is rehashed.

### Why not argon2 or bcrypt

Both are the better methods for passwords; argon2 is the current recommendation
because it also costs memory and thus slows GPUs. But both bring a dependency with a
compiled part, and that costs in three places:

* **Build time on ARM.** The project runs on a single-board computer (§1) and is built there.
  A wheel that is missing for the architecture means a compiler in the image.
* **Attack surface.** A library that manages memory and is written in C, in the login path,
  the only path an attacker reaches from outside.
* **Local-first.** A project meant to run without internet should also be buildable without
  a package source.

**The price of this decision is known:** PBKDF2 is weaker than argon2 against GPU attacks.
That is bearable because the installation stands in the home network (§1), so the password database
is not the target of a mass attack, and because the switch stays open: the method
is in the value, `verify_password` recognizes it, and a move to argon2 can happen
password by password at login. **Whoever puts the installation on the internet should switch.**

## Decision 2: Sessions server-side, token in an HttpOnly cookie

One row per session in the database; the cookie holds a random value, and only its hash
is stored, the same form as with node tokens.

### Why not JWT

A JWT would be stateless and thus more convenient. But it has two properties that
hurt here:

1. **It cannot be revoked.** An issued token is valid until expiry. Whoever loses a
   device must be able to rely on "log out" taking effect immediately; for an installation
   that switches lamps and pumps that is no small matter.
2. **It needs key management** that someone has to maintain: signing keys,
   rotation, expiry. For a single device in the home network a table row is the
   more honest solution: visible, deletable and without ceremony.

The database is used on every call anyway; a session lookup costs one
indexed access.

> **Addendum 2026-09-01 (code review, P1-6): this last sentence was wrong for two months.**
> The storage form was initially `sha256$salt$hash`, "the same form as with the
> node tokens", as stated above. But a **salted** hash is not look-up-able: for a given token
> you find the row only by recomputing each one. Exactly
> that is what `auth.service.resolve` did, on every request that carried a cookie. The index
> `ix_app_session_token` existed from the start and could never be used.
>
> The error is not one of the decision but of its implementation, and it was not noticed
> because the documentation described what was meant. The storage form has since been `sha256d$hash`,
> deterministic. The salt could go because the token is 256 bits of randomness; that is the same
> argument with which ADR-0008 rejects the slow hash, and it holds equally for the salt.
> **For passwords it expressly does not apply**: they have few bits of entropy and need
> salt *and* a slow hash.
>
> Sessions of the old form remain valid and are rewritten on next use.
> The reasoning as a whole is at `core.secrets.LOOKUP_ALGORITHM`.

## Decision 3: Authentication is switchable off, and it is off by default

`MOTHERPLANT_REQUIRE_AUTH` (default `false`), exactly as with node tokens (ADR-0008).

§57 says "for single users initially optional", and that is no convenience but
the description of the most common case: one device on your own network, one person. A
login requirement enforced there leads to a password on a note at the tent.

**What always applies nonetheless:** a *wrong* password is an error and never a "fine, then
without" (the same rule as in ADR-0008). And the state is visible: `/health` and the
interface say whether the installation runs unprotected, the same attitude as with a grow without
safety limits.

## Consequences

* No new dependency, no compiler in the image, no key management.
* Logging out takes effect immediately, also for all sessions of a user.
* A move to argon2 remains possible without invalidating passwords.
* The round count should be recalculated once the target hardware is fixed (F-004): 0.5 s is
  bearable, 3 s would not be.

> **Addendum 2026-09-01 (code review, P1-7): the 0.5 s sat in the event loop.** asyncio is
> single-threaded, and `/auth/login` is reachable without login; while hashing was going on, no
> automation cycle ran, no telemetry intake, no alert check. The round count that
> protects the password was thereby an attacker's lever: ten login attempts per
> second stopped the control.
>
> Since then the computation runs via `asyncio.to_thread` (`core.secrets.hash_password_async`).
> The thread pool is finite, so there is additionally a failed-attempt count per
> login name (`auth.service.LoginThrottle`): five attempts free, after that the response
> time grows, capped at one minute. **Waited, not rejected**: a dedicated
> message would reveal that the name exists. And no lockout: a lockout would need a way
> back, and there is deliberately none on this installation.
>
> That also relativizes the sentence above, "whoever puts the installation on the internet should
> switch": the argument for argon2 remains, but the acute reason, a blocked
> process, no longer applies.

## Addendum 2026-09-06 (WP-202): the premise does not hold for form B

The choice "thirty days, fixed from login" rests in this ADR on one sentence: the
installation stands on your own network and is often operated from a phone next to the tent, and a
session that expires after eight hours leads there to a saved password in the
browser. **For form A that still applies unchanged.**

For form B (ADR-0025) it does not, the same pattern as with ADR-0008 and ADR-0017. Over
the public internet, a forgotten browser on a stranger's computer is a case
that does not exist in the home network.

**The thirty days stay.** The state of the art for cloud applications names exactly this order of
magnitude for the absolute upper limit; what was missing was the second limit next to it.

**New is a sliding idle expiry** (`MOTHERPLANT_SESSION_IDLE_DAYS`, default `0` =
none, `7` in customer instances). Whichever expires first wins. Sliding means: every
request extends it, so a wall tablet next to the tent polls constantly and never runs
into it, and neither does anyone who looks at their phone daily. What it hits is the case this
is about: an access nobody has used for weeks.

**No hard latch like `public_instance`.** That one protects against an installation in which
everyone may do everything; here it is about a deadline that is longer than ideal. Not letting
a running customer instance start at the next update would be disproportionate for that.
