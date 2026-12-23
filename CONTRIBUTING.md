# Contributing to OpenAirTwin

Thank you for contributing to **OpenAirTwin**. Read the
[Architecture & Development Guide](docs/architecture/overview.md) and the
[Workbench UI Contract](docs/architecture/ui-workbench.md) before adding a new
Feature or refactoring core modules.

## Prerequisites

- **Python 3.11+** (CI targets Python 3.11)
- **Node.js 22.13.0** and **npm 11.9.0** to match CI (Workbench also supports
  local builds on Node.js `^20.19.0`, `^22.13.0`, or `>=24`)
- **LLVM** on CPU-only hosts, or an **NVIDIA CUDA (`sm_70+`)** driver for GPU
  ray tracing with Sionna RT 2.2.0

## Local Development Setup

```bash
# 1. Configure Python runtime, sample scene, and test runner
python3 install.py --with-sample-scene
./.venv/bin/python -m pip install -r requirements-test.txt

# 2. Install Frontend Workbench toolchain
npm --prefix workbench ci

# 3. Install Website and Playwright browser test dependencies (as needed)
npm --prefix website ci
(cd tests/browser && npm ci && npx playwright install chromium)
```

For an existing checkout, follow the
[upgrade steps](README.md#updating-an-existing-checkout) to refresh Python
dependencies and rebuild the Workbench.

### Local UI Iteration

Load `.oat-env` first so LLVM/CUDA settings apply to the Python server:

```bash
# Fast HMR development (starts backend API on :8090 + Vite dev server at http://127.0.0.1:5173/workbench/)
set -a; . ./.oat-env; set +a
OAT_PYTHON="$PWD/.venv/bin/python" npm --prefix workbench run dev
```

To test the exact production bundle served by Python:

```bash
npm --prefix workbench run build
set -a; . ./.oat-env; set +a
./.venv/bin/python tools/run_production_server.py
```

## Verification Before Opening a PR

Run the checks relevant to your changes:

```bash
# Workbench typecheck, ESLint, Stylelint, Prettier, Vitest & verified build
npm --prefix workbench test

# Python backend, contract, dependency, and UI ownership suites
./.venv/bin/python -m pytest -q tests/

# Playwright browser E2E and Axe accessibility suite
npm --prefix tests/browser run test:ci

# Website contracts and build (if editing docs/ or website/)
npm --prefix website test && npm --prefix website run build
```

See [Architecture & Development Guide](docs/architecture/overview.md#continuous-integration--verification)
for Sionna RT CPU smoke commands and CI scope rules.

## Pull Request Guidelines

- Follow feature catalog isolation (`backend/features/catalog.py`,
  `backend/static/js/features/feature_catalog.js`) and unidirectional Astryx UI
  boundaries ([UI Contract](docs/architecture/ui-workbench.md)).
- Preserve existing REST routes, JSON schemas, and command names unless
  intentionally versioning a contract.
- If you edit `workbench/src/`, run `npm --prefix workbench run build` before
  running local Python or Playwright tests. Note that `backend/static/workbench/`
  is gitignored and built automatically in CI—do not commit build outputs.
- Update [`CHANGELOG.md`](CHANGELOG.md) under `## [Unreleased]` for
  user-visible changes, and keep all documentation and release-facing text in
  English (`./.venv/bin/python tools/check_release_english.py`).
