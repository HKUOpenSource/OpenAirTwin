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
- **[Global Building Data](#open-your-first-area)** — The Hong Kong scene uses Open3Dhk LoD3 models. Other regions use GlobalBuildingAtlas LoD1 models where coverage is available.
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

Open **`http://127.0.0.1:8090`** in a desktop browser with WebGL2 support (recommended viewport `≥ 1280 × 720`). The server listens on `127.0.0.1` by default. It has no built-in authentication. Use an authenticated reverse proxy for access from other machines.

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

Stop the server and update your checkout. Run the installer with
`--rebuild-workbench` to rebuild the frontend and update the Python
dependencies in `.venv`. This also refreshes the interface if **Explore world**
or **On demand** is missing. Add `--cpu` or `--gpu` as needed.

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

After the server starts, reload the browser. To apply
[footprint refinement](docs/gba-buildings.md#lod1-footprint-refinement-and-quality-checks)
to a saved area, prepare it again with **Refine footprints** enabled.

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

[GlobalBuildingAtlas (GBA)](docs/gba-buildings.md) provides building footprints
and estimated heights. OpenAirTwin uses them to create LoD1 scenes with
flat roofs. You can download data for a selected area or cache complete
5° tiles for reuse.

### Open your first area

1. From the entry map, choose **Explore world → New area**. Search for a
   place or enter WGS84 coordinates such as `22.543, 114.054` for Futian.
2. Set **Radius (m)** to `500` for a 1 × 1 km square, or draw a **Rectangle**.
   Under **Data access**, select **On demand** (the default).
3. Choose **Review area** and check the estimated download. Use **Edit area**
   to change the selection or access mode. Confirm with **Prepare scene**
   or **Prepare from cache** if offered.
4. In **My scenes**, select the prepared area and choose **Switch scene**.
   On the entry map, choose **Load Selected Tiles** to enter 3D.

Switching scenes clears device placements and results for everyone on the
server. The [Basemap switch](docs/gba-buildings.md#basemap-controls) shows
or hides the map beneath the 3D buildings. It affects the display only.

### Choose how to download buildings

| Data access | Best for | What the server retrieves |
| --- | --- | --- |
| **On demand** (default) | Exploring a new area | The spatial index and matching blocks from [Source Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1). Includes ODbL footprints. |
| **Full download** | Reusing cached tiles offline or excluding ODbL footprints | Complete files for each intersecting 5° tile from the official release. |

**Review area** retrieves the index needed for the estimate. Each download
mode requires confirmation. To change modes, choose **Edit area** and
review the new estimate.

For a [10 × 10 km area in Futian](docs/gba-buildings.md#shenzhen-validation),
both modes returned 28,721 matching footprints. On-demand access transferred
**11.00 MiB** including the index, **99.74% less** than the **4.14 GiB**
of uncached full files. Transfer sizes vary with building density, source
version and cache contents.

See the [Explorer guide](docs/gba-buildings.md#global-scene-explorer) for
area limits, scene management and offline reuse.

### Import from the command line

The CLI downloads complete source tiles from Hugging Face and caches them
in `generated/gba-cache/`. A first download can range from hundreds of MB
to several GB. This example builds an 8 × 8 km scene in central Tehran.

```bash
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 35.6892 --lon 51.389 --radius-m 4000 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran --label "Tehran (GBA)" \
  --replace

if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python -m backend.server
```

The default import combines Part I (`GBA.ODbLPolygon`) and Part II
(`GBA.Polygon`). In Tehran, most footprints come from Part I. The
[Futian example](docs/gba-buildings.md#acquisition-workflow) shows how to
import Part II alone with `--no-odbl`.

For GPU requirements and CPU setup, see
[GPU compatibility](docs/gba-buildings.md#gpu-compatibility).

**Data licenses** — GBA.LoD1 and GBA.Polygon use CC BY-NC 4.0
(non-commercial). GBA.ODbLPolygon uses ODbL 1.0. Review the
[scene data terms](docs/data-licenses.md) before publishing or
redistributing a scene.

## Development

Run the Workbench checks and Python tests from the repository root after installation.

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
