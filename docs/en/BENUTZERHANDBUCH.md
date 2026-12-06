# AutoFlower: User Manual

This manual is aimed at the **operator of the system**, not at developers. It assumes no
knowledge of the program code, only the willingness to type a few commands into a
terminal. Technical terms (Docker, MQTT, TLS, broker …) are briefly explained when they
first appear.

Whoever wants to work on the code instead will find the developer documentation in
[`docs/DEVELOPMENT.md`](../DEVELOPMENT.md) (German) and the architecture decisions in
[`adr/`](adr/).

**Structure of this manual:**

- **Part A: Installation and commissioning:** everything from "nothing installed yet" to
  "runs permanently and is secured", step by step.
- **Part B: UI reference:** every page of the web UI individually, with every field,
  every button and every error message explained.

**Straight to the guide:** [Rename, delete a grow and keep using the sensors](#grows-loeschen).

> Note on UI labels: the UI is available in German and English. Where this manual quotes a
> German label (for example "Einrichtung" or "Mehr → System"), the English UI label is given
> in the manual where it is known; the page paths (`/setup`, `/charts`, …) are identical.

---

# Part A: Installation and commissioning

## A.0 Two forms, and which one you have

AutoFlower exists in **two forms**. Which one you have decides what the system
can do, and the difference is larger than a feature list.

|  | **You have a hub** | **You have only sensors** |
|---|---|---|
| Where the software runs | at your place, on a small computer | on our server |
| Without internet | **keeps running completely** | nothing |
| Switching devices (light, exhaust, pump) | **yes** | **no** |
| Camera | yes | **not yet** |
| What you have to set up | set up the computer once (Part A) | nothing; you just log in |

**If you have no hub, the system switches nothing.** That is not a setting that can
be flipped, and not a function that will come later: you will not find a button for it in the UI.
The reason is safety, and it can be said in one sentence:
**the decision to switch off a pump must not run over a line that can
fail, least of all while the pump is running.** That is why it sits where the
pump hangs.

What the system without a hub does do: measure, record, detect correlations, warn
and **make suggestions**. It tells you that watering should happen. Watering you have to do
yourself.

**The rest of Part A applies to the first form.** If you have only sensors, skip
it: you get an address and an account, and there is nothing to install.

## A.1 What AutoFlower is

AutoFlower is a **Grow Operating System**: software that brings together the sensors (temperature,
humidity, CO₂ …) and devices (exhaust, light, irrigation …) of a system,
stores measurements permanently, detects correlations, makes suggestions and, if you
allow it, counteracts on its own within fixed safety limits. Every automatic
action is logged with a reason.

The most important property for operation at home: **Local First.** The core function runs
completely on your own computer in your own network, without internet and without cloud obligation.
If the internet connection fails, the system keeps running unchanged.

## A.2 Prerequisites

**Hardware**

- A computer that can run permanently: your own PC, a NUC, or a
  **Raspberry Pi 4/5** (the reference hardware named by the project). Both 64-bit PC processors
  and the ARM processors of the Raspberry Pi are supported.
- For a real sensor/actuator node (later, section A.7): an **ESP32** microcontroller,
  optionally a DHT22 temperature/humidity sensor and actuators (relays, PWM or 0–10 V outputs
  for fans, light, pumps).
- Sufficient free storage. Camera images grow quickly: with regular interval captures
  several gigabytes accumulate per grow run, plus the backups.

**Software**

- **Docker** (with Docker Compose). This is the **only** requirement on the computer;
  the application itself runs entirely in isolated "containers", so you do not need to install
  Python, Node.js or a database yourself.
- A terminal to type commands.
- Optionally `git` to download the project (alternatively: download as a ZIP file).
- Optionally `curl` to talk to the programming interface (API) directly later; handy
  for a few setup steps, but not mandatory, since almost everything also works via the
  web UI.

**Network**

- The hub computer, all sensor nodes and the devices from which you open the UI
  (laptop, phone, tablet) should be on the same **home network** (WiFi/LAN).
- By default the message broker for sensors (MQTT broker, see
  A.6.2) is open to any device reachable on the same network; acceptable for a pure home network,
  not for a network with foreign or untrusted devices.

## A.3 Download and prepare

```bash
git clone git@github.com:0x21co/autoflower.io.git
cd AutoFlower
```

The directory is called like the repository, so `AutoFlower`, not like the
project name in older notes. Whoever clones via HTTPS instead of SSH uses
`https://github.com/0x21co/autoflower.io.git`; the directory is called the same in both cases.

(Alternatively: download as a ZIP file and unpack.)

Copy the configuration template; this is the file in which all your own
settings will live later:

```bash
cp .env.example .env
```

This `.env` file will later also contain passwords and therefore deliberately stays **only on your
own computer**; it must not be uploaded or shared anywhere.

## A.4 First start

From the main directory of the downloaded project:

```bash
docker compose -f docker/docker-compose.yml up
```

This downloads or builds all required components (database, message broker, backend,
UI) and starts them. Without any further setting the system immediately runs in
**simulation mode**: no real hardware is needed, a built-in physical
model generates plausible measurements itself. That is the simplest way to look at the UI
first without real sensors.

For permanent operation in the background (without an open terminal):

```bash
docker compose -f docker/docker-compose.yml up -d
```

**Recommended changes in the `.env` even before the first "real" start:**

- `POSTGRES_PASSWORD=change-me` → replace with your own password.
- `MOTHERPLANT_TIMEZONE=UTC` → set to your own time zone, e.g. `Europe/Berlin`. This is
  important because light schedules and time-controlled rules mean **local time**; left at UTC,
  a light schedule would run two hours wrong in central European summer.

Everything else (MQTT password, encryption, login, backup target, AI connection) is unimportant for the
first start and is covered in the following sections.

**Set up the database** (in a second terminal while the stack is running):

```bash
docker compose -f docker/docker-compose.yml exec backend python -m core.seed
```

The backend container creates the **schema** itself at startup (`alembic upgrade head` in the
entry point, ADR-0023). Only the master data comes by hand; it is content, not schema.

The first command sets up the database schema or brings it up to date;
that is **not an optional step**. Without it the backend does start, but every call
that needs the database fails with a clear error message that points to exactly this
command. The second command creates the bundled sensor types (temperature, humidity,
CO₂ …); it can be run several times without risk, without creating duplicates.

## A.5 First call of the UI

| Address | Content |
|---|---|
| http://localhost:3000 | Web UI |
| http://localhost:3000/setup | Settings page (see Part B) |
| http://localhost:8000/health | System state (raw data) |
| http://localhost:8000/docs | Interactive API documentation |

If you call `localhost:3000` on another device on the same network (phone, tablet), replace
`localhost` with the network address of the hub computer, e.g. `http://192.168.1.50:3000`.

**If the UI appears via the network address but reacts to nothing**
(buttons stay grayed out although fields are filled in; nothing reloads): then the
development server does not deliver its JavaScript files to this address. Common private
network ranges (`192.168.x.x`, `10.x.x.x`, `172.16–31.x.x`) and names ending in `.local` are
preset and work without doing anything. If the system is called under a different address,
such as a fixed hostname from your own DNS, it belongs in the `.env`:

```bash
MOTHERPLANT_DEV_ORIGINS=hub.meine-domain.example
```

Afterwards `docker compose -f docker/docker-compose.yml up -d --force-recreate frontend`. The
corresponding message is in the container's log
(`docker compose -f docker/docker-compose.yml logs frontend`) and begins with
"Blocked cross-origin request"; nothing of it is visible in the UI itself.

**On the very first call there is no grow yet.** That is normal; setup
is done via the page `/setup` (described in detail in Part B): there a grow,
sensors, devices and safety limits are created.

**Important to know for first contact:** a newly created grow is at
**autonomy level 0 (monitoring only)**. That means nothing is switched automatically,
even if rules exist. So if no device reacts at first, that is not an error
but intended: the level must be deliberately raised on the settings page (details in
Part B, section "Autonomy level", and the level table in A.9).

To see the UI with sample data right away (e.g. to test the history chart with real
curves), a simulation scenario can be loaded:

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off --ingest
```

Then in the history (`/charts`) choose the time range "entire grow".

## A.6 Securing the system

Basic attitude of the project: **all protection mechanisms are off by default.** The
reason: a forced login or encryption that makes a fresh installation
unusable ends in practice with a password on a note next to the grow
tent. `GET /health` honestly shows at any time what is currently active and what is not; the
most dangerous state is not an open system but one that you wrongly believe to be
closed.

**Recommendation for a pure home user** (system only on your own trusted
home network, no foreign people or devices on the same network):

- **Enable login** as soon as more than one person has access, or as soon as the system is
  important enough that an accidental misoperation hurts (section A.6.1).
- **Set an MQTT password**: little effort, sensible basic protection (section A.6.2).
- **TLS (encryption)** can be dispensed with for most pure home users. The effort
  (own certificate authority, distribution to all devices) is worthwhile mainly if the
  network also contains foreign or untrusted devices (section A.6.3).

### A.6.1 Login/user management

Create the first user (this works without prior login and automatically makes this user
the **owner**, the highest role):

```bash
curl -X POST localhost:8000/api/v1/auth/users \
  -H 'content-type: application/json' \
  -d '{"name": "thomas", "password": "ein-langes-passwort"}'
```

This can also be done directly via the UI, but only **once login is enabled**
(`MOTHERPLANT_REQUIRE_AUTH=true`, see below): only then does the start page
automatically show the login form with the heading "Create first account" (see Part B,
section "Login form"). By default (login **off**, see A.6) this form does
**not** appear; the UI is then usable without login, and a first user can
only be created via the `curl` command above or later via `/setup`.

Enforce the login requirement permanently, in the `.env`:

```bash
MOTHERPLANT_REQUIRE_AUTH=true
```

Then restart (`docker compose -f docker/docker-compose.yml up -d --force-recreate backend`).
Without this setting the login stays **optional**: the UI also works without
login, but a created user can log in voluntarily.

Roles, from the lowest to the highest right:

| Role | May |
|---|---|
| `viewer` | view only |
| `operator` | additionally switch devices, record costs/notes |
| `admin` | additionally set up grows/sensors/devices |
| `owner` | additionally create and manage further users |

Further users are created via the UI under `/setup`, tab **System**, card
"Users" (visible only to owners); see Part B.

### A.6.2 Set an MQTT password (recommended basic step)

In the `.env`:

```bash
MQTT_USERNAME=motherplant
MQTT_PASSWORD=ein-langes-passwort
```

Restart:

```bash
docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt backend
```

As soon as a password is set, the broker (the message broker between
sensors/devices and the hub) requires credentials and rejects anonymous connections. To check:

```bash
# Without credentials: should be rejected with "Connection Refused"
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_sub -h localhost -t 'test/#' -C 1 -W 3

# With credentials: should work
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -u motherplant -P ein-langes-passwort -t test/x -m hallo
```

Important: without additional encryption (TLS, see A.6.3) these credentials travel in
plain text over the network; better than no password, but no protection against someone who is actively
reading along on the same network.

### A.6.3 TLS (encryption), optional

TLS encrypts the network connection so that nobody on the network can read along or
tamper with data. AutoFlower generates a small certificate authority of its own for this: once
distributed, every device afterwards automatically accepts every future certificate of the system.

1. **Generate certificates.** With a fixed address or your own name on the network, pass them
   along right away:
   ```bash
   HOSTS="growbox.local,192.168.1.50" scripts/certs.sh
   ```
   The result is in `certs/` (stays local, is never transferred to the repository):
   `ca.crt` (onto nodes and into the certificate store of browsers), `ca.key` (secret, stays
   on the hub), `server.crt`/`server.key` (for the broker).
2. **Distribute `certs/ca.crt`** to every ESP32 node (section A.7) and into the
   certificate store of every computer/browser you want to access from. **Only then
   continue**, otherwise nodes "fall silent" after the switch, which looks like a defect
   but is not one.
3. **Restart the broker:**
   ```bash
   docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt
   ```
   Check:
   ```bash
   docker compose -f docker/docker-compose.yml exec mqtt \
     mosquitto_pub -h localhost -p 8883 --cafile /mosquitto/tls/ca.crt -t test/tls -m hallo
   ```
4. **Switch the hub to TLS** (in the `.env`: `MQTT_TLS=1`, then restart):
   ```bash
   docker compose -f docker/docker-compose.yml up -d --force-recreate backend
   ```
   Afterwards `GET /health` shows the addition "· TLS" for the MQTT component.

**TLS for the web UI as well** (optional, as an optionally enabled Compose profile that does
not start by default):

```bash
docker compose -f docker/docker-compose.yml --profile tls up -d proxy
```

Afterwards call it via `https://<address>` (port release `PROXY_TLS_PORT`, default 443). The
browser warns as long as `certs/ca.crt` is not entered in its certificate store.

## A.7 Commissioning a physical ESP32 node

A "node" is an ESP32 microcontroller with the supplied firmware that reads
sensors and switches devices (fans, light, pumps).

**There are two ways, and for the normal case it is the first.**

| | Who | What is needed |
|---|---|---|
| **A.7 (this section)** | anyone who wants to connect a node | a USB cable |
| **A.7b** | whoever changes the firmware themselves | repository, Docker, command line |

### The short way: via the UI

1. **Plug in the node.** USB cable from the node to the computer on which this system runs.
   Not to the computer you are sitting at, if those are two different ones.
2. **Open the UI**, page **Firmware**, area **"Set up a new node"**.
3. **Choose the device.** The node appears there with its chip and its MAC address. If only
   one is attached, it is already selected. If nothing is there: **"Search again"**. If it stays empty,
   the hint below says what the cause is, almost always a charge-only cable without
   data wires.
4. **Write the firmware.** The matching version is preselected; only what belongs to
   this device is offered. The bar shows progress. It takes about a minute;
   **do not unplug the cable during this time.**
5. **Describe what kind of node this is:** identifier, name, WiFi, the address of this
   system on the network, and which sensors are attached. Then **"Set up"**.
6. **Wait until it reports in.** Only then does it say "The node has reported to the system.
   The cable can come off." Until then it may stay plugged in.

**Afterwards never touch the cable again.** Name, zone, sensors and target values are set later in the
UI, updates run over WiFi.

**Three things that can go wrong, and what they mean:**

- **"2.4 GHz only."** An ESP32 does not see a pure 5 GHz network. If your router runs both
  bands under the same name, that is usually enough; otherwise the name of the
  2.4 GHz network is needed.
- **The address of this system on the network** is the IP address of the computer it runs on,
  the way a device on the WiFi reaches it (e.g. `192.168.1.50`). It cannot be
  guessed: with a wrong address the node looks correctly set up and never
  reports in.
- **The humidity sensor belongs on a connector between GPIO 32 and 39.** On others
  it measures at the desk and falls silent in operation. The node therefore rejects them instead of
  accepting them.

**Bonus while the cable is plugged in:** if a substrate moisture sensor is switched on, its raw values
show in the window, and two buttons ("In air", "In water") calibrate it.
Before, that needed a console and a new firmware build.

### Connecting a scale (load cell)

The usual kits consist of **four 50 kg cells and an HX711 module**. Two things
are important here, and both cost time if you only learn them afterwards:
**The four cells belong together.** They are half bridges; individually none of them is measurable.
Only all four together make a scale, then up to about 200 kg. If you connect a single one,
the node shows a stop value and tells you so:
"are all four half bridges wired into one full bridge?"

**Cable colors are deliberately not listed here.** They differ between suppliers, and
a table that is wrong for your delivery does more harm than none. If the kit includes
a small combiner board, use its labeling; it applies to exactly these cells.

**The connection at the node:** two lines from the HX711 to the ESP32, "DOUT" and "SCK". In the
wizard you enter both pin numbers; 32 and 26 are suggested, the two
contacts on the Grove connector of the M5Stack Atom Lite. **SCK must be a pin that can
output**; 34 to 39 cannot, and the node rejects them.

**Check before you calibrate.** While the cable is plugged in, the raw values run along in the window.
Three things must hold: the value is not at the stop, it is steady, and it
**changes clearly when you press on the cells**. If one does not hold, a wire is
swapped; continuing would be wasted time.

**Calibrate** then with two buttons: **"Tare empty"** with the scale empty, then an
object of known weight on it, enter the weight and **"Weight is on"**.
Until both are done, the node reports **nothing**; a number in kilograms looks plausible
even if it is not.

**What is not stated here, deliberately:** how you plug in the sensor. Which pins your
board has is stated by the manufacturer, and a wrongly plugged cable shows up in the measurements
that run along in the same window, not in a picture in this guide.

---

## A.7b The developer path: building the firmware yourself

**Only needed if you change the firmware.** Whoever commissions a purchased node
does not need this section; A.7 is enough.

Building runs completely in Docker; nothing additional has to be installed on your own computer.

**The two header files below are now only a preset.** What the node actually
uses is in its own flash (NVS). If you like you can skip A.7b.1 to A.7b.3:
the firmware also builds without the two files, and the same image then fits on every
node.

### A.7b.1 Prepare configuration files (optional)

```bash
cd firmware/esp32
cp include/secrets.h.example include/secrets.h
cp include/node_config.h.example include/node_config.h
```

Both copies subsequently contain credentials or wiring information and are
never transferred to the repository.

### A.7b.2 Fill in `secrets.h`: WiFi and broker credentials

| Entry | Meaning / origin |
|---|---|
| `GM_WIFI_SSID` | Name of the WiFi network |
| `GM_WIFI_PASSWORD` | WiFi password |
| `GM_MQTT_HOST` | Network address of the hub computer, e.g. `192.168.1.50` |
| `GM_MQTT_PORT_PLAIN` | Default `1883` |
| `GM_MQTT_PORT_TLS` | Default `8883` |
| `GM_MQTT_USE_TLS` | `0` or `1`, depending on whether A.6.3 (TLS) is set up |
| `GM_MQTT_USERNAME` / `GM_MQTT_PASSWORD` | the same values as in the hub `.env` (A.6.2) |
| `GM_MQTT_CA_CERT` | TLS only: insert the content of `certs/ca.crt` here |

### A.7b.3 Fill in `node_config.h`: wiring and identifiers

| Entry | Meaning / origin |
|---|---|
| `GM_FIRMWARE_PUBLIC_KEY_HEX` | public firmware signing key (see A.9, firmware update): the value `public_key_hex` from `curl localhost:8000/api/v1/firmware/signing-key`, unchanged in quotation marks. **It differs per installation**; without it the node accepts no firmware update |
| `GM_GROW_ID` | three-digit grow number as shown in the backend (e.g. `"001"`) |
| `GM_NODE_ID` | freely selectable, unique name of this node, e.g. `"node-zelt-a"` |
| `GM_FAILSAFE_TIMEOUT_S` | seconds without connection to the hub before the node runs a safety fallback profile on its own (default 60) |
| `GM_FALLBACK_LIGHT_ON_S` / `GM_FALLBACK_LIGHT_OFF_S` | emergency light schedule for this case |
| `GM_LOCAL_UTC_OFFSET_S` | fixed UTC offset of local time |
| `GM_DHT_PIN` | GPIO pin of the temperature/humidity sensor |
| `GM_SENSOR_SOURCE` | zone/name under which measurements are published (e.g. `"canopy"`) |
| `GM_MEASUREMENT_INTERVAL_MS` / `GM_STATUS_INTERVAL_MS` | interval for measurements and status message |
| `GM_DEFAULT_ACTUATORS(X)` | list of actuator channels: every `device_id` **must** match exactly the device ID created later in the backend, otherwise the switching commands go nowhere. The list may be omitted; a pure sensor node has no actuators |

### A.7b.4 Building (Docker, no local tool needed)

```bash
cd firmware/esp32
docker run --rm -v "$(pwd)":/fw -v gm_pio_cache:/root/.platformio -w /fw python:3.12-slim \
  bash -c "pip install -q platformio && pio run -e esp32dev"
```

The first run downloads tools and libraries (about 5 minutes), later runs are
faster. The finished firmware package is then in
`firmware/esp32/.pio/build/esp32dev/firmware.bin`. The actual transfer to the ESP32
via USB cable is done with the usual PlatformIO or `esptool` procedure with the
device connected.

### A.7b.5 Setting up the node by hand on the cable

**Since WP-166c this also works via the UI** (A.7); this section describes the
manual way, for the case that no UI is at hand.

The node is set up over the same USB cable over which it was flashed. Open the serial
console (115200 baud, e.g. `pio device monitor`) and send `HELP`; the node
answers with an overview of commands. Each of its answers begins with `cfg> `.

```
SET node.id node-zelt-a
SET node.grow 001
SET node.source canopy
SET wifi.ssid Name des WLAN
SET wifi.password das WLAN-Passwort
SET mqtt.host 192.168.1.50
SET mqtt.user motherplant
SET mqtt.password das Broker-Passwort
SET ota.public_key <public_key_hex aus A.9>
CHECK
SAVE
REBOOT
```

(Placeholders: "Name des WLAN" = name of the WiFi, "das WLAN-Passwort" = the WiFi password, "das Broker-Passwort" = the broker password, "aus A.9" = from A.9.)

`LIST` shows all settings, `CHECK` says what is still missing, `SAVE` writes them into the
node, `REBOOT` applies them. `ERASE` resets the node to its delivery state.

**The node itself says at startup what it is missing.** Right after power-on it names
its MAC address, its settings and every gap as `fehlt : …` (missing). A node without
settings still starts; a silent node could not be told apart from a defective one.

**Passwords do not come back.** `GET wifi.password` answers `<gesetzt>` (set) or `<leer>` (empty);
that way you can check that something arrived without the password travelling
back over the cable.

### A.7b.6 Letting the backend recognize the node

A node is **not created manually**; as soon as it reports to the broker once, it appears
automatically:

```bash
curl localhost:8000/api/v1/nodes
```

Afterwards create sensors and devices on the settings page (`/setup`, Part B), using
exactly this node and the same device IDs as in `kActuatorChannels[]`.

## A.8 Setting up backups

Backups are **active by default**: for a system that nobody supervises, a
backup that first has to be switched on would be practically no backup. Important settings:

```bash
MOTHERPLANT_BACKUP_ENABLED=true      # default: on
MOTHERPLANT_BACKUP_DIR=/backups      # target directory; a NAS can be mounted here
MOTHERPLANT_BACKUP_INTERVAL_H=24
MOTHERPLANT_BACKUP_KEEP=7
MOTHERPLANT_BACKUP_MIN_FREE_GB=2
```

A backup always comprises **both**: the database (measurements, configuration, log) and
the camera images; never only one of the two.

**Manual backup with restore test** (recommended, to make sure a backup
really works in an emergency):

```bash
scripts/backup.sh                        # write, check, trial restore
scripts/backup.sh --no-verify            # write only, without test (faster)
BACKUP_DIR=/mnt/nas scripts/backup.sh    # e.g. back up directly onto a NAS
```

The state of the last backup can be checked at any time via `GET /health`; if it is older
than twice the configured interval, the system reports itself as
impaired.

**Encrypt the backup** (recommended as soon as a backup reaches a target outside your own house;
backups contain, among other things, password hashes). Choose exactly **one** of the two
following variants:

```bash
# A) Public key: the private key is deliberately NOT on the system
MOTHERPLANT_BACKUP_GPG_RECIPIENT=backup@example.com

# B) Passphrase: the system can fully check its own backups itself
MOTHERPLANT_BACKUP_GPG_PASSPHRASE=ein-langes-passwort
```

**Remote target (e.g. with a cloud storage provider), optional:**

```bash
MOTHERPLANT_BACKUP_S3_BUCKET=meine-backups
MOTHERPLANT_BACKUP_S3_ACCESS_KEY=...
MOTHERPLANT_BACKUP_S3_SECRET_KEY=...
MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB=20
```

Only **encrypted** backups are uploaded there; there is no exception switch for that.
A cost cap per month is mandatory as soon as a target is set,
so that no surprising bill arises.

**Restoring in an emergency:**

```bash
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py restore --target /backups/<zeitstempel>
# After checking the output, really run it:
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py restore --target /backups/<zeitstempel> --force
```

A restore is a step back in time; everything that arose afterwards is lost in the process.

## A.9 Ongoing operation: recurring tasks

**Apply a platform update** (take over a new code state):

```bash
git pull
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

**The migration is no longer a separate step** (ADR-0023): the backend container brings the
schema to the state of the code at startup. It stood here until 2026-09-02 as a
mandatory line, and was forgotten three times, with the same result: the hub did not come up
and answered every request with 500. Whoever wants a backup before it does it **before** the
`up -d` (A.8).

The last command is again **not an optional step**. (Historical note: database migrations used to never
run automatically at startup, deliberately, so that the database schema never changes unobserved; since ADR-0023 the
startup does it, see above.)

**Rolling back if an update causes problems:**

```bash
docker compose -f docker/docker-compose.yml exec backend alembic downgrade <vorherige-revision>
git checkout <vorheriger-commit>
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

Caution: a downgrade discards data that arose under the newer state.

**Roll out a firmware update to a node**: generate a signing key pair once:

```bash
scripts/firmware_key.sh
```

Then register a new firmware package (it is signed automatically) and send it to a
specific node:

```bash
curl -X POST localhost:8000/api/v1/firmware/releases \
  -F target=esp32 -F version=1.5.0 \
  -F file=@firmware/esp32/.pio/build/esp32dev/firmware.bin

curl -X POST localhost:8000/api/v1/nodes/<node-id>/ota \
  -H 'Content-Type: application/json' \
  -d '{"release_id":"<id>","grow":"001","base_url":"http://<hub-adresse>:8000"}'
```

The node verifies the digital signature of the firmware **before** it downloads even one byte of the file;
a wrong or manipulated source delivers at most discarded data, never
an unnoticed accepted forgery. If an update fails along the way (wrong signature,
aborted transfer, wrong checksum), the previously running firmware remains untouched.

**Both are more convenient via the UI:** under `/firmware` (Part B, B.15) the
package can be uploaded and then rolled out per node with a button; release, grow and hub address
are preselected or suggested there. The commands above are the equivalent path for
scripts and automation.

**What the UI cannot do either: the very first flash.** A new node has no
firmware yet, no WiFi and no connection to the broker, so it cannot receive the update command at all.
First contact always runs via USB (section A.7), and never again afterwards.

**Check the system state regularly:**

```bash
curl localhost:8000/health
```

Shows, among other things: age of the last backup, whether login/node tokens/TLS are active, the
connection status to the broker, the number of MQTT messages that cannot be assigned (a hint of
a misconfigured node), and whether camera video export is technically available.

**Maintaining sensors/devices:** to take out of service temporarily or permanently, always
use **Decommission** first instead of deleting; the entire previous history
is retained, the object just delivers no new values or is no longer actuated
(see Part B, section "Settings").

**Autonomy levels as a reminder:**

| Level | Name | Behavior |
|---|---|---|
| 0 | Monitoring | measure and store only, switch nothing |
| 1 | Insights | the system describes detected patterns |
| 2 | Recommendations | suggestions to accept/reject, implemented by hand |
| 3 | Approval automation | suggestions with a button "Approve & execute" |
| 4 | Guarded Autopilot | the system switches itself, but only within ranges explicitly permitted per device |
| 5 | Full Autopilot | the system controls itself; you only set goals and limits |

## A.10 All configuration variables at a glance

All values go into your own `.env` file. Values not listed have a sensible
built-in default and do not have to be set.

### Operation, time, language

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_MODE` | `SIMULATION` | `SIMULATION` (no hardware needed), `LOCAL` (real operation, no internet obligation), `LOCAL_CLOUD` (additionally remote access/push) | After setting up a real node, `LOCAL` |
| `MOTHERPLANT_TIMEZONE` | `UTC` | Time zone for light schedules/time rules (local time); timestamps are always UTC | Your own time zone, e.g. `Europe/Berlin` |
| `MOTHERPLANT_LOG_LEVEL` | `INFO` | Log detail level | Keep default |

### Network

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `BACKEND_PORT` | `8000` | Port of the programming interface | Default, unless port conflict |
| `FRONTEND_PORT` | `3000` | Port of the web UI | Default, unless port conflict |
| `MOTHERPLANT_CORS_ORIGINS` | `http://localhost:3000` | permitted address from which the browser may access | Adapt if the UI is called via a different address |

### Database

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `POSTGRES_USER` | `motherplant` | Database user name | Keep default |
| `POSTGRES_PASSWORD` | `change-me` | Database password | **Be sure to set your own password** |
| `POSTGRES_PORT` | `5432` | Port | Default, unless port conflict |

### MQTT (message broker for sensors/actuators)

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_MQTT_ENABLED` | `true` | Connection can be switched on/off | Leave on, unless devices exist only via other paths |
| `MQTT_PORT` | `1883` | unencrypted port | Default |
| `MQTT_TLS_PORT` | `8883` | encrypted port | Default |
| `MQTT_USERNAME` | `motherplant` | Broker user name | Keep default |
| `MQTT_PASSWORD` | empty | Broker password; empty = open to anyone on the network | Set as soon as other devices are on the network (A.6.2) |
| `MQTT_TLS` | off | switches the hub to the TLS port | Only after certificate distribution is complete (A.6.3) |

### Access and security

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_REQUIRE_NODE_TOKEN` | `false` | Mandatory access token for sensor data via HTTP | `true` if the network also contains foreign devices |
| `MOTHERPLANT_REQUIRE_AUTH` | `false` | Login required for the entire system | `true` as soon as several people have access |
| `MOTHERPLANT_SESSION_COOKIE_SECURE` | `false` | Send the session cookie only over an encrypted connection | `true` as soon as TLS is active for the UI |

### Images and camera

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_IMAGE_RETENTION_DAYS` | `0` | Retention period for interval images in days; `0` = never delete automatically | Default, unless storage gets tight |
| `MOTHERPLANT_MAX_IMAGE_MB` | `10` | maximum image size | Keep default |

### Backup

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_BACKUP_ENABLED` | `true` | automatic backup | Leave on |
| `MOTHERPLANT_BACKUP_DIR` | `/backups` | Target directory; a NAS can be mounted here | Point to external disk/NAS if available |
| `MOTHERPLANT_BACKUP_INTERVAL_H` | `24` | Backup interval in hours | Keep default |
| `MOTHERPLANT_BACKUP_KEEP` | `7` | Number of backups kept | Default or higher, with enough storage |
| `MOTHERPLANT_BACKUP_GPG_RECIPIENT` / `_GPG_PASSPHRASE` | empty | Encrypt backup (set only one of the two) | Set as soon as a backup leaves the house |
| `MOTHERPLANT_BACKUP_S3_BUCKET` etc. | empty | remote backup target | Only if needed, requires encryption and cost cap |

### Home Assistant (optional)

| Variable | Default | Meaning | Recommendation |
|---|---|---|---|
| `MOTHERPLANT_HOME_ASSISTANT_ENABLED` | `false` | automatically mirrors sensors/devices to Home Assistant | Enable only if Home Assistant is used |

---

## A.11 What is essential, what is a bonus?

The system can be run with very little hardware or with a lot; this
overview separates what is really needed for a safe, working grow result
from what makes operation more convenient or delivers additional insights
but changes little about the actual result. The classification follows two sources: what the
software itself treats as "core" versus "optional" (`docs/SPEC.md` §7), and what stops working in practice
without the respective component.

### Essential sensors

Without these two values **in the same zone** the dashboard stays largely empty; the
system says so itself, literally: "Needs temperature and humidity in the same
zone."

- **Air temperature**: basis of every safety limit, every target-range evaluation
  and the climate stability.
- **Relative humidity**: together with temperature the basis for VPD
  (vapor pressure deficit), the central derived metric of this system. Without
  humidity there is no VPD, no climate stability, no sensible control.

With only these two sensors the complete basic control loop already works
(measurement → metric → rule → safety check → device → log) for temperature
and humidity.

### Essential actuators

- **Exhaust**: the most important lever against excessive temperature/humidity.
- **Circulation**: prevents cold/warm air pockets and thus local
  mold; without it a single temperature/humidity sensor can be unnoticed
  unrepresentative for the rest of the zone.
- **Light with a fixed schedule**: the photoperiod determines the growth phase
  (vegetative vs. flowering) and is therefore not a convenience function but a
  basic prerequisite for a result according to plan.

### Essential software functions

- **Set safety limits** (`/setup`, tab **Safety**, card
  "Safety limits"). A grow without
  set limits runs, according to the system itself, "unprotected"; this is the
  only settings page whose absence the dashboard answers with a warning.
- **Create zones and phases.** Without a phase there are no target ranges and no
  climate stability; the number then simply is not there: not wrong, but not
  helpful either.
- **Node/device assignment**, so that measurements and switching commands arrive at all.

### Optional sensors ("bonus")

From `docs/SPEC.md` §7, each with the practical benefit it additionally delivers;
none of them prevents a grow result if it is missing:

| Sensor | What it is additionally good for |
|---|---|
| CO₂ | Make accelerated growth in later phases with CO₂ enrichment visible/controllable; without an enrichment system hardly any practical extra benefit. |
| Leaf/surface temperature | Refines VPD to the actual leaf value instead of the air temperature; noticeably more accurate only with very dense canopies. |
| Substrate moisture | Enables demand-based instead of time-controlled irrigation; without it a fixed watering time still works. |
| Water temperature | Mainly relevant for hydro/nutrient solution systems (root health); usually secondary with soil. |
| Tank level | Prevents a pump from running dry; important as soon as irrigation is automated, otherwise dispensable. |
| Power consumption | Basis of the energy/cost card on the dashboard; purely informative, no influence on growth. |
| Air pressure, VOC, air velocity | Finer environmental diagnosis, no direct control intervention planned in this system. |
| **Weight** | Shows water consumption/dry weight of a pot or reservoir; useful as an early indicator of drought stress, but (as of now) only a recorded measurement, no automated irrigation logic based on it. |
| Flow, water consumption | Relevant for automated irrigation systems with several circuits; irrelevant for hand watering. |
| pH, EC | Practically mandatory with hydro/fertigation systems (nutrient lockout from wrong pH is a real risk); usually dispensable with soil and manual fertilizing. |
| Leak/door sensor | Pure damage prevention (water damage, unauthorized access); concerns the installation, not the plant. |
| Cameras | Documentation and timelapse; no control intervention. |

### Optional software functions ("bonus")

- **Autonomy level 2 and higher** (recommendations, approval automation, autopilot): level 0
  (monitoring only) and level 1 (fixed rules) already deliver a working,
  safe basic framework; higher levels are convenience and optimization stages on top.
- **Digital twin/"experience"**: improves the fine-tuning, changes nothing about the
  basic safety.

- **Comparison, cost tracking**: evaluation and understanding, no
  control intervention.
- **Home Assistant integration, firmware OTA via the UI**: operational
  convenience, no prerequisite for a grow result.

**In short:** temperature and humidity sensor, exhaust/circulation, a light schedule
and set safety limits are the minimum equipment for a safe,
working grow. Everything else, from CO₂ through substrate moisture to
AI-assisted automation, improves accuracy, convenience or evaluation, but can be
retrofitted without anything "missing" beforehand.

---

## A.12 Hardware shopping list

This list says **which devices you actually have to buy** to run the system completely.
It is built in three stages: Minimum (runs safely), Recommended
(complete control loop), Full build-out (everything the software can evaluate).

**Important in advance, what this list is *not*:** the concrete component and model names
below are examples for the respective sensor type, not tested purchase recommendations. The
system is hardware-agnostic: it talks to everything connected via a driver. Which model
is suitable in a particular case depends on accuracy, price and availability;
that is a purchase decision, not a software requirement. The exceptions are the sensors
that the supplied ESP32 firmware can read **itself**:

| Sensor | Connection | Switch on with |
|---|---|---|
| **DHT22** (temperature, humidity) | one data line | `sensor.dht.enabled 1` + `sensor.dht.pin` |
| **SHT3x** (temperature, humidity), among others **M5Stack ENV II and ENV III** | I²C (SDA/SCL) | `sensor.sht.enabled 1` + `sensor.sht.sda` / `.scl` |
| **MLX90614** (leaf temperature, contactless), **M5Stack NCIR** | I²C (SDA/SCL, shared bus with SHT3x possible) | `sensor.ncir.enabled 1` + `sensor.ncir.sda` / `.scl` |
| capacitive substrate moisture sensor | analog input (ADC1 only: GPIO32–39) | `sensor.soil.enabled 1`, then calibrate |
| load cell via **HX711** | two digital pins | `sensor.weight.enabled 1`, then tare |

**DHT22 and SHT3x not at the same time.** Both report `temperature` and `humidity`; in the
system one of the two would silently draw the curve. The firmware rejects the combination,
and the wizard deselects the other automatically.

**The M5Stack NCIR measures a leaf, not the air.** The firmware publishes its
value under a key of its own (`leaf_temperature`), separate from the
air/ambient temperature of the DHT22/SHT3x; both coexist. For the value
to arrive in the system, a sensor must be created once for it (`/devices`, like
every other sensor: sensor type "Leaf temperature", source of this node). It shares the
I²C bus with the SHT3x if both are operated on the same Grove connector; then
`sensor.ncir.sda`/`.scl` must carry the same pins as `sensor.sht.sda`/`.scl` (the
wizard rejects a differing combination).

**The air pressure sensor of the ENV III unit (QMP6988) is not read yet.** The unit
still works completely for temperature and humidity; the pressure is simply missing.

Everything else needs either a firmware extension or a finished device that itself
speaks MQTT.

### Stage 0: the hub (always needed)

| What | Quantity | Purpose | Note |
|---|---|---|---|
| Computer as hub | 1 | Runs the whole platform (database, broker, UI) | Raspberry Pi 4/5 is the project's reference hardware; any computer with Docker works too (amd64 and arm64 supported) |
| SD card / SSD | 1 | Operating system + data | With a Pi: an SSD instead of an SD card saves trouble, measurements and images write permanently |
| Power supply, case | 1 | — | — |
| Network (LAN/WiFi) | — | Connection hub ↔ nodes ↔ browser | All devices on the same home network |

Without a physical node the system already runs completely, in **simulation mode**
with self-generated measurements. For trying it out you therefore need no
sensor hardware at all at first.

### Stage 1: minimum for a real, safe grow

This is the smallest equipment with which the complete control loop (measure → evaluate →
switch → log) works:

| What | Quantity | Purpose | Connection |
|---|---|---|---|
| **ESP32 development board** | 1 | The "grow node": reads sensors, switches actuators, speaks MQTT | Directly supported by the supplied firmware |
| **DHT22** *or* **SHT3x / M5Stack ENV III** (temperature + humidity) | 1 | The two essential measurements in one component | Both supported in the firmware: the DHT on a data line, the SHT3x on the I²C bus (on the M5Stack Atom Lite without soldering at the Grove connector) |
| **Relay module or MOSFET/PWM module** | 1 (multi-channel) | Switches light, exhaust, circulation | Firmware knows relay, PWM and 0–10 V |
| Exhaust fan | 1 | Most important lever against excessive temperature/humidity | Via relay (on/off) or PWM/0–10 V (continuous) |
| Circulation fan | 1 | Prevents cold/warm air pockets and local mold | as above |
| Grow light | 1 | Photoperiod determines the growth phase | Via relay; dimmable via PWM/0–10 V if the ballast supports it |
| 5 V power supply for the ESP32 | 1 | — | — |
| Small parts: breadboard/board, cables, case | — | Wiring | Mains voltage only with suitable relays and, if unsure, with expert help |

**Safety note:** as soon as mains voltage (230 V) is switched, the wiring belongs
in a closed case with adequately rated relays. If in doubt consult an
electrician; the software does not replace a safe installation.

### Stage 2: recommended for an optimal result

In addition to stage 1. This makes the most meaningful metrics of the system usable
and control goes beyond pure on/off:

| What | Quantity | Purpose | Why it is worth it |
|---|---|---|---|
| Second ESP32 node | 1 | Separates canopy from root zone/room | The system calculates metrics per zone; two zones are what make the zone temperature gradient visible |
| Second temperature/humidity sensor | 1 | Second zone (e.g. room or intake) | see above |
| **Substrate moisture sensor** (capacitive) | 1 per pot | Water on demand instead of on a timer | Capacitive instead of resistive: resistive sensors corrode in continuous use |
| **Dimmable drive** (PWM or 0–10 V module) | 1 | Continuous exhaust/circulation control | Only with it does the PID controller take effect; with pure on/off the climate fluctuates much more |
| **Irrigation pump + valve** | 1 | Automated watering | Together with the substrate moisture sensor the biggest convenience gain |
| **Tank level sensor** (float or ultrasonic) | 1 | Prevents the pump from running dry | As soon as watering is automated: effectively mandatory, not a bonus |
| **Smart plug with consumption measurement** | 1 per device | Energy and cost card with real instead of estimated numbers | Shelly Plug S/Plus/Gen3 (own driver `shelly`) or any other Tasmota/ESPHome-capable model (driver `mqtt`); both speak MQTT directly, without own firmware |
| Humidifier or dehumidifier | 1 | Actively control humidity instead of only observing | Depending on the climate at the location |
| Heater / heating mat | 1 | Hold the lower temperature limit | Mainly in cool rooms and at night |

### Stage 3: full build-out

Everything else the software can evaluate. Each item can be retrofitted individually:

| What | Purpose | Makes sense if |
|---|---|---|
| CO₂ sensor (NDIR) | Control/monitor CO₂ enrichment | Only with a CO₂ system; little practical use without it |
| CO₂ system (valve/generator) | Accelerated growth in flowering | Advanced optimization |
| Light sensor (lux) or PPFD sensor | Measure the actual amount of light | PPFD is the more meaningful quantity for plants but considerably more expensive than a lux sensor |
| Infrared leaf temperature sensor | More accurate VPD (leaf instead of air temperature) | Noticeable with dense canopies; otherwise fine-tuning |
| Water temperature sensor (e.g. DS18B20) | Root health | Mainly hydro/nutrient solution |
| **pH and EC probe** | Monitor nutrient availability | Practically mandatory with hydro/fertigation (wrong pH locks out nutrients); dispensable with soil and manual fertilizing |
| Flow sensor | Actual amount of water applied | Several irrigation circuits |
| Scale / load cell (HX711) | Pot weight as an early drought stress indicator | Is recorded and displayed as a measurement; **no** automated irrigation based on it |
| Leak sensor | Detect water damage early | Damage prevention, concerns the installation, not the plant |
| Door contact | Detect unauthorized access / light leaks | Damage prevention |
| Air pressure, VOC, air velocity sensor | Finer environmental diagnosis | No control intervention planned for it |
| **Camera** | Timelapse, reference images, documentation | Purely documentary; needs a camera driver |

### Do I have to solder?

**No, if you pay attention to the right variant when buying.** Almost every component comes
in two versions, and only one of them needs a soldering iron:

| Component | Without soldering | With soldering |
|---|---|---|
| ESP32 board | buy **with soldered pin headers** | variant with loose pin strips included |
| DHT22 | **as a module (3-pin)**: pull-up resistor is on the board | bare sensor (4-pin), needs a 10 kΩ pull-up between data line and 3.3 V |
| Relay | **finished relay module** with optocoupler: pin strips on the control side, screw terminals on the load side | single relay on perfboard |
| Connections | Breadboard + Dupont cables (female-female) | fixed wiring |

**For trying it out** this is enough: ESP32 with headers, DHT22 module, relay module,
breadboard, Dupont cables; no tool except a small screwdriver for the
terminals.

**For permanent operation** the breadboard should still go: plug connections
work loose over weeks, and a loose contact at the temperature sensor looks in the software
like a failed sensor, so you end up searching in the wrong place. Two ways without
a soldering iron:

- **ESP32 screw-terminal adapter board** ("terminal adapter board"): the ESP32 is
  plugged on, all cables go into screw terminals. The most convenient permanent solution.
- **Connector terminals** (e.g. WAGO) for the connections outside the board.

Soldering is worthwhile if it is to be clean and permanent; it is not required.

**The 230 V side is excluded from this.** There, too, nothing is soldered (the relay
has screw terminals), but the wiring belongs in a closed case with
strain relief and adequately rated relays. If unsure, consult
an electrician; that is the one part where "it will hold" ends
badly.

### How the hardware is connected

There are three ways, and all three can be mixed:

1. **Your own ESP32 node with the supplied firmware**: the intended standard path
   (section A.7). Sensors and actuators hang directly on the ESP32, the firmware reports itself
   to the hub. For sensors that the firmware does not know (table above), it must be
   extended.
2. **A finished device that already speaks MQTT** (Tasmota, ESPHome, many smart plugs):
   create it in the UI as a device with the driver `mqtt`, no firmware adaptation
   needed. The most convenient way for sockets and finished sensors. **A Shelly socket
   (Plus/Gen3) instead gets the own driver `shelly`** (`docs/MQTT.md`,
   section "Third-party devices with their own MQTT vocabulary"): it speaks its own
   MQTT schema, not that of the driver `mqtt`.
3. **Directly via HTTP**: any device or script that can call `POST /api/v1/measurements`
   feeds in measurements, completely without MQTT.

For the beginning without any hardware: **simulation mode** (default) generates its own
measurements so that the complete UI and the control loop can be tried out beforehand.

---

# Part B: UI reference

This reference describes **every page** of the web UI individually: what it shows, every
input field, every button and what it triggers, and the exact notice and error texts that
you may encounter.

## B.1 Basic layout: the same on every page

### Sidebar and navigation

The main navigation is a **sidebar at the left edge**. On narrow screens
(under 860 pixels, e.g. a phone) it appears at the bottom with icons and short
labels.

| Menu item | Address | Described in |
|---|---|---|
| Overview | `/` | B.2 |
| Grow | `/grow` | Phases, target ranges, humidity guidance and measurement locations |
| Camera | `/camera` | B.4a |
| History | `/timeline` | B.4 |
| Devices | `/devices` | B.6 |
| More | `/mehr` | see below |

The currently open menu item is visually highlighted. Pages that were opened from another
area (for example "Alerts" via "More") show a "Back" link at the top to where you
came from.

**Below the menu items** are the **system state** (a colored dot plus "`<mode>` ·
v`<version>`", e.g. "production · v1.4.2"; green = all fine, yellow/orange = something is
impaired, red = something has failed; hovering over it shows the affected
components, otherwise "All fine."), the **language choice** "Deutsch · English" and at the very
bottom who is logged in: name and role with the button **"log out"**. Without a login requirement
it says "Guest · Local". The system state is refreshed every ten seconds.

**"More" (`/mehr`)** collects everything you do not need at every glance at the grow, in
five groups:

| Group | Entries |
|---|---|
| Your grow | Manage grow (B.17), Start new grow, All measurements (B.8b), Reports & comparisons (B.12) |
| Hardware | Nodes (B.15), Sensors & cameras (Settings → Hardware), Switchable devices |
| Safety & notifications | Safety limits, Notifications, Alerts (B.10) |
| Automation | Climate automation (B.8a), Rules (B.7), Experience (B.8), Energy & costs (B.11) |
| System | Setup status, System settings, Backup, Language choice |

Every entry under **More** opens its own task directly. There **Back to More** leads
to the overview; a second tab bar with the other More entries does not appear.
If the target page has only one expandable task, it is already expanded on opening,
for example for **Notifications**. On pages with several tasks you choose the matching card.

**"Switchable devices" and the entire group "Automation" appear only if the system
may control devices.** If the operating mode "monitor only" is set, they are missing;
monitoring, alerts and safety continue to run unchanged.

### Login form

If a login is required and nobody is logged in, the login form replaces the entire
page (deliberately not as a window on top, so that no "not authorized" errors
arise in the background).

- **If no user exists yet:** heading "Create first account", text: "This system
  has no user yet. Whoever registers here becomes **owner** and can create further
  accounts later." Fields name and password, button **"Create and log in"** (during
  processing: "…").
