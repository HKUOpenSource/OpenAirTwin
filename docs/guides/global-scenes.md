# GlobalBuildingAtlas & Global Scenes

Hong Kong uses Open3Dhk LoD3 models with detailed roofs, facades, and terrain.
For other regions, OpenAirTwin builds LoD1 scenes (vertical walls, flat roofs,
and stepped tower-podium profiles) from
[GlobalBuildingAtlas (GBA)](https://github.com/zhu-xlab/GlobalBuildingAtlas).

| Scene type | Default directory | Default tile size |
| --- | --- | --- |
| Hong Kong (Open3Dhk LoD3) | `scene/` | Open3Dhk survey grid |
| Explorer-prepared GBA scene | `generated/world-scenes/` | 2,000 m |
| CLI GBA import (`import_gba_buildings`) | `generated/gba-scene/` | 1,000 m (`--tile-size-m`) |
| CLI GeoJSON import (`import_geojson_buildings`) | `generated/geojson-scene/` | 1,500 m (`--tile-size-m`) |

> **Data licenses** — `GBA.LoD1` / `GBA.Polygon` (Part II) use **CC BY-NC 4.0**
> (non-commercial). `GBA.ODbLPolygon` (Part I) uses **ODbL 1.0** and is included
> by default. See [Scene Data and Third-Party Terms](data-licenses.md#globalbuildingatlas-gba)
> for attribution, citations, and redistribution rules.

## Global Scene Explorer (UI)

1. On the entry map, choose **Explore world → New area**. Search by place name
   (OpenStreetMap Nominatim) or enter WGS84 coordinates (`lat, lon`).
2. Select an area using **Centre & radius** (square half-width, e.g., `500` m
   for 1 × 1 km) or **Rectangle** (two opposite corners). Selections support up
   to 20 km per side and 100,000 features; split areas crossing the antimeridian.
3. Choose **Data access** (**On demand** by default, or **Full download** to
   cache official 5° tiles for offline reuse or exclude ODbL footprints).
   **Refine footprints** is enabled by default.
4. Click **Review area** to inspect WGS84 bounds, source tiles, download
   estimates, and free disk space (at least 512 MiB above the estimated
   transfer). Estimates expire after 15 minutes.
5. Click **Prepare scene** (or **Download and prepare** / **Prepare from
   cache**). The server runs one preparation job at a time while you continue
   using the active scene; cancellation takes effect at the next checkpoint.
6. In **My scenes**, select the prepared area and click **Switch scene**, then
   choose **Load Selected Tiles** to enter 3D.

### Managing Local Scenes and Cache

- **Shared server state**: All browser clients share one active scene. Finish
  active simulations or tile downloads before switching; switching clears device
  placements and results. Run separate servers with distinct `OAT_PORT` and
  `OAT_GENERATED_ROOT` values for isolated workspaces.
- **Library controls (`My scenes`)**: Search by name, provider, or tile ID; sort
  by recency, name, size, or building count; inspect geometry quality under
  **… → Scene details**; rename any non-startup scene. CLI imports placed
  directly under `OAT_GENERATED_ROOT` with an importer inventory appear
  automatically.
- **Removal & undo**: **Delete scene** removes Explorer scenes with a 30-second
  **Undo** window. **Remove from library** hides CLI imports without deleting
  files (**Removed imports → Show** restores them). Switch away before removing
  the active scene.
- **Cache cleanup (`My scenes → Storage`)**: Inspect disk usage and use
  **Clear unused cache** to permanently delete unreferenced 5° tile downloads,
  partial transfers, and merged GeoJSON files.

### 3D Basemap & Lighting Controls

- **Basemap**: In flat generated scenes, toggle **Basemap** beside the FPS
  indicator to show or hide the OpenFreeMap ground layer and attribution. The
  preference persists per scene, and snapshots load only when visible.
- **Daylight & backdrop**: Open the FPS popover to pick **09:00**, **12:00**, or
  **15:00** equinox solar presets, switch **Auto / Quality / Fast** shadow
  modes, or enable **Sky and city background** (display-only; excluded from
  picking and Sionna RT).

## CLI Acquisition Workflow

Run commands from the repository root after installation (`install.py` installs
NumPy, Shapely, and PyArrow from [requirements.txt](../../requirements.txt)).

### GlobalBuildingAtlas Official Tiles (`import_gba_buildings`)

```bash
# Central Tehran, 8 × 8 km (4 km half-width), Part I + Part II
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 35.6892 --lon 51.389 --radius-m 4000 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran --label "Tehran (GBA)" \
  --place-label "Tehran" --country-codes ir \
  --replace

# Alternative: explicit WGS84 bounding box (west,south,east,north)
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --bbox 51.35,35.65,51.45,35.73 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran_bbox --label "Tehran (GBA)" \
  --replace

# Part II only (CC BY-NC 4.0, excludes ODbL footprints)
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 22.543 --lon 114.054 --radius-m 500 \
  --scene-root generated/futian-part-ii \
  --scene-id futian_part_ii --label "Futian (Part II)" \
  --no-odbl
```

Key options for `backend.tools.import_gba_buildings`:

| Flag | Default | Purpose |
| --- | --- | --- |
| `--lat`, `--lon`, `--radius-m` | `radius-m=2500` | Square selection centered at WGS84 coordinates |
| `--bbox W,S,E,N` | — | Explicit WGS84 bounds (mutually exclusive with `--lat`/`--lon`) |
| `--no-odbl` | Include Part I + II | Import Part II (`GBA.Polygon`) only (can be empty in OSM-only areas) |
| `--cache-dir` | `generated/gba-cache` | Cache directory for official 5° tile archives and merged GeoJSON |
| `--tile-index` | Downloaded (~200 KB) | Path to a local `representative/lod1.geojson` for offline imports |
| `--refresh` | Off | Re-download cached official source files |
| `--tile-size-m` / `--ground-cell-size-m` | `1000` / `20` | Output tile size and ground mesh cell size in metres |
| `--no-refine` | Refinement on | Skip alignment/overlap refinement and run quality checks only |
| `--no-ground` | Ground on | Omit ground meshes |
| `--max-buildings` | Unlimited | Cap imported buildings for smoke tests |
| `--replace` | Off | Safely rebuild an existing importer-owned scene directory (stop server first) |

**Offline cache layout**: Pass `--tile-index /path/to/lod1.geojson` and place
each 5° tile's files under `<cache-dir>/tiles/<tile_id>/` (`lod1.json`,
`polygon.geojson`, plus `odbl.geojson` when including Part I).

### Custom Projected GeoJSON (`import_geojson_buildings`)

Import your own `FeatureCollection` of `Polygon` / `MultiPolygon` footprints in
**EPSG:3857** with optional numeric `height` (in metres):

```bash
./.venv/bin/python -m backend.tools.import_geojson_buildings \
  --input /path/to/buildings.geojson \
  --scene-root generated/other-scene \
  --center-lon 51.389 --center-lat 35.6892 \
  --scene-id other_scene --label "Other Scene" --replace
```

Useful options: `--tile-size-m` (default `1500`), `--ground-cell-size-m`
(default `20`; `0` writes one quad per tile), `--max-features` (cap features for
trials), `--tile-prefix`, `--country-codes`, `--place-label`, `--no-ground`, and
`--replace`. Note that `--no-refine` applies only to `import_gba_buildings`;
`import_geojson_buildings` converts projected footprints directly.

## Starting the Server with a Generated Scene

```bash
if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python -m backend.server
```

Use `tools/run_production_server.py` in place of `-m backend.server` to also
require a verified Workbench build. See [Configuration & Troubleshooting](configuration.md)
for GPU compatibility (`sm_70` / CPU fallback) and all runtime environment
variables.

## Further Technical Reference

- [LoD1 Pipeline, GeoParquet & Geometry Checks](../reference/lod1-pipeline.md) —
  5° tile naming, on-demand GeoParquet protocol, Shenzhen transfer benchmarks,
  LoD1 footprint refinement tolerances, mesh validation, and local test suites.
- [Global Scene Explorer API](../reference/explorer-api.md) — `/api/explorer/*`
  HTTP contracts and server lifecycle.
- [Scene Data and Third-Party Terms](data-licenses.md#globalbuildingatlas-gba) —
  Official Hugging Face / Source Cooperative links, licenses, and required
  paper citations.
