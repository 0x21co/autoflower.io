# How the climate automation really works — explained simply

This document explains how AutoFlower controls your devices (exhaust, circulation fan,
heater, humidifier/dehumidifier, light …) automatically. No formulas, no grow jargon,
step by step — but complete enough that in the end you understand **why**
your installation does exactly what it does, and **when** it deliberately does nothing.

It is not a replacement for the detailed [user manual](BENUTZERHANDBUCH.md)
(chapters 10–14 there go into more technical detail), but the readable introduction
to it.

---

## 1. The basic principle in one sentence

**The installation regularly looks at your measured values, compares them with the target values
of the current growth phase, and then sets your devices so that the measured values
approach the target values — for each device in a way that suits that device.**

The last half-sentence is the most important. There is **not one** automation,
but a suitable method for each task. A window that you can only open or
close is treated differently from a blind you can set to any
intermediate position — even though both have the same goal (regulating light).
It is the same with your devices.

---

## 2. The three ingredients every rule is made of

Before the installation can build a rule at all, it needs three things. If one of them is
missing, **no** rule is created for the task concerned — the installation does not guess,
it deliberately leaves it open and tells you so (as a hint).

| Ingredient | Example | Where it comes from |
|---|---|---|
| **A measured value** | Temperature, humidity | A connected sensor that already delivers data |
| **A target value** | "22–25–27 °C" (minimum–target–maximum) | The currently running growth phase of your grow |
| **A device with a suitable role** | Exhaust, circulation fan, heater, cooling, humidifier, dehumidifier, light | Assigned by you during device setup |

A device's **role** is decisive — it tells the installation what the device is responsible
for. A device without a role is ignored completely by the automation, no matter
what it is called or which driver is behind it.

---

## 3. Two very different device types — and why that matters

This is the core point of this document, because it most
often leads to misunderstandings.

### 3.1 The switch

Some devices know only two states: **on** or **off**. A simple
socket, for example, or a device that has several levels itself but is
not controlled by the system and was set by hand on a knob on the device —
the system may then only say "power on" or "power off".

**How the installation controls a switch:** with two switching points instead of one.

Imagine a heater with a thermostat that switches on at 18 °C and only switches off again at
21 °C — not on **and** off at exactly 20 °C. If it switched on and off at one and the
same value, it would click constantly at every slightest wobble of the
measured value. Two different points — one for switching on,
one for switching off, with some distance in between — prevent that. This technique
is called **hysteresis** in the installation; the basic principle is simply that of an ordinary
thermostat.

### 3.2 The dimmer

Other devices can be set continuously or in many small steps —
for example 0 to 100 percent, or with some manufacturers (such as AC Infinity)
in steps from 0 to 10. With such a device it would be a waste to merely switch it on and off:
the installation can adjust much more finely.

**How the installation controls a dimmer:** with a **continuous controller** that constantly
recalculates how far the measured value is from the target and adjusts the output
accordingly — not just "on/off", but every intermediate step. The principle
behind it is called a PID controller; the details are in section 4.

### 3.3 How does the installation know which type a device is?

**You decide that**, when setting up the device, with the setting
"Steuerungsmodus" (in code `control_mode`, either "Ein/Aus" or "Prozent/Stufen").
It does **not** depend on the manufacturer or driver — an AC Infinity device can
just as well be set up as a pure switch as a simple socket relay can be set up as
"percent" (even if the latter makes little sense). Each time it creates rules, the installation queries exactly this one
setting and then decides which of the
two methods from 3.1/3.2 it builds for this device.

**There is a safety net underneath:** even if "percent" were set by mistake on a device
that technically cannot dim at all, the
installation would still round to 0 % or 100 % before sending to the hardware — it also
asks the technical driver what the device can actually do, and
acts accordingly. Sending wrong percentage values to a relay therefore cannot happen.

---

## 4. The continuous controller (PID) — the heart of dimmers

This sounds complicated at first, but it is a very old, very simple principle —
the same one found in every household thermostat with a control valve or in a
cruise control in a car.

### 4.1 The basic idea: the further from the target, the harder it counters

Imagine you are showering and want to set the water temperature:

- If the water is **very** cold, you turn it up a lot.
- If it is only **a little bit** too cold, you turn it only a little.
- If the temperature is right, you leave the tap where it is.

That is exactly what the controller does with your exhaust, heater or humidifier: it
looks at the measured value regularly (typically every 60 seconds), calculates the
distance to the target value and sets the output proportionally — not
jumping between two fixed values, but finely graded.

### 4.2 The tolerance: not accurate to the decimal place

If the installation controlled exactly to the target value (for example exactly 24.00 °C), it would have to
counter at full force immediately at every tiny deviation — the
device would constantly run to its limit, only to end up reaching 24.3 °C instead of
24.0 °C because more is physically not possible. So the
installation controls to the **edge of a small tolerance band** around the target value
(for example ±0.3 °C for temperature, ±1.0 percentage points for humidity).
This automatically finds the smallest output that is enough to stay within this
band — quieter, more economical, without constant up and down.

