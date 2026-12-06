# ADR-0021 — One error format for the entire API, with a transition

**Date:** 2026-09-01 · **Status:** accepted · **Spec:** §44

## Context

Since the base skeleton `core/errors.py` has promised a stable `code` per error, "so that
frontend and API clients can react to strings instead of HTTP status or message
texts". The exception handler in `api/main.py` delivers for that
`{code, message, details, correlation_id}`.

The promise applied to a fraction of the responses. The code review of 2026-09-01
(P2-6) found **three** formats on the wire:

1. `AutoFlowerError` → `{code, message, details, correlation_id}`
2. about 135 `HTTPException` in `api/v1/` → `{detail: "..."}`: a text, no `code`
3. FastAPI's input validation (`RequestValidationError`) → `{detail: [{type, loc, msg, …}]}`:
   a **list**

A client could therefore not rely on `code`. For that the interface had to build `readDetail`
(`frontend/lib/api.ts`), which distinguishes three forms; the comment
there describes a real page crash from this inconsistency (WP-074): the list
was passed on unchecked as text, React cannot render an object, and a
number that was too small in the form brought down the whole page.

## Decision: all three paths lead into the same format

Two additional handlers in `api/main.py` map `HTTPException` and
`RequestValidationError` to the same shape. `HTTP_CODES` gives per HTTP status the same
identifier that `core/errors.py` uses: a client should not learn two vocabularies depending
on which place in the backend threw the error.

For a rejected input, the field list is in `details.felder` (`feld`, `meldung`) and
next to it the same statement as **one sentence** in `message`. Both are needed: a form
wants to know which field is meant, and a status line wants a sentence.

## Why `detail` stays alongside

Removing it would mean changing the contract of about 135 endpoints in one go. That is
a design decision about the public interface and not a follow-up from a review, and it would
break every existing client without anything working better as a result.

The transition is thus: **whoever writes new code reads `code` and `message`; whoever reads `detail`
notices nothing.** Since the same day the interface reads `message` first and falls back to
`detail` for as long as it exists.

The target state, `detail` disappears, belongs in a work package of its own, together with
the decision of whether the API then immediately moves to RFC 9457 (Problem Details). Both
in one step would be right; both in the course of a review would be scope creep.

## Consequences

* Every error response carries `code`, `message`, `details` and `correlation_id`, including those
  from `HTTPException` and input validation.
* Every error response carries a correlation ID that also appears in the log lines of the same
  call. For an installation without support that is the difference between "it did not work"
  and an answerable question.
* `HTTPException` remains the ordinary means in the endpoints. Forbidding it and demanding
  domain errors everywhere would be the other possible answer; it would have
  the advantage that the `code` comes from the domain instead of the status code, and the disadvantage of 135
  changes. It stays open.
* A client that checks `detail` works unchanged.
