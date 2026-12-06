# ADR-0011 — Hardware belongs to the installation, not to the grow

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §40, §41, §42

## Context

Spec §40 wants "electricity, water, consumables, hardware, other costs →
complete grow evaluation". Four of the five items are simple: they are consumed in one grow
and belong to it. **Hardware is not.** A lamp for 200 EUR is bought
once and runs through many grows.

That is not an accounting question but one about the meaningfulness of every number that results from it,
in particular for the grow comparison (§42), whose whole purpose is the question:
"Which change actually brought something?"

**A: Charge hardware to the grow in which it was bought.** The first grow costs
340 EUR, the second 40 EUR. A comparison of the two then mainly shows when someone
shopped. The most expensive number in the report has nothing to do with the grow.

**B: Leave hardware out.** Then "what did my grow cost" is too small by the largest item,
and the installation appears in no evaluation. Concealing is no answer.

**C: Depreciate over an expected lifetime.** Technically right and the way of every
business. But it requires a number nobody knows: over how many grows does this
lamp last? Whoever guesses 20 halves the share compared with whoever guesses 10, and this estimate
then multiplies through every report and every comparison. An invented number
passing itself off as precision.

**D: Hardware belongs to the installation, and the evaluation shows two numbers.**

## Decision

**D.**

1. A cost item has `grow_id`, and `NULL` means: **belongs to the installation, not to a
   grow**. For hardware that is the normal case.
2. `GET /costs/summary` answers with **two separate sums**: `grow_total` (what was consumed
   in this grow, including electricity) and `installation_total` (what the installation
   cost). **There is no common sum**: it would be the number nobody can
   interpret, and exactly that is what this decision was meant to prevent.
3. Whoever wants to assign hardware to a grow anyway can (set `grow_id`), for example an
   accessory bought only for this experiment. The path is open but not the
   default.
4. There is **no** depreciation. If it comes later, then as an explicit statement on the
   item ("over N grows") and not as a default; nothing is guessed.

### Electricity is not recorded by hand

`category = electricity` is **forbidden** (422). Electricity is calculated from the device time series
(WP-029a, Spec §39). An item "Electricity 31 EUR" next to the calculated number would be
two truths about the same thing, and the evaluation would have to decide which applies,
or add both. The error message says where the number comes from instead of merely rejecting.

### One currency for the installation

`MOTHERPLANT_CURRENCY` (default `EUR`), not per item. Several currencies in one sum
need rates, rates need a point in time and a source, and Local First (§1)
means no core function depends on a rate service. An installation stands in one place
(ADR-0001) and buys in one currency.

## Consequences

- The grow report (§41) and the comparison (§42) calculate with `grow_total`. The installation
  appears next to it, never in it.
- "Cost per gram" (an obvious future key figure) is thereby comparable across grows
  because no purchase time distorts it.
- Whoever wants to spread the installation over time has all the data for it (purchase date, amount,
  number of grows), but the platform does not do it by itself.
