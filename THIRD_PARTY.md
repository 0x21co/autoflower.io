# Drittlizenzen

AutoFlower steht unter der [AGPL-3.0](LICENSE). Dieses Projekt benutzt die unten
aufgeführten Bibliotheken, jede unter ihrer eigenen Lizenz. Der Stand wurde mit
`pip-licenses` (Backend-Image) und `license-checker` (Frontend, nur Produktions-Abhängigkeiten)
erhoben; bei neuen oder aktualisierten Abhängigkeiten ist die Liste neu zu erzeugen.

## Hinweise zu einzelnen Lizenzen

- **`esptool` (GPL-2.0-or-later):** wird zum Flashen von ESP32-Nodes aufgerufen
  (`python -m esptool`) und ist mit der AGPL-3.0 kombinierbar.
- **`certifi` (MPL-2.0):** unverändert eingebunden; Änderungen an dessen Dateien müssten
  unter der MPL offengelegt werden.
- **`@img/sharp-libvips-*` (LGPL-3.0-or-later):** unveränderte Binärbibliothek von `sharp`
  (Next.js-Bildoptimierung). Wer das Docker-Image weitergibt, gibt diesen Lizenzhinweis mit.
- **`caniuse-lite` (CC-BY-4.0):** Browser-Kompatibilitätsdaten von Alexis Deveria und
  Contributors, https://github.com/browserslist/caniuse-lite.
- **Firmware (`firmware/esp32`):** PlatformIO-Plattform `espressif32` und Bibliotheken wie
  `PubSubClient` bringen eigene Lizenzen mit; diese sind hier noch nicht einzeln erfasst.

## Backend (Python)

| Paket | Version | Lizenz |
|---|---|---|
| aiomqtt | 2.3.0 | BSD License |
| alembic | 1.14.0 | MIT License |
| annotated-doc | 0.0.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| argcomplete | 3.7.2 | Apache Software License |
| asyncpg | 0.30.0 | Apache Software License |
| bitstring | 5.0.0 | MIT License |
| certifi | 2026.10.23 | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.2 | MIT |
| click | 8.5.0 | BSD-3-Clause |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause |
| ecdsa | 0.19.2 | MIT |
| esptool | 4.8.1 | GNU General Public License v2 or later (GPLv2+) |
| execnet | 2.1.2 | MIT |
| fastapi | 0.141.1 | MIT |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT License |
| httpcore | 1.0.9 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| httpx | 0.28.1 | BSD License |
| idna | 3.20 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| intelhex | 2.3.0 | BSD License |
| Mako | 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| mypy | 1.14.1 | MIT License |
| mypy_extensions | 1.1.0 | MIT |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| paho-mqtt | 2.1.0 | EPL-2.0 OR BSD-3-Clause |
| pillow | 11.3.0 | MIT-CMU |
| pluggy | 1.7.0 | MIT License |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.10.4 | MIT |
| pydantic-settings | 2.7.1 | MIT |
| pydantic_core | 2.27.2 | MIT License |
| pyserial | 3.5 | BSD License |
| pytest | 8.3.4 | MIT License |
| pytest-asyncio | 0.25.0 | Apache Software License |
| pytest-xdist | 3.6.1 | MIT License |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-json-logger | 3.2.1 | BSD License |
| python-multipart | 0.0.32 | Apache-2.0 |
| PyYAML | 6.0.2 | MIT License |
| reedsolo | 1.7.0 | MIT No Attribution License (MIT-0); The Unlicense (Unlicense) |
| reportlab | 5.0.1 | BSD License |
| ruff | 0.8.6 | MIT License |
| six | 1.17.0 | MIT License |
| SQLAlchemy | 2.0.36 | MIT License |
| starlette | 1.6.0 | BSD-3-Clause |
| tibs | 2.0.2 | MIT License |
| types-PyYAML | 6.0.12.20241230 | Apache Software License |
| typing-inspection | 0.4.4 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uvicorn | 0.34.0 | BSD License |
| uvloop | 0.23.0 | Apache Software License; MIT License |
| watchfiles | 1.3.0 | MIT License |
| websockets | 17.4 | BSD-3-Clause |

## Frontend (npm, Produktion)

| Paket | Lizenz |
|---|---|
| @img/colour@1.1.0 | MIT |
| @img/sharp-libvips-linux-x64@1.3.3 | LGPL-3.0-or-later |
| @img/sharp-libvips-linuxmusl-x64@1.3.3 | LGPL-3.0-or-later |
| @img/sharp-linux-x64@0.35.4 | Apache-2.0 |
| @img/sharp-linuxmusl-x64@0.35.4 | Apache-2.0 |
| @next/env@16.3.6 | MIT |
| @next/swc-linux-x64-gnu@16.3.6 | MIT |
| @next/swc-linux-x64-musl@16.3.6 | MIT |
| @swc/helpers@0.5.23 | Apache-2.0 |
| atob-lite@2.0.0 | MIT |
| baseline-browser-mapping@2.11.19 | Apache-2.0 |
| caniuse-lite@1.0.30001810 | CC-BY-4.0 |
| client-only@0.0.1 | MIT |
| detect-libc@2.1.2 | Apache-2.0 |
| esptool-js@0.5.4 | Apache-2.0 |
| nanoid@3.3.18 | MIT |
| next@16.3.6 | MIT |
| pako@2.2.0 | (MIT AND Zlib) |
| picocolors@1.1.1 | ISC |
| postcss@8.5.23 | MIT |
| react-dom@19.3.0 | MIT |
| react@19.3.0 | MIT |
| scheduler@0.28.0 | MIT |
| semver@7.8.5 | ISC |
| sharp@0.35.4 | Apache-2.0 |
| source-map-js@1.2.1 | BSD-3-Clause |
| styled-jsx@5.1.6 | MIT |
| tslib@2.8.1 | 0BSD |
