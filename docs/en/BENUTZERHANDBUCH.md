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

> **Translation in progress.** This English version is complete up to and including section B.4a (Camera). Sections B.5 onwards (Images, Devices, Rules, Experience, Alerts, Energy & costs, Reports, Nodes, Manage grows and the rest of Part B) are still to be translated; until then see the [German original](../BENUTZERHANDBUCH.md) from `## B.5 Bilder` onwards.

