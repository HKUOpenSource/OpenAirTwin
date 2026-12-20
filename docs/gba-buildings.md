# GlobalBuildingAtlas Building Data

The Hong Kong scene uses Open3Dhk LoD3 models with detailed roofs,
facades and terrain. For other regions, OpenAirTwin builds LoD1 scenes
from [GlobalBuildingAtlas (GBA)](https://github.com/zhu-xlab/GlobalBuildingAtlas)
footprints and estimated heights. These models have vertical walls
and flat roof surfaces. Where a tower rises above a podium, the two roof
levels can form a stepped profile.

Use the [Global Scene Explorer](#global-scene-explorer) to select an area
on the map or the [command line](#acquisition-workflow) to automate imports.

| Scene | Default location |
| --- | --- |
| Hong Kong | `scene/` |
| GBA area prepared in the Explorer | `generated/world-scenes/` |
| GBA command-line import | `generated/gba-scene/` |

The server starts with the Hong Kong scene by default. Set `OAT_SCENE_ROOT`
to [start with a different scene](#scene-use-at-runtime).

> **Data licenses** — GBA.LoD1 and GBA.Polygon use **CC BY-NC 4.0**
> (non-commercial). GBA.ODbLPolygon uses **ODbL 1.0** and is included by
> default. See [Scene Data and Third-Party Terms](data-licenses.md) for
> attribution and redistribution requirements.

## Global Scene Explorer

1. Choose **Explore world → New area** on the entry map. Search for a place
   or enter WGS84 coordinates as `latitude, longitude`. Place searches go to
   OpenStreetMap Nominatim. Coordinate searches run locally and work even
   when the OpenFreeMap basemap is unavailable.
2. In **Centre & radius**, click a centre and set **Radius (m)** to half the
   side length of the square. For example, 500 m selects a 1 × 1 km area.
   Alternatively, choose **Rectangle** and click two opposite corners.
   Each side can measure up to 20 km. Split areas that cross the date line
   into two selections. Each import accepts up to 100,000 matching features.
3. Find **Data access** below **Scene name**. **On demand** is the default.
   Choose **Full download** to cache official tiles for reuse or to exclude
   ODbL footprints. [**Refine footprints**](#lod1-footprint-refinement-and-quality-checks)
   is on by default.
4. Select **Review area** to check the exact WGS84 bounds, source tile IDs
   and free space. **On demand** separates the index already received from
   the remaining download. **Full download** checks cached files and shows
   unknown sizes separately. Estimates expire after 15 minutes.
5. Confirm with **Prepare scene** for on-demand data or
   **Download and prepare** for full tiles. If the inputs are cached, choose
   **Prepare from cache**. If the scene already exists, go directly to **My scenes**.
6. In **My scenes**, select the scene and confirm **Switch scene**. On the
   reloaded entry map, check the selection and choose **Load Selected Tiles**
   to enter 3D. Use **My scenes** to return to Hong Kong.

To change download modes after reviewing an area, choose **Edit area**,
select a mode under **Data access** and review the estimate again.
If **Data access** is missing from **New area**, follow the
[checkout upgrade steps](../README.md#updating-an-existing-checkout).

### Preparation and scene switching

The server processes one preparation job at a time. It requires 512 MiB
of free space beyond the estimated transfer. Allow additional space for
meshes and render bundles. You can use the active scene during preparation
and reopen the Explorer to check progress. Cancellation takes effect at
the next processing checkpoint, which may follow a network read.

All clients on a server share one active scene. Finish simulations and
Hong Kong tile downloads before switching. **Switch scene** clears the
selected tiles, device placements and displayed results. Reload any other
open tabs to use the new scene. For independent workspaces, run separate
servers with distinct ports and generated directories.

### Saved scenes and cached data

**My scenes** lists the startup scene and areas prepared in the Explorer.
It also lists CLI imports whose directories sit directly under
`OAT_GENERATED_ROOT` (default `generated/`) and contain an importer
inventory. Restarting the server stops active jobs and opens the startup
scene. Completed scenes are available offline.

The Explorer identifies a scene by its bounds, data source, ODbL selection
and footprint refinement settings. The display name is independent of
these settings. Opening a saved scene loads its stored meshes.

To generate stepped roofs for a saved area, select the same bounds and
source with **Refine footprints** enabled. A different refinement setting
or algorithm version creates a separate scene. **Prepare from cache**
checks the SHA-256 digest of the merged GeoJSON before copying it to the
new scene. If verification fails, preparation stops. If the source file is
missing, review the download estimate again.

### Finding and naming scenes

**My scenes** searches the local library by name, provider or GBA source tile
ID. Use the sort button to order by name, file size or building count. The
default order puts the most recently prepared scene first.

Open **… → Scene details** to see the source, size, tile counts and, when
available, the selected area on the map. Coordinates are displayed as WGS84
latitude and longitude. Select the active row to see its details without
switching scenes.

**Rename** changes the display name for everyone using the library.
The name persists across restarts and restores. The startup scene has a
fixed name.

### Removing and restoring scenes

In **My scenes**, use the **…** menu beside a scene. The size shown is the
total size of its local files, excluding shared downloads. It can take up
to 30 seconds to reflect changes.

- **Delete scene** removes an Explorer scene from the list immediately.
  You have 30 seconds to select **Undo**, including after a page reload.
  The server checks the file inventory before deleting the files. Pending
  deletions resume when the server restarts.
- **Remove from library** hides a CLI import for all clients. The files
  stay on disk. Use **Undo** or **Removed imports → Show** to restore it.

The startup scene and scenes in use are protected from deletion. Switch
to another scene before deleting the active one. If several servers share
a library, close the scene on each server first.

If a scene has changed since you opened the list, refresh **My scenes**.
Deletion requires a directory free of symbolic links and unrelated files.
The shared download cache is managed separately under **Storage**.

### Managing storage

Open **My scenes → Storage** to see free space on the generated directory's
volume, the size of scene files (including hidden imports), pending deletions
and the download cache. File totals use logical sizes. Free space can change
by a different amount on volumes with compression or shared file blocks.

**Clear unused cache** shows the files eligible for removal, including
unfinished downloads. Deletion is permanent. A later import may need to
download the same files again.

The preview covers official tile files, partial downloads, validation
records and merged GeoJSON files. It excludes the tile index, symbolic
links, unrelated files and data referenced by the startup scene or local
library, including hidden imports and pending deletions.

Wait for active imports to finish. If the cache changes, refresh the
preview before confirming. Review affected area estimates again after
cleanup. If another project or server shares the cache, stop its downloads
and back up any files it needs for offline use.

## On-demand data source

**On demand** uses [Taylor Geospatial’s GeoParquet conversion on Source
Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1).
The September 2025 conversion combines both dataset parts. Coverage can
differ from later official releases. Cite the original dataset and the
hosted conversion, including both license notices.

- **Review area** retrieves the GeoParquet trailer and footer for each
  5° tile and uses WGS84 bounding boxes to select row groups. Adjacent
  groups share a request of up to 8 MiB. Select a smaller area if the
  index exceeds 8 MiB per tile or the compressed data exceeds 256 MiB.
- The server checks the HTTP 206 response ranges, file size and strong
  ETag against the estimate. If the source changes, review the area
  again. To use official tiles, choose **Full download** and confirm a
  new estimate.
- The importer selects whole footprints whose bounding boxes touch or
  intersect the area. It projects WKB coordinates from longitude and
  latitude to EPSG:3857. A footprint hash distinguishes buildings with the
  same source ID. Both access modes use the same local coordinate system,
  height rules and mesh generation process.
- Scene metadata records the hosted dataset, tile versions, row groups,
  transfer sizes and the SHA-256 digest of the merged GeoJSON. Each new
  on-demand area retrieves its own index and blocks. **Full download**
  caches complete source tiles in `gba-cache/` for reuse.

### Shenzhen validation

A 10 × 10 km square in Futian, Shenzhen, centred on `22.543, 114.054`
with a radius of 5,000 m, falls within tile `e110_n25_e115_n20`. The
comparison includes ODbL footprints in both modes. On-demand sizes count
HTTP response bodies for hosted ETag `"eb4a33677c69a3d3dbce2606665b564c-70"`.
Full download sizes cover the three official files before cache reuse.

| Metric | On demand | Full download |
| --- | ---: | ---: |
| Source data | 698,896 B index + 10,835,154 B in 3 ranges | 4,442,621,932 B |
| Matching footprints with heights | 28,721 | 28,721 |
| Buildings after geometry checks | 28,521 | 28,521 |
| Scene tiles (2 km) | 36 | 36 |

The on-demand transfer totalled **11.00 MiB**, or **99.74% less** than the
full files. It included two index requests and three data requests covering
seven row groups. Transfer sizes vary by region and source version.

Both sources produced the same tile coverage, heights and height variances.
All 28,721 footprint pairs matched within 1 mm. Source identifiers differed
for 21,514 footprints (`3dglobfp` with ID `0` in the hosted data and `clsm`
in the official files). To reproduce the comparison, match the two
`source_geojson` files by EPSG:3857 bounds rounded to a millimetre and
check that each key is unique.

## Official Data Source

The CLI and **Full download** read the official dataset files.

| Data | Official location | Format | License |
| --- | --- | --- | --- |
| Tile index | [`representative/lod1.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/blob/main/representative/lod1.geojson) | GeoJSON | CC BY-NC 4.0 |
| GBA.LoD1 heights (Part II) | [`LoD1/<continent>/<tile>.json`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | JSON object keyed by `source + id + region` | CC BY-NC 4.0 |
| GBA.Polygon footprints (Part II) | [`Polygon/<continent>/<tile>.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | GeoJSON, EPSG:3857 | CC BY-NC 4.0 |
| GBA.ODbLPolygon footprints (Part I) | [`zhu-xlab/GBA.ODbLPolygon`](https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon) | GeoJSON, EPSG:3857 | ODbL 1.0 |
| GBA.Height (optional) | [mediaTUM](https://mediatum.ub.tum.de/1782307) / [DOI](https://doi.org/10.14459/2025mp1782307) | GeoTIFF / ZIP | CC BY-NC 4.0 |

The official GBA web viewer is for interactive visualisation only.
Its WFS service prohibits feature streaming, automated queries and bulk
extraction. Use the published files for imports.

## Geographic Selection and Tile Identification

GBA distributes data in **5° × 5° tiles**. Each identifier lists the west
longitude, north latitude, east longitude and south latitude, in that order.

```text
e110_n50_e115_n45
 │    │    │    └── south = 45°N
 │    │    └─────── east  = 115°E
 │    └──────────── north = 50°N
 └───────────────── west  = 110°E
```

Longitudes use `e` or `w` and three digits. Latitudes use `n` or `s` and two
digits. A point on a 5° boundary belongs to the tile to the east or north.
The index in `representative/lod1.geojson` maps each published tile to its
continent directory (`africa`, `asiaeast`, `asiawest`, `europe`,
`northamerica`, `oceania` or `southamerica`).

A small area around a grid intersection can span four tiles. The CLI
accepts up to nine tiles per selection. Use the
[Global Building Atlas Tile Explorer](https://dannyravi.github.io/Global-Building-Atlas-Tile-Explorer/)
to look up tile identifiers on a map.

## Acquisition Workflow

Run the following commands from the repository root after installation.
The CLI uses the official full tiles. NumPy and Shapely are required to
build meshes. The Explorer also needs PyArrow to read on-demand GeoParquet
data. `install.py` installs all three from [requirements.txt](../requirements.txt).

```bash
# Central Tehran, 8 × 8 km (4 km half-width)
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 35.6892 \
  --lon 51.389 \
  --radius-m 4000 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran \
  --label "Tehran (GBA)" \
  --place-label "Tehran" \
  --country-codes ir \
  --replace
```

The latitude and longitude set the local origin. `--radius-m` sets the
half-width of a square in local metres. The importer selects whole buildings
whose bounding boxes intersect the square's enclosing WGS84 bounding box.
Some buildings can extend beyond the selection.

Use `--bbox west,south,east,north` to set the selection directly. Its
longitude and latitude midpoints define the origin.

```bash
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --bbox 51.35,35.65,51.45,35.73 \
  --scene-root generated/gba-scene \
  --scene-id gba_tehran_bbox \
  --label "Tehran (GBA)" \
  --replace
```

The default import combines Part I (`GBA.ODbLPolygon`, ODbL 1.0) and
Part II (`GBA.Polygon`, CC BY-NC 4.0). Most footprints in central Tehran
come from Part I. A Part II import alone can yield an empty scene there.

Use `--no-odbl` to import Part II alone. In Futian, Shenzhen, the following
1 × 1 km selection produced 75 buildings. Counts vary by dataset version.
The first import downloads the full height and Part II polygon files for
the 5° tile.

```bash
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 22.543 --lon 114.054 --radius-m 500 \
  --scene-root generated/futian-part-ii \
  --scene-id futian_part_ii --label "Futian (Part II)" \
  --no-odbl
```

The importer uses the official tile index (about 200 KB) to locate each
intersecting 5° tile. It downloads the height JSON and polygon GeoJSON
files into the cache. Use `--refresh` to download them again.

The importer streams the polygon files, selects footprints by bounding
box and matches them to heights using `source + id + region`. Missing
heights and negative sentinel values default to 3 m. The cache stores
the merged footprints in EPSG:3857 GeoJSON.

The output directory contains `tiles/`, `meshes/`, `coverage.json` and
`scene_metadata.json`. The metadata records the selection, tile IDs,
ODbL setting, source counts, height matches, licenses, citation and
SHA-256 digests of the input and merged files.

### Download Size and Caching

A first import of Tehran tile `e050_n40_e055_n35` downloads about 2.1 GB
with both parts or 400 MB with Part II alone. Allow additional space for
the merged GeoJSON and scene meshes.

| File | Approximate size |
| --- | ---: |
| Part II polygon GeoJSON | 87 MB |
| LoD1 height JSON | 313 MB |
| Part I ODbL polygon GeoJSON | 1.7 GB |

The default cache is `generated/gba-cache/`. Use `--cache-dir` to choose
another location. For offline imports, pass the official tile index with
`--tile-index /path/to/lod1.geojson` and place each tile's files in
`tiles/<tile_id>/` under the cache directory. Each tile requires
`lod1.json` and `polygon.geojson`, plus `odbl.geojson` for Part I.

### Rebuilding and reproducing a scene

Use separate directories for the cache and scene. The importer validates
downloads and resumes a partial file only when the strong ETag and byte
range match. Merged filenames include a SHA-256 digest so multiple inputs
can share a scene ID. Archive the original inputs to reproduce a scene
after the source data changes.

Stop the server before rebuilding. `--replace` accepts an empty directory
or a scene directory containing only the files listed in the importer's
`.openairtwin-geojson.json` inventory and the inventory itself. For other
directories, choose a fresh destination.

Allow disk space for two copies of the scene. The importer builds and
validates the replacement beside the destination, then swaps directories.
If the swap fails, it restores the original scene. After an interruption,
check for active writers and a backup next to the scene directory before
removing a stale import or download lock.

## Scene Use at Runtime

The Three.js viewer and Sionna RT load the selected tiles. OpenAirTwin
builds their `.glb` render bundles on demand.

Set `OAT_SCENE_ROOT` to start the server with a generated scene.

```bash
if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python -m backend.server
```

The production entry point also checks the Workbench build.

```bash
if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python tools/run_production_server.py
```

`install.py` creates `.venv/` and `.oat-env`. For a manual installation,
use your Python interpreter in place of `./.venv/bin/python`.

The entry map reads `coverage.json` and `scene_metadata.json` to frame the
area. Place searches use the scene bounds and optional `--country-codes`.
Explorer scenes start with all tiles selected. CLI scenes start with the
origin tile or, with `--no-ground`, the nearest nonempty tile.

The ground grid divides the WGS84 selection into rows and columns close to
the requested tile size. Ground vertices and buildings share a local east
and north coordinate system. Adjacent tiles share edge vertices. By default,
tiles without buildings also include ground.

The selected ground defines the measurement surface and camera view.
Buildings can extend beyond this surface. Place receiver grids within
the loaded area.

### LoD1 footprint refinement and quality checks

Footprint refinement is on by default in the Explorer and CLI. Use
`--no-refine` to run projection, geometry repair, extrusion and quality
checks without adjusting footprint shapes for alignment or overlap.

For scenes with a quality report, open **My scenes → … → Scene details →
Geometry quality**. **Why overlaps remain** groups overlapping pairs by
cause. **View metrics** shows building counts for layered groups, hidden
roof area, mesh checks and height flags.

- Refinement runs in local ENU metres at mesh precision. Isolated shallow
  bends within 1° or short edges under 20 cm are candidates for removal
  when the point is within 5 cm of the replacement segment. The importer
  protects runs of curved edges, sharp corners and interior rings.
- Four walls at least 1 m long and within 3° of perpendicular may be fitted
  to a rotated rectangle. The candidate must preserve tile membership,
  topology and courtyards. Both boundaries must lie within 15 cm of each
  other and their symmetric difference must cover at most 0.5% of the
  original area. Independent straightening skips repaired footprints and
  buildings within 31 cm of a neighbour.
- Exact duplicate footprints with the same reliable height and tile set
  share a single solid. A second pass removes an inner solid only if it is
  no taller than the outer solid, is fully covered in both source and mesh
  coordinates and has no interior rings. Both require reliable heights,
  identical tile membership and unrepaired geometry. Courtyard holes in
  the outer polygon count as open space.
- A seam between two buildings can be aligned when it covers at most 1 m² and 1%
  of the smaller footprint. Both buildings must meet the height, tile and
  geometry checks, have no holes and have no third neighbour within 31 cm.
  Equal-height pairs can be united. At different heights a corner can move
  up to 5 cm for an intrusion spanning at most 20 cm. Otherwise the lower
  prism can be cut back to the taller one. Both walls must have exactly
  matching float32 vertices along the seam. A shared wall or union must
  preserve the exterior within 2 mm and 0.001% symmetric difference.
  Both members of a new wall or corner must pass the individual 15 cm and
  0.5% limits, preserve tile membership and introduce no additional roof
  triangles below 5°.
- For larger intersections, the importer groups connected footprints with
  reliable heights, identical tile membership and unrepaired geometry. It
  divides each group at the intersections and uses the tallest roof over
  each region. A tower on a podium forms one solid with stepped roofs,
  exposed walls and a floor. The building count includes each member.
  **Verified solids** counts the group once. **Hidden roof area** is the
  sum of the source roof areas minus the area of their footprint union.
- At each height, the resulting profile must have the same components and
  holes as the source. The boundary tolerance is 2 mm and the symmetric
  difference limit is 0.01% of the source area. The importer can subdivide
  long edges on both sides of a seam to avoid thin triangles.
- Groups qualify for a stepped roof if they have at most 32 members and
  4,096 input coordinates, expose multiple heights and pass validation.
  The importer skips groups that cross courtyards, change neighbouring
  contacts or introduce roof triangles with angles below 5°. Each unresolved
  pair counts once under its reported cause.
- Buildings that share a wall are separate solids. Overlaps can affect
  ray paths. **Resolved overlaps** counts pairs after exact deduplication,
  including equal-height unions. Removing one solid can resolve several
  pairs. **Overlap area** measures the union of the remaining footprint
  intersections larger than 0.000001 m² in local ENU, counting multiple
  coverage once. It measures plan area, independent of building height.
- For convex roofs with a triangle angle under 5°, the importer compares
  the fan with constrained Delaunay triangulation and prefers fewer thin
  triangles, then the larger minimum angle. The importer checks each solid
  for paired edges, Euler characteristic, orientation and volume. It also
  checks roof, floor and wall areas on stepped solids and verifies their
  geometry after render triangle deduplication.
- The importer reads back each building PLY and its receiver index to
  verify vertices, triangles, rings and bounds. A mismatch stops the import.
  **Mesh and index checks** counts verified file pairs. If the number of
  candidate pairs exceeds one million, select a smaller area.

The `lod1_quality` field in `scene_metadata.json` summarizes the checks.
`lod1_quality.json` lists adjustments, duplicates, unions, covered solids,
wall alignments, snapped corners and layered groups. Each group lists
source positions and available IDs, source heights, exposed roof levels,
hidden roof area, volume and the number of resolved pairs.

The report includes up to 100 examples each of unresolved overlaps and
height flags. Feature and polygon positions in the merged GeoJSON start
at 1. A building under 1 m after extrusion receives a low-height flag and
can also be flagged as clamped.

Maximum shift measures the discrete Hausdorff distance between boundaries
for individual adjustments, including seam repairs. Union metrics compare
the rounded result with the exact union. The PLY meshes, receiver index
and viewer use the same geometry. Rerun simulations after changing the
refinement setting.

### LoD1 display

GBA scenes use matte white facades, bright roofs and cooler shadow tones.
Open the FPS panel to choose **09:00**, **12:00** or **15:00**. The light
uses approximate equinox solar time at the scene latitude, clamped to
±65° to limit grazing shadows. These presets do not use civil time or a
weather service.

On WebGL 2, **Auto** and **Quality** bake overhead and sun-facing height
maps (up to 2048 × 2048 each) when the selection or sun changes. Buildings
cast shadows on each other and on the street map or fallback ground.
Hiding buildings hides their shadows. **Fast** releases both height maps.

With **Basemap** on, **Sky and city background** adds a sky and loads a
wider OpenFreeMap snapshot after the main map is ready. The teal perimeter
marks the selected tiles. Outside it, up to 3,600 approximate blocks follow
vector building footprints. Sparse data or zoomed-out views can leave only
streets and water. The viewer skips the outer map above 32 selected tiles
or if its extent would cross the date line or exceed ±85° latitude.

The background is display-only. Picking, camera framing and Sionna RT
continue to use the original scene. The 2D selector keeps its own style.

### Basemap controls

In flat generated scenes, **Basemap** shows or hides the OpenFreeMap
layer and its attribution. The control is beside the FPS indicator in
the 3D toolbar and appears as a layers icon on narrow screens. **Map**
opens the 2D tile selector. The Hong Kong scene uses modelled terrain
and has no flat basemap control.

The basemap is on by default. The browser saves the setting for each
scene on the server, including after a rename. Each CLI import and
rebuild has its own setting, even when several imports share a scene ID.

When the basemap is hidden, the viewer requests a snapshot for the
selected tiles only when you show the map again. If loading fails, choose
**Retry** below the toolbar to reload just the map.

The viewer positions the basemap using tile corners and local bounds.
It excludes the map layer from ray casting, scene bounds, performance
estimates and Sionna RT. If the coverage data is missing or inconsistent,
the viewer prompts you to reload.

### GPU compatibility

If the server reports the OptiX error
`Instruction 'match' requires .target sm_70 or higher`, the GPU does
not meet the compute capability requirement. Use the CPU/LLVM backend
for that session.

```bash
CUDA_VISIBLE_DEVICES="" \
  OAT_SCENE_ROOT="$PWD/generated/gba-scene" \
  ./.venv/bin/python -m backend.server
```

`install.py --cpu` saves this setting in `.oat-env`. CPU ray tracing
supports Link, Mobility, Radio Map, DeepMIMO and Radar. Simulations
typically take longer on the CPU.

## GeoJSON Conversion Notes

Use the GeoJSON importer for your own projected building footprints.

```bash
./.venv/bin/python -m backend.tools.import_geojson_buildings \
  --input /path/to/buildings.geojson \
  --scene-root generated/other-scene \
  --center-lon 51.389 --center-lat 35.6892 \
  --scene-id other_scene --label "Other Scene" --replace
```

Supply a GeoJSON `FeatureCollection` with `Polygon` or `MultiPolygon`
geometry in **EPSG:3857** (Web Mercator). The optional numeric `height`
property specifies metres. The importer assigns 3 m to missing, invalid
or nonpositive heights and caps heights at 500 m.

The importer converts EPSG:3857 footprints to WGS84 and projects their
ellipsoidal surface positions into the local east and north axes at the
scene origin. The scene uses metres with X east, Y north and Z up.
Ground is flat at Z = 0. Height is independent of horizontal projection.
Use city-scale extents. At larger distances, local tangent coordinates
diverge from geodesic distances.

Constrained triangulation leaves courtyards open in the roof and base.
Inner walls face into the courtyard. Buildings that span multiple tiles
load once, in full, for any intersecting selection.

Each mesh has a companion `.npz` receiver index. The v2 index groups
exterior and interior rings using the mesh's float32 coordinates. For
stepped roofs it uses only the ground boundary rings. DeepMIMO accepts
receivers in courtyards unless they fall on a wall or inside another
building. Include the indexes when copying a scene.

The importer checks winding and triangle area before writing a mesh.
For valid source geometry, it can split a projection-induced crossing at
millimetre precision or separate a point contact between rings by trimming
up to 2 mm from a courtyard corner. A valid correction has the same
number of courtyards, passes validation at mesh precision and changes
the area by at most 0.1%. The importer skips unrecoverable polygons and
footprints below 0.25 m². **My scenes → … → Scene details** shows the
number of repairs and skips when either is nonzero.

The GBA grid supports up to 4,096 tiles and 4,000,000 ground cells.
Reduce the area to use fewer tiles or increase `--ground-cell-size-m`
to use fewer cells. The importer streams source files and stores selected
footprints and mesh buffers in memory. Use `--max-buildings` to limit
memory use during a trial.

## Local checks

Install the test dependencies and run the import and selection tests
from the repository root. The CPU tests in the second command also
require the full runtime and LLVM.

```bash
./.venv/bin/python -m pytest tests/test_gba_source.py tests/test_geojson_buildings.py tests/test_gba_integration.py tests/test_gba_geometry.py tests/test_lod1_quality.py tests/test_scene_explorer.py tests/test_gba_parquet.py
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m pytest tests/test_gba_integration.py tests/test_gba_geometry.py -k "_cpu"
```

## Limitations

- **Building detail.** LoD1 models use estimated heights and flat roof
  surfaces. Height accuracy and footprint completeness vary by region.
- **Coverage.** Imports require a published 5° tile. The official index
  lists 922 populated tiles. For areas that cross the antimeridian, make
  one selection on each side. Latitude must fall within Web Mercator bounds.
- **Data use.** Generated scenes are derivatives of the source datasets.
  The default import includes both Part I and Part II. Review the
  [terms for each part](data-licenses.md#globalbuildingatlas-gba) before
  sharing a scene. Exclude generated data from source control.
## Attribution

Cite the GlobalBuildingAtlas paper in publications and screenshots that use GBA data.

> Zhu, X. X., Chen, S., Zhang, F., Shi, Y., and Wang, Y. (2025).
> GlobalBuildingAtlas: an open global and complete dataset of building polygons,
> heights and LoD1 3D models. *Earth System Science Data*, 17, 6647–6668.
> <https://doi.org/10.5194/essd-17-6647-2025>

Include the [dataset DOI](https://doi.org/10.14459/2025mp1782307), the
relevant source pages and the applicable CC BY-NC 4.0 and ODbL notices.
