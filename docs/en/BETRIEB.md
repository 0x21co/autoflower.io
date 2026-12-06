# Installing, updating and restoring AutoFlower

**Technical status: checked on 6 September 2026 against commit `f1ccc1218f243252b57b50b05fc8ec4899d72bb7`.**

This guide describes the checked repository state. It is not an assurance that every piece of hardware or every server has already been tested with it. The cloud setup in particular still has technical gaps; these are noted at the affected steps.

> Note on language: the shell variables and sub-commands in the scripts are German words (for example `ART=lokal`, `PROJEKT`, `instance.sh anlegen`); they are kept unchanged so the commands work as written. Where it helps, the meaning is given in parentheses.

## Contents

1. [Operating form and prerequisites](#1-operating-form-and-prerequisites)
2. [Standard path: install a local system](#2-standard-path-install-a-local-system)
3. [Always run commands for the right system](#3-always-run-commands-for-the-right-system)
4. [Access and configuration](#4-access-and-configuration)
5. [Setting up cloud instances](#5-setting-up-cloud-instances)
6. [Operation and function check](#6-operation-and-function-check)
7. [Backups](#7-backups)
8. [Updates](#8-updates)
9. [Rollback from a cold backup](#9-rollback-from-a-cold-backup)
10. [Restoring an application backup](#10-restoring-an-application-backup) (emergency move: 10.3, UI: 10.4)
11. [Troubleshooting](#11-troubleshooting)
12. [Limits and sources](#12-limits-and-sources)
13. [Camera node on a Raspberry Pi](#13-camera-node-on-a-raspberry-pi)
14. [Connecting AI agents (MCP)](#14-connecting-ai-agents-mcp)

## 1. Operating form and prerequisites

A **hub** is the computer with database, application and MQTT broker. A **node** is, for example, an ESP32 that delivers measurements. An **instance** is an independent system with its own data and credentials.

| Need | Path |
|---|---|
| Your own system on a private network | **Standard path in section 2** |
| Several separate customer systems on one central server | Section 5; administration of DNS, TLS and reverse proxy required |
| Just try it out with simulated data | Development path in `README.md`; no guide for a secured real system |

A local system uses `.env` in the repository root. Cloud instances each use `instanzen/NAME/.env`. On a cloud server **do not start a local stack alongside**: a Compose call without an instance name can create or address another project.

### Decide in advance: does the hub need direct USB access?

**Since WP-092, USB cameras work in the production image without a root server.**
The private device folder `/run/motherplant-camera` belongs to UID 10001 (0700).
There the driver uses the existing CAP_MKNOD to create the video nodes currently found in sysfs. The stable USB identifier survives a restart and re-plugging (ADR-0033).

Directly connected **ESP32 boards** use a different device path: their
write permissions are therefore not fixed. A board on the browser computer is likewise
a separate access path. For cameras no switch to the development build is needed.


### Required

- For the described installer: a dedicated Debian or Ubuntu computer with `apt`, Bash version 4 or later (the scripts use `mapfile`), systemd and administrator access via `sudo`.
- Internet access during installation and builds: operating system packages, GitHub, container images and package dependencies are downloaded. Core functions of the local system need no cloud afterwards; a later rebuild may need internet again.
- Docker Engine and Docker Compose **version 2.24.4 or later** for the `!override` overlays used. The installer installs Docker if no Docker including Compose is found. It does not automatically update an existing, too-old Compose version. [Docker documentation](https://docs.docker.com/reference/compose-file/merge/)
- Sufficient storage for container builds, database, images **and additional backup copies**. The repository gives no reliably tested minimum size for all use cases. The cloud idle measurement is not a capacity guarantee.
- A separate storage location for backups. A second file on the same disk does not protect against a disk failure.

The Compose file names amd64 and arm64 as target platforms. The availability of all image tags and hardware functions must be checked on the target device; a successful build on a different architecture is not sufficient for that.

**Before a fresh installation:** the target must hold no existing motherplant installation and no foreign services whose ports or Docker configuration are unclear. Inventory a server that is already in use first. `install.sh` is not a repair command.

## 2. Standard path: install a local system

### 2.1 Prepare on the target computer

The following commands belong on the **hub**, not on the laptop from which the browser will be opened later.

```bash
sudo -s
bash
```

From here on you work in this **administrator Bash**. `exit` first ends this Bash, another `exit` the previous administrator shell. The privileges apply only to this session; no entry in the Docker group is required.

Look at the existing state:

```bash
cat /etc/os-release
uname -m
free -h
df -h / /var/lib
ss -ltnp
```

By default the ports 3000, 8000, 5432, 1883, 9001 and 8883 are needed locally. If ports are occupied, do not blindly terminate processes. On a computer that is already in use, interrupt the installation here and clarify the port usage.

Fetch the repository; the block aborts if `/opt/motherplant` already exists:

```bash
(
  set -eu
  test ! -e /opt/motherplant || {
    echo '/opt/motherplant existiert bereits. Keine Neuinstallation ausführen.' >&2
    exit 1
  }
  apt-get update
  apt-get install -y git ca-certificates curl openssl
  git clone https://github.com/0x21co/autoflower.io.git /opt/motherplant
)
```

(The message in the block means: "/opt/motherplant already exists. Do not run a fresh installation.")

**Expected:** the clone was created; no error in the block. If there is an error, do not continue with the next section.

```bash
cd /opt/motherplant
```

This guide is checked against the commit named above. `git rev-parse HEAD` shows the checked-out state. If `/opt/motherplant` exists, the installer additionally fetches the current state with `git pull --ff-only`. If `main` has moved on in the meantime, first look at the changes to installation and Compose files against the checked state; a future state is not promised here as tested.

### 2.2 Run the installer

```bash
bash scripts/install.sh
```

If needed the installer installs Docker, creates `.env` with random passwords, sets up a local certificate authority in `certs/`, builds and starts the stack and loads master data as well as the first user. The preset system time zone is `Europe/Berlin`.

**Expected:** at the end "Installation fertig" (installation finished), the local addresses and the first access appear, by default user `admin`. Store the initial password in a password manager; do not share the output publicly. If a step fails, stop here and use section 11.

**Since WP-197:** on a fresh installation the installer sets `BACKEND_TARGET=prod` and loads the production overlay for it. The local updater evaluates the same entry. The configuration selection is implemented; according to the work plan, proof of a real local fresh installation is still outstanding. Therefore carry out section 2.3 as a check before releasing network access or real control.

**Since WP-277:** at the end the installer additionally sets up the systemd unit `motherplant-compose.service` (`scripts/lib/systemd_unit.sh`) and enables it. After a restart of the host (reboot or Docker daemon restart) it starts the complete stack with `docker compose ... up -d --wait`, instead of relying on `restart: unless-stopped` of the individual containers. That checks no start order/health dependencies and can leave backend/proxy permanently at "Exited" if Postgres or another service is not yet ready on the first attempt. The unit automatically chooses the same Compose files as the installer (`docker-compose.prod.yml` only with `BACKEND_TARGET=prod`) and `--profile tls` as soon as `PUBLIC_HOSTNAME` is set; `scripts/tls.sh` writes it again when TLS is set up later, so that the proxy comes along after a later restart. Check: `systemctl status motherplant-compose.service`. Only for the local hub (`ROLLE=hub`); since WP-279 a cloud machine (`--cloud`) gets its own unit `motherplant-edge-heal.service` (section 5.1).

### 2.3 Check production mode

First run section 3.1 in the same shell. In the checked state the certificate generator sets the private server key to `644`. The broker start routine now copies it itself with suitable permissions; on the host it can therefore be protected:

```bash
chmod 600 certs/server.key
```

Then:

```bash
docker compose version
dc config --quiet
dc ps
```

Run each command individually and continue only after success. `config --quiet` must not print an error. The installer has already run build, start and master data initialization; they are not repeated here without reason. The functional check follows in section 6.

**Expected:** database, broker, backend and frontend are running. Backend and frontend use `motherplant-backend-prod` and `motherplant-frontend-prod`. The frontend starts with `node server.js`, and neither frontend nor backend mounts application source code under `/app`.

```bash
docker inspect "$(dc ps -q frontend)" --format '{{json .Config.Cmd}}'
docker inspect "$(dc ps -q backend)" "$(dc ps -q frontend)" \
  --format '{{.Name}} {{range .Mounts}}{{.Destination}} {{end}}'
```

For direct Compose commands keep using section 3. Installer and updater currently recognize production mode by a line `BACKEND_TARGET=prod` without quotation marks or an appended comment. Write the entry exactly like that. `scripts/tls.sh` and the local `scripts/backup.sh` still use only the base configuration. Do not start the installer again as an update or repair tool.

### 2.4 Logging in

On **your own laptop**, in a separate terminal:

```bash
read -r -p 'SSH-Ziel (Benutzer@Hub-IP): ' SSH_ZIEL
ssh -N -L 3000:127.0.0.1:3000 "$SSH_ZIEL"
```

(The prompt means "SSH target (user@hub-IP)".)

The terminal stays open; the tunnel normally shows no further output. Open `http://localhost:3000` in the laptop's browser. If port 3000 is occupied there, use `13000` on the left side of the tunnel and open `http://localhost:13000`.

Log in with the initial password that was printed and set the new password that is requested. Then, in the administrator Bash on the hub:

```bash
sed -i 's/^MOTHERPLANT_INITIAL_OWNER_PASSWORD=.*/MOTHERPLANT_INITIAL_OWNER_PASSWORD=/' .env
chmod 600 .env
dc up -d backend
```

The existing user remains in the database. The variable serves only for the initial creation and is not a password reset. An example grow may have been created by the master data; before real measurements, review the setup.

## 3. Always run commands for the right system

The function `dc` is a shorthand for a complete Docker Compose call. It exists only in the current Bash. **Define it again after a new login. Choose exactly one of the following paths.** All later `dc` commands refer to this choice.

### 3.1 A single local system

In the administrator Bash:

```bash
cd /opt/motherplant
ART=lokal
PROJEKT=motherplant
ENV_DATEI=/opt/motherplant/.env
COMPOSE=(docker compose -p "$PROJEKT" --env-file "$ENV_DATEI"
  -f /opt/motherplant/docker/docker-compose.yml
  -f /opt/motherplant/docker/docker-compose.prod.yml)
dc() { "${COMPOSE[@]}" "$@"; }
```

If the local TLS proxy has already been set up, additionally activate the profile:

```bash
COMPOSE+=(--profile tls)
```

### 3.2 An existing cloud instance

```bash
cd /opt/motherplant
ART=cloud
read -r -p 'Vorhandener Instanzname: ' PROJEKT
ENV_DATEI="/opt/motherplant/instanzen/$PROJEKT/.env"
EDGE=$(cat /opt/motherplant/instanzen/EDGE)
test -f "$ENV_DATEI"
printf 'Instanz: %s; Kantenmodus: %s\n' "$PROJEKT" "$EDGE"
```

(The prompt means "Existing instance name".)

Continue only if the file exists and `EDGE` is exactly `host` or `container`. Do not replace a missing `EDGE` file by guessing; first determine the proxy that is actually running.

```bash
COMPOSE=(docker compose -p "$PROJEKT" --env-file "$ENV_DATEI"
  -f /opt/motherplant/docker/docker-compose.yml
  -f /opt/motherplant/docker/docker-compose.prod.yml
  -f /opt/motherplant/docker/docker-compose.instance.yml
  -f "/opt/motherplant/docker/docker-compose.edge-$EDGE.yml")
dc() { "${COMPOSE[@]}" "$@"; }
```

### 3.3 Check the selection

```bash
printf 'Zielprojekt: %s\nKonfiguration: %s\n' "$PROJEKT" "$ENV_DATEI"
dc config --quiet
dc ps -a
```

(The output labels mean "Target project" and "Configuration".)

Stop at an unexpected project or an error. A bare `docker compose -p NAME logs` is not sufficient in the repository root: the path to the Compose file is missing. `dc` combines project name, configuration and all overlays.

## 4. Access and configuration

### 4.1 Important settings

Edit the configuration with `sudoedit /opt/motherplant/.env` from the normal user shell; for a cloud instance use its actual path. Do not copy secrets into chats or tickets. **Never overwrite an existing `.env` with `.env.example`.**

| Setting | Meaning |
|---|---|
| `MOTHERPLANT_MODE=LOCAL` | Real system; `SIMULATION` generates simulated data |
| `MOTHERPLANT_TIMEZONE=Europe/Berlin` | Example for Germany; adapt to the system location |
| `MOTHERPLANT_REQUIRE_AUTH=true` | Login required for users |
| `MOTHERPLANT_REQUIRE_NODE_TOKEN=true` | Node token required; does not replace the broker password |
| `POSTGRES_PASSWORD` | A change in `.env` does not change the password of an existing database |
| `MQTT_PASSWORD` | Do not leave empty; otherwise the broker allows anonymous connections |
| `BIND_ADDRESS=127.0.0.1` | Local port publishing only on the hub; also applies to PostgreSQL and plain-text MQTT |
| `MQTT_TLS_BIND=127.0.0.1` | Separate binding of the local MQTT TLS port |
| `MOTHERPLANT_SESSION_COOKIE_SECURE=false` | For HTTP through the SSH tunnel; set to `true` with HTTPS |
| `MOTHERPLANT_PUBLIC_INSTANCE=true` | For public instances; requires login, node token, secure cookie and a mode other than simulation |
| `PUBLIC_HOSTNAME` | Actual DNS name of the HTTPS access |

`.env` is read for Compose substitution but **not completely** passed on as container environment. Only values explicitly listed in Compose arrive. For example, backup interval and retention are not passed through in the checked Compose state. The backend defaults are: backup on, every 24 hours, seven backups, at least 2 GiB free space. An additional line in `.env` is not enough here; a change needs a checked Compose extension.

After supported changes:

```bash
dc config --quiet
dc up -d
```

`restart` alone does not pick up a changed container environment. A full `dc config` can print passwords; for a pure check use `--quiet`.

### 4.2 Access on the private network

The SSH tunnel is the standard for the first login. It does not yet make the hub reachable for nodes in the LAN.

**Since WP-259, `scripts/install.sh` does this itself on a fresh, local installation**:
on an interactive run with a single question (default: yes), with
`curl | sudo bash` without a terminal automatically. The script's final message then
already names host, port and the complete node setup commands. The rest of this
section remains valid for the manual path: if "no" was answered, if an
`.env` already exists (a second `install.sh` run does not ask again) or if the
host's LAN address changes later.

`BIND_ADDRESS=0.0.0.0` opens several services on all IPv4 interfaces, **including PostgreSQL, API and plain-text MQTT**. It is not a "UI only on the home network" switch. Do not use it on publicly addressed servers. For permanent LAN access, deliberately set the private bind address and required ports, or set up a reverse proxy/VPN. A VPN alone does not make a service bound only to loopback reachable.

For MQTT TLS on a local system, HTTP and database can stay on loopback: set `MQTT_TLS_BIND` to the hub's actual LAN IP. Nodes need a matching hostname, port, the CA from `certs/ca.crt` and broker credentials. The name must be contained in the server certificate.

- `MQTT_TLS_PORT=8883` determines the published port on the hub.
- `MQTT_TLS=8883` switches the **internal backend connection** to the broker to TLS; it is not a boolean variable.
- The broker only enables TLS with readable files `ca.crt`, `server.crt` and `server.key`.
- Port 1883 remains in the base configuration. Enabling TLS does not remove the plain-text release.

Do not distribute private keys to nodes. Back up `certs/` before certificate changes. `scripts/certs.sh` keeps an existing CA but recreates the server certificate. Afterwards recreate the broker and check every node.

### 4.3 Public access

Prerequisites: your own DNS name, correct A record, if applicable correct AAAA record, port 80 reachable from outside for ACME and port 443 for HTTPS, an existing owner with a changed password and suitable security variables. The scripts agree to the Let's Encrypt terms with `--agree-tos`.

`scripts/tls.sh DOMAIN EMAIL` exists but uses only the base Compose file and can start a local system from the development source code again. It does not set the public safety latch itself. **It is therefore not a recommended copy-paste path for the system already switched to production.** Use the existing TLS profile operation only with a matching, checked setup; for separate public customer instances read section 5.

Check network rules at the provider or on the router. Do not rely solely on an ordinary UFW rule: Docker port publishing needs a matching firewall configuration. Preserve existing SSH, mail and web services. Do not transfer a generic firewall template to shared servers.

## 5. Setting up cloud instances

**In the checked state this path is not yet an installation that can be used unattended.** The scripts contain errors that concern, among other things, proxy commands and firmware publishing. Whoever merely wants to install their own system uses section 2. Here follow the existing flow and its limits.

### 5.1 Who serves 80 and 443?

| Edge mode | Prerequisite |
|---|---|
| `container` | Dedicated machine; 80/443 free; own nginx container |
| `host` | Existing system nginx serves 80/443; its configuration is extended |

In the administrator Bash, after cloning the repository:

```bash
cd /opt/motherplant
ss -ltnp
mkdir -p instanzen
```

Enter **exactly one** variant; for existing instances keep the actual mode:

```bash
printf 'container\n' > instanzen/EDGE
```

Or with an existing system nginx:

```bash
printf 'host\n' > instanzen/EDGE
```

**`install.sh --cloud` does not read this file and always starts a container proxy on 80/443. Do not run it on a host with an existing nginx.** Only on a fresh dedicated server with free ports:

```bash
bash scripts/install.sh --cloud
```

Expected: Docker and edge proxy are running; there is no customer instance yet and no local system `.env`.

**Since WP-279:** `install.sh --cloud` additionally sets up the systemd unit `motherplant-edge-heal.service` and enables it. After a restart of the host it calls `scripts/instance.sh heilen` (heal), the same command that already applied before for a manual `--force-recreate` of the proxy: bring up the edge proxy and **re-attach it to every existing instance network** (`docker/proxy/docker-compose.yml` deliberately has no `networks:` of its own, so a freshly created container is attached to none). Without this unit the proxy did come back via `restart: unless-stopped`, but isolated: every customer instance would have been unreachable until a manual `instance.sh heilen`. Check: `systemctl status motherplant-edge-heal.service`. A cloud machine that has already been set up gets the unit retroactively by running `sudo bash scripts/install.sh --cloud` again (idempotent, see the script header).

In `host` mode, Docker/Compose and system nginx must already be set up. Additionally `certbot`, `openssl`, `curl`, `getent` and `ss` are needed. The script expects `/etc/nginx/sites-available`, `/etc/nginx/sites-enabled` and `/etc/nginx/conf.d`. Beforehand back up the nginx configuration and `/etc/letsencrypt` and run `nginx -t`.

**Host nginx and ACME:** before the call, the new domain must already serve files from `/var/www/html/.well-known/acme-challenge/` over HTTP. The script requests the certificate before it writes the new site. An existing website does not automatically provide this path for every hostname. Check from another computer. With host nginx, certificate renewal including nginx reload must be set up and tested separately.

### 5.2 Create an instance

Prepare DNS and firewall first. One MQTT TLS port from 8883 upward is assigned per instance; occupied ports are skipped. The instance overlay removes public direct exposure of database and backend.

```bash
read -r -p 'Neuer Instanzname (z. B. site-001): ' NEUE_INSTANZ
read -r -p 'Vollständiger DNS-Name: ' NEUER_HOST
read -r -p 'E-Mail für das Zertifikat: ' ACME_EMAIL
bash scripts/instance.sh anlegen "$NEUE_INSTANZ" "$NEUER_HOST" "$ACME_EMAIL"
```

(The prompts mean "New instance name (e.g. site-001)", "Full DNS name" and "Email for the certificate".)

The intended flow: check DNS, create its own `.env`, request web certificate, start instance, create master data and owner, populate firmware catalog, enter site.

**Note in the current state:**

- Some internal proxy calls contain only `-p motherplant-edge` and no `-f` file. From the repository root they can abort with "no configuration file provided". `liste` (list) can therefore also print a wrong service count.
- On abort, `.env`, containers or certificates may remain. `anlegen` is not a resume command: a second run rejects an existing instance directory. **Do not delete and start over** before the data and the failed step have been clarified.
- The Let's Encrypt HTTPS certificate is not automatically the MQTT certificate. The broker mounts the shared `certs/`. The cloud installer creates no MQTT CA and no server certificate there. Opening port 8883 does not prove a working TLS broker.
- `firmware_seed.sh` hard-codes the host overlay, even with a container edge. A firmware error is only reported by `anlegen`; the system can still appear as created.

The cloud updater now waits for startup with retries during its HTTP acceptance check. That improves the start check but does not fix the setup problems above.

Hand over as operational only after an error-free run, login with password change, measurement intake and section 6. With these script errors a correction or targeted manual completion is required; this guide does not claim a working one-click path.

### 5.3 Firmware

For an existing cloud instance, selected according to section 3.2, the intended command is:

```bash
bash scripts/firmware_seed.sh "$PROJEKT"
```

The browser setup now preselects the highest offered firmware version that has a factory image, writes the WiFi password under `wifi.password` and restarts the node after setup. Rejected configuration values are no longer displayed as complete success merely because saving succeeded. Still check target hardware and selected version.

The local installer does not populate the catalog this way. The default of the firmware script is `esp32dev`, with no automatic detection of arbitrary boards. Before flashing, check target hardware and catalog.

The shared key `certs/firmware-signing.key` must be protected and backed up externally. All instances of the machine use the same signing key. A loss can make a new trust anchor on existing nodes necessary.

Existing `firmware.bin` and `factory.bin` are reused: a git update does not force a rebuild. PlatformIO is not version-pinned in the actual installation command (`pip install platformio`), despite a comment saying otherwise. Plan firmware rollout and platform update separately; publishing does not yet prove an update of the nodes.

## 6. Operation and function check

First establish the right `dc` selection from section 3:

```bash
dc ps -a
dc logs --tail 100 backend mqtt frontend
dc exec -T backend python -c \
  'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=10).read().decode())'
```

**Expected:** `mode` is `LOCAL`, `require_auth` and `require_node_token` are `true`; for a public instance additionally `public_instance: true`. Database component `ok`; look at MQTT, backup, camera and other components individually.

**`status: ok` or HTTP 200 is not enough.** The overall status is oriented toward the database. MQTT and other components can be disturbed. Log in in the browser, check current measurements and, if applicable, a new camera image. After maintenance/restore also check automations, time zone and actual device states.

Additionally check public access from **another computer outside the server**:

```bash
read -r -p 'Öffentlicher Hostname: ' PRUEF_HOST
curl --fail --show-error --max-time 15 "https://$PRUEF_HOST/api/v1/health"
```

(The prompt means "Public hostname".)

Check MQTT TLS separately from there; `./ca.crt` must be a trusted copy of the actual broker CA:

```bash
read -r -p 'MQTT-TLS-Port: ' PRUEF_PORT
openssl s_client -connect "$PRUEF_HOST:$PRUEF_PORT" \
  -servername "$PRUEF_HOST" -verify_hostname "$PRUEF_HOST" \
  -CAfile ./ca.crt -verify_return_error </dev/null
```

Expected: successful certificate verification. Then a real node connection attempt and a current measurement. A TLS handshake checks neither the broker password nor the sensor assignment. For nodes that deliver via HTTPS instead of MQTT, check the actual HTTPS measurement intake: authenticated ingest now also updates online status and last contact. The firmware reports missing WiFi and the first successful API send; these new messages require a corresponding firmware build on the node.

### Regular checks and logs

`instance.sh pruefen` (check) calls public HTTPS addresses **from the server** and checks only the HTTP status. It is not an independent external monitor and checks neither response content nor MQTT.

The repository does **not** install a ten-minute cron job automatically. If desired, add it with `crontab -e` in the root crontab:

```cron
*/10 * * * * cd /opt/motherplant && /bin/bash scripts/instance.sh pruefen
```

A working evaluation/notification must go with it; otherwise errors may go unnoticed. Additionally monitor backup age, storage, certificate expiry and external access.

Address the container proxy correctly:

```bash
docker compose -p motherplant-edge -f docker/proxy/docker-compose.yml logs --tail 100 proxy certbot
```

System nginx:

```bash
nginx -t
journalctl -u nginx -n 100 --no-pager
```

In container mode `instance.sh heilen` (heal) tries to restore proxy network connections but likewise contains incomplete Compose calls. Its output does not prove a repair. In host mode it tests and reloads system nginx.

## 7. Backups

| Kind | Content | Use |
|---|---|---|
| Application backup | Tables as NDJSON, manifest, images | Regular data backup and data import |
| Cold backup | Stopped Docker volumes, configuration, code and image state | Way back after update/migration on a compatible platform |

**Setting up is done in the UI (section 7.4):** schedule, USB stick, retention and restoring.

The automatic backup is not a complete server backup: additionally back up `.env`, TLS/firmware keys, proxy configuration and images. The local update script, in turn, backs up only the DB volume.

### 7.1 Create and check an application backup

**Before a code change**, with code matching the database, with the database running. The `dc` selection from section 3 must be right. That way the backup also stays in the production mode actually used:

```bash
BACKUP_PFAD="/backups/$(date -u +%Y%m%dT%H%M%SZ)"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py dump \
  --target "$BACKUP_PFAD" --defer-encryption
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py check --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py verify --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py encrypt --target "$BACKUP_PFAD"
```

Run each step only after the previous one succeeded. Without encryption set up, the last step reports that there is nothing to encrypt. This sequence corresponds to the tasks of `scripts/backup.sh` but consistently uses the selected overlays. The local `backup.sh` uses only the base configuration; `instance.sh sichern [NAME]` (back up) calls it with the respective cloud instance.

**Expected:** dump successful, checksums fine, row counts after test restore match. The test takes place in the separate database `motherplant_verify`; the active system database is not replaced. The verification database remains and is deleted at the next test. Do not start tests of the same system at the same time.

On errors, do not fake a successful test with `--no-verify`. The backups are under `/backups` **in the Docker volume**, not in the host directory of the same name. `BACKUP_DIR=/mnt/nas` does not mount a NAS; a corresponding mount is required for that.

View files and copy a backup to the host:

```bash
dc exec -T backend ls -lah /backups
read -r -p 'Exakter Backupname aus der Liste: ' BACKUP_NAME
HOST_KOPIE="/var/backups/motherplant/$PROJEKT/$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 700 "$HOST_KOPIE"
dc cp "backend:/backups/$BACKUP_NAME" "$HOST_KOPIE/"
```

(The prompt means "Exact backup name from the list".)

For encrypted backups additionally copy the corresponding `.manifest.json`. Then transfer the host copy to separate protected storage and test restorability there. `/var/backups` alone is not external storage.

GPG encryption and S3 are provided for. For S3, encryption, credentials and cost cap must fit together. The automatic scheduler handles the upload; `backup.sh` itself contains no upload step. A successful manual backup does not prove an S3 upload.

### 7.2 Prepare the way back before an update

The system selected in section 3 is backed up. For cloud, run it for **every affected instance**. First bring real devices into a safe maintenance state: during the pause, backend control and monitoring do not run.

This block stops the system and then leaves it stopped. It backs up the actually mounted named volumes, configuration, and the images of database, broker, backend and frontend. Plan enough free space; the backup volume is backed up as well.

```bash
SICHERUNG="/var/backups/motherplant/$PROJEKT/$(date -u +%Y%m%dT%H%M%SZ)-kalt"
(
  set -euo pipefail
  umask 077
  install -d -m 700 "$SICHERUNG"
  git rev-parse HEAD > "$SICHERUNG/commit.txt"
  printf '%s\n' "$PROJEKT" > "$SICHERUNG/projekt.txt"
  printf '%s\n' "$ART" > "$SICHERUNG/art.txt"
  git bundle create "$SICHERUNG/repository.bundle" --all HEAD
  cp "$ENV_DATEI" "$SICHERUNG/anlage.env"
  tar -czf "$SICHERUNG/docker-konfiguration.tgz" docker
  if test -d certs; then tar -czf "$SICHERUNG/certs.tgz" certs; fi
  if test -d instanzen; then tar -czf "$SICHERUNG/instanzen.tgz" instanzen; fi
  : > "$SICHERUNG/images.tsv"
  for dienst in db mqtt backend frontend; do
    container=$(dc ps -q "$dienst")
    test -n "$container"
    image=$(docker inspect "$container" --format '{{.Image}}')
    printf '%s\t%s\n' "$dienst" "$image" >> "$SICHERUNG/images.tsv"
    docker image save "$image" | gzip > "$SICHERUNG/image-$dienst.tar.gz"
  done
  docker inspect $(dc ps -q) \
    --format '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' \
    | sed '/^$/d' | sort -u > "$SICHERUNG/volumes.txt"
  test -s "$SICHERUNG/volumes.txt"
  docker pull alpine:3
  dc stop
  while IFS= read -r volumen; do
    docker run --rm --network none \
      --mount "type=volume,src=$volumen,dst=/quelle,readonly" \
      --mount "type=bind,src=$SICHERUNG,dst=/ziel" \
      alpine:3 tar czf "/ziel/volume-$volumen.tgz" -C /quelle .
    test -s "$SICHERUNG/volume-$volumen.tgz"
    tar -tzf "$SICHERUNG/volume-$volumen.tgz" >/dev/null
  done < "$SICHERUNG/volumes.txt"
  cd "$SICHERUNG"
  sha256sum *.tgz *.gz *.txt *.tsv *.env *.bundle > SHA256SUMS
  sha256sum -c SHA256SUMS
  touch VOLLSTAENDIG
)
```

**Expected:** all checksums `OK`, file `$SICHERUNG/VOLLSTAENDIG` ("complete") present. This checks archive readability, not yet a system start after restore. Additionally rehearse the way back on an isolated test machine without connection to real actuators.

On error, **do not start an update**. If it has already been stopped, the system can start again before a code change with `dc up -d --wait --wait-timeout 180`. Do not use incomplete backups.

Additionally for cloud, back up the **shared infrastructure**: in host mode `/etc/nginx` and `/etc/letsencrypt`; in container mode the proxy configuration, sites and its Let's Encrypt volume. Determine volume names with `docker inspect` on the actual proxy. This restore affects all instances and must be rehearsed separately before a server move.

The archives contain secrets; `instanzen.tgz` can contain credentials of all instances. Restrict access, keep encrypted externally, do not send as a support attachment.

### 7.3 Additional copy on Google Drive (WP-462)

Supplements section 7.1/7.2, does not replace it: the local path remains the basis. This is a **second copy kept off-site** for the case that the local host fails (theft, defect, fire). It deliberately contains **no images**, only the database: smaller, faster, cheaper, and per the user's decision images are dispensable for this. A complete backup including images remains reserved for section 7.1/7.2 (S3, NAS, cold backup).

**Set up once**, on the machine that creates the backup (the hub):

```bash
sudo apt-get install rclone   # or https://rclone.org/downloads/
rclone config
```

In the interactive dialog: new remote, type `drive` (Google Drive), browser login to authorize. The name is freely selectable; if it does not match the default `gdrive`, set `GDRIVE_REMOTE` on invocation. Details on scopes and service accounts: [rclone documentation for Google Drive](https://rclone.org/drive/).

**Prerequisite: encryption is configured** (`MOTHERPLANT_BACKUP_GPG_RECIPIENT` or `_PASSPHRASE`, section 7.1). A backup that leaves the house must be encrypted, the same rule as for the S3 target (`core/backup_remote.py`). `scripts/backup_gdrive.sh` aborts without encryption.

**Run:**

```bash
scripts/backup_gdrive.sh
```

Calls `scripts/backup.sh --no-media --no-verify` (database only, see there; the orphan check of `verify` would produce only false alarms without images), uploads the encrypted `.tar.gpg` together with `.manifest.json` to the remote and removes older copies there (default: keep the last 14, `GDRIVE_KEEP` changes this). `GDRIVE_ORDNER` ("folder") selects the target folder (default: `motherplant-backups`).

**Run regularly:** a cron job or systemd timer on the host, outside this repo (as with the other host configurations, see the pitfalls in `docs/STATUS.md`). Example for daily 03:15:

```
15 3 * * * cd /home/<user>/motherplant.io && ./scripts/backup_gdrive.sh >> /var/log/motherplant-backup-gdrive.log 2>&1
```

**Restoring:** download the file from Google Drive (`rclone copy gdrive:motherplant-backups/<file>.tar.gpg .` plus the corresponding `.manifest.json`), then treat it like a local encrypted backup: section 10.2, then 10.3 for a completely new instance.

### 7.4 Backup via the UI: schedule, USB stick, restore (WP-463)

**More → System → Backup** (`/backup`). Four tabs:

| Tab | What it does |
|---|---|
| **Schedule** | Automatic backup on/off, **frequency** (daily, weekly, every *n* hours or a custom **cron expression**, e.g. `30 2 * * 1-5` = weekdays 02:30), **target** (internal disk or USB stick), **how many backups to keep** (older ones are deleted), **include photos** (default: off). Calculated in the system's local time (`MOTHERPLANT_TIMEZONE`). The values are in the database and apply without a restart, and are themselves part of every backup. |
| **Backups** | State of the last run, target, encryption, all existing generations; "Back up now". |
| **USB stick** | Only on the local device (see below). Detect stick, **set up (format)**, safely remove. |
| **Restore** | Import a backup: section 10.4. |

**What is backed up:** every table of the database (measurements, devices, rules, grows, events, users, settings …), **without** logged-in sessions. Photos only if "include photos" is on: they make a backup large, and on FAT32 a single file may be at most 4 GB. Without photos, after a restore the `Image` rows come back, but not the image files.

**Encryption** remains a matter of the `.env` (`MOTHERPLANT_BACKUP_GPG_RECIPIENT` or `_PASSPHRASE`, section 7.1) and is shown on the "Backups" tab. For a backup that leaves the system (USB stick, Google Drive, S3) the recommendation applies: **encrypt it**; it contains password hashes.

**If the stick is missing, no internal backup is made as a substitute.** Whoever chose USB wants to be able to take the copy with them; silently falling back would be the opposite. The error then appears in `GET /health` (component `backup`) until the stick is plugged in again.

#### Setting up a USB stick on the NUC

Only the **local** system: a host service (`scripts/usb_agent.py`, systemd unit `motherplant-usb-agent`) detects USB storage devices, mounts the set-up stick under `/srv/motherplant-usb` and formats on request from the UI. The backend itself formats nothing (it runs in the container). Cloud instances do not have the service; there the "USB stick" tab does not appear at all.

**Once on the host** (on a fresh installation `scripts/install.sh` does this):

```bash
sudo bash scripts/usb_agent_setup.sh          # installs dosfstools, sets up the service
```

Afterwards recreate the backend once so that the container sees `/usb` and `/usb-agent` (the two new mount points in `docker/docker-compose.yml`): the next `scripts/update.sh` does that, or `docker compose ... up -d --force-recreate backend` with the files from section 3.1.

Then: plug in the stick → tab **USB stick** → **Set up as backup stick**, type "FORMATIEREN" (format). In the background the partition table is rewritten and **a FAT32 partition with the label `MOTHERPLANT`** is created, because a FAT32 stick is readable on **any** computer; that is the emergency case (section 10.3). Then choose "USB stick" as the target on the **Schedule** tab. Backups end up in the folder `motherplant-backups` on the stick. **Press "Safely remove" before unplugging.**

**What the service never does:** only storage devices with transport `usb` come into question at all (not the system disk); a storage device from which anything under `/`, `/boot`, `/home`, `/var`, `/usr` or as swap is mounted is **never** formatted. Checked in `scripts/usb_agent_check.py` (part of `check.sh infra`).

**Limit of FAT32:** one file at most 4 GB. A backup without photos is far below that; with photos this is the reason to leave them off the stick.

## 8. Updates

**For a controlled way back, use the following manual procedure.** With `BACKEND_TARGET=prod` the local updater now keeps the production overlay. The remaining limits stay: incomplete update backup, writing cloud `--check` and no reliable version-bound rollback. The manual procedure backs up code, images and data together.

### 8.1 Look at the changes

As owner of the repository, with the root-owned clone described, in the administrator Bash:

```bash
git status --short
git fetch origin main
ZIEL_COMMIT=$(git rev-parse origin/main)
printf 'Vorgesehener Stand: %s\n' "$ZIEL_COMMIT"
git log --oneline HEAD.."$ZIEL_COMMIT"
git diff HEAD "$ZIEL_COMMIT" -- .env.example docker scripts backend/migrations
```

(The output label means "Intended state".)

`fetch` updates git metadata, not checked-out code or containers. First back up and evaluate your own changes separately; no `reset --hard`. Check in particular: migrations, database image, mandatory configuration, mounts and ports. A changed PostgreSQL/TimescaleDB version needs an upgrade path checked for it; this general procedure does not replace it.

**Local system with USB camera or directly connected board:** before the update, note section 1. With `BACKEND_TARGET=prod` the new updater now actually uses the production overlay. USB cameras have been checked in the production image since WP-092; directly connected serial boards remain a separate access path.

Cloud: source code and prod image names are shared. Plan for all affected instances; no parallel updates or instance creations. The checked cloud updater does not automatically reconcile configurations per instance.

### 8.2 Back up, switch code, start

1. Create and check the application backup from 7.1.
2. Create the cold backup from 7.2, for cloud for all affected instances. All remain stopped.
3. Only then switch the code:

```bash
git switch --detach "$ZIEL_COMMIT"
```

Add necessary changes selectively in the respective existing `.env`, keep passwords. Re-establish the selection from section 3 if necessary.

```bash
dc config --quiet
dc build backend frontend
dc up -d --wait --wait-timeout 180
dc exec -T backend python -m core.seed
```

Continue only after the previous command succeeded. Migrations run automatically at server start. `core.seed` reconciles master data. On error do not start further instances: check logs, if necessary section 9. For further cloud instances use the same images; no new build per instance is needed.

Afterwards carry out section 6 completely. With a container edge the proxy must still be attached to the instance networks; after its recreation that is not guaranteed automatically. A platform update also does not automatically update firmware on nodes.

End maintenance only after a successful check. Keep the backup and old images until after the observation period and a successful new backup; no image cleanup during maintenance.

### 8.3 Limits of the existing scripts

| Call | Actual limit |
|---|---|
| `update.sh` | Locally selects the production overlay with `BACKEND_TARGET=prod`; still backs up only the DB volume and only after the git update |
| `update.sh --check` | Runs `fetch`; before the check exit it can, after confirmation, move or create an old `.env` |
| `update.sh --cloud --check` | The shared `git pull` comes before the cloud check exit; can update the checkout |
| `update.sh --cloud` | No automatic backup; updates all instances and afterwards checks HTTP up to twelve times, with a five-second pause between failed attempts. Response content and MQTT remain unchecked |
| `--no-backup` | Suppresses DB copy or the cloud note; does not take the process offline |
| `instance.sh aktualisieren [NAME]` | Builds shared prod images, starts instances; no master data reconciliation and no complete acceptance |

## 9. Rollback from a cold backup

**Replaces data with the backup state. Everything recorded afterwards can be lost.** If possible back up the error state separately, secure real devices and block access during the restore.

This path applies to the same compatible platform and the backup from 7.2. Do not use a PostgreSQL file copy unchecked between architectures or database major versions.

### 9.1 Selection and check

Establish `dc` from section 3 for the affected system:

```bash
read -r -p 'Absoluter Pfad zur vollständigen kalten Sicherung: ' SICHERUNG
cat "$SICHERUNG/projekt.txt" "$SICHERUNG/commit.txt"
test -f "$SICHERUNG/VOLLSTAENDIG"
(cd "$SICHERUNG" && sha256sum -c SHA256SUMS)
```

(The prompt means "Absolute path to the complete cold backup".)

Continue only on complete success and the right project. `volumes.txt` contains the actual names from the time of the backup; on another computer a controlled mapping is needed.

### 9.2 Restore the old state

```bash
dc stop
ALT_COMMIT=$(cat "$SICHERUNG/commit.txt")
git switch --detach "$ALT_COMMIT"
cp "$SICHERUNG/anlage.env" "$ENV_DATEI"
chmod 600 "$ENV_DATEI"
```

If a git object is missing, the bundle can be read into a separate clone. Do not forcibly overwrite an existing clone that has its own changes. **Do not call `update.sh`:** it would fetch a branch again or fail on a detached HEAD.

Load the backed-up images and create a temporary addition in the backup directory that selects exactly these images:

```bash
(
  set -euo pipefail
  while IFS=$'\t' read -r dienst image; do
    gzip -dc "$SICHERUNG/image-$dienst.tar.gz" | docker image load
  done < "$SICHERUNG/images.tsv"
  printf 'services:\n' > "$SICHERUNG/rollback-images.yml"
  while IFS=$'\t' read -r dienst image; do
    printf '  %s:\n    image: "%s"\n' "$dienst" "$image" \
      >> "$SICHERUNG/rollback-images.yml"
  done < "$SICHERUNG/images.tsv"
)
```

Define `dc` from section 3 again and then add:

```bash
COMPOSE+=(-f "$SICHERUNG/rollback-images.yml")
dc config --quiet
```

### 9.3 Replace volumes

**This block deletes the previous content of every listed volume.** Use only your own completely checked backups. All containers with access to these volumes must be stopped; do not reset shared volumes on the side.

```bash
read -r -p "Zum Ersetzen der Daten exakt $PROJEKT eingeben: " BESTAETIGUNG
if test "$BESTAETIGUNG" = "$PROJEKT" &&
   test "$(cat "$SICHERUNG/projekt.txt")" = "$PROJEKT"; then
  (
    set -euo pipefail
    test -z "$(dc ps --status running -q)"
    while IFS= read -r volumen; do
      docker volume inspect "$volumen" >/dev/null
      test -s "$SICHERUNG/volume-$volumen.tgz"
      docker run --rm --network none \
        --mount "type=volume,src=$volumen,dst=/ziel" \
        --mount "type=bind,src=$SICHERUNG,dst=/quelle,readonly" \
        -e ARCHIV="volume-$volumen.tgz" alpine:3 sh -eu -c \
        'find /ziel -mindepth 1 -maxdepth 1 -exec rm -rf {} \; ; tar xzf "/quelle/$ARCHIV" -C /ziel'
    done < "$SICHERUNG/volumes.txt"
  )
else
  echo 'Nicht bestätigt oder falsches Projekt. Keine Volumes ersetzt.'
fi
```

(The prompt means "To replace the data, enter exactly <project>"; the last message means "Not confirmed or wrong project. No volumes replaced.")

Stop here on any error. Only after a successful replacement:

```bash
dc up -d --no-build --pull never --wait --wait-timeout 180
```

Do not rebuild. Carry out section 6 completely. Users, passwords and settings come from the backup; a later password change may have been reverted.

TLS/firmware keys and shared proxy infrastructure must still match. If these were changed, additionally restore backed-up files selectively after checking. `certs/`, `instanzen/` and cloud proxy can affect several customers; do not unpack across the running machine wholesale.

## 10. Restoring an application backup

NDJSON restores application data and images, but not an old schema. Use matching code and a correspondingly migrated database. Test a cross-version restore in isolation first.

### 10.1 Unencrypted backup

A directory with `manifest.json`, `data/` and, if applicable, `media/` is needed under `/backups` of the selected backend. Transfer a host copy there with `dc cp`; it must be readable by the container user.

Announce maintenance, secure real devices and, if possible, back up the current state separately:

```bash
read -r -p 'Backupverzeichnis im Container (z. B. /backups/20260906T120000Z): ' BACKUP_PFAD
dc stop frontend backend mqtt
dc up -d --wait --wait-timeout 120 db
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py check --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py verify --target "$BACKUP_PFAD"
```

(The prompt means "Backup directory in the container (e.g. /backups/20260906T120000Z)".)

Run the preview only after successful checks:

```bash
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py restore --target "$BACKUP_PFAD"
```

**Expected:** warning about data to be replaced, return value **2**. This is the intended preview, not an interactive prompt. The number of newer records is only an approximation.

Only after checking actually replace:

```bash
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py restore \
  --target "$BACKUP_PFAD" --force
```

On error leave it stopped. The code writes the database first and copies media afterwards; a copy error does not automatically roll back the database. Additional media files are not removed.

On success:

```bash
dc up -d --wait --wait-timeout 180
```

Check login, measurements, images, devices and backups. Aggregations are rebuilt via refresh policies. Credentials come from the backup; `.env` does not reset existing user passwords.

### 10.2 Encrypted backups

The current `restore` command **cannot import a `.tar.gpg` directly**. First decrypt/unpack, then section 10.1. A passphrase or the matching private GPG key is required for that. Test before an emergency.

On a protected recovery computer with GnuPG and Python 3.12 or later:

```bash
umask 077
read -r -p 'Absoluter Pfad zur .tar.gpg-Datei: ' GPG_DATEI
ENTPACKT=$(mktemp -d)
gpg --output "$ENTPACKT/backup.tar" --decrypt "$GPG_DATEI"
```

(The prompt means "Absolute path to the .tar.gpg file".)

GnuPG requests the decryption through its intended dialog. No passphrase as a command argument. Only after success unpack your own trustworthy archive:

```bash
python3 - "$ENTPACKT" <<'PY'
import sys, tarfile
from pathlib import Path
ziel = Path(sys.argv[1])
with tarfile.open(ziel / "backup.tar", "r") as archiv:
    archiv.extractall(ziel, filter="data")
print(ziel)
PY
```

Transfer the contained timestamp folder completely to the hub and into its backup volume; carry out checksums and test restore from 10.1. Afterwards remove the plain text in line with your own protection concept. `backup_cli.py fetch-s3 --key … --target …` downloads an S3 file but does not decrypt or import it.

### 10.3 Emergency: failure of the local host (WP-462, extended WP-463)

**No instant switch, no mirror operation.** ADR-0025 deliberately rejects a running `LOCAL+CLOUD` mirror (reconciliation of two instances, conflicts, partial failures; the only gain would be remote access for a system that already has everything). What is described here is instead a **rehearsed, short recovery procedure**: it takes minutes, not seconds, but has none of the risks of a real mirror. If the local host fails (hardware defect, theft, power failure beyond the backup battery), the system is set up again on **another** machine, a replacement computer on the same network or a prepared cloud instance per section 5, from the most recent backup. **After importing, everything is back** (devices, rules, grows, measurements, users, settings, including the backup schedule); all that remains is to **switch the nodes to the new address** (step 5).

**Where the backup comes from**, in this order of convenience:

| Source | When | How |
|---|---|---|
| **USB stick** (7.4) | Replacement machine is next to you | Plug the stick into the new machine (FAT32, readable on any computer), step 3 |
| **Google Drive** (7.3) | Stick is gone | `rclone copy gdrive:motherplant-backups/<file>.tar.gpg .` plus `.manifest.json` |
| **S3 / NAS** (7.1) | If configured | `backup_cli.py fetch-s3`, or file from the NAS |

1. **Prepare the target:** run `scripts/install.sh` (local) or `scripts/install.sh --cloud` (section 5) on the replacement machine: a fresh, empty system, same code state as the failed host (`git log -1` of the last known deploy, if documented, otherwise `main`). Log in with the login name from the installation.
2. **For an encrypted backup have the passphrase ready** (`MOTHERPLANT_BACKUP_GPG_PASSPHRASE` of the old system, from your password manager). In recipient mode (`MOTHERPLANT_BACKUP_GPG_RECIPIENT`) the **private** key must be imported on the new machine (10.2).
3. **Import in the UI (recommended):** **More → System → Backup → Restore** (10.4). Locally with a stick: plug in the stick and skip the set-up step; an already set-up stick is detected and its backups appear in the list. Without a stick (cloud): select the files `<timestamp>.tar.gpg` and `<timestamp>.manifest.json` under "Upload backup file" (up to 64 MB) or put them into the backup folder with `scp`. Choose the backup, enter the passphrase, type "WIEDERHERSTELLEN" (restore). Then log in again, with the **users of the old system** (they are part of the backup).
   *Alternatively on the command line:* section 10.2 (decrypt), then 10.1 (`check`, `verify`, `restore --force`).
4. **Check:** overview, devices, rules, grows. Without "include photos" the image files are missing (the `Image` rows are there), the deliberate price of a small backup.
5. **Switch the nodes:** nodes still point to the old host (MQTT target address). If the address changes (new IP, new hostname), they must be **re-flashed or reconfigured** (`MOTHERPLANT_NODE_MQTT_HOST`/DNS to the new machine, section 5.3 and the manual's "Nodes"). If the address stays the same (DNS name repointed to the new machine, or same IP), they are immediately back after importing. **No automatic path**, ADR-0025 decision 1a.

6. **Check the backup target of the new system:** the schedule comes along from the backup. If "USB stick" was chosen and none is plugged in, the new system reports a backup error (`GET /health`): set up the stick (7.4) or set the target to "Internal disk".

**Rehearse this procedure at least once before an emergency** (isolated test machine, no connection to real actuators); unrehearsed emergency procedures are guesses, not a plan.

### 10.4 Restoring in the UI (WP-463c)

**More → System → Backup → Restore.** The list shows all backups from the internal backup folder, from the plugged-in stick and from the folder `upload/` (uploaded files), newest first.

* **Replaces the entire system**, it does not "merge". Everything created after the backup is lost; beforehand the UI states how many grows currently exist. Confirmation is by **typing "WIEDERHERSTELLEN"** (restore).
* Runs in the background; the tab shows the step (decrypt → verify checksums → import data → apply settings). An error in one of the steps leaves the existing data unchanged (the import runs in one transaction).
* Only with role `admin` (as soon as a login is required).
* **Log in again afterwards:** the users come from the backup, the old sessions are invalid.
* **Code and backup should have the same version** (introduction to this section): a backup contains data, not schema; rehearse across versions on a test machine first.

## 11. Troubleshooting

**First select the right system from section 3.** Then `dc ps -a` and logs. No deleting volumes, no `down -v`, no `docker system prune --volumes`, no `git reset --hard` as a general repair.

| Symptom | Check and act |
|---|---|
| "no configuration file provided" | Use the complete `dc` or `-f docker/proxy/docker-compose.yml`. Inside a script its call must be corrected. |
| "unknown tag !override" | Compose at least 2.24.4 required. |
| "port is already allocated" | `ss -ltnp`, `dc ps -a`; keep the service, correct port or edge mode selectively. |
| Installer: `gelb: command not found` | Error in the current development branch of the installer. Do not blindly switch to `prod` if USB is needed; wait for the script fix or a checked hardware path. |
| USB camera on the hub missing in prod mode | Since WP-092: rebuild the production image and recreate the backend. `MOTHERPLANT_CAMERA_DEVICE_ROOT=/run/motherplant-camera`, folder UID 10001/0700; existing CAP_MKNOD and video cgroup required (ADR-0033). The camera must appear in `/sys/class/video4linux`. No `privileged` or host `/dev` mount needed. Serial boards are a separate access path. |
| Docker "permission denied" | Administrator Bash/`sudo`; do not open the Docker socket for everyone. |
| Wrong database password | Right `.env` and project choice. `.env` does not change an existing PostgreSQL password. Keep the DB volume. |
| UI reachable only on the hub | Intended with loopback; use the SSH tunnel, do not blindly open all ports. |
| HTTP login does not stay logged in | Check secure cookie: `true` for HTTPS, `false` for HTTP tunnel; recreate the backend with `up -d`. |
| Backend down after update | `dc logs --tail 150 backend db`; check migration, schema, configuration; if necessary use the backed-up way back. |
| Page visible, buttons do not react | In dev mode check origins; verify prod mode via start command/mounts; browser console and frontend logs. |
| HTTPS 502 | Check frontend/backend, with the container proxy network membership, with host nginx the loopback port. |
| HTTP 200, nodes silent | Check MQTT component, logs, TLS, credentials, node token and sensor assignment separately. |
| Certificate issuance failed | Check A/AAAA, port 80, the actual ACME webroot; do not blindly request several times. |
| "No firmware with factory image" | Check catalog, board target, build and publishing; note the limits from section 5.3. |
| `role "motherplant" does not exist` after "what is now in the catalog" | Outdated version of `instance.sh`: the firmware may already have been imported correctly, only the verification call used a host fallback. Install the current version and run `instance.sh firmware <NAME>` again; do not create a role in the database on suspicion. |
| Backup "Permission denied" | Check the owner with `dc run --rm --no-deps -T --entrypoint sh backend -c 'id; ls -ld /backups /data/media'`. Prod UID is 10001; no blanket `chmod 777`. |
| `volume ... already exists but was not created by Docker Compose` | Typical after a manual project/volume move: check content and Compose ownership labels separately. Do not set `external: true` merely because of the warning; that changes the deletion semantics of `instance.sh loeschen`. First make a cold backup, check checksums and have Compose recreate the volume in a controlled way, or document the deviating life cycle explicitly. |
| Good backup status, no external copy | The Docker volume is local. Prove the external copy/upload and restore separately. |
| Wrong schedules | Check the system time zone and the settings stored in the application. |
| Initial password forgotten | Before the first change in the protected `.env`; afterwards there is no reset path. No fresh installation or deletion of users. |
| Stack not up again after host restart (WP-277) | `systemctl status motherplant-compose.service`; if the unit does not exist (installation before WP-277), call `motherplant_compose_unit_einrichten` from `scripts/lib/systemd_unit.sh` once by hand. No manual `dc up -d` as a permanent solution. |
| Customer instances of a cloud machine unreachable after host restart, edge proxy running (WP-279) | `systemctl status motherplant-edge-heal.service`; if the unit does not exist (installation before WP-279), call `sudo bash scripts/instance.sh heilen` once by hand; it attaches the proxy to every instance network again. No manual `docker network connect` as a permanent solution. |

For error reports: note step, commit, Compose version, project, service and relevant logs. Remove secrets and personal content beforehand.

## 12. Limits and sources

Taken into account are the changes up to the technical state named above: production overlay selection, repeated cloud reachability check, improvements to node setup and the documented open USB access. The blanket statement of the repository's operating guide that USB remains available in both versions contradicts the WP-092 restriction added afterwards in the work plan.

This guide does not fix program errors. Before unattended operation, in particular accept cloud setup, MQTT TLS, firmware, restore and device behavior on the target environment.

The blanket installer warning that maximum runtimes do not shut down in principle is outdated according to the current status: WP-079a is done; `duration_s` is still named there as an open subtask. Promise neither unrestricted safety nor the old error unchecked. Use actuators only after checking their concrete shutdown behavior; for maintenance provide a safe state outside the running application.

Reconciled in particular:

- Installation, update, instance, backup, TLS, certificate and firmware scripts
- `.env.example`, `docker/.env`, base, production, instance and edge Compose files
- Dockerfiles, backend, nginx and Mosquitto start scripts
- Backup CLI, data import, encryption, scheduler and backend configuration
- Health endpoints and master data initialization
- `README.md`, `docs/CLOUD.md`, relevant operating sections in `docs/DEVELOPMENT.md` and `docs/STATUS.md`

[Checked repository state](https://github.com/0x21co/autoflower.io/tree/main)

**Scope of checks:** source code comparison, syntax check of the Bash blocks, local resolution of the Compose configurations and an isolated flow proof of the cloud `--check` error in the first checked state with test dummies; its still faulty order in the new state was reconciled against the code; no server installation, no real data restore, no hardware test and no productive intervention.

---

## 13. Camera node on a Raspberry Pi

**The way from a fresh Raspberry Pi OS Lite to a sharp image in the
UI.** Fifteen minutes if nothing gets in the way.

> **This version is an interim solution, and that is stated here deliberately.** It requires
> SSH, a git checkout on the Pi and a token copied by hand. For a
> customer that is not a way: **WP-236** builds it. Until then this is the honest
> guide, and it ran through completely once on 2026-09-07.

### 13.1 What must be in place beforehand

* A Raspberry Pi (tested: Pi 4) with **Raspberry Pi OS Lite**, reachable via SSH.
* A **UVC webcam** on USB. Tested: Logitech BRIO, MJPG up to 4096×2160.
* A running system with a **grow**, reachable via HTTPS. HTTPS only: the node
  rejects `http://` (§24).
* On the Pi enough space for the queue (default 5 GiB, §11.3).

### 13.2 Create it in the UI: first, not afterwards

**The camera must exist before the Pi can deliver anything.** `Camera.node_id` is the
boundary at which the system decides whether this node may feed this camera (§16).
A Pi that sends beforehand gets `404` and keeps its captures.

Under **Setup → Cameras → Create edge camera**: node name, camera ID, grow, zone,
interval and optionally the quiet period at night. The response contains three things that you need right away:

* the **node token**: it is shown **exactly once** (ADR-0008). Afterwards only
  its hash exists. If lost: generate a new one.
* the finished **configuration block** for the Pi,
* the **camera ID** that you enter there.

### 13.3 Get the software onto the Pi

Until WP-236 the Pi needs a checkout of the repository:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone git@github.com:0x21co/autoflower.io.git ~/motherplant.io
cd ~/motherplant.io
git branch --set-upstream-to=origin/main main
```

**The `set-upstream-to` is not a finishing touch.** Without it every later `git pull` fails
with "There is no tracking information for the current branch": the `fetch` runs, the
merge does not, and the installer then silently builds the **old** state. On 2026-09-07
exactly that cost half an hour, because "Fertig" (done) looks like success.

Without a deploy key on the Pi, HTTPS also works:

```bash
git clone https://github.com/0x21co/autoflower.io.git ~/motherplant.io
```

Then install:

```bash
cd ~/motherplant.io && sudo edge/camera-node/scripts/install.sh
```

The script sets up system packages, the user `motherplant-edge`, the directories, the venv
and the systemd unit. **It never overwrites an existing configuration or an existing
token**; it is therefore also the update path (§25, see 13.7).

### 13.4 Setting up

The list that the installer prints at the end applies **only the first time**. On every
further run it is done and can be ignored.

```bash
# 1. Read the camera identifier: do not enter /dev/video0 (§8):
#    the kernel assigns the number anew on plugging in, the serial number does not change.
/opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --cameras

# 2. Fill in the configuration: insert the block from 13.2, plus camera.device_key
#    from step 1 and the resolution that the camera can really do:
sudo nano /etc/motherplant-camera-edge/config.yaml
v4l2-ctl -d /dev/video0 --list-formats-ext | grep -E "^\s*\[|Size:"

# 3. Store the token: it appears nowhere else, not even in config.yaml (§24).
#    The service does not start if the file is readable for the group or everyone:
sudo install -m 0600 -o motherplant-edge -g motherplant-edge /dev/stdin \
  /etc/motherplant-camera-edge/node-token

# 4. Check without capturing:
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge \
  --config /etc/motherplant-camera-edge/config.yaml --check

# 5. One image and one upload:
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge \
  --config /etc/motherplant-camera-edge/config.yaml --once

# 6. Continuous operation:
sudo systemctl start motherplant-camera-edge
```

**There is no command in the `PATH`.** The systemd unit calls the absolute path; `sudo
motherplant-camera-edge` fails with "command not found". And always `sudo -u
motherplant-edge`: files in the queue created as root belong to root afterwards, and
the service can no longer reach them.

After step 5 it must say `Warteschlange: 0 Aufnahmen offen` (queue: 0 captures pending). If it shows a number > 0,
the line above names the reason; the capture is not lost, it is waiting.

**7. Test the live view (WP-261, ADR-0030): part of the acceptance, not optional.** The
hourly capture from step 5 proves that the camera captures and uploads; it does
**not** prove that the live view works. Although both paths share the code
(`main.py::_durchgang`), the live view additionally depends on
`Camera.stream_requested_until`, which arrives only if someone opens `/camera` and clicks "Watch
live". On 2026-09-10 a Pi ran unnoticed for months with a version so old
that this part was completely missing from the installed code (`grep stream_requested_until
.../motherplant_edge/main.py` found nothing); the hourly images kept arriving
all the time, nobody noticed until the live view was needed.

So after step 6: open `/camera` in AutoFlower, click "Watch live", wait up to a
minute (ADR-0030), and then a new image should arrive every 3–5 s. If none comes,
first run this command on the Pi:

```bash
grep -c stream_requested_until \
  /opt/motherplant-camera-edge/venv/lib/python3*/site-packages/motherplant_edge/main.py
```

If it says `0`, the live view never arrived in the installed code; section
13.7 (updating) is missing or failed, regardless of how long the
hourly capture has been running.

**And, before checking any of this: are you really on the right device?**
`hostname` and `lsusb` first (is the expected camera in it, e.g. `046d:085e Logitech,
Inc. BRIO`?); a home network with several computers (hub, NUC, Pi) is easily mixed up
across SSH tabs, and the error messages of a wrong machine
("No video device visible" on a computer without a connected camera) look like
a software error but are not.

### 13.5 Focusing: the part that is overlooked

**The focus from `config.example.yaml` is almost certainly wrong.** It was measured on a different
setup, and `focus_absolute` depends on the distance between camera and canopy. A
copied starting value cost an evening on 2026-09-07.

**Turning on autofocus is not a solution**: on uniform foliage moved by air flow it finds no anchor,
and two images of different days would no longer be
comparable (§9.4). Fixed focus, correct value.

Since WP-233 this works **in the UI**: Setup → Cameras → *Adjust image*.
Save values, then *Request capture*; the node picks up both within a minute.

Whoever wants to narrow down the range first measures it on the Pi; with fixed exposure the
JPEG size is a usable sharpness measure:

```bash
sudo systemctl stop motherplant-camera-edge
mkdir -p /tmp/fokus && rm -f /tmp/fokus/*.jpg
for F in $(seq 0 20 240); do
  v4l2-ctl -d /dev/video0 --set-ctrl=focus_automatic_continuous=0,focus_absolute=$F
  sleep 1
  v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=MJPG \
    --stream-mmap=3 --stream-skip=20 --stream-count=1 --stream-to=/tmp/fokus/f$F.jpg
  printf 'focus %3d → %8d Byte\n' "$F" "$(stat -c%s /tmp/fokus/f$F.jpg)"
done
sudo systemctl start motherplant-camera-edge
```

**Start the service again afterwards, without fail.** If it stays stopped, the Pi captures nothing
any more, and the system still reports it as `online`, because the heartbeat is
a path of its own. In an SSH session this belongs in a script with
`trap '... systemctl start ...' EXIT`, otherwise a dropped connection leaves exactly
this state.

The sweep only serves to narrow it down. **The decision is made on the image**, not on the file size.

### 13.6 Check that the path really works

On the **system**, not on the Pi:

```bash
sudo grep -h "ingest/cameras" /var/log/nginx/access.log | tail -5
```

Expected: `POST …/images` with `201` and, since WP-233, `GET …/config` with `200` every
minute.

**The log of the backend container is not the reliable source here.** On 2026-09-07
it wrote nothing at all for hours while the system answered flawlessly:
`docker logs` was empty even though images were arriving. An empty backend log is not proof.

If the `…/config` call is missing, a version without WP-233 is running on the Pi:

```bash
ls /opt/motherplant-camera-edge/venv/lib/python3*/site-packages/motherplant_edge/fernkonfig.py
```

### 13.7 Updating

**Needs a way to GitHub that lasts beyond the one-time clone in 13.3.** A Pi cloned
via HTTPS without stored credentials can no longer run `git fetch` later
(`fatal: could not read Username`); found on 2026-09-10 on a Pi that
had not been updated for months, for exactly that reason. A **deploy key**
(read-only, one per Pi) fixes it permanently:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_motherplant_deploy -N "" -C "<pi-name>-deploy"
cat ~/.ssh/id_ed25519_motherplant_deploy.pub   # enter at GitHub: Settings → Deploy keys,
                                               # do NOT set "Allow write access"
```

Then store the public key under `github.com/<org>/motherplant.io` → **Settings →
Deploy keys → Add deploy key**, and switch the remote once to this
key:

```bash
git remote set-url origin git@github.com:<org>/motherplant.io.git
# or, if a host alias with its own IdentityFile is entered in ~/.ssh/config:
git remote set-url origin git@<alias>:<org>/motherplant.io.git
```

```bash
cd ~/motherplant.io
git status --short          # own changes? Clarify first, do not throw anything away.
git fetch origin main
git merge --ff-only origin/main
git log --oneline -1        # is the expected commit shown here?
sudo edge/camera-node/scripts/install.sh
```

**`--ff-only` is deliberate:** if there are own commits on the Pi, it aborts instead of
merging.

**And the line with `git log` is the actual point.** The installer does not name
its source and reports "Fertig" (done) even if it rolled out a year-old version.
Without this check an update that did nothing looks like a successful one,
the same trap as WP-229. That the installer has to say this itself is in WP-236.

### 13.8 When something is stuck

| Symptom | Cause |
|---|---|
| `command not found` with `sudo motherplant-camera-edge` | No command in the `PATH`; use the absolute path (13.4) |
| `Cannot open device /dev/video0` | Path with space/tab taken from `--list-devices`, or the service holds the camera; first `systemctl stop` |
| Camera "not found" although plugged in | `device_key` no longer matches; read again with `--cameras` |
| `401` on upload | Token wrong or not set |
| `403` on upload | The camera belongs to another node (§16) |
| `404` on upload | The camera ID does not exist in the system |
| Node "online" but no images | Service stopped; the heartbeat is a path of its own |
| Image blurry after a restart | Focus was only local and was not applied; maintain values in the UI (13.5) |

Journal of the service:

```bash
journalctl -u motherplant-camera-edge -n 50 --no-pager
```

### 13.9 What this path cannot do yet

* **No SSH-free entry.** Checkout, YAML and token by hand: WP-236.
* **The installer does not check its own source** (13.7).
* **The resolution can only be set in the file**, not in the UI: the system
  does not know which modes the camera supports: WP-234.
* **No remote update.** A delivered Pi never gets new software;
  the ESP32 has OTA for that, the Pi does not: WP-236.

## 14. Connecting AI agents (MCP)

Every instance has an **MCP server** at `/mcp` and, for client login, OAuth endpoints
at `/oauth/…`. Decisions and limits: [`adr/0037-mcp-server-je-instanz.md`](adr/0037-mcp-server-je-instanz.md),
[`adr/0038-agenten-zusammenarbeit.md`](adr/0038-agenten-zusammenarbeit.md); the overall picture:
[`AGENTEN_KONZEPT.md`](AGENTEN_KONZEPT.md). There is **no central** MCP server: whoever has several instances
adds several entries to their client.

MCP is included in every plan (Free and Pro). `MOTHERPLANT_MCP_ENABLED=false` in the `.env` switches off
`/mcp` and `/oauth/…`; the default is `true`.

### 14.1 Local or hosted: what works where

| | **Local (Form A, hub in your own network)** | **Hosted (Form B, public address with HTTPS)** |
|---|---|---|
| `/mcp` present | yes: `http://<hub>:8000/mcp` (backend port, by default only on `127.0.0.1`) | yes: `https://<name>/mcp` via the instance's nginx |
| Connection with a fixed token (Claude Desktop via `mcp-remote`, Claude Code) | yes, on the home network, via SSH tunnel or an exposed port | yes |
| **OAuth, connector dialog, ChatGPT** | **only with a publicly reachable HTTPS address** (own domain, reverse proxy or tunnel); a hub without one cannot do this | yes |
| Switching devices via the agent | yes, via the same path as the UI (safety policy and gateway apply) | **no**: Form B has no switching path (ADR-0025) |
| Safety limits, autonomy level | locked for agents, only as a proposal | the same |

**Prerequisite on every instance:** a user account. With `MOTHERPLANT_REQUIRE_AUTH=false` there is no
login requirement, but MCP always demands a token anyway. Then you log in once via the API and create
the token:

```bash
curl -c jar -X POST http://<hub>:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"name":"<benutzer>","password":"<passwort>"}'
curl -b jar -X POST http://<hub>:8000/api/v1/auth/tokens -H 'Content-Type: application/json' \
  -d '{"name":"claude","scope":"read"}'
```

### 14.2 Logging in: OAuth (recommended where reachable) or fixed token

**OAuth (connector dialog in Claude Desktop, ChatGPT Developer Mode):** enter
`https://<name>/mcp` as the server address. The client opens the login page of the instance; there you log in with your
normal AutoFlower access and choose the scope (`read only` is preselected). The access is valid for one hour and
is renewed by the client itself; revocation is done under Settings → System → Agent access.

**Fixed token:** Settings → System → **Agent access (MCP)**, create a token (shown only once),
enter it in the client as `Authorization: Bearer afl_…`. Example Claude Code:

```bash
claude mcp add --transport http autoflower https://<name>/mcp --header "Authorization: Bearer afl_…"
```

Claude Desktop via the configuration file (bridge `mcp-remote`, needs Node.js):

```json
"autoflower": {
  "command": "npx",
  "args": ["-y", "mcp-remote", "https://<name>/mcp", "--header", "Authorization: Bearer afl_…"]
}
```

### 14.3 What the agent gets

- **Task tools:** `grow_status`, `grow_report`, `grow_history`, `grow_diagnose`, `setup_checklist`,
  `propose_change`. Status and report deliver on request (`format: "markdown"`) a ready-to-read report; every
  result additionally contains the structured data.
- **Playbooks** (German and English): `rules`, `status`, `history`, `diagnose`, `setup`, as MCP prompt, MCP resource
  and via the tool `playbook_get` (to our knowledge ChatGPT uses only tools).
- **General tools** for everything else: `api_search`, `api_describe`, `api_read`, `api_write` (with mandatory reason).
  The list of endpoints comes at runtime from the OpenAPI schema of the instance.

The permissions are those of the **owner's role**; the scope of the token can only restrict them.

### 14.4 What an agent may never do

Regardless of role and scope: change safety limits and autonomy level (also via AI mode and
operating mode), manage users, passwords and tokens, restore backups, upload or flash firmware
(`AGENT_BLOCKED` in `backend/api/auth_guard.py`). Instead it creates a **proposal** with `propose_change`:
it has no effect until an `admin` approves it under Settings → System → **Proposals from agents**.
The fail-safe call remains allowed.

**Traceable:** every change via `api_write` appears in the audit log as actor `agent` / `mcp:<token name>`, with the
agent's reason and the body (fields containing `pass`, `token`, `secret`, `key` redacted); every approval of a
proposal as an entry of the approving user.

**Prompt injection:** notes, names and alarm texts from the system end up in the agent's context. That is why
`read only` is the default, and the client should let `api_write` be confirmed (`destructiveHint`).

### 14.5 Cloud proxy

The nginx templates (`docker/proxy/`, `docker/nginx/`) pass exactly `/mcp`, `/oauth/authorize|token|register` and
`/.well-known/oauth-protected-resource|authorization-server` directly to the backend (without buffering, with the rate limits
of the respective `server` block). On a host nginx (as with `seed.autoflower.io`) the same block is in
`/etc/nginx/sites-available/<name>`; after entering it run `nginx -t` and `systemctl reload nginx`.
