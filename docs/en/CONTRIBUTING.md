# Contributing

Thank you for your interest in AutoFlower. The project is maintained by one person in their
spare time. Replies can therefore take a while, and not every suggestion fits the
direction of the project.

## Before you start

- **Issues** are the right place for bugs, questions and ideas. Write what you expected,
  what happened and how to reproduce it (version or commit, operating mode, log excerpt).
  German and English are both welcome.
- **Larger changes** please discuss as an issue first. That saves you work if the direction
  does not fit. Architecture decisions are in [`adr/`](adr/) and stand
  until someone proposes a new ADR with a justification.
- **Security vulnerabilities** please do not report as a public issue, see [`SECURITY.md`](../../SECURITY.md).

## License of your contributions

The project is licensed under the [AGPL-3.0](../../LICENSE). With a pull request you agree
that your contribution is published under the same license. Only submit code that you wrote
yourself or whose license permits it, and name your sources.

## Developing

Everything runs in containers; the only requirement on your machine is Docker. The introduction is in
[`DEVELOPMENT.md`](../DEVELOPMENT.md) (German), the overview in [`README.md`](../../README.md).

```bash
docker compose -f docker/docker-compose.yml up -d     # simulation mode, no hardware needed
scripts/check.sh fast                                   # lint, types, frontend, configuration checks
scripts/check.sh test                                   # pytest against a real database
```

**Careful with the tests:** `scripts/check.sh test` starts the Compose services `db` and `mqtt`.
If a real installation is already running on the same machine, set your own project ID and your own
ports so that the tests do not touch its database:

```bash
COMPOSE_PROJECT_NAME=autoflower-test POSTGRES_PORT=55432 MQTT_PORT=51883 \
  MQTT_TLS_PORT=58883 MQTT_WS_PORT=59001 scripts/check.sh test
```

## Pull requests

- One change per pull request, with a short explanation of **why** it is needed.
- `scripts/check.sh fast` and, if you changed backend code, `scripts/check.sh test`
  must pass.
- New behavior needs a test; a fixed bug needs a test that fails without the fix.
- Adapt affected documentation (README, `docs/`, possibly a new ADR) and add an entry to
  [`CHANGELOG.md`](../CHANGELOG.md).
- Device drivers belong exclusively in `drivers/`. The Safety Policy Engine always sits between AI and
  hardware; changes to it need especially careful justification.
- No credentials, tokens, real IP addresses or hostnames in code, tests, documentation or
  commit messages.

## Working with AI agents

[`CLAUDE.md`](../../CLAUDE.md) (and `AGENTS.md` as a pointer to it) describes how the project is worked on
with AI agents. The same quality requirements apply to human contributions.
A contribution written by an agent is the responsibility of the human who submits it: please read and
test it yourself before you submit it.
