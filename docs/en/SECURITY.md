# Security

AutoFlower controls devices such as lights, ventilation and heating. Security problems can
therefore have consequences beyond the software. Please report vulnerabilities responsibly.

## Reporting a vulnerability

**Please do not open a public issue.** Use the confidential report on GitHub instead:
in the repository under **Security → Report a vulnerability**
(<https://github.com/0x21co/autoflower.io/security/advisories/new>).
If that route is not available, send an e-mail to **mail@0x21.co** with the subject
"AutoFlower Sicherheit". Please describe the problem there without making it public beforehand.

Say what is affected (version or commit, component), how to reproduce the problem and
what impact you expect. I usually acknowledge receipt within a week. The project is
maintained in spare time, so I cannot promise a fixed response time. Please give me
reasonable time for a fix before you publish details.

## Supported versions

There are no long-term-maintained version branches. Fixes land on `main`.

## Notes on secure operation

- The default `MOTHERPLANT_REQUIRE_NODE_TOKEN=false` is meant for trying things out in
  simulation mode. On a network with other devices, and for every installation with hardware, set it to `true`
  and create one token per node (`.env.example`, ADR-0008). `GET /health` shows the current value.
- Do not put the installation on the internet without TLS and login. The way to do that is described in
  [`BETRIEB.md`](BETRIEB.md), section 4.
- The real `.env` with the passwords does not belong in the repository, nor in backups without
  encryption.
- The software is not a substitute for protective devices. Thermal or electrical protection
  (fuses, over-temperature protection, residual-current protection) belongs in the hardware, not in
  the control logic alone.
