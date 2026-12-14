<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="backend/static/assets/openairtwin_logo_dark.png">
  <source media="(prefers-color-scheme: light)" srcset="backend/static/assets/openairtwin_logo.png">
  <img src="backend/static/assets/openairtwin_logo.png" alt="OpenAirTwin" width="540">
</picture>

<p><strong>Open-Source 3D Digital Twin Platform for Wireless Communication, Sensing, and AI Research</strong></p>

<p>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-green"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-blue">
  <img alt="Sionna RT 2.2.0" src="https://img.shields.io/badge/Sionna_RT-2.2.0-brightgreen">
  <a href="https://github.com/HKUOpenSource/OpenAirTwin/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/HKUOpenSource/OpenAirTwin/actions/workflows/ci.yml/badge.svg"></a>
</p>

<p>
  <a href="https://hkuopensource.github.io/OpenAirTwin/">Website</a> ·
  <a href="https://hkuopensource.github.io/OpenAirTwin/architecture/">Architecture</a> ·
  <a href="docs/development.md">Development</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="LICENSE">License</a>
</p>

</div>

**OpenAirTwin** simulates wireless propagation and sensing in real-world 3D city scenes.
Its browser-based workstation combines **React** and **Three.js** with
CPU and GPU ray tracing powered by **Sionna RT 2.2.0**.

<p align="center">
  <img src="backend/static/assets/openairtwin_showcase.png" alt="OpenAirTwin workbench interface" width="100%">
</p>

## Features