### 4.3 Why temperature and humidity are controlled with different "sharpness"

For temperature, this tolerance band was calibrated on a real, measured installation
(see user manual, section 10.3) — the values are therefore
not a guess but observed behaviour of a real box. For humidity,
this calibration on real data does **not** exist yet — the starting values there
are plausibly chosen but not yet verified on a real installation. This will
improve over time, as soon as enough experience values are available.

### 4.4 Important: the target value is not fixed in the rule

The controller reads the target value fresh from the currently running growth phase on **every** calculation —
it does not remember it. If you change the phase (e.g.
from "vegetative" to "flower") or a ramp is in progress (a smooth transition
from one target value to the next over several days), the controller automatically continues
with the then-valid new value on its next run — without
anyone having to touch the rule itself.

### 4.5 When more exhaust no longer helps

If the tent is so warm that the exhaust can no longer cool it noticeably (for example
because the lamp produces more heat than the exhaust removes), the temperature stays above the
tolerance band — no matter how hard the exhaust runs. Previously the exhaust then sat for hours at
80 % and more without achieving anything (night from 1 to 2 October: 80 % at 26.5 °C,
then level 2 at 26.6–27.0 °C).

Since WP-538, the exhaust temperature controller recognizes this itself: if the output was at least 80 % for half an
hour without the deviation getting smaller by 0.2 K, it **holds** the
exhaust at 50 %. It is released as soon as the temperature comes back to the band edge, the
deviation gets worse by 1.5 K or three hours are up — then it is checked again whether
more exhaust helps again in the meantime. The action log then says "Mehr Ausgang
bringt nichts … gehalten bei 50 %", and the watchdog keeps reporting the target as unreachable.
The values (`temperature_futile_*`) are in the synthesis configuration; `0` for
`temperature_futile_after_s` switches the function off. It does not apply to heaters. It takes
effect only after the rule set has been rebuilt (section 9).

---

## 5. The threshold switch (hysteresis) — the heart of on/off devices

### 5.1 Two switching points instead of one

As described in section 3.1: a device switches on at the **edge** of the allowed range
(for example "humidity above 60 %" for a dehumidifier) and only switches off again at the **target value**
(for example "humidity below 52 %"), not at the same point. The
distance between the two points prevents the clicking that a thermostat with only
one switching threshold would have.

### 5.2 "Holding": when two controllers get in each other's way

Sometimes **two** rules control the same device — for example the
temperature rule normally controls the exhaust, but when the humidity gets too high,
**the humidity** should briefly be in charge, not the temperature.

**The problem without "holding":** as soon as the humidity briefly drops below the switching threshold
thanks to the raised exhaust, the humidity rule would go quiet immediately — and
at the same moment the temperature rule would turn the exhaust back down. The humidity
rises again immediately, the humidity rule intervenes again, and so on. The device
oscillates back and forth every minute.

**The solution:** a second, somewhat lower threshold — the **release threshold**.
The humidity rule switches on at the same upper limit, but **holds** the higher
output until the humidity has dropped noticeably below this lower
release threshold — only then does it hand the device back to the
temperature rule. A detailed example with real installation values can be found in the
[user manual, section 12.2a](BENUTZERHANDBUCH.md).

---

## 6. Who wins when two rules want the same device?

Every rule has a **priority**. In a conflict, the rule with the
higher priority wins first. In most phases humidity ranks before temperature —
70 % humidity in late flower is a real mold risk, two degrees
too warm usually is not. This ranking can be set differently per phase in the
phase template.

With **equal** priority, the rule that demands the higher output wins —
better to cool once too much than once too little.

---

## 7. The safety brakes: what the automation deliberately does NOT do

This is the part you explicitly asked about — when may a device
**not** be readjusted at all for a while?

### 7.1 Minimum switching time — "after switching, first a rest"

Every on/off change (really only **off → on** or **on → off**, not a
pure output change like "40 % to 45 %") wears a relay a little bit. Therefore every device can have a
**minimum switching time** in seconds
(adjustable under "Geräte" → "Verwalten"): if a device has just been
switched, the installation blocks a new switching request **in the other
direction** until this period has passed.

**Concretely:** if the minimum switching time is 600 seconds (10 minutes) and a
humidifier has just switched on, it can be switched off again after 10 minutes at the earliest
— even if the humidity was fine again before that. Newly
created on/off humidifiers automatically get 600 seconds as default (because
exactly this problem — a humidifier clicking every few minutes — was observed on a
real installation); you can change the value or switch it off completely with `0`.

**Important:** this applies only to automation and AI-mode rules, never to the
emergency run/fail-safe of the installation (see 7.4) — that may always intervene immediately, even
if a device has just switched. A relay is replaceable, an overheated
tent is not.

### 7.2 Maximum run time — "not endlessly in one go"

Some devices (typically pumps) must not exceed a set maximum time in one go —
this protects, for example, against an overflowing water pot
if a rule ever "gets stuck". If a device runs longer than allowed, a
watchdog of its own intervenes and switches it off independently of the actual rule.

