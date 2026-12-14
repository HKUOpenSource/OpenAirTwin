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

**OpenAirTwin** is an open-source 3D digital twin platform for physics-based wireless communication, sensing, and AI research. Built on **Sionna RT 2.2.0**, **Three.js**, and a **React** web workstation, it pairs real-world 3D city geometry with GPU- and CPU-accelerated ray tracing for propagation analysis, mobility, coverage mapping, DeepMIMO dataset generation, and OFDM radar sensing.

<p align="center">
  <img src="backend/static/assets/openairtwin_showcase.png" alt="OpenAirTwin workbench interface" width="100%">
</p>

## Features

- **3D City Digital Twin** — Load real-world 3D urban tiles on demand, including buildings, terrain, infrastructure, and vegetation, for site-specific ray tracing.
- **[Global Building Data](#open-your-first-area)** — Prepare a GlobalBuildingAtlas scene on demand or cache full tiles for reuse. Keep the Hong Kong LoD3 scene available alongside it.
- **Link Analysis** — Compute 3D multipath propagation between configurable Tx/Rx antenna arrays, and inspect ray geometry, received power, CIR, and power delay profiles.
- **Mobility Simulation** — Evaluate time-varying multipath channels along 3D trajectories with synchronized per-step metrics and interactive path playback.
- **Radio Map** — Generate terrain-following coverage and path-gain heatmaps across dense urban scenes for blockage and deployment analysis.
- **DeepMIMO Dataset Export** — Export site-specific, ray-traced channel datasets over custom 3D regions of interest in standard DeepMIMO format for wireless AI research.
- **OFDM Radar Sensing** — Simulate monostatic and bistatic urban radar with moving 3D UAV targets, physical RCS and clutter modeling, range–Doppler processing, and CA-CFAR detection.

## Quick Start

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

Open **`http://127.0.0.1:8090`** in a desktop browser with WebGL2 support (recommended viewport `≥ 1280 × 720`). By default, the server binds to `127.0.0.1` without authentication; place it behind an authenticated reverse proxy before exposing it beyond localhost.

<a id="installation-details"></a>
<details>
<summary><strong>Requirements, CPU Setup, Installer Flags, and Troubleshooting</strong></summary>

- **Runtime** — Use Python `3.11+`, Chrome or Chromium with WebGL2 support (`≥ 1280 × 720`), and either an NVIDIA GPU for CUDA acceleration or LLVM for CPU-only execution.
- **Source builds** — Use Node.js 22 (22.13.0 or later) or Node.js 24 with npm 10+. CI uses Node.js 22.13.0 and npm 11.9.0. Prebuilt release archives include the Workbench bundle and need no Node.js installation.
- **CPU-only setup:** Install LLVM first, then pass `--cpu`:
  - **macOS:** `brew install llvm && python3 install.py --cpu --with-sample-scene`
  - **Ubuntu / Debian:** `sudo apt update && sudo apt install -y llvm && python3 install.py --cpu --with-sample-scene`
  - **Windows:** Install LLVM from [LLVM releases](https://releases.llvm.org/download.html), then run `py -3.11 install.py --cpu --with-sample-scene` in a new PowerShell window.
- **Installer flags (`python3 install.py --help`):** `--with-sample-scene` / `--no-sample-scene`, `--rebuild-workbench` / `--skip-workbench`, `--cpu`, `--gpu <index-or-uuid>`, `--yes`, `--doctor`, `--recreate-venv`, and `--dry-run`.
- **Troubleshooting:**
  - Run `python3 install.py --doctor` if CUDA or LLVM initialization fails.
  - If `npm ci` reports `EACCES` inside the npm cache, point `npm_config_cache` at a writable directory for this shell and rerun the installer.
  - Select and load at least one scene tile (`11_SW_7A-D`) in **Map** if solver controls appear disabled.
  - Source `.oat-env` (or `.oat-env.ps1` on Windows) before starting the server.

</details>

### Updating an existing checkout

Stop the server and update your checkout. If a previous Workbench build
still passes its integrity check, the installer reuses it. Rebuild after a
frontend update, especially if **Explore world** or **On demand** is missing.
The same command updates the Python packages in `.venv`, including PyArrow
and Shapely. Keep your usual `--cpu` or `--gpu` option if needed.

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

Reload the browser after restarting. Existing scenes keep their original
meshes. See [footprint refinement](docs/gba-buildings.md#lod1-footprint-refinement-and-quality-checks)
to prepare a new version of a saved area.

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="backend/static/assets/openairtwin_architecture_dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="backend/static/assets/openairtwin_architecture.svg">
    <img src="backend/static/assets/openairtwin_architecture.svg" alt="OpenAirTwin system architecture" width="100%">
  </picture>
</p>

Explore the full dependency graph, feature boundaries, and module layout in the **[Interactive Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/)** (source: [`docs/openairtwin-architecture.html`](docs/openairtwin-architecture.html)).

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

## Configuration

The bundled sample scene includes four Open3Dhk tiles (`11_SW_7A`, `11_SW_7B`, `11_SW_7C`, and `11_SW_7D`). Override runtime settings via environment variables before launching the server:

```bash
OAT_HOST=127.0.0.1 OAT_PORT=8090 OAT_SCENE_ROOT=/path/to/scene ./.venv/bin/python -m backend.server
```

See [`backend/config.py`](backend/config.py) for all `OAT_*` options and validation bounds, and [`docs/data-licenses.md`](docs/data-licenses.md) for third-party spatial data and 3D UAV model licensing terms.

## GlobalBuildingAtlas Data

Explore buildings outside Hong Kong with GlobalBuildingAtlas (GBA). Each
area becomes a separate LoD1 scene built from footprints and estimated
heights. The original Hong Kong LoD3 scene stays available.

### Open your first area

1. From the entry map, choose **Explore world → New area**. Search for a
   place or enter WGS84 coordinates such as `22.543, 114.054` for Futian.
2. Set **Radius (m)** to `500` for a 1 × 1 km square, or draw a **Rectangle**.
   Under **Data access**, leave **On demand** selected.
3. Choose **Review area** and check the estimated download. Use **Edit area**
   to change the selection or access mode. Confirm with **Prepare scene**
   or **Prepare from cache** if offered.
4. In **My scenes**, select the prepared area and choose **Switch scene**.
   On the entry map, choose **Load Selected Tiles** to enter 3D.

Switching scenes resets the workspace for everyone on the server. In 3D,
the [Basemap switch](docs/gba-buildings.md#basemap-controls) changes only
the map display. The buildings and simulation stay in place.

### Choose how to download buildings

| Data access | Best for | What the server retrieves |
| --- | --- | --- |
| **On demand** (default) | Exploring a new area | The spatial index and matching blocks from [Source Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1). Includes ODbL footprints. |
| **Full download** | Reusing cached tiles offline or excluding ODbL footprints | Complete files for each intersecting 5° tile from the official release. |

**Review area** can fetch index data. Building downloads require confirmation.
If an on-demand request fails, switching to **Full download** requires a new
review and confirmation.

In a [10 × 10 km Futian comparison](docs/gba-buildings.md#shenzhen-validation),
the on-demand transfer used **11.00 MiB** including the index, compared with
**4.14 GiB** for uncached full files. Both yielded 28,721 matching footprints.
The 99.74% saving applies to that selection. Transfer sizes vary with building
density, source versions and cache contents. See the
[Explorer guide](docs/gba-buildings.md#global-scene-explorer) for limits,
scene management and offline reuse.

### Import from the command line

The CLI uses full official tiles. For a smaller transfer, use **On demand**
in the Explorer.

```bash
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 35.6892 --lon 51.389 --radius-m 4000 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran --label "Tehran (GBA)" \
  --replace

if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python -m backend.server
```

The tool resolves official GBA 5° tiles with the dataset's published tile index,
downloads the required files directly from the official Hugging Face release,
caches them under a git-ignored directory, and converts the selected footprints
into the standard OpenAirTwin per-tile scene. Both official parts are merged by
default: Part II (`GBA.Polygon`, CC BY-NC 4.0) and Part I
(`GBA.ODbLPolygon`, ODbL 1.0). Part II alone can be empty in OSM-covered cities
such as Tehran. See the [Part II example](docs/gba-buildings.md#acquisition-workflow)
for a tested `--no-odbl` selection in Futian. The first run
for a large city can download hundreds of MB to several GB. See
[GlobalBuildingAtlas Building Data](docs/gba-buildings.md) for tile identifiers,
download sizes, conversion details, the preparation/runtime-loading boundary,
and limitations.

The independent [Global Building Atlas Tile Explorer](https://dannyravi.github.io/Global-Building-Atlas-Tile-Explorer/)
is an optional human-facing reference for locating areas and reading GBA tile
identifiers. OpenAirTwin does not contact it at runtime.

`install.py` creates `.venv/` and `.oat-env`; if you set up Python manually,
substitute its interpreter for `./.venv/bin/python` in the commands above. On GPUs below
OptiX's sm_70 requirement, start with `CUDA_VISIBLE_DEVICES=""` (or run
`install.py --cpu`) to use the CPU/LLVM backend.

GBA data are **not** Apache-2.0. GBA.LoD1 and GBA.Polygon are CC BY-NC 4.0
(non-commercial); GBA.ODbLPolygon is ODbL 1.0 and is included by default. Review
[Scene Data and Third-Party Terms](docs/data-licenses.md) before publication or
redistribution. No GBA datasets or generated scenes are committed here.

## Development

Running `python3 install.py` automatically builds the production Workbench locally from a `git clone` checkout when missing (prebuilt release archives already bundle it and require only Python). Contributors modifying the frontend UI or backend solvers can run:

```bash
npm --prefix workbench ci && npm --prefix workbench test
./.venv/bin/python -m pip install -r requirements-test.txt
./.venv/bin/python -m pytest -q tests/
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/development.md`](docs/development.md) for contributor setup, UI conventions, and additional test suites.

## Citation

If OpenAirTwin supports your research, please cite:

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