- **[3D City Scenes](#open-your-first-area)** — Explore the Hong Kong LoD3 scene from Open3Dhk or build LoD1 scenes wherever GlobalBuildingAtlas provides coverage.
- **Link Analysis** — Inspect multipath geometry, received power, channel impulse responses, and power delay profiles between antenna arrays.
- **Mobility Simulation** — Track channel changes along 3D trajectories with synchronized metrics and path playback.
- **Radio Map** — Visualize coverage and path gain across urban terrain.
- **DeepMIMO Dataset Export** — Export site-specific channel datasets in DeepMIMO format for wireless AI research.
- **OFDM Radar Sensing** — Simulate monostatic and bistatic radar in urban scenes with moving UAVs.

## Quick Start

For a source installation, use Python 3.11+ and npm 10+. We recommend
Node.js 22 (22.13.0 or later) or 24. Ray tracing uses an NVIDIA GPU with
CUDA or a CPU with LLVM. See [installation details](#installation-details)
for CPU setup.

### macOS / Linux

```bash
git clone https://github.com/HKUOpenSource/OpenAirTwin.git
cd OpenAirTwin
python3 install.py --with-sample-scene
set -a; . ./.oat-env; set +a
./.venv/bin/python -m backend.server
```

### Windows PowerShell

```powershell
git clone https://github.com/HKUOpenSource/OpenAirTwin.git
Set-Location OpenAirTwin
py -3.11 install.py --with-sample-scene
. .\.oat-env.ps1
.\.venv\Scripts\python.exe -m backend.server
```

Open [http://127.0.0.1:8090](http://127.0.0.1:8090) in Chrome or Chromium
with WebGL2. For the Hong Kong sample, select one or more tiles on the map
and choose **Load Selected Tiles** to enter 3D.

The server listens on `127.0.0.1` by default and has no built-in authentication.
Use an authenticated reverse proxy for access from other machines.

<a id="installation-details"></a>
<details>
<summary><strong>Installation details and troubleshooting</strong></summary>

Prebuilt release archives include the Workbench bundle and run without Node.js.
For all installer options, run `python3 install.py --help`.

**CPU setup** — Install LLVM and pass `--cpu` to the installer.

- **macOS** — `brew install llvm && python3 install.py --cpu --with-sample-scene`
- **Ubuntu / Debian** — `sudo apt update && sudo apt install -y llvm && python3 install.py --cpu --with-sample-scene`
- **Windows** — Install LLVM from [LLVM releases](https://releases.llvm.org/download.html), then run `py -3.11 install.py --cpu --with-sample-scene` in a new PowerShell window.

**Troubleshooting**

- Run `python3 install.py --doctor` if CUDA or LLVM initialization fails.
- If `npm ci` reports `EACCES` inside the npm cache, point `npm_config_cache` at a writable directory for this shell and rerun the installer.
- If solver controls are disabled, open **Map** and load at least one tile.
- Source `.oat-env` (or `.oat-env.ps1` on Windows) before starting the server.

</details>

### Open your first area

1. On the entry map, choose **Explore world → New area**. Search for a
   place or enter coordinates such as `22.543, 114.054` for Futian, Shenzhen.
2. In **Centre & radius**, click a point on the map and set **Radius (m)** to
   `500` for a 1 × 1 km square. **Data access** defaults to **On demand**.
3. Choose **Review area** to check the estimated download, then select
   **Prepare scene** or **Prepare from cache**.
4. In **My scenes**, select the area and choose **Switch scene**. On the
   entry map, choose **Load Selected Tiles** to enter 3D.

Switching scenes clears device placements and results for everyone on the server.

**On demand** retrieves the index and data blocks for your selection.
**Full download** caches complete 5° tiles for offline reuse and lets you
exclude ODbL footprints.

See the [Global Scene Explorer guide](docs/gba-buildings.md#global-scene-explorer)
for scene management and the [CLI guide](docs/gba-buildings.md#acquisition-workflow)
for scripted imports.

**Data licenses** — GlobalBuildingAtlas heights and Part II footprints use
CC BY-NC 4.0 (non-commercial). Part I footprints use ODbL 1.0. Both parts
are included by default. See the [scene data terms](docs/data-licenses.md#globalbuildingatlas-gba).

### Updating an existing checkout

<details>
<summary>Rebuild the Workbench and update Python dependencies</summary>

Stop the server and update your checkout. Run the commands for your
platform, then reload the browser. Add `--cpu` or `--gpu <index-or-uuid>`
to the installer command if needed.

**macOS / Linux**

```bash
python3 install.py --rebuild-workbench --no-sample-scene
set -a; . ./.oat-env; set +a
./.venv/bin/python -m backend.server
```

**Windows PowerShell**

```powershell
py -3.11 install.py --rebuild-workbench --no-sample-scene
. .\.oat-env.ps1
.\.venv\Scripts\python.exe -m backend.server
```

</details>

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="backend/static/assets/openairtwin_architecture_dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="backend/static/assets/openairtwin_architecture.svg">
    <img src="backend/static/assets/openairtwin_architecture.svg" alt="OpenAirTwin system architecture" width="100%">
  </picture>
</p>

Explore modules and dependencies in the [Interactive Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/) or open the [local copy](docs/openairtwin-architecture.html).

## Configuration

Set environment variables before starting the server to choose a host,
port, or scene directory.

```bash
OAT_HOST=127.0.0.1 OAT_PORT=8090 OAT_SCENE_ROOT=/path/to/scene ./.venv/bin/python -m backend.server
```

See [runtime settings](backend/config.py) for the full list of `OAT_*` options.

## Development

### Project Layout

```text
.
├── backend/       # Python HTTP server, Sionna RT 2.2.0 solvers, job managers, scene pipeline, and UI assets
├── workbench/     # React, TypeScript, and Astryx workstation UI source
├── website/       # Official landing page, interactive 3D Lab, and embedded architecture docs
├── docs/          # Architecture map, development guide, data notices, and UI contracts
├── tests/         # Python unit/integration suites and Playwright browser tests
├── tools/         # Scene build, local launch, and packaging utilities
└── install.py     # Cross-platform environment installer and diagnostics
```

Run the Workbench checks and Python tests from the repository root after installation.

```bash
npm --prefix workbench ci && npm --prefix workbench test
./.venv/bin/python -m pip install -r requirements-test.txt
./.venv/bin/python -m pytest -q tests/
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/development.md`](docs/development.md) for contributor setup, UI conventions, and additional test suites.

## Citation

If you use OpenAirTwin in your research, please cite the software.

> Wang, Z., Zhou, Z., &amp; Zhao, Z. (2026). OpenAirTwin (Version 1.2.0) [Computer software]. https://github.com/HKUOpenSource/OpenAirTwin/releases/tag/v1.2.0

```bibtex
@software{wang2026openairtwin,
  author  = {Wang, Zhaolin and Zhou, Zihao and Zhao, Zongyao},
  title   = {OpenAirTwin},
  version = {1.2.0},
  year    = {2026},
  url     = {https://github.com/HKUOpenSource/OpenAirTwin/releases/tag/v1.2.0},
  license = {Apache-2.0}
}
```

Machine-readable citation metadata is available in [`CITATION.cff`](CITATION.cff).

## License

OpenAirTwin is released under the **Apache License 2.0**. See [`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for software notices, and [`docs/data-licenses.md`](docs/data-licenses.md) for scene data and 3D model terms.