### 7.3 The blind-flight lock — "no controlling on stale values"

If a sensor has not delivered new values for a while, the installation blocks
automatic switching that is based on this measured value — it does not control
"blind" to a value that may long since no longer be right. A human may still
intervene by hand in such a case (they can see on the screen that the
data is old), an automatic rule may not.

### 7.4 The emergency run (fail-safe) — the only exception to everything above

There is exactly one actor for which **none** of the brakes above applies:
the system itself, in a real emergency (for example a safety limit is
drastically exceeded). This emergency run may intervene immediately, regardless of
minimum switching time or blind-flight lock — precisely so that a
wear-protection rule does not prevent the exhaust from
switching on at the very moment it gets dangerously hot in the tent.

---

## 8. How much freedom does the automation have? The automation levels

The installation has six levels (0 to 5) that determine what may happen automatically. Roughly
summarized:

| Level | What happens automatically |
|---|---|
| **0** | Nothing. Pure observation, only you switch by hand. |
| **1–2** | Rules that are already set up may switch. From level 2, suggestions also appear that you can look at. |
| **3** | You can adopt suggested individual actions and rules with one click. |
| **4–5** | The installation can also implement certain, clearly bounded suggestions entirely without your click. |

**Important:** a higher level does not automatically build new rules or recalculate
existing ones. If, for example, you had switched on the "AI mode" (the automatic
climate control according to phase targets) below level 3,
its rules stay **deactivated** at first even after raising the level — you
have to switch the AI mode off and on again once (or change the phase) so that it
rebuilds itself with the new state. Details and a troubleshooting table ("Why is nothing happening?") are in the
[user manual, section 13](BENUTZERHANDBUCH.md).

---

## 9. When is the rule set rebuilt at all?

This is a common mix-up: **new code on the server does not automatically change
existing, already stored rules.** The rule set is only regenerated
in these cases:

- You switch the AI mode off and on again.
- You explicitly trigger a "rebuild rule set".
- Your installation automatically moves into the next growth phase.

So if, for example, how a device is controlled changes (say because an
improvement was rolled out), this only takes effect once one of these three triggers
occurs — not immediately when the server starts up.

---

## 10. Where do you see what the installation is doing right now?

| Where | What you find there |
|---|---|
| **Action log / history** | Every actual switching, with the triggering rule and a plain-language reason (e.g. "Feuchte über 66,6 %, gehalten bis unter 63,6 % — aktuell 65,1 %"). |
| **Automations** | Your rules that are set up, whether active, conditions and action. |
| **AI mode** | Phase, target values, the rules generated from them, and hints if no rule could be built for a task. |
| **Recommendations** | Suggestions that are not (yet) a fixed rule, with reason, expected effect and your decision status. |

If a rule did **not** intervene, this order is worth following when
looking into it: is the rule active at all? Is the automation level high enough? Is
the trigger/condition met? Is the device reachable? Is one of the
safety brakes from section 7 currently in effect?

---

## 11. Honestly: what the automation does NOT do

So that no false expectations arise:

- **An output limit is not a promise of success.** If you limit a fan to
  "maximum 80 %" but it would be too weak for your tent even at 100 %,
  the target is still not reached — the installation only limits what is
  requested, it cannot outwit physics.
- **A recommendation approved "for 30 minutes" does not necessarily restore the device automatically afterwards.**
  There is currently no general timer that
  restores the previous state — another active rule, your own
  intervention, or a protective function can change the state in the meantime.
- **An alarm does not switch anything by itself.** A warning (e.g. "humidity too
  high") is information for you — whether and how strongly to counter-steer
  is still decided by the respective rule, not by the alarm itself.
- **Irrigation, CO₂ dosing and pH/EC control** do not currently arise from
  this automatic climate control.

---

## 12. Short glossary

| Term | Meaning in simple words |
|---|---|
| **Role** | What a device is responsible for (exhaust, heater, humidifier …) |
| **Target band** | Minimum–target–maximum of a measured quantity in the current growth phase |
| **Continuous controller (PID)** | Calculates the distance to the target and sets the output in fine steps (only for dimmable devices) |
| **Tolerance band** | How close to the target value is "good enough" so the controller does not constantly readjust |
| **Hysteresis** | Two separate switching points (on/off) instead of one, against constant clicking |
| **Holding / release threshold** | A rule keeps a device until the measured value is noticeably better, not just "barely in the green" |
| **Priority** | Determines which rule wins when two want the same device |
| **Minimum switching time** | Time that must pass after an on/off change before switching again is allowed |
| **Blind-flight lock** | Prevents automatic control on measured values that are too old |
| **Emergency run/fail-safe** | The only path that may override all brakes, in a real emergency |
| **Automation level** | How much the installation may do without your click (0 = nothing, 5 = most) |

---

*For the technical details, edge cases and the exact code behind every statement
in this document: [user manual](BENUTZERHANDBUCH.md), chapters 10–15, as well as
`backend/automation/synthesis.py` (rule generation), `backend/automation/pid.py`
(continuous controller) and `backend/automation/safety.py` (safety brakes).*