- **If users already exist:** heading "Log in", fields name and password (Enter submits),
  button **"Log in"**. The button is disabled as long as one of the two fields is empty.
- On a failed login a red error message appears, usually "Login
  failed".
- If the connection runs without encryption, the note additionally appears: "The connection
  runs without HTTPS, which is common on a home network. Whoever makes the system reachable from outside should set up
  TLS."

### Live status indicator

On several pages a small indicator appears next to
the heading, showing whether the page is connected to the server in real time:

| Indicator | Meaning |
|---|---|
| gray dot, "live" | Real-time connection exists, values are current. An unobtrusive, good state. |
| gray dot, "connecting …" | Connection is currently being established. |
| highlighted yellow/orange, "not connected" | No real-time connection; the page keeps polling data automatically anyway, only less often. The displayed values can then be up to a few seconds old. That is a delay, **not** data loss. |

**With the login requirement switched on, this connection also needs a login.** Whoever
is not logged in permanently sees "not connected"; the page stays usable and
keeps polling. That is the expected state and not an error: every measurement, every alert and every switching action goes
over this connection, and leaving it open without login
would mean leaving the entire state of the system open.

### Grow switcher

On pages that refer to exactly one grow, a selection field appears at the top right with
all created grows (number and name), but only if more than one grow exists. The
selection is remembered in the browser, not in the address; a tablet on the wall shows
the same grow again after a restart. If the remembered grow becomes invalid (e.g. deleted),
the selection automatically jumps to the active or most recent grow.

