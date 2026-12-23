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
  <a href="docs/README.md">Docs</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="LICENSE">License</a>
</p>

</div>

**OpenAirTwin** simulates wireless propagation and sensing in real-world 3D city scenes.
Its browser-based workstation combines **React 19** and **Three.js** with
CPU and GPU ray tracing powered by **Sionna RT 2.2.0**.

<p align="center">
  <img src="backend/static/assets/openairtwin_showcase.png" alt="OpenAirTwin workbench interface" width="100%">
</p>

## Features

- **[3D City Scenes](docs/guides/global-scenes.md)** — Explore the Hong Kong LoD3 scene from Open3Dhk or build LoD1 scenes anywhere GlobalBuildingAtlas provides coverage.
- **Link Analysis** — Inspect multipath geometry, received power, channel impulse responses, and power delay profiles between antenna arrays.
- **Mobility Simulation** — Track channel changes along 3D trajectories with synchronized metrics and path playback.
- **Radio Map** — Visualize coverage and path gain across urban terrain.
- **DeepMIMO Dataset Export** — Export site-specific channel datasets in DeepMIMO format for wireless AI research.
- **OFDM Radar Sensing** — Simulate monostatic and bistatic radar in urban scenes with moving 3D UAV targets.

## Quick Start

Source installations require **Python 3.11+** and **npm 10+** with **Node.js 20.19+, 22.13+ (recommended), or 24+**.
Ray tracing uses an NVIDIA CUDA GPU (`sm_70+`) or a CPU with LLVM.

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

Open [http://127.0.0.1:8090](http://127.0.0.1:8090) in a modern desktop browser
with WebGL2 (tested on Chrome and Chromium). With the sample scene installed,
select one or more Hong Kong tiles on the entry map and choose
**Load Selected Tiles** to enter 3D.

To explore another city worldwide, choose **Explore world → New area** on the
entry map to prepare a GlobalBuildingAtlas LoD1 scene on demand or from cached
5° tiles. See the [Global Scenes Guide](docs/guides/global-scenes.md) for
Explorer workflows and CLI imports, and
[Scene Data and Third-Party Terms](docs/guides/data-licenses.md) for dataset
licenses.

The server binds to `127.0.0.1` by default and has no built-in authentication.
Use an authenticated reverse proxy for remote access.

<a id="installation-details"></a>
<details>
<summary><strong>CPU setup, upgrades, and troubleshooting</strong></summary>

Prebuilt release archives bundle the Workbench and run without Node.js.
Run `python3 install.py --help` for all options.

**CPU setup** — Install LLVM before running `install.py`. On hosts without an
NVIDIA GPU (such as macOS), `install.py` selects CPU/LLVM automatically; pass
`--cpu` to force CPU mode on hosts with an NVIDIA GPU (for example, GPUs below
`sm_70`):

- **macOS**: `brew install llvm && python3 install.py --with-sample-scene`
- **Ubuntu / Debian**: `sudo apt update && sudo apt install -y llvm && python3 install.py --cpu --with-sample-scene`
- **Windows**: Install LLVM from [LLVM releases](https://releases.llvm.org/download.html), then run `py -3.11 install.py --cpu --with-sample-scene` in a new PowerShell window.

<a id="updating-an-existing-checkout"></a>
**Updating an existing checkout** — Stop the server, pull updates, rebuild the Workbench, and restart (add `--cpu` or `--gpu <index-or-uuid>` if needed):

```bash
# macOS / Linux
python3 install.py --rebuild-workbench --no-sample-scene
set -a; . ./.oat-env; set +a
./.venv/bin/python -m backend.server
```

```powershell
# Windows PowerShell
py -3.11 install.py --rebuild-workbench --no-sample-scene
. .\.oat-env.ps1
.\.venv\Scripts\python.exe -m backend.server
```

**Troubleshooting** — Run `python3 install.py --doctor` for environment checks,
and see [Configuration & Troubleshooting](docs/guides/configuration.md#troubleshooting)
for CUDA `sm_70` CPU fallback, npm cache permissions, and missing Workbench bundle (`HTTP 503`) errors.

</details>

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="backend/static/assets/openairtwin_architecture_dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="backend/static/assets/openairtwin_architecture.svg">
    <img src="backend/static/assets/openairtwin_architecture.svg" alt="OpenAirTwin system architecture" width="100%">
  </picture>
</p>

Explore modules and REST flows in the
[Interactive Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/)
or read the [Architecture & Development Guide](docs/architecture/overview.md).

## Configuration

Set `OAT_*` environment variables before starting the server:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OAT_HOST` | `127.0.0.1` | Server bind address |
| `OAT_PORT` | `8090` | HTTP port |
| `OAT_SCENE_ROOT` | `<repo>/scene` | Startup scene directory |
| `OAT_GENERATED_ROOT` | `<repo>/generated` | Explorer scenes, GBA cache, and job outputs |
| `OAT_RT_STANDBY_MESH_BYTES` | `536870912` (512 MiB) | Max mesh bytes cached for RT selection reuse (`0` disables) |

See [Configuration & Troubleshooting](docs/guides/configuration.md) for full
operational guidance and [`backend/config.py`](backend/config.py) for all solver
bounds and defaults.

## Development

```text
.
├── backend/       # Python HTTP server, Sionna RT 2.2.0 solvers, job managers, scene pipeline, CLI scene builders, and 3D viewer JS
├── workbench/     # React 19, TypeScript, and Astryx workstation UI source
├── website/       # Official landing page, interactive 3D Lab, and hosted architecture map
├── docs/          # Guides, architecture docs, UI contracts, ADRs, and references
├── tests/         # Python unit/integration/CPU suites and Playwright browser tests
├── tools/         # Production server launcher, CI scoping, dependency audits, and release packaging
└── install.py     # Cross-platform environment installer and diagnostics
```

Run Workbench and Python verification suites from the repository root:

```bash
npm --prefix workbench ci && npm --prefix workbench test
./.venv/bin/python -m pip install -r requirements-test.txt
./.venv/bin/python -m pytest -q tests/
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/README.md`](docs/README.md)
for contributor setup, UI contracts, and browser/runtime test suites.

## Citation

If you use OpenAirTwin in your research, please cite the software:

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

Machine-readable metadata is available in [`CITATION.cff`](CITATION.cff).

## License

OpenAirTwin is released under the **Apache License 2.0**. See
[`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for
software notices, and [`docs/guides/data-licenses.md`](docs/guides/data-licenses.md)
for scene data and 3D model terms.
