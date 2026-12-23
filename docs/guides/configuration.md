# Configuration & Troubleshooting

OpenAirTwin reads runtime settings from `OAT_*` environment variables defined in
[`backend/config.py`](../../backend/config.py) and validates request inputs
against those limits at runtime.

## Common Runtime Settings

| Variable | Default | Description |
| --- | --- | --- |
| `OAT_HOST` | `127.0.0.1` | Bind address. OpenAirTwin has no built-in authentication; place it behind an authenticated reverse proxy if exposing beyond loopback. |
| `OAT_PORT` | `8090` | HTTP server port. |
| `OAT_SCENE_ROOT` | `<repo>/scene` | Startup scene directory (Hong Kong sample or any generated scene). |
| `OAT_GENERATED_ROOT` | `<repo>/generated` | Root for Explorer scenes (`world-scenes/`), GBA download cache (`gba-cache/`), incremental tiles, and DeepMIMO jobs. |
| `OAT_REQUIRE_WORKBENCH_BUILD` | `0` | Set to `1` to fail fast at startup if the production Workbench bundle is missing or invalid (`tools/run_production_server.py` enables this automatically; with `0`, the server starts and serves HTTP `503` until built). |
| `OAT_WORKBENCH_DIST_ROOT` | `backend/static/workbench` | Override path to a prebuilt Workbench bundle. |
| `OAT_RT_STANDBY_MESH_BYTES` | `536870912` (512 MiB) | Max total input mesh size eligible for Sionna RT standby cache reuse. Set to `0` to disable on memory-constrained hosts. |
| `OAT_MAX_REQUEST_BODY_BYTES` | `16777216` (16 MiB) | Maximum HTTP JSON request body size. |
| `OAT_DEEPMIMO_ENV_PYTHON` | Current `sys.executable` | Python interpreter used by the DeepMIMO export worker subprocess. |

Example launch with custom port and scene directory:

```bash
set -a; . ./.oat-env; set +a
OAT_HOST=127.0.0.1 OAT_PORT=8090 OAT_SCENE_ROOT="$PWD/generated/gba-scene" \
  ./.venv/bin/python -m backend.server
```

Treat changes that bind beyond `127.0.0.1`, raise `OAT_MAX_REQUEST_BODY_BYTES`,
or enlarge job queue capacities (`OAT_*_MAX_PENDING_JOBS`,
`OAT_*_MAX_STORED_JOBS`) as security-sensitive configuration changes.

For the complete list of solver defaults, antenna bounds, and job TTL settings,
inspect [`backend/config.py`](../../backend/config.py).

## Troubleshooting

### CUDA / OptiX GPU Compatibility (`sm_70`)

If Sionna RT fails with the OptiX error
`Instruction 'match' requires .target sm_70 or higher`, the installed GPU does
not meet OptiX's compute capability requirement. Switch that session to the
CPU/LLVM backend:

```bash
CUDA_VISIBLE_DEVICES="" ./.venv/bin/python -m backend.server
```

To make CPU mode persistent in `.oat-env` (or `.oat-env.ps1` on Windows), run:

```bash
python3 install.py --cpu --no-sample-scene
```

CPU ray tracing supports Link, Mobility, Radio Map, DeepMIMO, and Radar, though
simulations take longer than on a supported CUDA GPU.

### Environment Diagnostics

- Run `python3 install.py --doctor` if CUDA, LLVM, or Workbench bundle checks
  fail.
- Always load `.oat-env` (macOS/Linux: `set -a; . ./.oat-env; set +a`) or
  `.oat-env.ps1` (Windows PowerShell) before starting the server so LLVM/CUDA
  library paths are exported.
- If `npm ci` fails with `EACCES` on the npm cache, set `npm_config_cache` to a
  writable directory and rerun `install.py`.
- If solver controls appear disabled in the UI, open **Map** and load at least
  one tile.
- If the server returns HTTP `503` reporting a missing or invalid Workbench
  bundle, run `python3 install.py --rebuild-workbench --no-sample-scene` (or
  `npm --prefix workbench ci && npm --prefix workbench run build`).