### Deleting sensors, devices and other entries

For individual entries such as sensors, devices, cameras and channels the following pattern applies.
You delete **an entire grow** instead with a name confirmation under
**More → Manage grows**; see [B.17](#grows-loeschen).

1. If **no** history exists for the object yet, it is deleted immediately and permanently on the first click.
2. If history already exists, the server refuses direct deletion and names the exact
   number, e.g.: "Sensor 'Canopy' has history: 4 measurements. … To decommission without
   data loss: mark with `enabled: false`." Only then does a second, red
   highlighted button **"Delete permanently"** appear; only a click on it really deletes.

**Deleting cannot be undone.** As a data-preserving alternative there is always
**Decommission** first (sensor/device/camera) or **Disable** (user/channel): the
complete previous history is retained, the object just delivers no new values or
is no longer actuated.

---

## B.2 Overview (`/`)

The start page: the quick overview of the currently selected grow. (State of the
UI as of 2026-09-19; the former state sentence and the cards "Noticed" and
"Recommendation for action" no longer exist here; warnings are under Alerts, B.10.)

**Without a created grow:** "Welcome to AutoFlower" with the button **"Set up grow"**
(leads to `/start`).

**Header:** name of the grow as the heading, on the right the live indicator (B.1), the grow
switcher (only with more than one grow) and the button **"Manage grow"** (B.17).

**Note "Protection not yet completely set up":** appears as long as no safety limits
are set for the grow. The button **"Set up now"** leads to Settings
→ Safety. Please catch up; without limits the system cannot warn you reliably
at critical values.

**Measurements:** a row of tiles for the most important quantities of the main zone (zone name and
"As of `<time>`" above, at most four; if it says "Shown: 4 of 7", there are further
quantities under "All measurements"). Each tile shows:

- the quantity and a **verdict** against the target range of the current phase: **"In target"**,
  **"Too high"**, **"Too low"**, **"Not current"** (sensor has reported nothing for too long),
  **"No target"** (the phase names no target range), **"No sensor"** or "Unknown",
- the current value with unit,
- a small history line of the last six hours ("No history yet" as long as too few
  values exist),
- the target range and the change over six hours (e.g. "+1.2 °C / 6 h"),
- "Sensor reported … ago": how old the last value is.

A click on a tile opens the climate overview (`/ueberwachung`, B.8b) with the selected grow, measurement, sensor and measurement location. The corresponding time series is there directly next to the value. "No measurements
yet" means: no sensor has delivered yet ("Set up sensors →").

**Devices:** the devices of the grow, separated into **"Dimmable devices"** (output in percent) and
**"On/off devices"**. A click on a card opens the device (B.6). Each card shows the state ("On", "Off" or the percentage value) and
below it "Active", "Ready" or "Please check" (device not reachable). **"All devices →"**
opens the devices page (B.6). Without devices: "No devices set up yet." with
**"Set up devices →"**.

**History:** up to eight most recent events of the last 24 hours with time, source and
reason, automatic and manual ones. The list scrolls inside the card; the card
ends at the bottom at the height of the device card. **"Full history →"** leads to the timeline (B.4).
"Nothing happened in this period." is a good state. You create a watering entry
in the history.

**Grow timeline:** a bar across all phases of the grow, the current phase highlighted,
with "`<phase>` · Day `<n>` · Grow day `<m>`" and a symbol for light on/off (hovering over it
shows the current light state).

---

## B.3 Climate history (`/charts`)

Time series of the measurements as a chart, together with the automatic switching operations of the
system.

**Time range selection:** 1 h · 6 h · 24 h · 7 d · 30 d · entire grow. The choice is remembered.

**Quantity selection (multiple selection):** temperature, humidity, CO₂, VPD, leaf temperature,
substrate moisture, each with its own color that stays the same across all charts. Without
selection: "No quantity selected."

**The chart:**
- With the same unit the curves share a common value axis on the left.
- With different units each curve gets its own value range, without
  a number axis; the range is shown in the legend instead, so that nothing is misread.
- Around each curve, where available, a shaded band of minimum/maximum per
  point in time: so short spikes do not disappear in the mean.
- Every automatic switching operation from the log appears as a vertical line with a dot;
  blocked actions that did not take effect are not shown.
- The mouse over the chart shows a crosshair line with the values of all active curves
  at the respective time.
- For the three shortest time ranges (1 h/6 h/24 h) a dashed
  forecast line additionally appears, with an error band as soon as an accuracy has been measured.
- There is no zooming/dragging in the chart itself; the time range is chosen exclusively via the
  button row at the top.

**Without measurements in the range:** "No measurements in the selected period."

Below the chart are fixed explanatory texts on the vertical lines (switching operations) and,
if visible, on the forecast and its error band.

---

## B.4 Timeline (`/timeline`)

Chronological history of all events of a grow: automatic system events and
manually entered notes together, for example to place a jump in a curve.

**Add an entry:** a click on **"Add entry"** opens a form
("Add event"):
- **Type** (selection): Watered, Fertilized, Training / Pruning, Problem found, Harvest,
  Plant update, Note. The heading and the icon follow the chosen type.
- **Title**: optional; without a title the type of the event is used.
- **Note**: optional, free text. "Record only what will still matter later."
- **Photo** (optional): JPEG, PNG or WebP.
- Button **"Save"**: if the image upload fails, the entry still exists.
- Button **"Cancel"**: discards the input.

**List of events** (newest first): day in the grow, title, time, type, origin
("manual" or a system source), text, image thumbnails (clickable for original size). A
defective image shows, instead of a broken icon, the text "The image cannot be displayed. The file is missing
or damaged."

**Editing** is possible only for entries you created yourself (manual); automatic
system events can only be deleted, not changed, because they serve as proof of
what the system actually did.

**Without events:** "Your grow history begins here: nothing recorded yet."

---

## B.4a Camera (`/camera`)

*Main menu item "Camera".*

The camera page shows how the grow is developing, not just how it looks right now. Without a
selected grow: "Select a grow." If there is no capture yet, "Your first
capture is still missing." appears with the buttons **"Set up camera"** and **"Open images"**.

Three tabs:

- **Camera**: the **most recent image** in original size (a click opens it in a new tab)
  with capture time, below it the button **"Capture now"**. For a camera on an edge
  node it is called **"Request capture"**: the node picks up the request at its next poll, the
  image appears after about a minute at the latest. With several active cameras there is a
  button per camera. A decommissioned camera does not capture; if a capture fails,
  the reason appears ("Capture failed: …").
- **Live view**: rolling single images, no video. Without a live-capable camera: "No
  live-capable camera set up."
- **Latest captures**: the last eight images as a strip.

On the right is **"More from your images"** with timelapse, compare two days and all
captures (all three lead to B.5).

The same button **"Capture now"** / **"Request capture"** exists under Settings →
Hardware → Camera, in the area **"Adjust image"**, there to see an image immediately after changing brightness
or contrast.

---

## B.5 Images (`/bilder`)

View camera images: as a timelapse, as a comparison of two days, and as a complete gallery.

**Without a selected grow:** "No grow selected."

Three tabs (`Tabs` pattern as on other pages): **"Timelapse"**, **"Two days"**,
**"Gallery"**, never visible at the same time (WP-077): whoever runs a timelapse is not
comparing two days at that moment.

### Tab "Timelapse"

- **Choice of image kind:** Daily images (same time of day) · Interval captures · Manual
  captures · All captures. Note: "Daily images at the same time of day make growth
  clearly visible. With all captures together, light changes stand out more."
- **"Only at … o'clock":** selects per day the capture closest in time (local time); it turns
  interval images into a comparable daily series.
- Large image display with caption "DAY `<n>` · `<date/time>`".
- Button **"Play"**/**"Pause"** for automatic image change, slider for manual
  selection (`<index>` / `<count>`), speed 2/4/8/16 images per second, button
  **"Fullscreen"**/**"Exit fullscreen"** (also follows `Esc` or a browser key).
- Status line with number and time span of the captures.
- **"Download as video file (MP4)"**: only visible if a video file can actually be
  generated (depends on whether the necessary tool is available on the server);
  otherwise the reason why not is shown there.
- **Without matching images:** "There are no captures for this selection yet. Under Settings
  you can set up cameras and their capture schedules. For automatic captures a
  schedule is needed."

### Tab "Two days"

Fields **"Day"** and **"Comparison day"** (day numbers), button **"Compare"**: shows the
reference images of both days side by side, clickable for original size. If the server returns
a note for a day (e.g. because no matching image existed), it appears verbatim in
warning color below.

### Tab "Gallery"

Grid view of all images, newest first (at most 200; for longer histories the
timelapse above is there). A click opens original size. Every image can be **deleted** (two-step
pattern, see B.1). **Without images:** "No images yet. Under Settings you can add
a camera."

---

## B.6 Devices (`/devices`)

> **Its own item of the main navigation** (B.1) and additionally linked via "More" → "Switchable
> devices". Shows **all** devices of the selected grow (grow switcher at the top, B.1) with
> current state and allows manual switching.

**Two tabs: "Overview" and "Manage".** Both use the same view (role tiles,
search, expandable device rows, WP-447); "Manage" additionally shows the complete edit form
in the expanded row and above it **"Create device"**.

**Header of the overview:** summary "`<n>` on · `<n>` off" and, if applicable,
"· `<n>` unreachable" / "· `<n>` not active". If at least one active device
does not respond, a note "A device is not responding"/"Several devices are not
responding" additionally appears, with the names and the sentence "Whether these devices are currently on or off is unknown."

**Role tiles:** one tile per role with existing devices: "Lighting", "Ventilation",
"Climate", "Irrigation", "No role", with icon, number of devices and state
("`<n>` unreachable", otherwise "`<n>` on" or "Off"). A click opens the devices of this role
as a list; **"← All roles"** leads back. The **search field** searches across roles over
all device names and shows hits with a role label.

**Every device row** shows icon, name, role (or, in a search result, the role label),
time of the last change, state with dot and text (**"On"**, **"Off"**, **"Not
active"** or **"Unknown"**, for a running dimmable device additionally the percentage value) and
"confirmed `<time>`" (when the state was last confirmed). Expanding opens the card
**"Operate & details"** (tab "Overview") or **"Edit"** (tab "Manage").

**"Operate & details" (Overview):**
- For a device that cannot be used, first the driver error or health detail as an error line.
- Dimmable devices: a **stepper** (minus/plus, value in the middle tappable for direct input)
  instead of a slider (WP-352). If the driver reports fixed levels (for AC Infinity: 0 =
  off, then 1–10), the stepper shows "Level `<n>`" and counts in levels; otherwise "`<n>` %". On a
  level change a supporting device vibrates briefly. Every tap shows the new
  value immediately, but switching happens only 350 ms after the last tap; tapping several times quickly
  triggers one switching operation, not one per tap. Non-dimmable devices have the buttons
  **"Off"**/**"On"**.
- Dropdown **"Role"** (takes effect immediately, no confirmation needed).
- Small technical line: device ID · driver type · zone, for a decommissioned device additionally
  "decommissioned".
- Table **"State"**: current output, power in W (if known), health (with
  detail text), "Last seen", "Last change".
- Expandable sub-card **"Change history"**: table of the switching operations of this device
  (time, triggered by, change, reason, result); the same source as the timeline
  (B.13), here filtered to the device; loads only on expanding.
- Edit fields **Name**, **Zone**, **Output min %**, **Output max %** (note if
  the driver technically allows less than entered), below them Save/Discard,
  **"Decommission"**/**"Reactivate"** and **"Delete"** (two-step pattern, B.1).

**"Edit" (Manage):** the same complete form as when creating a device
(name, zone, node, driver, limits etc.), instead of the operating controls above.

**Important: no direct switching.** Every request goes through the safety check of the
system (ADR-0004) and immediately appears as a notice line, verbatim from the server, for example
"allowed", "limited to `<n>` % instead of `<n>` % (`<limit>`): `<detail>`" or "blocked
(`<limit>`): `<detail>`". A limited or blocked result is **not an error**
but a deliberate safety decision; that is also stated as a fixed note text
below the overview: "Every device change is checked against your safety limits and
logged. If a change is limited or blocked, the system thereby protects your
set limits." There is no confirmation dialog when switching itself; the click takes effect
immediately, the safety check happens afterwards on the server.

**Without devices:** "No device set up yet."

---

## B.7 Automation (`/automations`)

> **Reachable via More → Automation → Rules.** This group appears only if the system
> may control devices (B.1): every rule needs a device of its own, without one there is nothing
> a rule could do.

**Since WP-264 a rule can be created, changed and deleted completely here**;
before, it was a pure read view whose form had to be operated via the programming interface
(`docs/DEVELOPMENT.md`).

**Button "Automation wizard" (WP-299)** at the top right: guided initial setup for a
grow whose devices are already configured. Based on the current phase, its
target values, the light schedule and the existing devices it suggests an entire rule set with sensible
defaults (one row per suggestion, with short description, can be selected/deselected and partly
adjusted); **"Create `<n>` rule(s)"** adopts only the ticked ones. If something is missing for it
(no running phase, no target values, no assigned device), "Still missing for
suggestions:" lists the missing prerequisites. Every adopted rule afterwards remains
editable in the usual form; the wizard is a suggestion, not a rule type of its own.

**Create a rule:** a sentence form. First the **trigger**: "A measurement" (as
before) or **"A time window"** (WP-292). For "A measurement": "If this
quantity in this zone has a too high/low value" → "Switch (on/off)"
(needs separate switch-on/switch-off thresholds, otherwise the device flutters around the limit)
or "Set to percentage" (sets the output when the condition holds, but does
**not** reset it by itself once the condition no longer applies; for a device that
should switch off again by itself, "Switch (on/off)" is the right choice). For "A
time window": "From"/"To" (may span midnight, e.g. 22:00 to 06:00); the
device switches on directly between these times and off again outside them, **without**
a sensor and **without** touching the phase's light schedule (for that see B.16.9, light schedule).
Both forms then → **Target: "One device" or "All devices of a role"**
(WP-267), **"Release threshold: above/below (optional)"** (WP-433: holds the output until the
value reaches this limit instead of releasing immediately as soon as it is just below/above
the trigger threshold; sensible if a PID controller controls the same device; empty = old
behavior), minimum pause, priority. **"Check now"** calculates the rule before saving
against the current state and shows whether it **would have triggered now**.

**"All devices of a role" is the "group of devices"** from an obvious
wish: switching two circulation fans in the same tent together without maintaining
a separate rule for each. It is not a group concept of its own but the same role
that is assigned per device on `/devices`. Example: two devices with role "Exhaust";
a rule "temperature above 28 °C → role Exhaust on" switches both, independently
of each other: a fan that is already running simply stays on, the other jumps on.
A third exhaust device added later is switched along automatically without saving the
rule again. With this target "Check now" shows one row **per
affected device**.

**Table per rule:** status dot (green = active **and** currently taking effect, gray =
disabled or currently not taking effect, with the reason below, continuously
updated), name with short description, how often it has already triggered, time of the
last trigger. A click on "Edit" opens the same form with the
saved values, where you can also disable/enable and delete.

**Without rules:** "No rules created yet. With rules you can control connected devices
automatically. For that you need at least one device of your own."

**Card "Logic check"** (below the rule list, only if rules exist): button
**"Check rule set"** calculates all rules of this grow together with the safety limits and
the light schedules of the phases, independent of the current measurement. It finds, e.g., rules on
the same device that do not combine reliably, or target values beyond the
safety limits. Without findings: "No irregularities found. (`<n>` rules checked)"; otherwise
one row per finding with severity label and text.

**Important for understanding:** a rule never switches a device "directly"; every proposal
goes through the same safety check as a manual switch on the devices page, the
result appears in the timeline in the tab "Device actions".

---

## B.8 Experience / Digital twin (`/digital-twin`)

Shows what the system knows about the effect of its own devices on the climate of **this particular**
grow, from measured past, not from a textbook.

**The menu item was called "Learning" until 2026-09-02.** The name promised more than the page
does: no model is trained here, instead the median over past, actually
re-measured switching operations is formed, with sample count, uncertainty and time range
next to it. That is experience, not learning.

**The page needs devices of its own.** Learning happens exclusively from the audit log of this
system, that is, from switching operations that it carried out itself and measured afterwards.
What a foreign controller does (Spec §77) is not in it: the tables then stay
empty, and that is not an inaccuracy but the right answer.

**Four tabs (WP-377): "Experience", "Forecasts", "Details", "Advanced".** Two earlier
tabs "Environment" and "Devices" were dropped; they showed the same values as Monitoring (B.8b)
and Devices (B.6) a second time without explaining the learned model itself.

**Tab "Experience":** introductory text ("AutoFlower currently uses this experience to
evaluate whether device actions had the expected effect. The running climate control is
not yet adapted by it."). Without any experience: "AutoFlower has no evaluated
device actions for this grow yet. As soon as rules or manual switching take effect and their effect
is measured, experience accumulates here, by itself, without you having to do anything." Otherwise:
"From `<n>` evaluated device actions AutoFlower has learned `<n>` reliable correlations."
For each learned effect a row in plain language (direction, effect, sample count and quality).
Below, if present, **"AutoFlower is still gathering experience"**: device/quantity pairs
below the minimum count (default 4), with sample state "`<n>` of at least `<n>`
actions", note "You do not need to trigger anything."

**Tab "Forecasts":** new compared with the old card view. Card **"How good are the
forecasts?"**: hit rate per quantity ("`<n>` % correct", number correct/missed/
not verifiable); without an evaluated forecast: "No evaluated forecast yet." Card
**"Forecasts"** with the explanation "A forecast predicts whether a value will leave the target band.
It switches nothing and is later measured by whether it was right." List per forecast:
quantity, "Leaves the target band"/"Stays in the target band", time and predicted value,
status **open**/**correct**/**missed**/**not verifiable**.

**Tab "Details":** table **"Details per learned effect"**: per device/quantity the
expected change at +10 % output with unit, uncertainty (`±`), number of measurements,
assessment, model weight in %, time range and method. Without a model: "No learned
effect yet; see tab "Experience" for the learning progress." Fixed note:
"Model weight is not a probability of success but a combined quantity from number of
measurements and relative uncertainty. The running climate control does not currently use this value;
the model evaluates actions afterwards but does not yet influence any control."

**Tab "Advanced":** button **"Recalculate experience from log"** triggers a learning run
from the log. Normally it is not needed: learned effects are
recalculated automatically as soon as a new device action has been evaluated; the button is meant for
targeted diagnosis, for example after a manual intervention in the action log. After
the run a summary appears and, if present, lists "New", "Changed" and
"Removed".

---

### Connecting a USB camera

**Plug in, select in the UI, done.** No device path has to be looked up
or entered anywhere.

1. Plug in the camera via USB.
2. Once, and only if the system dates from before September 2026, restart the backend service
   with the current `docker-compose.yml`:

   ```bash
   docker compose -f docker/docker-compose.yml up -d backend
   ```

   Since then it contains the line `device_cgroup_rules: "c 81:* rmw"`. With it the hub may
   open video devices, **all** of them, not one named beforehand, and other device classes
   still not.
3. Under *Settings → Hardware → Add camera* the field **Camera** is at the top. On opening it
   searches and lists what is connected, with plain names, for example "Logitech
   BRIO". Select, assign ID and name, save.
4. "Capture now" tests the connection immediately.

**Why no device path?** `/dev/video0` is not a property of the camera but an
order: the kernel assigns the number when plugging in. A different USB port, a
restart with a stick plugged in, and the same camera is called `/dev/video2`. What is stored
is therefore the identity of the camera (manufacturer, model, serial number); the system looks for the path
anew on every capture. **Re-plugging is therefore harmless**, even during
operation.

**Not every entry of the list delivers images.** A webcam often occupies several nodes
(image, metadata, possibly infrared); only what delivers MJPG is offered for selection. Cameras
already set up are hidden: a USB camera usually allows only one
user at a time; created twice, both fail.

**If the search finds nothing**, it says why. The most frequent reason is not the camera
but a backend that is still running without the access rule (step 2).

**Known limitation:** with `BACKEND_TARGET=prod` the hub runs as a user without the
right to create device files; the search then reports missing access. The default
`BACKEND_TARGET=dev` is not affected (WP-092).

---

## B.8b Monitoring (`/ueberwachung`)

**The page that answers one question: are the values right at the moment?** It starts from the
**phase**, not from the measurements, and that is the difference from the dashboard.

The dashboard shows what is measured, with the target range next to it. This page goes
through every quantity that the running phase *prescribes* and asks how it stands.
It therefore knows a state that a list of measurements cannot know: a
quantity with a target range for which there is **no sensor**. In a measurement list it is
simply missing, and the target range looks like one that is being met.

**Header:** phase with day, followed by "Light phase" or "Dark phase" (from the
measured or configured light state).

**Summary** (colored bar at the top, with traffic-light icon) shows one of five fixed
sentences: "The connection is interrupted" (last poll failed), "One/Several
measurements are outside the target range" (at least one quantity too high/too low),
"All measured values are within target" (everything completely checked and fine) or
"The assessment is not yet complete" (phase missing, no measurements, or
at least one quantity without sensor/stale/unevaluated). An incomplete picture explicitly does
**not** count as "all fine"; that would be the more dangerous of the two
lies.

**Measurement cards**: one per quantity with target range and current or earlier value:
- **State**, with icon: *In target*, *Too high*, *Too low*.
- the current value,
- the **configured range** (a different one by day than at night) or the note that for
  this value no target range has been configured yet,
- the **share of the last 24 hours within the configured range**, or "not yet with
  sufficient data".

**Measurement details** (expander per card, WP-270): explanatory text, last measurement, deviation
from target (if outside) and the change of the last 10 minutes (if it is
significant). If a sensor delivers the quantity, its
**sign of life** is additionally shown here, when it last sent a value, and the same
bar chart over the last 24 hours that shows the data flow under "Nodes". So
you can see without changing pages whether a "too high" or "stale" value is due to the quantity
or to the node behind it.

**Card "Not yet completely evaluated"** appears only if there is something to clarify:
missing phase (with link "Check phase"), no measurements at all, or one
row per quantity with a gap: *Sensor missing* (target range without matching probe, e.g. CO₂ or EC), *Not
current* (sensor delivers but stale; check connection/power supply) or *Not yet
evaluated* (sensor delivers but no target range configured, with link "Set target
range"). **These quantities are not monitored**, and without this card exactly that
would look like "all fine".

**Climate history:** below it the charts of the same quantities over time (the same
component as under Climate history, B.3), without having to change pages.

### What this page does not do

It controls nothing and suggests nothing. It is built for the case in which light and
fans belong to a manufacturer controller and the platform observes (Spec §77).

---

## B.8a AI mode (`/ai-modus`)

> **Reachable via More → Automation → Climate automation** (only with controllable devices, B.1).
> Without own switchable devices with roles (`exhaust`, `circulation`, …) the mode can do
> nothing.

The operating mode in which the system **itself holds** the target values of the running growth
phase: temperature, humidity, circulation, light.

**What the mode does, and what it does not.** It generates **rules**, not switching commands. From the
phase, its target values and the role of each device a rule set is created, and it runs
over the same path as every rule written by hand: rule engine → safety policy →
device → log. That is why the tab "Rule set" shows verbatim what is currently
happening. It does **not** control: irrigation, CO₂ dosing, pH and EC. Their target ranges
are monitored, and when switching on, this is stated as a note.

**Device roles are a prerequisite.** Under *Devices* (`/devices`) every device gets a
role: `exhaust`, `circulation`, `heater`, `humidifier`, `light` and so on. Without a
role a device is invisible to the mode. **Exhaust and circulation are mandatory:** the
exhaust is the only actuator that lowers temperature *and* humidity, and without circulation
the measured humidity is not the one the plant experiences at the leaf.

**Tab "State":**
- Card **"Operating mode"**: switched on/off, autonomy level, running phase
  with day. Button "Switch mode on" (disabled as long as the start check has not been passed)
  and "Rebuild rule set".
- Card **"Can the mode start?"**: the start check, with **all** open points at
  once: missing phase, unfilled mandatory role, sensor without measurements, missing
  safety limits. Below, notes that do not prevent the start (for example: no
  heater present; then the mode controls in one direction only).
- Card **"Target values for today"**: the **interpolated** values, not the raw ones from the
  phase. In late flowering, temperature and humidity are lowered over the weeks;
  here it says what applies today. For each quantity it is noted whether it is controlled or monitored.

**Tab "Control tasks":** every generated rule, grouped understandably, with name,
reason for its thresholds, priority and last trigger. The reason is the
point: there it says, for example, "For a healthy evaporation climate of the plant
(technical term VPD) the humidity at the current 24 °C would be between 42 and 48 %. This
phase allows 45–60 %, so control is actually to 45–48 %." Every threshold is thus
traceable to its origin, without presupposing prior knowledge of VPD or kPa.

**Tab "Phase template":** apply one of the bundled templates to the grow.
Bundled are "Photoperiod · Soil · Standard" (nine phases from germination to
fermentation) and "Autoflower · Standard" (seven phases, 18/6 throughout; an
autoflower variety changes by age, not by light length). The phases are **copied**:
a running grow does not change if the template is edited later. Applying
**replaces** existing phases.

### The dry run: the recommended entry

At **autonomy level 0 to 2** the mode, when switched on, generates the complete
rule set, but **disabled**: nothing is switched. On the tab
"Rule set" you see exactly what the system would do. Only from level 3 does it act. That is not a
special case but the intended way in.

### Simulation mode: calculating along without having control

> Configurable under "Set up grow" → "Simulation mode" (`PUT /ai-mode/{grow_id}/simulation`).

Unlike the dry run above (which applies only at a **low autonomy level** and presupposes the
mode itself): simulation mode is a **separate switch**, independent of
whether climate automation is switched on at all or which autonomy level
applies. It **continuously** calculates what the rule set would currently do, and never
switches a device in doing so.

**What it is meant for.** Whoever is currently running the system with a reference device (e.g.
an AC Infinity controller in its own automatic mode) and still wants to see how
our rule set would have decided, for comparison, without handing over the devices.
The dry run above answers "what does the automation do once I give it the devices";
simulation mode answers "what would it do **right now**, while something
else leads the devices".

**Where the result appears.** In the grow timeline, clearly marked as **"Simulation"**
and phrased in the subjunctive: "would have set exhaust to 50 %", not "set exhaust to 50 %".
That is not a visual detail: next to it are real switching operations, and the wording alone
says that nothing happened here.

**Continuous, not retroactive.** The mode starts when switched on and calculates forward from
there, a bit further every few minutes. It does **not** catch up on older history;
whoever wants to know what the rule set would have done days or weeks ago needs
the rule backtest (developer tool, not part of the UI).

**Can it switch something by accident?** No. Simulation mode has no access
to the Actuation Gateway, the safety policy or a device driver; structurally, not
just by intention: the responsible code does not import these packages at all.

### What happens when it is switched off

The mode's rules are removed; rules created by hand are left untouched. **The devices
stay at their last state**: when switched off, the mode rolls nothing back. A
switching operation at the very moment you take control back would be exactly the one
nobody ordered.

### Phase change

The rule set applies only to its phase and is rebuilt automatically on a change
(the controller state is discarded too). Once a phase's planned day is reached,
a note appears on the "State" tab, as a **suggestion**. The change into
flowering depends on the size of the plant, the end of flowering on the trichomes;
a calendar day is a reason to take a look, not a finding.

<a id="die-autonomiestufen-0-bis-5-im-detail"></a>

### The autonomy levels 0 to 5 in detail

> This deep dive used to be a file of its own (`docs/AUTOMATIKSTUFEN.md`) and is now part of the manual, right next to the interface it explains.

As of: 16 September 2026. Code reviewed: `501166b`.

This guide describes the behavior AutoFlower actually implements.
The names correspond to the settings in the interface. The older specification
partly uses other names and in some places describes a more far-reaching target picture.
Such differences are named explicitly here.

#### 1. The three separate settings

**The automation level answers who may act. A rule describes when and how
to act. The AI mode generates a coherent rule set.**

A level alone does not set up complete climate control. In particular, switching
to level 5 does not automatically create the rules of the AI mode.

| Building block | Task | Example |
|---|---|---|
| Automation level | Permissions for recommendations and automatic interventions | Level 3 requires human approval to execute a recommendation. |
| Active automation rules | Recurring control according to defined logic | Switch heating on below a temperature and off at the target value. |
| AI mode | Generate rules from phase, target values and device roles | Build temperature control, humidity rules, base load and light schedule together. |

In addition there is the **operating scope of the installation**: monitor only or control
devices. It applies to the whole installation. When switching to monitor only,
the application sets the grows to level 0 and hides device operation. The
automation level itself, in contrast, is stored per grow.

```mermaid
flowchart TD
    A[Set up the system] --> B[Sensors and measurements]
    A --> C[Devices, roles and output limits]
    A --> D[Phase, targets and light schedule]
    A --> E[Safety limits]
    B --> F[Observations and recommendations]
    C --> F
    D --> F
    C --> G[Switch on AI mode separately]
    D --> G
    E --> G
    G --> H[Generated automation rules]
    I[Manually set up rules] --> J[Rule engine]
    H --> J
    K[Automation level] --> L[Permission check]
    F --> M[Approval or autopilot]
    M --> L
    J --> L
    E --> L
    L --> N[Device action and log]
```

The term "proposal" has two meanings: the rule engine internally calculates a
switching request that is checked immediately. A **recommendation in the interface**,
in contrast, is a stored record with reasoning and status. Not every internal
switching request ends up as a recommendation with an approval button in the interface.

#### 2. All levels compared

| Behavior | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| Record and display measurements | Yes | Yes | Yes | Yes | Yes | Yes |
| Existing active rules may switch | No | Yes | Yes | Yes | Yes | Yes |
| Generate new recommendations | No | No | Yes | Yes | Yes | Yes |
| Accept or reject a recommendation | Old entries are kept | Old entries are kept | Yes | Yes | Yes | Yes |
| Implement a concrete recommendation via Execute | No | No | No | Yes | Yes | Yes |
| Execute a new concrete device recommendation itself | No | No | No | No | With an explicitly set device range | Also without an additional device range |
| Create and activate a permanent rule from a recommendation itself | No | No | No | No | No | No |
| AI mode when switched on | Disabled rules | Disabled rules | Disabled rules | Active rules | Active rules | Active rules |

"Yes" is a permission, not a guarantee of success: an unsuitable condition, an
unreachable device or a safety check can prevent an action.

**Observations are currently not a sharp boundary between 0 and 1.** The periodic
analysis and forecast run for active grows without checking the automation level. Alerts
are also not a privilege of higher levels. The clear runtime boundary between 0 and 1
is the permission for rule-based device actions.

In other words: at level 0 the system already collects and analyzes data. Level 1
does not switch "thinking" on but allows existing active rules to act.
Level 2 allows, for the first time, deriving new recommendations from the analysis. Which
analysis results arise, how they are stored and what happens when a
grow is deleted is explained in [Analysis and data lifecycle](../ANALYSE_UND_DATENLEBENSZYKLUS.md) (German).

#### 3. Common prerequisites

##### 3.1 Sensors and data

For monitoring, sensors must be assigned to the grow and deliver measurements. For
a sensor-controlled rule the required quantity must be available. Historical
analyses need sufficient history; a freshly set-up system cannot yet make a reliable
statement about several nights or the longer-term effect of devices.

A schedule, in contrast, primarily needs a correct clock and time zone. The
safety check treats time-controlled actions without measurement dependency differently
from sensor-based actions.

##### 3.2 Devices and roles

For actual control you need set-up, enabled and reachable devices
with a suitable driver. Control type and limits must be right: an on/off socket
is not a continuously controllable dimmer.

For rules with a direct device assignment a role is not mandatory. For the
AI mode and role-based suggestions it is essential: only the role tells the
system whether a device heats, dehumidifies, humidifies or exchanges air. A device name
alone does not replace this assignment.

##### 3.3 Phase and targets

A manually defined rule with fixed thresholds does not fundamentally need a
complete phase profile. A PID controller that controls to the phase setpoint, however, needs
that setpoint. The AI mode needs a running phase with target values.

Three kinds of numbers must be told apart:

| Setting | Meaning | Effect |
|---|---|---|
| Target value and target band | Desired climate | Basis for control, assessment and suggestions |
| Control threshold | Trigger of a specific rule | Triggers a concrete, configured action |
| Safety limit | Limit on permitted actions or alarm condition | Limits or blocks interventions; does not replace a rule |

An entered maximum humidity value therefore does not automatically mean that a
fan is switched on. For that, a control path must request a suitable action.

##### 3.4 Background operation

The rule engine runs every **10 seconds** by default. The slower
analysis/recommendation run runs every **10 minutes** by default; it first generates
observations and forecasts, then recommendations, and from level 4 on then runs the
autopilot. Individual controllers additionally have their own sampling interval.
The periodic grow runs process active grows. An open browser is not
required for that.

The built-in recommendations and the rule synthesis described here need
**no language model and no cloud API key**. They are fully programmed
procedures.

#### 4. Level 0: monitor only

##### Idea and general behavior

You use the system to measure, observe and document. Normal automatic
device actions from rules and AI recommendations are blocked. New recommendations are
not generated.

The level is **not an emergency stop**: it does not blanket-switch off running devices.
Manual operation remains permitted in the central permission check; whether it is available in the
interface additionally depends on the operating scope and your rights.
System actions for protective functions also remain permitted.

##### Required configuration

- Grow and sensors with actual measurements.
- Target ranges, if you want to judge deviations from the desired climate.
- Alert configuration, if you need notifications.
- No actuators and no automation rules required.

##### Do I have to define rules?

No. Existing rules remain stored but must not execute normal automatic
switching operations. When the AI mode is switched on, its generated rules
are stored disabled at this level.

##### What happens with results and interactions?

Measurements, analyses and alerts remain observable. Existing recommendations
are not deleted by a level change. Their device action cannot be executed via the
recommendation at level 0. A status change on a historical
entry is to be distinguished from an actual device action.

```mermaid
flowchart LR
    A[Measurements] --> B[Display, history, analysis and alerts]
    C[Active rule requests an action] --> D[Level 0 blocks automation]
    E[New recommendation] --> F[Generation blocked at level 0]
```

#### 5. Level 1: observations and rules

##### Idea and general behavior

You determine the control logic yourself. The system executes set-up rules
automatically and delivers observations. New action recommendations are not yet
generated. The older name "Insights" alone describes this level incompletely:
**active rules may already switch without individual approval.**

##### Required configuration

For pure observation the setup from level 0 is enough. For automatic control
you additionally need devices, suitable rules and sensibly set-up limits.
Every rule needs a trigger and an action; depending on the type additionally
switch-back thresholds, times, phase setpoints or conditions.

##### Do I have to define rules?

**For recurring control: yes, active rules must exist.** They can
be created by hand or set up via the automation wizard.
The separately switched-on AI mode stores its rules below level 3
initially disabled. Raising to 1 alone does not create rules.

For a first active setup the order is therefore relevant: first
set the desired automation level, then switch on the AI mode. Whoever
switches on the AI mode at level 0–2 and only later raises it to 3–5 currently has to
additionally rebuild the rule set or switch the mode off and on again. The pure
level change does not activate the rules previously stored disabled.

##### What happens with results and interactions?

A satisfied rule leads to an internal switching request. After conflict resolution and
safety check it is executed, limited or blocked. You do not confirm
every rule cycle. Observations describe anomalies; they change neither a device
nor a rule themselves.

Example: you define a heating rule with a switch-on and a switch-off threshold.
The system then switches on its own according to that setting. It does not invent
a new heating strategy.

```mermaid
flowchart LR
    A[You activate a rule] --> B[Check measurement or time of day]
    B --> C{Condition met?}
    C -->|No| D[No new action]
    C -->|Yes| E[Conflict and safety check]
    E --> F[Switch or block with a reason]
```

#### 6. Level 2: recommendations

##### Idea and general behavior

The system additionally makes concrete suggestions. You decide whether you
want to follow them and implement them yourself. Existing active rules run as at level 1.

##### Required configuration

The required data depends on the recommendation:

| Recommendation source | Required basis |
|---|---|
| Missing permanent rule | Running phase, target band and suitable device role; no matching active rule yet |
| Situational humidity adjustment | Fresh humidity measurement outside the phase band and a suitable continuously controllable device |
| Device does not act as expected | Evaluated earlier device actions and measurements |
| Conspicuous energy consumption | Sufficient consumption data and a corresponding analysis finding |

Not every source delivers an executable action. "Review rule" can be a pure
note. If a device already runs at its limit, a note
without an executable switching request can likewise arise.

##### Do I have to define rules?

For recommendations not fundamentally. A recommendation can precisely point out
that a rule is missing. For permanent automatic control you still need
active rules. Recommendations alone do not form a complete rule set.

##### What happens with suggestions?

- **Accept:** the entry gets the status `accepted`. That switches nothing.
- **Reject:** the entry gets `rejected` and stays documented.
- **Do not react:** the suggestion is not executed. As long as it is open,
  a later analysis run can carry the same suggestion forward with current data.
- **Implement yourself:** you can, for example, configure a rule or operate a
  device by hand. The result can then be documented.

The execute endpoint for a recommendation requires at least level 3. Even if
a recommendation already contains a concrete device and a percentage value,
"Accept" at level 2 is not a switching command.

```mermaid
flowchart LR
    A[Analysis] --> B[New recommendation]
    B --> C[Accept]
    B --> D[Reject]
    B --> E[Leave open]
    C --> F[You implement the change yourself]
    F --> G[Document the result]
    D --> H[Decision stays stored]
    E --> I[No execution]
```

#### 7. Level 3: execute after approval

##### Idea and general behavior

The system prepares concrete changes. You approve their implementation. In the
action log the intervention counts as a **user decision**, because you
gave the approval.

This approval requirement concerns the execution of recommendations. Already activated
rules continue to run without confirmation per switching operation. The
separately switched-on AI mode also generates active rules from this level on.

##### Required configuration

In addition to the basics from level 2, the proposed device and its
driver must be operational. The suggestion must contain a device action or a whole
rule. For a device action, validity period and safety check
must fit. A pure text suggestion cannot be executed as a device action.

##### Do I have to define rules?

For approving a single device action, no. For recurring behavior
you need active rules. You can create them yourself, adopt them from a recommendation
or have the AI mode generate them.

##### What happens on approval?

The interface can combine Accept and Execute in one button. Technically
they are two steps: first accept, then execute.

**For a device action:** the system checks status, level and currency, hands
the action to the central safety check and then controls the device.
Success links the recommendation to the audit entry and sets it to `executed`.
A safety block leaves it at `accepted`; the reason is returned.
It can be retried later as long as the action is still valid.

**For a rule suggestion:** the system creates the permanent rule **disabled**.
You review it under Automations and activate it there separately. "Recommendation
executed" here means "rule created", not "device switched". If a rule
for the same device and the same quantity already exists, no second one is created.

```mermaid
flowchart TD
    A[New recommendation] --> B[You approve]
    B --> C[Status accepted]
    C --> D{Type of suggestion}
    D -->|Device action| E[Check deadline and safety]
    E -->|Allowed| F[Switch device and link audit]
    E -->|Blocked| G[Stay accepted, show reason]
    D -->|Permanent rule| H[Create rule disabled]
    H --> I[You review and activate the rule]
    I --> J[Rule engine executes it from now on]
    D -->|Note only| K[No technical execution]
```

#### 8. Level 4: AI with device limits

##### Idea and general behavior

You give the system permission to execute suitable new device recommendations itself.
For that you explicitly set a permitted range for each device concerned. The autopilot
then does not wait for an individual approval.

##### Required configuration

- The basics for generating a concrete recommendation from level 2.
- An operational device.
- An explicit entry under **Permitted ranges per device**.
- A proposed output within this range.
- A still valid action and passed further safety checks.

Example of how it works, not a recommendation for concrete system values: for the
exhaust 30–75 % is permitted. A new suggestion of 60 % can be executed automatically.
A suggestion of 85 % stays pending. If the additional device range is missing,
the suggestion likewise stays pending.

**The technical min/max values in the device entry do not replace this explicit
approval at level 4.**

##### Do I have to define rules?

For automatic single actions from recommendations, no. For continuous
climate control you need active rules or the switched-on AI mode. Level 4
alone does not build a complete rule set.

The duty to have an explicitly set device range belongs to the
**recommendation autopilot**. Normal rules, including the rules generated by the AI mode,
run as `automation` and do not pass through this special pre-filter.
Their actions are nevertheless subject to the configured limits of the safety policy.

##### What happens with suggestions?

The autopilot considers exclusively **new recommendations with a concrete
device action**. Successful execution changes directly from `new` to `executed`.
There is no human acceptance step. The log names the AI as
actor and the automation level as part of the reasoning.

Unsuitable or blocked recommendations stay open. Already accepted
recommendations are not taken over automatically by the autopilot; they stay in the human
approval path. Pure notes and proposed permanent rules are not implemented
automatically. Permanent rules from recommendations still have to be adopted, reviewed and
activated.

```mermaid
flowchart TD
    A[New recommendation with device action] --> B{Action still valid?}
    B -->|No| X[Leave open, log reason]
    B -->|Yes| C{Device range explicitly set?}
    C -->|No| X
    C -->|Yes| D{Suggestion within the range?}
    D -->|No| X
    D -->|Yes| E[Central safety check]
    E -->|Blocked| X
    E -->|Allowed or limited| F[Switch device]
    F --> G[Document directly as executed]
```

The range pre-filter discards suggestions outside the explicitly set
range. Further safety limits can still limit a request admitted after that.
The decisive thing is then the outcome actually logged.

#### 9. Level 5: AI with general limits

##### Idea and general behavior

The system may execute concrete device recommendations itself, even if no additional
permitted range was set for the device. Device and general
safety limits continue to apply. An existing additional device range is
also respected at level 5.

The difference from level 4 in the current code is exactly this additional
range requirement. Level 5 uses the same recommendation autopilot; it does not unlock
a fundamentally different, all-knowing optimizer.


##### Required configuration

For single actions the prerequisites from level 4 apply, but without the duty to have
an additional device range. For the desired complete climate control
you additionally need a suitable phase, target values, device roles, safety limits
and either active rules you set up yourself or the separately activated AI mode.

Priorities and physical possibilities remain decisive: a system without
a heater cannot actively correct too-low temperatures by heating. More
autonomy does not make up for missing hardware.

##### Do I have to define rules?

**Not by hand, if you activate the AI mode with its prerequisites met.**
It generates the supported rules. Without the AI mode, level 5 alone
creates no such rules. Individual recommendations can still be executed by the system itself.

##### What happens with suggestions?

The flow corresponds to level 4; only the missing additional device range is no longer
a reason for rejection. Pure notes remain notes. New permanent rules from
recommendations remain, here too, a process with human review and activation.
The already activated rules and the recommendation autopilot can work side by side;
their interaction has to be taken into account.

```mermaid
flowchart TD
    A[New concrete device recommendation] --> B{Still valid?}
    B -->|No| X[No automatic execution]
    B -->|Yes| C{Additional device range present?}
    C -->|Yes| D{Suggestion lies within it?}
    D -->|No| X
    D -->|Yes| E[Device and safety check]
    C -->|No| E
    E -->|Blocked| X
    E -->|Allowed or limited| F[Switch and document]
```

##### Preview while you are at a lower level

If you run at level 1 to 3, the system shows you by itself what a broader
automation would have done with the currently open recommendations, without switching
anything. You find this as an entry of its own in the timeline as soon as something has changed
since the last time, and as a short note right at the automation level
under Settings. This helps with deciding whether a higher level is worthwhile,
without having to switch to it first.

#### 10. The separate AI mode

##### 10.1 Prerequisites when switching on

Before switching on, the mode checks:

1. There is a running growth phase.
2. This phase contains target values.
3. The mandatory roles **exhaust and circulation** are filled by enabled devices.
4. Enabled sensors for **temperature and humidity** exist and have
   delivered data at least once.
5. Safety limits are stored for the grow.

Missing mandatory items prevent the start with a list of problems. Missing optional
devices such as heating, cooling, humidifier or dehumidifier are reported but do not
fundamentally prevent the start. Devices without a role are not used for the synthesis.

This pre-check is not a complete live functional check: a sensor that has ever delivered
is not necessarily current right now. The runtime checks remain necessary.
Also, the presence of target values is no guarantee that a complete and usable
target band exists for every quantity.

##### 10.2 Which rules are created?

| Task | Rule type | Origin of the setting |
|---|---|---|
| Temperature, continuously controllable device | Continuous PID controller | Current temperature setpoint of the phase |
| Temperature, on/off device | Hysteresis with switch-on and switch-off threshold | Edge and target value of the phase band |
| Night temperature, if configured | Hysteresis, tied to lights-off | Night band of the phase |
| Humidify and dehumidify | Hysteresis | Humidity band; with VPD control derived from the VPD target and intersected with the phase band, with temperature+humidity control directly the humidity band entered for the phase (switchable under "Set up grow" → "Humidity control", WP-471) |
| Exhaust at too-high humidity | Threshold rule with raised output that holds its output (see 12.2a) | Upper limit of the humidity band, release threshold 3 points below (never below the target value) and configured gain |
| Circulation and supply air | Continuous base load | Configured base load, limited to the device |
| Light | Phase light schedule | Light times and settings of the phase |
| Light in a phase without a light schedule | Dark rule | Output 0 % |

Irrigation and CO₂ dosing are not set up by this synthesis. Likewise
no automatic pH/EC dosing results from it.

##### 10.3 Why do some rules have no thresholds?

A PID controller does not ask "Has a fixed limit been exceeded?" but
"How far is the measured value from the current setpoint, and what output
follows from that?". The setpoint is read from the running phase during
evaluation. It therefore does not have to be in the rule as a fixed threshold.

The synthesis's default configuration uses for temperature an interval of
60 seconds, a dead zone of 0.2 °C and a proportional plus integral component;
the differential component is zero by default. The dead zone keeps the output
unchanged for small deviations. The values are configurable.

Base-load rules likewise need no measurement threshold: they request a
fixed output. Light-schedule rules follow the clock and the phase schedule.

For hysteresis rules, in contrast, two switching limits are explicitly provided. They
prevent constant on/off switching at the same limit. For target bands that are too narrow
the synthesis can adjust a threshold and report this, or omit the rule.

##### 10.4 Relation to the level

```mermaid
flowchart TD
    A[Switch on or rebuild AI mode] --> B[Check prerequisites]
    B -->|Missing| C[Report problems, refuse start]
    B -->|Met| D[Translate phase and device roles into rules]
    D --> E{Current level}
    E -->|0 to 2| F[Store generated rules disabled]
    E -->|3 to 5| G[Store generated rules active]
    G --> H[Rule engine, actor Automation]
    H --> I[Conflict resolution and safety policy]
    I --> J[Device and audit]
```

Activating the mode at level 3 is already the setup of a running
rule set. Its individual device actions do not afterwards wait for
approval as a recommendation.

##### 10.5 Changes and switching off

On a rebuild the mode replaces its own rules marked `ai_mode`.
Manually created rules are kept. Controller states are
discarded on replacement so that, for example, an accumulated integral component from the old phase
does not keep acting. Individual changes to generated rules can
be lost on a rebuild.

A phase change triggers a rebuild while the mode is on. In addition there
is an explicit rebuild endpoint. PID targets are read at runtime from the valid
phase targets including ramps. Numbers stored in hysteresis and threshold rules,
in contrast, are concrete values from the time of generation: their
currency after changes must be ensured via a rebuild.

On switching off, the AI mode removes its rules. **Devices keep their last
state.** Switching the mode off does not mean that all devices are switched off.
Other active rules remain in effect.

#### 11. Life cycle of a recommendation

##### 11.1 Three different contents

| Content | What can be executed? | Result |
|---|---|---|
| Textual note | No technical action | A human reviews and, if needed, implements something themself |
| Concrete device action | From level 3 with approval; from 4 possibly automatically | Device output changed, audit linked |
| Whole permanent rule | From level 3 through human adoption | Disabled rule created; activation separate |

##### 11.2 States

```mermaid
stateDiagram-v2
    [*] --> new
    new --> accepted: Human accepts
    new --> rejected: Human rejects
    new --> executed: Autopilot from level 4, device action only
    new --> superseded: Reason for a rule suggestion lapses
    accepted --> rejected: Withdraw commitment before execution
    accepted --> executed: Execute or document implementation
    executed --> successful: Effect confirmed
    executed --> unsuccessful: Effect not achieved
    rejected --> [*]
    superseded --> [*]
    successful --> [*]
    unsuccessful --> [*]
```

The internal status values are `new`, `accepted`, `rejected`, `executed`,
`superseded`, `successful` and `unsuccessful`.

"Executed" is not yet proof of effectiveness. For linked device actions the
effect measurement can later evaluate the outcome. High or medium effect can be
rated automatically as a success; no or opposite effect as a failure.
With only a small effect the assessment stays open and requires human
classification. Without suitable measurement data or a linked audit entry there is no
automatic proof.

##### 11.3 Open, rejected and outdated suggestions

An open suggestion with the same key is carried forward on renewed detection:
current values, reasoning, action, time of last detection and
number of occurrences are updated. Already decided entries are not
rewritten afterwards.

A rejection is kept as a decision, but is no general permanent
ban on this kind of recommendation. On later renewed detection a new entry
can arise. For already accepted or executed rule suggestions there are additional
safeguards against duplicate suggestions and duplicate rules.

An expired device action is not executed late. Its deadline is checked before
execution. A later analysis run can update a still-open suggestion
if the situation persists. That is to be distinguished from executing the
old, unchanged expired switching request.

**Validity period and duration are different.** `valid_until` limits the
point in time until which an action may be executed. `duration_s` describes the
proposed duration. From it, the central gateway currently creates no general
timer that afterwards restores the previous device output; see section 14.

#### 12. Safety, conflicts and traceability

##### 12.1 The common path to the hardware

```mermaid
flowchart TD
    A[Manual operation or approved recommendation] --> U[Actor User]
    B[Active rule, also from AI mode] --> V[Actor Automation]
    C[Recommendation autopilot] --> W[Actor AI]
    D[Protective function] --> X[Actor System]
    U --> G[Actuation Gateway]
    V --> G
    W --> G
    X --> G
    G --> S[Safety policy: level, currency, switching interval, runtime, quantities and output limits]
    S -->|Blocked| N[No device action, log result]
    S -->|Allowed or limited| T[Device driver]
    T --> R[Reached state or driver error]
    R --> P[Audit and event]
```

The permitted actors are:

| Level | User | Automation | AI | System |
|---|---|---|---|---|
| 0 | Yes | No | No | Yes |
| 1–3 | Yes | Yes | No | Yes |
| 4–5 | Yes | Yes | Yes | Yes |

Which further checks apply depends on the configuration and kind of action.
For example, the blind-flight lock applies to automatically
measurement-dependent actions when the corresponding timeout is set. User and system actions are
exempt from it. That currently also applies to a recommendation approved by the user;
its additional currency check is the action's validity period.

An output limit is no guarantee that an environmental quantity will be kept. A
fan can be too weak despite maximum power. The safety check limits
requested actions; an exceeded environmental limit value does not automatically create
a missing climate rule. Runtime watchdogs and failure protection are mechanisms of their own.

##### 12.2 Several rules for the same device

Within one rule evaluation the higher priority wins. At equal priority
the higher requested output wins. A rule whose requested output is already
applied can keep defending it under competition without switching again.

Example: the temperature rule wants little exhaust, the higher-priority
humidity rule requests more. As long as the humidity condition holds, the
humidity rule prevails. Which quantity is preferred depends, among other things, on the
priority list of the phase template; by default humidity is ranked before temperature.

This conflict resolution concerns rule proposals within the rule engine. A
time-limited action (an action with a duration, for example an approved recommendation
"exhaust 30 minutes at 70 %"), in contrast, reserves the device: as long as the deadline runs,
no rule switches the device; afterwards the system restores it to the value from before the
intervention. An action without a duration reserves nothing and can be changed again by the next
rule cycle.

<a id="warum-pendelt-meine-abluft"></a>

##### 12.2a Why does my exhaust oscillate? "Holding" explained simply

This section explains step by step what happens when two rules control the same
device and what the system does about it. You need no prior knowledge.

**The picture: two people, one knob.** Imagine a single
volume knob. Two people may turn it. Person A ("temperature") looks at the thermometer
every minute and sets the knob however suits them. Person B
("humidity") looks at the humidity meter and only turns it up strongly when it is too
humid. When B has turned it up and then looks away briefly, A immediately turns the knob
back. After that it is too humid again, and B turns it up again. It goes back and
forth like this. That is exactly the "oscillation".

**What is meant in your system:**

- The knob is the **exhaust**, a fan that runs continuously in percent.
- Person A is the **temperature rule**. It is a *controller* (PID): every minute it
  recalculates how much exhaust the temperature needs and sets that. If it is cool, it wants
  little or no exhaust.
- Person B is the **humidity rule**. It is a *threshold rule*: "If humidity is above
  a limit, exhaust to 50 %."

**What used to go wrong.** The humidity rule applied only *as long as* humidity was above the limit.
The exhaust lowers humidity quickly. After about a minute the value was just under
the limit, and the humidity rule fell silent. At exactly that moment the
temperature rule set the exhaust back to 0 %. Humidity rose, and everything started over.
Example from a real system (limit 66.6 % humidity):

| Time | Humidity | What happens |
|---|---|---|
| 10:14 | 66.6 % | Above the limit: humidity rule sets the exhaust to 50 %. |
| 10:15 | 64.8 % | Just under the limit: humidity rule falls silent, temperature rule sets 0 %. |
| 10:21 | 66.7 % | Above the limit again: exhaust back to 50 %. |

**What the system does now: "holding".** The humidity rule additionally gets a
**release threshold**, by default 3 percentage points below the limit (but never
below the phase's target value). The rule then applies as follows:

1. **Switch on:** humidity rises above the limit (66.6 %). The rule sets the
   exhaust to 50 %.
2. **Hold:** humidity falls but is not yet below the release threshold (for
   example 63.6 %). The rule *holds* the 50 %. The temperature rule may not change
   anything about it during this time, because the humidity rule has priority.
3. **Release:** only when humidity has fallen below the release threshold does the
   rule let go. Now the air is visibly drier, and the temperature rule takes over
   again and controls the exhaust by temperature.

Back to the picture: person B keeps the knob in hand until it is really dry enough
and only then hands it to person A.

**Important details:**

- **Only what the rule set itself.** The rule holds only if the exhaust
  is actually still at its value (50 %). If you change the exhaust by hand, the
  rule does not take it back against your will.
- **When holding ends:** at the latest when humidity reaches the release threshold.
  If it never reaches it (for example because the fan is too weak), the exhaust stays at
  50 %. That is intended, because then the air is still too humid.
- **On/off switches (for example sockets) are not affected.** A humidifier
  on a Shelly socket knows only "on" and "off" and has its own
  on/off rule with two limits. Holding concerns only devices that run in percent,
  above all the exhaust.
- **The note in the consistency check.** The check previously always reported a warning
  when two rules control the same device. If a controller (PID) controls the device together with
  a threshold rule that has a release threshold, this is safeguarded and the check
  shows only a note ("safeguarded") instead of a warning.

**How do I see that it works?** In the action log every switching operation shows the
triggering rule and the reason. If the humidity rule is currently holding, the reason reads for example
"humidity above 66.6, held until below 63.6 (currently 65.1): output is held until
the value reaches 63.6". You then see that the exhaust does not jump back and forth between the humidity value and
the base load but stays at 50 % for a while.

**Important: existing rules have to be regenerated.** The release threshold is stored in the
rule itself. Rules the AI mode generated *before* this change do not have it yet.
Switch the AI mode off and on once (or change the phase)
so that the rules are regenerated. Hand-written rules stay unchanged. For a threshold rule (output in %)
you find in the rule editor under "Automation" the field **Release threshold (optional)**:
enter the limit at which the rule should let go (for "above 66", for example,
63). Empty means the old behavior without holding. For "above" the release threshold must lie below
and for "below" above the threshold; otherwise the editor rejects it.

**What to do if it still oscillates?**

1. Look in the action log: which two rules alternate?
2. If humidity is constantly right at the limit, the limit lies at the system's operating
   point. Then adjust the phase's target range further so that the limit
   no longer lies exactly where your system sits in normal operation.
3. When in doubt, switch off one of the two rules. One rule fewer is better than
   two that work against each other.

##### 12.2b Setting controller coefficients (PID), without prior knowledge

This section is for anyone who has never dealt with controllers.
You find the fields described here under **Settings → [Grow] → card
"Controller coefficients (PID)"**. The values apply only to **continuously controllable devices**
(dimmers, 0–10 V modules); a plain socket knows only on/off and has a
switch-on/switch-off threshold instead (see 12.2a).

**The picture: a shower with a temperature control.** You turn the tap on, the water
is still cold, you turn it further. If you turn too slowly and too little, it takes forever
until it is warm enough. If you turn too hastily and too much, it suddenly gets too hot, you
turn back in a fright, and sway between too hot and too cold for a while before it
settles. Exactly this behavior is what you tune with the five values here: how
forcefully, how patiently and how carefully the system readjusts.

**The five values, in order:**

- **kp: gain.** How strongly the output reacts when the measured value deviates from the
  target. A deviation of 1 °C at `kp = 5` gives an output jump of 5
  percentage points. **Too high:** the system overshoots and oscillates back and forth (as with
  turning the tap too hastily). **Too low:** it barely reacts noticeably, the deviation
  hardly shrinks.
- **ki: persistence.** Compensates a deviation that **persists over time**
  even though kp is already doing something, for example because a device is stuck at its power limit
  and still not sufficient. ki slowly accumulates as long as the deviation
  lasts. **Too high:** the output "runs away" and overshoots the target even
  after the measured value is long since close (you often feel it only with a delay, like
  a shower with a sluggish water heater that stays unimpressed for minutes
  and then suddenly gets too hot). **Too low or 0:** a small but permanent
  deviation from the target is never fully compensated.
- **kd: damping.** Slows down fast changes, a kind of caution against reacting
  too jerkily. In practice with climate sensors usually superfluous, because their
  measured values are slightly noisy anyway and kd would amplify this noise.
  **Leave kd at 0 unless you know exactly why you need it.**
- **Dead zone.** From this deviation from the control point on, the system considers a new command
  not worth the effort: it **keeps calculating**, but sends no new
  value as long as the change would be too small to have any effect at the device.
  **Too small or 0:** the system reacts to every sensor noise, the output ticks
  constantly in tiny steps. **Too large:** the system leaves a noticeable deviation
  untouched for a long time before it intervenes again (see example below);
  since a fix in September 2026 (WP-482), however, it can no longer get stuck
  forever: the calculation continues unchanged inside the dead zone,
  only the sending pauses.
- **Tolerance.** Shifts the actual control point a bit away from the actual
  target value, in the direction in which overshooting is harmless (for a
  heater downward, for a cooler/exhaust upward, for a humidifier/dehumidifier
  correspondingly). The point: the system does not have to control exactly to the point,
  it may rest within the band that is allowed anyway and switches less often.
  **Too large:** the actual control point slides noticeably away from the target value, and in
  combination with a generous dead zone (see below) the system can stop controlling long before
  the target value is reached.

**How dead zone and tolerance interact, and how it can go wrong.** Both
together yield the actual "rest area": control point = target value minus/plus
tolerance, and around this control point once more the dead zone. An example from a
real system: humidity target 60 %, tolerance 3.0, dead zone 2.0. The control point then lies
at 57 % (60 minus tolerance), the dead zone extends from 55 % to 59 %. If humidity
falls to 56 %, noticeably below the actual target of 60 %, it lies in this
rest area, and the system sends no new command for the time being.

**Until September 2026 it stayed that way, forever, until humidity left the
dead zone by itself.** That was a real bug (WP-482, observed on a system: a
humidifier stood at 0 % for eight hours, an exhaust at full output stayed at maximum for hours
despite the target temperature being reached), not intended
behavior: the dead zone froze not only the command but also the internal
calculation. Since the fix the system keeps calculating normally inside the dead zone
and recovers on its own once enough has accumulated to justify a new command.
The rule of thumb still makes sense, because a generous combination
of tolerance and dead zone noticeably **delays** the reaction: **the sum of tolerance and
dead zone should be clearly smaller than the range you still consider acceptable around
the target value.**


**Symptom → cause → what to do:**

| What you observe | Probable cause | What to change |
|---|---|---|
| Device noticeably switches every 1–2 minutes, constantly "ticks" | Dead zone too small, kp too high | Raise the dead zone slightly; if that is not enough, lower kp |
| Device keeps cycling at a 1–3 minute rhythm although dead zone/tolerance are already generous and the measured value, according to the timeline, even lay *inside* the rest area | The smallest possible device step (e.g. 10 % on some AC Infinity controllers) itself overshoots the target, a limit cycle that dead zone/tolerance alone do not resolve (WP-500) | Set "confirmation cycles" (see below) to 2 or 3 instead of raising dead zone/tolerance further |
| Measured value overshoots the target and swings back and forth several times before it settles | kp too high, possibly ki too high as well | Lower kp in small steps (e.g. by a quarter) |
| Measured value approaches the target only very slowly and never quite reaches it | ki too low or 0 | Raise ki carefully, small steps |
| Measured value overshoots the target late but violently, with a delay before intervening | ki too high | Lower ki |
| Device reacts only after an unusually long time although the measured value deviates noticeably from the target (see example above) | Tolerance + dead zone together too large | Reduce the dead zone; if that is not enough, reduce tolerance too |
| Everything seems stable, but control reacts "sluggishly" to real events (door opened, lamp on) | Dead zone too large for the purpose | Reduce the dead zone |

**Recommended procedure, one number after the other:**

1. **Change only one value at a time.** If you change two values at once, you do not know
   afterwards which one had an effect.
2. **Start small.** Change a value by about a quarter to a half, not
   tenfold.
3. **Wait, do not pile on immediately.** A controller needs a few cycles (see
   `sample_interval_s`, usually 60 seconds) until a change visibly takes effect. Look into the action log
   (tab "Device actions" of the timeline) after 10–15 minutes, not
   after 30 seconds.
4. **Read the reason in the timeline, do not guess.** Every controller decision shows
   its calculation there, for example "humidity 56.4 against target 60 (controlled to 57) ·
   deviation +0.53 · P +2.6 I +3.2 D +0.0". P, I and D show exactly which share
   is acting how strongly; that is the best feedback on whether a change went in the
   right direction.
5. **First kp, then ki, usually leave kd alone.** Start with the gain:
   as high as possible without overshooting. Only then use ki, if
   a permanent small deviation remains. Touch kd only if you have
   a concrete reason.
6. **After every change, calculate the rest area once deliberately** (as in the example
   above): control point = target ± tolerance, rest area = control point ± dead zone. If the
   edge of this area lies noticeably further from the target value than you like, tolerance
   or dead zone are too large, regardless of how calm it has become as a result.

**Important:** if climate automation is currently running, a change takes effect immediately: the rule set
is rebuilt with the new values. A device already fixed at an old value
does not move by itself; the effect shows only at the next
rule cycle afterwards.

**Confirmation cycles (humidity controller only, WP-500).** Some devices only know
coarse steps: an AC Infinity controller, for example, switches in steps of ten. In a
small room even the smallest step (10 %) can push humidity so far past the target
that the next control cycle immediately switches back: a cycle
every 1–3 minutes that a more generous dead zone alone does not resolve, because the
overshoot itself is already larger than the dead zone. The "confirmation cycles" value
requires that the same change is requested several times in a row before it is
actually sent: a single outlier is then no longer enough, a sustained need (e.g. because the
door was open) still is. Default `0`
(off, no difference from previous behavior). A value of 2–3 is a
good first attempt; higher makes control noticeably more sluggish.

##### 12.3 Where do I see what happened?

- **Recommendation:** observation, reasoning, expected effect, risk, data,
  confidence and processing status.
- **Automations:** set-up rules, activation, conditions and actions.
- **AI mode:** phase, targets, generated rules and setup notes.
- **Audit/action log:** requested and actually applied output,
  actor, reasoning, limitation, block or driver error.
- **History:** actual output changes and relevant grow events.
- **Backend log:** among other things, reasons for suggestions skipped by the autopilot.

A skipped suggestion is not necessarily a new visible status message on
the recommendation. A change without a new output difference is likewise not a new
visible switching operation. For the question "Why did the system do nothing?"
status, rule conditions and logs therefore have to be looked at together.

#### 13. Level changes and troubleshooting

##### 13.1 What does a level change alter?

Changing the automation level requires admin rights. It changes the permissions
for the following operations but does not automatically rebuild the entire grow.

- **Reset to 0:** normal new automation/AI actions are blocked.
  Devices already running are not blanket-switched off by this.
- **From 0 to 1 or higher:** already active rules can switch again.
- **To 2 or higher:** new recommendations can arise in the next analysis run.
- **To 3 or higher:** suitable accepted recommendations can be executed.
- **To 4 or 5:** still-new, valid device recommendations can be executed by the next
  autopilot run without an individual click.

**A level change does not automatically rebuild AI mode rules.** If the mode was
switched on below level 3, its rules stored disabled at that time
stay disabled at first even after raising. For the active rule set,
rebuild the AI mode and check the activation.

Conversely, active rules generated at level 3 or higher stay active after lowering to
1 or 2: these levels allow normal automation. The label dry run
in the AI mode is derived from the current level and does not replace a check of the
actual activation state of existing rules. For a safe switch into
pure observation, level 0 is therefore decisive; to remove the generated rule set,
switch the AI mode off.

##### 13.2 Why is nothing happening?

| Observation | Check |
|---|---|
| No recommendations | Level at least 2? Grow active? Enough matching measurement data, targets and devices? Analysis cycle already run? |
| Rule present, device does not react | Rule active? Level at least 1? Trigger/conditions met? Device reachable? Measurement present? Cooldown or safety block? |
| Level 3, recommendation accepted, no action | Does it contain an action at all? Was Execute triggered? Is it still valid? Was it blocked? |
| Rule suggestion executed, nothing switches | A newly created rule is disabled at first. Review and activate separately. |
| Level 4, AI does not act | Additional device range set? Suggestion within it? Status still `new`? Concrete, current action present? |
| Level 5, no automatically created rules | Switch on the AI mode separately; level 5 alone creates no rule set. |
| AI mode without effect after raising | Rules possibly still disabled from an earlier dry run; check the rebuild. |
| No threshold in a rule | PID, base load or light schedule? Then the settings are elsewhere. |
| Single action is quickly overwritten | Check active rules for the same device and their priorities. |
| Humidity alarm, but no counteraction | Is there a matching active rule or executable recommendation? An alarm itself switches no fan. |

#### 14. Limits of the current implementation

These points are essential for understanding the actual behavior and
must not be covered up by the name "Full Autopilot":

1. **Level 0 does not stop all analysis.** The background run analyzes active
   grows even at level 0; the level blocks new recommendations and normal automatic
   device actions. The older specification describes a stricter separation here.
2. **Level 3 does not require approval for every rule cycle.** The approval concerns
   recommendations, not already activated permanent rules.
3. **Level 4 checks the additional device range in the recommendation autopilot.**
   AI mode rules are normal automation and do not pass through this special
   range requirement. Configured safety limits apply nevertheless.
4. **Level 5 does not activate any arbitrary new permanent rule.** Rule suggestions are
   created disabled through human adoption; the separate AI mode synthesis
   is a different, explicitly switched-on path.
5. **Proposed duration is not a guaranteed reset timer.** The reviewed
   gateway path hands the driver power and on/off state, but no
   general return to the previous output after `duration_s`. The validity period
   protects against late execution. A later change can come from other rules,
   manual operation or configured protective functions. Statements like "for
   30 minutes" are therefore currently no promise of automatic restoration.
6. **Single actions and permanent rules have no common time reservation.**
   Conflict resolution within the rule engine does not prevent another
   control path from subsequently changing the same output.
7. **A level change does not synchronize existing AI mode rules.** Activation
   and the current display of the dry run can drift apart; see section 13.
8. **Not all recommendation sources use identical target processing.** The PID path
   takes into account the currently processed phase targets. The situational
   humidity recommendation currently reads the raw humidity band of the running phase. It is therefore
   not guaranteed that every recommendation uses the same ramp/night/VPD processing
   as the running control.

The documentation describes these limits; it changes neither runtime code nor
the configuration of the productive system.

#### 15. Sources in the code

The following places are the basis of the description. Comments were compared with the
executed conditions; in case of contradictions this guide describes
the executed code.

| Topic | Source |
|---|---|
| Visible level names and settings | [frontend/app/setup/page.tsx](../../frontend/app/setup/page.tsx), `LEVELS`, `AutonomyForm`, operating scope |
| Older target picture | [docs/SPEC.md](SPEC.md), §3 |
| Permitted actors, safety limits and exceptions | [backend/automation/safety.py](../../backend/automation/safety.py), `ALLOWED_ACTORS_BY_LEVEL`, `SafetyPolicy` |
| Common device execution | [backend/automation/gateway.py](../../backend/automation/gateway.py), `apply` |
| Rule cycle and actor Automation | [backend/automation/scheduler.py](../../backend/automation/scheduler.py), `run_for_grow`, `_to_request` |
| PID target value and rule conflicts | [backend/automation/engine.py](../../backend/automation/engine.py), `_evaluate_pid`, `_resolve_conflicts` |
| Controller behavior | [backend/automation/pid.py](../../backend/automation/pid.py) |
| AI mode pre-check, storage and switching off | [backend/automation/ai_mode.py](../../backend/automation/ai_mode.py), `preflight`, `_store`, `enable`, `disable`, `state` |
| Generated rule types and settings | [backend/automation/synthesis.py](../../backend/automation/synthesis.py) |
| Mandatory roles | [backend/devices/roles.py](../../backend/devices/roles.py), `REQUIRED_ROLES` |
| Recommendations, states, execution and autopilot | [backend/ai/recommendations.py](../../backend/ai/recommendations.py), `generate`, `record`, `execute`, `_execute_rule_suggestion`, `autopilot`, `settle` |
| Approval API and executability | [backend/api/v1/recommendations.py](../../backend/api/v1/recommendations.py), `to_out`, `execute_now`, `_transition` |
| AI tools create suggestions instead of device switching | [backend/ai/tools.py](../../backend/ai/tools.py) |
| Analysis interval and level barriers | [backend/api/main.py](../../backend/api/main.py), `_insight_loop` |
| Level change and phase change | [backend/api/v1/grows.py](../../backend/api/v1/grows.py), `update_grow`, phase change |
| Explicit rebuild | [backend/api/v1/ai_mode.py](../../backend/api/v1/ai_mode.py) |

---

### Email as a delivery channel

Under *Settings → Notifications* you can set up **email** in addition to the webhook.
Required are an SMTP server, a sender and at least one recipient address;
username and password only if the server requires a login.

| Field | Meaning |
|---|---|
| SMTP server | e.g. `smtp.example.com` |
| Port | 587 for STARTTLS (default), 465 for SSL, 25 unencrypted |
| Encryption | `starttls`, `ssl` or `none` |
| Sender | The address the alerts come from |
| Recipients | One or more, separated by commas |

The subject carries severity and cause: "motherplant: WARNING — humidity 68 outside the
phase target range". That is intentional: whoever gets three mails at night decides from
the subject line whether to get up. The body additionally contains grow, affected quantity,
duration and the code, so the mail is usable without the interface.

**The password never leaves again after saving.** Server, port and recipients
do: whoever sets up a system has to be able to see where the alerts go; a
recipient list shown as `***` could not be checked, and a wrong address would otherwise only be noticed
when an alert fails to arrive.

---

## B.9 Insights (`/insights`), discontinued

The "Insights" page no longer exists (WP-427). Its tasks are distributed:

- **Warnings:** the Alerts page (B.10).
- **Recommendations, forecasts and observations** continue to run in the background (see the section
  on the automation levels) but no longer have an overview page of their own.

The descriptions further down in the manual that still refer to `/insights` are
outdated.

---

## B.10 Alerts (`/alerts`)

*Reachable via More → Safety & notifications → Alerts.*

Overview of all warning and fault messages of the selected grow, with the
live indicator at the top right (B.1).

**Two tabs:** **"Open"** (with the number of open alerts) and **"With history"**, which
also lists alerts that have already ended, and a search field ("Search by message or alert type …")
filters the list by text or code.

**Table:** columns *Urgency* (colored label: critical red, warning yellow/orange,
info), *Message* (text with internal code below), *Duration*, *Since*, *Delivery* (per
notification channel, on failure "— not delivered: `<reason>`") and the state
**"open"** or **"ended"**.

An alert cannot be "acknowledged" here; it stays visible in the list until the system
itself recognizes that the cause no longer exists (see note below).

Note below the table: "An alert stays active until the system recognizes that the cause
no longer exists." The alert is therefore ended by the system, not by you.

**Empty states:** "No open alert." (tab "Open"), "No alert has occurred yet."
(tab "With history"), "No alert matches the search."

**Watchdog alerts (WP-448).** Besides the limits and target ranges, the system checks three things that
nobody would otherwise notice, because they lie in the configuration and not in the hardware. They
appear like any other alert (list, notification):

| Code | When | What you can do |
|---|---|---|
| `device_cycling` | An on/off device has switched automatically at least 6 times in the last hour (setting `max_switches_per_hour` in the safety limits, `null` turns the watchdog off). | Widen the phase's control band or raise the device's minimum switching time (Devices → Manage). |
| `targets_inconsistent` | The phase's temperature, humidity and VPD targets together are not achievable, or the VPD target at the target temperature requires a humidity outside the humidity range. | Adjust one of the phase's three target quantities. |
| `power_data_missing` | A device has been created for more than a day but has neither a measured power nor a rated power; its electricity is missing from the cost evaluation. Information only. | Enter the rated power (Devices → Manage). |
| `target_unreachable` | A continuously controlled device has been running at full load for half an hour without reaching its target value (setting `notify_target_unreachable` in the safety limits). The device is at the end of its effect: an exhaust cannot cool the tent below the temperature of the room it draws from, a humidifier cannot humidify beyond that room's humidity. **More power does not help here.** | Set the phase's target value realistically, change the environment (cool/dehumidify the room) or use a stronger device. Letting it keep running only costs electricity. |

---

## B.11 Costs (`/kosten`)

> **Reachable via More → Automation → Energy & costs** (only with controllable devices, B.1).
> The electricity share cannot be calculated without a device time series; water, consumables and
> equipment can be recorded by hand.

Record and review costs, separated into "what this grow consumed" and "what the
system cost overall" (hardware used across several grows). There is
deliberately **no** common grand total of the two because they answer different questions.

Three tabs: **"This grow"**, **"System"**, **"Record"**. The two summary cards sit
above the tabs and are always visible; the item list and the record form belong to their
respective tab.

**Card "This grow":** total amount, below it electricity (calculated from the measured/estimated
consumption, not entered yourself; "no price set" without a stored
electricity price, which can also be **edited** there), an expandable list **"Per device"** with the
electricity costs per socket and, only for categories with actual entries, sorted by amount
in descending order, rows for water, consumables, equipment, other. **Devices
without a measurement and without an entered rated power do not count towards electricity** (see the alert
"Power missing", B.10).

**Card "System":** one-time costs that run across several grows. **Without entries:**
"No costs recorded yet."

**Form "Record costs":**
- **Type** (selection): Water / Consumables (soil, fertilizer, filters) / Equipment (lamp,
  tent, fan) / Other.
- **Belongs to** (selection): "this grow" or "the system"; for type "Equipment" "the
  system" is suggested automatically but can be overridden.
- **Label**, **Amount** (required fields), **Quantity** and **Unit** (optional), **Date**
  (empty = today).
- Button **"Record"**, disabled without a label or amount. Note next to it:
  "Electricity costs are calculated automatically. You do not need to enter them here."

**Lists** per recorded item with **"Edit"** (change fields, save) and
**"Remove"**.

---

## B.12 Comparison (`/vergleich`)

> **Reachable via More → Your grow → "Reports & comparisons".**

Puts key figures of several grows side by side, **without** determining a ranking or a "winner",
because differences can have many causes (duration, variety, season,
attention).

**Card "Choose grows":** checkbox per grow (number, name, status). As long as fewer than
two are chosen: "Choose at least two grows for the comparison."

**Card "Key figures":** table with key figures as rows (with unit and the indication of whether more
or less of it is better) and the chosen grows as columns. Values not recorded
appear grayed out as "not recorded", not as 0. No column is visually
marked as a "winner".

**Card "What limits the comparison":** limitation texts delivered by the server (e.g.
differing durations, missing data); the exact wording depends on the chosen
grows.

---

## B.13 Device actions (tab of the timeline)

> **Reachable via History (Timeline) → tab "Device actions".** The former "Log" page
> (`/audit`) no longer exists (WP-441); the address redirects to the timeline.

Complete log of all requested device actions: who/what changed what and when, for
what reason, with what result and what measured effect. Purely informational. The
timeline (B.4) shows only what was actually switched; **blocked attempts appear only
here.** The tab is thus the answer to "Why didn't the system do X?".

**Table** (last 60 entries): time, trigger (raw as `user`/`automation`/`ai`/`system`,
not translated, with rule name where applicable), device, output change (e.g.
"0 → 80 %"), stated reason (for a limitation or block additionally the limit that
applied), result (raw as `applied`/`clamped`/`blocked`/`failed`/`pending_approval`/
`rejected`; only `applied` and `blocked` are highlighted in color), measured effect (shows
"—" while the evaluation window is still running). Repeated identical operations are
grouped ("×`<n>`") instead of filling the table with repetitions.

**Without entries:** "No device actions have been logged for this grow yet." For a
grow with sensors only this is normal.

---

## B.15 Firmware (`/firmware`)

> **Since WP-200 under "Nodes" (`/knoten`, More → Hardware → Nodes)** as a tab of its own
> "Firmware". The former address `/firmware` redirects there.

Management of known nodes and registered firmware packages, **independent of grows**.

Fixed note at the top: a release is signed when registered, a node accepts only
signed updates and checks the signature **before** it downloads the file. Rolling out
sends only the command; the node downloads and flashes itself, which takes a moment.
**The very first flash does not go this way:** a new node is not yet connected to anything
and must be flashed once via USB; for that there is the first area
(section A.7).

**Important:** merely uploading a package does not flash anything yet; it only makes the update
available. Rolling out is the separate button per node (see below).

**Area "Add new node":** the flow for a freshly plugged-in device, in four
steps (in detail in A.7).

1. **Choose device:** chip and MAC address of the plugged-in devices are shown, **no
   device path**: `/dev/ttyUSB0` is not a property of the device but an order,
   and after a port change the same device has a different name. If a device is already set up
   as a node, that is noted. Button **"Search again"**; searching happens only on click, because
   every search addresses each device individually.
2. **Write firmware:** only versions with a first-install image that
   match the detected device are offered. Progress bar. A mismatched image is
   refused, not written.
3. **What kind of node is it:** identifier, name, grow number, source, WLAN, this
   system's address on the network, and the fitting (sensor type and connection, pre-filled). For
   switching nodes the switching channels below. **An empty password field means
   "unchanged".**
4. **Arrived?:** what the node reported back, what it is still missing, its serial
   output to follow along, and the confirmation. **"Set up" does not mean "arrived":**
   it is confirmed only when the node reports to the system over WLAN.

If a substrate-moisture sensor is switched on, the two buttons
**"In air"** and **"In water"** for calibration appear here additionally.

**Area "Nodes":** per row name/ID, current firmware version (or "not yet reported"),
below it state (**Online** / **In emergency mode** / **Offline**), time of the last report
and the number of sensors on this node. If applicable a green note
"Update available: `<version>`".

**Button "Remove node"**, only for nodes that are **not** online. It takes the node
out of this list; a second click on **"Really remove"** carries it out.

- **It is no intervention on the hardware.** If the node reports again, it reappears
  automatically, with the same identifier. That is why there is no name confirmation here like
  when deleting a grow.
- **A node that still has sensors, devices or cameras attached is not removed.** The
  message states the exact number. These entries need their node as the origin:
  first release the assignment (under Settings, field "Node") or delete the entries.
- **A node that is online right now is not removed.** It would be back in seconds.
  Whoever wants to get rid of it permanently switches it off or takes away its token.

Removing is useful for test boards, mistyped identifiers and nodes that no longer
exist; otherwise they stay in the list forever.

Below, per node, a button **"Roll out update"** (or **"Roll out firmware"** if the
node has not yet reported a version). If there is no release at all for the node type, a note
appears there instead that there is nothing to roll out. A click opens the rollout form:


| Field | Meaning |
|---|---|
| **Release** | Only releases that match the node type. The available update is preselected, otherwise the newest. A version that is already running carries the suffix "(already running)"; re-flashing and downgrades are possible. |
| **Grow** | Must match `GM_GROW_ID` in the node firmware. If it does not, the command lands on a topic the node has not subscribed to, and then passes **without consequence and without an error message**. |
| **Hub address** | The address at which **the node** reaches the hub, not the browser's. The current address with the backend port is suggested and remembered in the browser; behind a reverse proxy or with separate hosts it has to be overridden. |

Button **"Roll out now"** publishes the signed command. The feedback names topic
and version and points out that the node now downloads and flashes itself; the new
version appears in the list only the next time it reports.

A rollout goes to **one** node. With several nodes, repeat the procedure per node.

**Form "Register release":** node type (the build target, e.g. "esp32dev" or
"m5stack-atom"), version (digits only, separated by dots, e.g. "1.5.0"; otherwise not
comparable), notes (optional), file (required). Button **"Register"**, disabled without
file/version.

**A version can carry two files.** The ordinary update image (`firmware.bin`)
goes to a running node; the first-install image (`factory.bin`) also onto an
empty, freshly unpacked device. The first-install image **cannot be uploaded via
this form**; the operator deposits it from the command line when setting up
the system (`devices.firmware_publish`). Whether a release has one is not shown by
the list here; that can only be read from a successful first flash in the area
"Add new node". **The two files can be confused**: they
have the same name and look the same; the system therefore checks both directions and says in
the error message which one was meant.

**List "Registered releases":** node type and version, file size, file name, checksum
(shortened), notes, button **"Remove"** (deletes immediately, without a confirmation dialog).

---

## B.16 Settings (`/setup`)

The central configuration page: the whole system comes into being here. On an
error, all forms show the message verbatim as it comes from the server. After a successful save,
"Saved." appears and stays until the next attempt begins.

**The page is divided into six areas** (tabs below the heading). Only one
area is shown at a time; the last chosen one is remembered until the next visit. As long as
none has ever been chosen, the page starts in the **Overview**.

| Tab | Contains | When you need it |
|---|---|---|
| **Overview** | Next steps, system at a glance | on every visit |
| **Grow** | Create grow, phase, light schedule, experiment | start, phase change |
| **Hardware** | Sensors, cameras: one card each with list and create form; a link to the nodes | setup, occasionally |
| **Safety** | Safety limits, permitted ranges per device, autonomy level | once, then rarely |
| **Notifications** | Channels through which the system reaches you on alerts | once, then rarely |
| **System** | Own password, users, AC Infinity account, retain images, export | rarely |

A number appears on the **Overview** tab as long as mandatory steps are open.

**As long as no grow has been created yet**, no tabs appear; then there is only the
form "Create grow", because everything else depends on it.

**Two patterns that apply across the whole page:**

- **Creating lies below the list.** Sensors, devices and cameras each have *one* card: at the top
  is what exists, below it a collapsed area "… add". From eight entries on,
  the list gets a scroll area of its own so the page does not grow endlessly.
- **What does not work yet is still shown, disabled and with a reason.** A light schedule without a
  phase or safety limits without a sensor appear as a dashed card with the reason in
  plain text and usually a button that leads to where the prerequisite can be met.
  They are deliberately not hidden: a missing card looks like a missing
  function.

The following sections describe the individual cards. The tab under which a card is
found is given with each.

### B.16.1 Overview: "Next steps" and "System at a glance"

*Tab: Overview*

The tab contains two cards.

**"Next steps"** shows what is already set up for a working grow:
grow created, zones, sensors (with a warning if a sensor without a node cannot
receive MQTT values), devices, safety limits (with the warning "running unprotected" if none
are set), autonomy level, running phase. **Every open item has a button
"Do it"** that jumps to the tab where it is done; you do not have to look for it
yourself. Completed items have no button.

When **all** mandatory steps are done, the card is called "Set up" and says so in
plain text ("All mandatory steps are done …"). It does not disappear: an empty spot
would leave open whether really nothing is pending or the display is merely missing.

The same list provides the number on the "Overview" tab; it exists in the code exactly once
(`pflichtSchritte`) so that list and number cannot drift apart.

**"System at a glance"** is a four-line short overview: sensors (created), devices
(registered), cameras (set up), autonomy level (with "monitoring only" at level 0). One button
**"Open"** per row into the responsible tab.

Without any grow there are no tabs and no overview; then only the note
"No grow created yet. Everything else (sensors, devices, safety limits) depends on it
and appears as soon as it exists." appears, and below it the form "Create grow".

### B.16.1a Operating mode

*Tab: Grow · at the very top, before "Create grow"*

Selection **"This system"**: "only observes: measure, evaluate, warn" or "observes
and controls: with switchable devices". Applies **system-wide**, not per grow; wiring
is a property of the tent. Button **"Apply"**.

Whoever switches to "only observes": **every grow goes to automation level 0**, every
automation stops acting. Created devices are kept with their history;
if you later switch back to "observes and controls", everything is there again. The
feedback states how many grows were switched in the process. This setting decides
whether the switching panel, automation, rule assistant, experience, autonomy level and the
device cards of the settings appear at all (B.1).

### B.16.2 Create a grow

*Tab: Grow*

- **Name** (required), **Plants** (number, default 4), **Medium** (text, default "Soil").
- Checkbox **"Create phases (vegetative, flowering) with target ranges"** (default: on):
  automatically creates two phases with prepared target climate values (vegetative 28 days,
  22–25–28 °C / 55–65–72 % humidity; flowering 56 days, 22–25–28 °C / 45–55–62 % humidity).
- Checkbox **"Zone "Room" in addition to Canopy"** (default: on); the zone "Canopy"
  is always created.
- Button **"Create grow"**, disabled without a name. Note: "The running number is assigned
  automatically. The autonomy level is initially 0: nothing is switched until you
  allow it."

### B.16.3 Create a sensor

*Tab: Hardware · same card as B.16.10, under "Add sensor"*

- **Quantity** (selection, e.g. temperature, humidity …), **Zone** (selection, incl. "no
  zone"), **Name** (optional; leaving it empty yields a name from zone + quantity), **Node**
  (selection from known nodes, incl. "no node"; cannot be typed freely), **Offset**
  (calibration, default 0; e.g. "if a sensor reads 1.2 °C too high, enter −1.2 here").
- Without a known node: "No node known yet. Nodes appear here by themselves as soon as they
  report via MQTT; until then the sensor is reached only by values that go to
  the API with its sensor ID."
- If a sensor already exists for the same quantity+zone, a note appears (no error, only a
  note): "There is already a sensor for this quantity and zone. Two sensors of the same
  quantity in one zone are allowed."

### B.16.4 Create a device: dropped here

Devices are **no longer created or edited under Settings** but
entirely under Devices (B.6), tab "Manage" (WP-446/447), so that there are not two
competing places for it. All fields (ID, name, kind, driver, zone, output min/max %,
driver-specific configuration) are in the edit form there.

### B.16.5 Safety limits

*Tab: Safety · disabled without a sensor*

- **Temperature max/min °C**, **Humidity max %**, **Device output max %** (applies to all
  devices), **Sensor timeout s** (see below).
- **Important:** on saving, this form **replaces all** safety settings
  completely. Empty fields are not checked; existing values you did not edit are
  carried along automatically in the background so they are not lost.
- Emergency hold and finer per-device limits cannot be set in this interface,
  only directly via the programming interface.

#### Sensor timeout: the most important setting for a monitoring system

The value says: **how long may a quantity stay silent before the system reports it.**
It does two things, and for most systems the second one counts:

1. **It locks automation.** If all sensors are older than the value, no
   rule switches anymore: whoever sees nothing should not control. Manual interventions remain permitted:
   a human may act blind, a rule may not. *Without switchable devices of your own
   this part has no effect.*
2. **It produces the outage warning.** Every quantity that delivers nothing for longer than the value
   is reported as a warning and delivered through the configured channel.

**An empty field does not mean "default" but: no outage warning.** That is the
most dangerous setting this form knows, because a silent sensor looks on
the dashboard like a stable climate. The last measured number stays there,
unchanged, and nothing says it is from three hours ago. An unchanged number
is precisely what looks reassuring.

**Recommendation: 300 seconds (5 minutes).** The field is pre-filled with it.

| | |
|---|---|
| An ESP32 node typically sends every | 10–15 seconds |
| 300 s therefore correspond to | around 25 missed reports in a row: no coincidence anymore |
| **Shorter** (e.g. 60–120 s) | False alarms: a WLAN dropout or a router restart easily lasts a minute |
| **Longer** (e.g. 1800 s) | A real outage stays unnoticed for half an hour; in that time the temperature in a tent drifts far |

**Rule of thumb:** about **twenty times the send interval** of the slowest sensor,
but at least two minutes. Whoever later adds a sensor with a slower rhythm (a
soil moisture sensor measuring every five minutes) has to adjust the value; otherwise the
system reports an outage that does not exist.

The value applies **per grow**, not per sensor. It is thus the coarse promise "something
is silent"; the fine question of whether a single measurement is still fresh enough for a key figure
is answered by `stale_after_s` on the sensor itself (default 120 s, see B.16.10).

### B.16.6 Permitted ranges per device

*Tab: Safety · disabled without a device*

- Per device a field pair "min %"/"max %". **Without a set range the system does not switch this
  device on its own at autonomy level 4**: empty means "no permitted range",
  not automatically 0–100 %.
- From level 4: "the system switches itself, but only devices for which a range is set here,
  and only within it." Below level 4 these values only limit what rules/approvals
  may switch.

### B.16.7 Autonomy level

*Tab: Safety · disabled without safety limits or without a device*

Selection of the six levels (see table in Part A.9), button **"Apply"**. An explanatory text
directly below says what effect each level concretely has.

### B.16.8 Phase (phase change)

*Tab: Grow*

Shows the running phase, a selection for changing to another created phase, button
**"Change phase"** (disabled if the selection is already the running phase). A change
ends the running phase, sets the target ranges of the new one and enters an event in the
timeline; it is **not simply reversible**.

### B.16.9 Light schedule

*Tab: Grow · disabled without a created phase*

Editable only while a phase is running (the schedule belongs to the phase, not to the device). Fields
**"On"**/**"Off"** (local time, format HH:MM, may span midnight), **"Ramp (min)"**
(default 15, 0 = hard switching). With times filled in, the daylight duration is
shown directly. Button **"Set light schedule"**, button **"Remove schedule"**.

**Important:** a set light schedule **does not switch a device on its own** yet; for that you
additionally need a matching automation rule that reacts to this schedule.

### B.16.10 Manage sensors

Under **More → Sensors**, right at each sensor, are the last measured value with
unit and measurement time as well as the green data-flow bars of the last 24 hours.
The display updates every 30 seconds. The bars count received
measurements; gray, flat sections show gaps. "Not current" follows
the set sensor wait time. Without a node assignment no bar history is
available; the last measured value remains visible. **Edit** is next to it.

*Tab: Hardware · upper part of the same card as B.16.3*

List of existing sensors with an edit area: name, zone, node, offset, "Stale after
(s)". Actions: **Save**, **Decommission/Reactivate** (keeps measurements, merely delivers
no new ones), **Delete** (two-step pattern, see B.1).

**Reusing a sensor from a deleted grow:** under **Adopt existing sensor**
appear sensors that are currently not assigned to any grow. First choose
the new grow at the top, then the sensor and **Assign to this grow**. The detailed
guide with an example is in [B.17](#grows-loeschen).

### B.16.11 Manage devices: dropped here

See B.16.4: managing devices (including the driver-specific configuration, which, unlike
before, can now be edited **there too**) happens entirely under Devices
(B.6), tab "Manage".

### B.16.12 Users

*Tab: System*

**Visible only for the role "owner".** List of existing users with a role selection right in
the row (takes effect immediately) and a button "disable"/"enable" (your own access and the last
remaining owner cannot be disabled). Form for a new user: name,
password (at least 10 characters), role. There is **no** delete function for users, only
disabling, so that the origin of every log entry stays traceable.

### B.16.13 Alert delivery

*Tab: System*

List of configured channels with a status dot, button **"Test message"** (tests delivery
immediately), **"disable"/"enable"**, **"remove"**. Shows the time of the last
successful and failed delivery. New channel: name, webhook URL, minimum
severity (from info / from warning / critical only). A previously set secret (e.g. in
the webhook configuration) appears empty when editing; leaving it empty changes nothing about it.

### B.16.14 Retain images

*Tab: System*

Preview of the automatic photo cleanup rule: number of images that would be removed
on the next run, number that remain as a daily image, number of protected images. Button **"Clean
up now"**, **cannot be undone**. The retention period itself can only be set
via a server setting (`MOTHERPLANT_IMAGE_RETENTION_DAYS`, Part A.10), not via
this interface.

### B.16.15 Experiment

*Tab: Grow*

Checkbox "This grow is an experiment"; only then appear: question (free text, what
the grow should answer), baseline (selection of another grow as comparison), primary
metric (selection from the key figures the system can actually measure). The result appears
afterwards on the dashboard (B.2).

### B.16.16 Add a camera

*Tab: Hardware · same card as B.16.17, under "Add camera"*

If a camera driver is missing, the create button is disabled with the note "No
camera driver is loaded." Fields: ID (required), name (empty → ID), zone, driver (selection with
description), "Capture every … minutes" (empty = no interval capture), "Daily image at …
o'clock" (empty = no daily reference image), selection **"Do not capture at night"** (default:
off), which, when enabled, switches capture off in a time window **"Night rest from"**/**"Night rest until"**
(local time); useful for cameras without infrared.

**Two drivers are available:**

| Driver | What for |
|---|---|
| `simulation` | Without hardware: generates images with growing area, always available (Spec §49). |
| `v4l2` | A real USB webcam on the hub computer (UVC standard, e.g. plugged into a Raspberry Pi or NUC via USB). |

**Setting up a USB camera (`v4l2`):**

1. Plug in the camera via USB. **Nothing more has to be done on the host**: no path to look up,
   nothing to enter in `.env`. The hub may access video devices via
   `device_cgroup_rules: "c 81:* rmw"` in `docker/docker-compose.yml`,
   finds them via `/sys/class/video4linux` and creates the device file
   itself. If the backend service still runs from an older Compose file, run once
   `docker compose -f docker/docker-compose.yml up -d backend`.
2. On `/setup`, tab **Hardware**, under "Add camera": the field **Camera**
   searches on opening and lists the connected ones with plain names. Select, assign ID and name.
   Optionally `width`/`height` (default 1920×1080);
   `v4l2-ctl --list-formats-ext` shows which resolutions the device actually
   supports in MJPG.
3. Only what delivers **MJPG** is offered: a webcam often creates several nodes
   (image, metadata, possibly infrared for Windows Hello), and only one of them delivers
   images. The search shows the others with a reason instead of concealing them.
4. What is stored is the camera's **identifier** (`046d:085e:7AC013F9:0`: manufacturer,
   model, serial number, node), not `/dev/video0`. A port change alters the number,
   not the serial number: the setup survives it. A fixed path remains possible via the
   field `device` but is not recommended.
5. "Capture now" (B.16.17) tests the connection immediately. An error message names the
   cause in plain text (camera not found, no permissions, wrong resolution,
   timeout).

### B.16.17 Cameras (management)

*Tab: Hardware · upper part of the same card as B.16.16*

Visible only with at least one camera. Per camera: name, driver, zone, schedule, button
**"Capture now"** (immediate capture), last image as a preview, total number of
captures, where applicable the error message of the last failed capture. Edit, decommission,
remove as with sensors/devices.

### B.16.18 Export data

*Tab: System*

- **"Download entire grow"**: a ZIP file with manifest, all tables and images.
- List of individual datasets/tables with row/column count and download as CSV and NDJSON;
  a Parquet link appears only if this format is actually available.
- Expandable area **"What is not included"**: names verbatim which data is missing.
- Additional link **"Manifest as JSON"**.

All data of your own grow can thereby be taken along completely at any time.


<a id="grows-loeschen"></a>

## B.17 Rename and delete a grow, and reuse sensors

### Grow tasks

The menu item **Grow** opens the selected grow. The header shows name, status and
current phase. The entry opens **Current phase** directly. The other task tabs
lead to **Target ranges & light**, **Humidity control**, **Templates**, **Measuring points** and
**Grow data**. If several grows exist,
the selection stays visible in the page header and in the address.

**Measuring points** describe sensor positions within a grow, for example plant canopy
and room. A single sensor works without an additional measuring point. On removal,
the interface shows how many sensors and devices lose their location assignment;
the technical identifier is in an expandable detail.

Under **Templates** the phase sequence can be viewed before applying. Replacing
existing phases requires a second, explicit step. Via
**Edit selected template** the editor opens for metadata, all phases,
day/night targets, ramps, light schedules, priorities and safety limits. A
bundled template is saved as a copy of your own; for a template of your own
a new version is created. Running grows do not change automatically through editing the
template.

### Renaming a grow

The name is only a label; you can change it at any time.

1. Open **Manage grow** (next to the grow selection on the start page) or
   **More → Manage grow**.
2. Select the grow.
3. In the card **Name** change the field and click **Save name**.

**What does not change as a result:** measurements, photos, timeline, phases, sensors and
devices stay unchanged with this grow; they hang on its number, not on the name.
The number itself (`#3`) also stays.

**A note on deleting:** the safety question on permanent deletion asks for the
**current** name. If you rename, type the new one afterwards.

### Deleting an old grow

A **grow** is a single run with its measurements, photos and notes.
Your temperature sensor, in contrast, can accompany many runs. That is why you can delete an
old grow and then use the same sensor for a new grow.
For the following steps you need no terminal and no programming knowledge.

### First decide: just finish or really delete?

| Your wish | Matching action | What happens to the previous data? |
|---|---|---|
| The run is finished; I still want to look at photos and values later. | **Complete grow** | The data is kept. |
| I ended the run early and want to keep the records. | **Abort grow** | The data is kept. |
| I no longer need the old run and want to remove its data. | **Permanently delete grow with all data** | The data is removed from the application. There is no recycle bin. |

**You do not have to delete the old grow just for a new grow.** If you are still unsure,
complete it first and keep its records.

### Step by step: deleting an old grow

**Directly from the start page:** next to the grow selection you find **Manage grow**.
It opens the management already with the displayed grow. Via **Back to
grow** you return to the start page. Alternatively, the following path goes via More.

1. In the navigation open **More**. On a phone this item is at the bottom.
2. Open **Manage grows**.
3. Under **Select grow** choose the old run. Check **number and name** so
   you do not accidentally select a different grow.
4. If it is still running, first click **Complete grow** or **Abort grow**.
   This step alone deletes nothing yet. The delete area then appears.
5. Read the overview under **Delete permanently**. It says, for example, how many
   images, measurements and timeline entries are affected. First back up the photos or
   records you want to keep; an export is under
   **More → Grow settings → System → Export data** (B.16.18).
6. In the confirmation field enter the **full name exactly as displayed**,
   including spaces and capitalization. If your grow is called, say,
   "Summer 2026", enter `Summer 2026`. The number is part of it only if it is actually
   part of the name.
7. Only when the name matches does **Permanently delete grow with all data** become clickable.
   Check the name one last time and click it.
8. Wait for the success message. The grow then disappears from the list.
   If you had selected it on another page beforehand, a remaining grow is selected
   after the grow list refreshes.

As long as you have not carried out step 7, you can simply leave the delete area.

### What is deleted, what remains?

**The data of this grow is deleted:** its photos including the stored
image files and image analyses, measurements and curves calculated from them, phases and
target ranges, notes and events in the timeline, notes and recommendations,
alerts, logs, cost and device histories as well as its automations and own
notification settings. The records of other grows are kept.

**Your hardware stays set up:** sensors, cameras and controllable devices are
not deleted from the hardware list. They are deactivated and no longer assigned to the old grow.
"Deactivated" here means: the software does not use them further for now. That is not
switching off their power supply. Devices that are still switched on and
assigned must be switched off via device control before the grow is deleted;
otherwise the application names this reason and prevents the deletion.

Shared templates and general settings are also kept. Files already
downloaded, messages already sent and existing **backups** are not
deleted along with it. A backup is a separately stored copy; if you restore an old
backup, it may also contain the deleted grow again.

### Step by step: using the retained sensor in the new grow

Example: you deleted "Summer 2026" and now want to use your existing
temperature sensor for "Autumn 2026".

1. If not yet done, create the new grow via **More → Start new grow**.
2. Open **More → Sensors & cameras**.
3. Select **the new grow at the top**, in the example "Autumn 2026". If there is only one grow,
   no additional selection field is shown.
4. In the **Sensors** area look for **Adopt existing sensor**.
5. Under **Select sensor** choose the desired sensor.
6. Click **Assign to this grow**. The sensor then appears in the
   sensor list of the new grow and is activated again.
7. If you want to specify a measuring location, open **Edit** on the sensor and choose
   a **zone** of the new grow. A zone designates the measuring location, for example the area
   above the plants. The zone of the old grow is not carried over.
8. On the grow start page check whether new measurements arrive. That can take until the next
   regular measurement. The sensor and its connected sensor node must be
   reachable and switched on for that.

You do not have to create the sensor again. Its connection settings and its
**calibration** are kept. Calibration here means a stored correction
for the measurement, for example a compensation of 0.5 °C. The deleted measurements of the old grow
do not come back through the reuse; new measurements belong to the new grow.

The selection **Adopt existing sensor** applies to sensors. It does not automatically adopt cameras
and controllable devices.

### If something does not work

| What you see | What you can do |
|---|---|
| The delete button stays gray. | Check the full grow name in the confirmation field. During a delete operation in progress the button also stays disabled. |
| Only "Complete grow" or "Abort grow" appears. | End the grow first with one of these actions. Then the permanent deletion can be confirmed. |
| The necessary rights are missing. | With login enabled, only an administrator or owner may delete a grow completely. Ask the person who manages your system. |
| Assigned devices are still switched on. | Switch them off via device control and try the deletion again. |
| "The image files are still being cleaned up in the background." | The grow data is already deleted, but not all files are removed yet. Leave the application running; it retries the file cleanup. If the problem persists, have the system checked for storage or access errors. |
| "Adopt existing sensor" is missing or my sensor is not in it. | The selection shows only sensors without a grow assignment. Check whether the old grow was really deleted and not merely completed. Also check whether you selected the right new grow. |
| No values arrive after adopting. | Check the power supply and connection of the sensor or its sensor node. Check the settings under **Edit**; do not hastily create a second entry for the same sensor. |
