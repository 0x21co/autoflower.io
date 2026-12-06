# Deployment

This file is the short introduction. The complete, verified guide is in
[`BETRIEB.md`](BETRIEB.md): prerequisites, installation, backups, updates,
rollback and restore.

## Installing

A single local installation (hub) on a Linux machine with Docker:

```bash
git clone https://github.com/0x21co/autoflower.io.git
cd autoflower.io
sudo bash scripts/install.sh
```

The installer creates the `.env` and starts the stack with the production overlay
(`docker/docker-compose.yml` + `docker/docker-compose.prod.yml`). Details, options
and the choice of operating mode: `BETRIEB.md`, section 2.

To try things out without hardware, simulation mode is enough (`MOTHERPLANT_MODE=SIMULATION`,
the default in `.env.example`).

## Updating

On the server, in the checkout:

```bash
sudo bash scripts/update.sh --check   # only shows what would come
sudo bash scripts/update.sh           # backs up the database, pulls, builds, starts, checks HTTP
```

Create and verify a backup before every update (`BETRIEB.md`, sections 7 and 8). What
`update.sh` does exactly and where its limits are is described in section 8.3.

## From another machine: `scripts/deploy.sh`

`deploy.sh` calls `update.sh` over SSH on the server. Beforehand it checks that you are on
`main`, nothing is uncommitted, `main` matches `origin/main` and the running
stack comes from the given directory. Target and directory come from the environment,
there is no default:

```bash
export DEPLOY_HOST=user@server
export DEPLOY_DIR=/path/to/checkout
scripts/deploy.sh --check   # check only
scripts/deploy.sh           # asks for confirmation and deploys
```

## Rollback

Undo a faulty commit on `main` with `git revert`, push and deploy again.
`update.sh` fails on a detached HEAD, so there is no
`git checkout <hash>` on the server. Restoring from backups:
`BETRIEB.md`, sections 9 and 10.

## Multiple instances (cloud)

Running several separate instances on one host (`scripts/instance.sh`, overlay
`docker/docker-compose.instance.yml`) is described in `BETRIEB.md`, section 5, and
`CLOUD.md`.
