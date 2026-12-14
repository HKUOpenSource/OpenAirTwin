# GlobalBuildingAtlas Building Data

[GlobalBuildingAtlas (GBA)](https://github.com/zhu-xlab/GlobalBuildingAtlas) is
an open global dataset of building polygons, heights, and LoD1 3D building
models. OpenAirTwin can use it as a **complementary global building source** for
regions outside the bundled Hong Kong LoD3 coverage.

> **Licensing:** GBA data are third-party data licensed separately from
> OpenAirTwin's Apache-2.0 source code. GBA.LoD1 and GBA.Polygon are
> **CC BY-NC 4.0 (non-commercial)**; GBA.ODbLPolygon is **ODbL 1.0** and is
> included by default. Read
> [Scene Data and Third-Party Terms](data-licenses.md) before using, publishing,
> or redistributing generated scenes. No GBA data are committed to this
> repository.

## Relationship to the Hong Kong LoD3 Scene

The existing Hong Kong Open3Dhk LoD3 scene remains the default `scene/`
pipeline. GBA is additive:

- The default server still loads the bundled `scene/` directory.
- The CLI writes to `generated/gba-scene/` by default. The Explorer keeps
  each prepared scene under `generated/world-scenes/`. Both use a separate
  scene root from Hong Kong.
- The GeoJSON importer refuses to replace a scene root that it did not create,
  so `--replace` cannot delete the Hong Kong LoD3 scene accidentally.
- Open **Explore world** to build or switch scenes. Set `OAT_SCENE_ROOT`
  to choose a different startup scene.

GBA is LoD1 data: footprints extruded to an estimated height. It does not
replace LoD3 facade, roof, or terrain detail.

## Global Scene Explorer

1. Choose **Explore world → New area** on the entry map. Search for a place
   or enter WGS84 coordinates as `latitude, longitude`. Place searches go to
   OpenStreetMap Nominatim. Coordinate searches run locally and work even
   when the OpenFreeMap basemap is unavailable.
2. In **Centre & radius**, click a centre and set **Radius (m)** to half the
   side length of the square. For example, 500 m selects a 1 × 1 km area.
   Alternatively, choose **Rectangle** and click two opposite corners.
   Keep each side within 20 km and split areas crossing the date line.
   Each import accepts up to 100,000 matching source features.
3. Find **Data access** below **Scene name**. **On demand** is the default.
   Choose **Full download** to cache official tiles for reuse or to exclude
   ODbL footprints. Leave **Refine footprints** on for
   [geometry refinement](#lod1-footprint-refinement-and-quality-checks).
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

**Already looking at a download estimate?** Choose **Edit area** to return
to **Data access**, select **On demand** and review the area again. If the
control is missing from **New area**, follow the [checkout upgrade steps](../README.md#updating-an-existing-checkout).

The server reserves 512 MiB of free space in addition to the estimated
transfer. Allow space for meshes and bundles. One preparation job runs per
server. Reopen the dialog to check progress. Cancellation takes effect at a
download or processing checkpoint. A network read may need to finish first.
Moving the map never starts a building download or changes the simulation.

The library lives under `OAT_GENERATED_ROOT` (normally `generated/`). New
scenes are published under `world-scenes/` only after validation. Identical
areas, access modes, ODbL choices and refinement settings reuse the prepared
scene regardless of its label. A new refinement version or a change to the
refinement setting creates a second scene. Existing **Refined v1** and
**Refined v2** scenes stay available. Review the same area with **Refine
footprints** enabled to build a **Refined** scene with stepped roofs (v3).
If the first scene's complete merged GeoJSON is still cached,
**Prepare from cache** verifies its SHA-256 and gives the second scene its
own copy. A failed verification stops preparation. Missing inputs require a
new download estimate. No saved scene is rebuilt on open.
The list also includes the startup scene and marked GBA imports placed
directly under the generated directory. Restarting the server returns to the
startup scene and preserves completed scenes. Running jobs end with the server.

One active scene is shared by all clients. Use a trusted local server. Finish
active simulations and Hong Kong tile downloads before switching. Switching
clears the current RT selection, device placements and displayed results.
Reload other tabs before continuing there. Stale requests from the old
workspace are rejected. To keep two workspaces active, run separate servers
with distinct ports and generated directories.

### Finding and naming scenes

**My scenes** searches the local library by name, provider or GBA source tile
ID. Use the sort button to order by name, file size or building count. The
default order puts the most recently prepared scene first.

Open **… → Scene details** to see the source, size, tile counts and, when
available, the selected area on the map. Coordinates are displayed as WGS84
latitude and longitude. Select the active row to see its details without
switching scenes.

**Rename** saves a display name for this generation in the local library.
It applies to all clients sharing the library, survives restarts and undo,
and leaves imported files, geographic bounds and scene IDs unchanged.
The startup scene keeps its original name.

### Removing and restoring scenes

In **My scenes**, use the **…** menu beside a scene. The size shown is the
total size of its local files, excluding shared downloads. It can take up
to 30 seconds to reflect changes.

- For an area prepared in the Explorer, choose **Delete scene** and confirm.
  **Undo** restores it for 30 seconds, even after a page reload. The server
  moves it out of the list immediately and checks the file inventory again
  before deleting it. Cleanup resumes on restart. Preparing the same area
  again never overwrites a new scene with an older copy.
- For a GBA import under the generated directory, **Remove from library**
  hides it for all clients using that library. Its files stay in place.
  Use **Undo** or **Removed imports → Show** to bring it back at any time.
- Neither action clears the shared GBA cache. The startup and active scenes
  are protected. Switch away from a scene before deleting it. Servers with
  this version also protect scenes they have open in a shared library.
  Stop older servers pointing to the same data before deleting a scene.

The server refuses deletion if the scene has changed since the list was
loaded or contains symbolic links or unrelated files. Refresh **My scenes**
and check the directory before retrying.

### Managing storage

Open **My scenes → Storage** to see free space on the generated directory's
volume, the size of scene files (including hidden imports), pending deletions
and the download cache. File totals use logical sizes. Free space can change
by a different amount on volumes with compression or shared file blocks.

**Clear unused cache** previews the amount eligible for removal. The
confirmation also calls out unfinished downloads. Clearing is permanent.
A later import may need to download these files again.

- A local scene, hidden import or pending deletion protects its merged selection.
  Full downloads also protect their official tiles.
  The Explorer recognizes official tile downloads, their partial files and
  validators, and merged files named for Explorer scenes. The tile index,
  unrelated files and symbolic links are kept.
- Cleanup checks the reviewed files again and refuses stale requests. Wait for
  any active import to finish, then refresh storage. Affected area estimates
  must be reviewed again before preparing a scene.
- The reference check covers the local library and startup scene. If a
  separate project or an older server uses the same cache, stop its downloads
  and keep any source data needed for offline rebuilding before cleanup.

## On-demand data source

The Explorer reads the [Taylor Geospatial conversion on Source
Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1). This
September 2025 release combines sources and may differ from later official
files. Retain both attributions and license notices. Install the versions of
PyArrow and Shapely pinned in `requirements.txt` when upgrading. Hong Kong,
the CLI and full downloads do not import those libraries at startup.
All building imports use Shapely during mesh generation.

- Review fetches the GeoParquet trailer and footer per 5° tile. WGS84 bounding
  box statistics select row groups. Adjacent groups share a request, up to
  8 MiB per range. Review rejects indexes over 8 MiB per tile or selections
  over 256 MiB of compressed building data. Choose a smaller area if needed.
- Preparation requires matching HTTP 206 ranges, file size and strong ETag.
  If the source changes, review the area again to refresh the index. If a
  transfer times out, check the connection and retry. If the disk fills up
  during preparation, free space and retry. The Explorer never starts a full
  download automatically. To change providers, select **Full download**,
  review and confirm again.
  The CLI and API clients omitting `access` retain the official path.
- The server filters individual bounding boxes inclusively, preserves entire
  footprints and projects WKB coordinates from longitude/latitude to EPSG:3857.
  Both modes use the same local ENU transform, height fallback, triangulation
  and scene publisher. Repeated source IDs can identify different buildings,
  so the hosted path includes a footprint hash when removing duplicates.
- Scene metadata records the hosted dataset, tile versions, row groups,
  transfer sizes and SHA-256 of the merged GeoJSON. Completed scenes open
  offline. New on-demand areas read their own indexes and blocks. Only full
  downloads keep reusable source tiles in `gba-cache/`.

### Shenzhen validation

Select latitude `22.543`, longitude `114.054`, radius `5000` m in both modes.
Include ODbL footprints in the official reference. This 10 × 10 km Futian
selection used `e110_n25_e115_n20` with hosted ETag
`"eb4a33677c69a3d3dbce2606665b564c-70"`. The measured bytes below count
response bodies only. The official comparison uses the three cached file
sizes before any local reuse.

| Metric | On demand | Full download |
| --- | ---: | ---: |
| Source data | 698,896 B index + 10,835,154 B in 3 ranges | 4,442,621,932 B |
| Matching footprints with heights | 28,721 | 28,721 |
| Buildings after geometry checks | 28,521 | 28,521 |
| Scene tiles (2 km) | 36 | 36 |

The two index requests and seven groups in three data requests total
11.00 MiB, 99.74% below the full file sizes for this selection. To compare
the two `source_geojson` files, pair footprints by EPSG:3857 bounds rounded
to a millimetre and check that all keys are unique. All 28,721 pairs had
matching rings within 1 mm and equal heights and variances. For 21,514
footprints the hosted data uses `3dglobfp` with ID `0` where the official
files use `clsm`. With identical import settings the tile coverage records
also matched. Results in other areas depend on source version and density.

## Official Data Source

The CLI and **Full download** use the official dataset distribution.
Neither mode requires the separate Global Building Atlas Tile Explorer.

| Data | Official location | Format | License |
| --- | --- | --- | --- |
| Tile index | [`representative/lod1.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/blob/main/representative/lod1.geojson) | GeoJSON | CC BY-NC 4.0 |
| GBA.LoD1 heights (Part II) | [`LoD1/<continent>/<tile>.json`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | JSON object keyed by `source + id + region` | CC BY-NC 4.0 |
| GBA.Polygon footprints (Part II) | [`Polygon/<continent>/<tile>.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | GeoJSON, EPSG:3857 | CC BY-NC 4.0 |
| GBA.ODbLPolygon footprints (Part I) | [`zhu-xlab/GBA.ODbLPolygon`](https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon) | GeoJSON, EPSG:3857 | ODbL 1.0 |
| GBA.Height (optional) | [mediaTUM](https://mediatum.ub.tum.de/1782307) / [DOI](https://doi.org/10.14459/2025mp1782307) | GeoTIFF / ZIP | CC BY-NC 4.0 |

The official GBA README also documents the tile index and the Part I/Part II
split. The official web viewer is for interactive visualisation only; its WFS
service must not be used for feature streaming, automated querying, or bulk
extraction. OpenAirTwin therefore uses the released dataset files, not the web
viewer.

## Geographic Selection and Tile Identification

GBA distributes data in **5° × 5° tiles**. The official identifier order is
west longitude, north latitude, east longitude, south latitude:

```text
e110_n50_e115_n45
 │    │    │    └── south = 45°N
 │    │    └─────── east  = 115°E
 │    └──────────── north = 50°N
 └───────────────── west  = 110°E
```

Longitudes use `e`/`w` and three digits; latitudes use `n`/`s` and two digits.
Tiles are half-open: a point exactly on a 5° boundary belongs to the tile to
the east/north, matching the official naming convention. The tile index
published in `representative/lod1.geojson` maps each published tile to its
continent directory (`africa`, `asiaeast`, `asiawest`, `europe`,
`northamerica`, `oceania`, `southamerica`). This is why OpenAirTwin reads the
official index instead of hard-coding continent boundaries.

A selection that crosses a 5° boundary uses up to four tiles. The CLI rejects
selections spanning more than nine tiles; narrow the area instead of downloading
an entire continent.

The independent [Global Building Atlas Tile Explorer](https://dannyravi.github.io/Global-Building-Atlas-Tile-Explorer/)
is an optional human-facing reference for finding locations and reading tile
identifiers. OpenAirTwin never contacts it at runtime.

## Acquisition Workflow

Run the following commands from the repository root after installation.
The CLI uses the official full tiles. NumPy and Shapely are required to
build meshes. The Explorer also needs PyArrow to read on-demand GeoParquet
data. `install.py` installs all three from [requirements.txt](../requirements.txt).

```bash
# Example: central Tehran, 4 km selection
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

The supplied longitude and latitude define the exact local origin.
`--radius-m` sets the half-width of a square in local metres. The importer
uses its enclosing WGS84 bounding box and keeps whole footprints whose
bounding boxes intersect it. This can include buildings beyond the square.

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

By default the importer merges Part II (`GBA.Polygon`, CC BY-NC 4.0) and
Part I (`GBA.ODbLPolygon`, ODbL 1.0). Keep both for the Tehran example.
Excluding Part I can leave an area with few or no buildings.

To try `--no-odbl`, use this 1 × 1 km square in Futian, Shenzhen. It produced
75 buildings with the cached official Part II data. Counts can change with
the source version. A first import still downloads the full height and
Part II polygon files for the 5° tile.

```bash
./.venv/bin/python -m backend.tools.import_gba_buildings \
  --lat 22.543 --lon 114.054 --radius-m 500 \
  --scene-root generated/futian-part-ii \
  --scene-id futian_part_ii --label "Futian (Part II)" \
  --no-odbl
```

The command performs these steps:

1. Downloads and caches the official tile index (about 200 KB).
2. Resolves each intersecting 5° tile to its official continent directory.
3. Downloads the tile's LoD1 height JSON, Part II polygon GeoJSON, and — by
   default — the Part I ODbL polygon GeoJSON. Use `--no-odbl` to skip Part I.
   Existing files are reused; `--refresh` re-downloads them.
4. Streams the polygon files and keeps footprints whose bounding box intersects
   the selection. The official join key is `source + id + region`.
5. Streams the LoD1 height JSON and keeps only the selected keys. Missing or
   negative height sentinels become the importer's documented 3 m default.
6. Writes the selected EPSG:3857 GeoJSON in the cache and converts it into the
   standard OpenAirTwin per-tile scene (`tiles/`, `meshes/`, `coverage.json`,
   and `scene_metadata.json`).
7. Records the tile IDs, selection, ODbL setting, source counts, height matches,
   licenses, citation and SHA-256 digests of the input and merged files in
   `scene_metadata.json`.

### Download Size and Caching

GBA tiles are large. For example, the Tehran `e050_n40_e055_n35` tile is
approximately:

- Part II `Polygon` GeoJSON: ~87 MB
- Part II `LoD1` height JSON: ~313 MB
- Part I `GBA.ODbLPolygon` GeoJSON: ~1.7 GB

A default (both parts) Tehran run therefore downloads about 2.1 GB and writes a
merged GeoJSON plus scene meshes. Use `--no-odbl` for the lighter ~400 MB Part II
path where it has coverage.

The first run for a tile can therefore take several minutes and consume
substantial disk space. Files are cached under `generated/gba-cache/` by
default and are git-ignored. Use `--cache-dir` to place the cache on a larger
volume. The cache is a local download, not a repository asset.

For air-gapped or reproducible environments, download
`representative/lod1.geojson` and the needed tile files separately from the
official release, then pass `--tile-index /path/to/lod1.geojson`. The tool still
looks for the tile files in `--cache-dir`; prime that directory with
`tiles/<tile_id>/lod1.json`, `tiles/<tile_id>/polygon.geojson`, and
`tiles/<tile_id>/odbl.geojson` (omit the last file with `--no-odbl`).

### Rebuilding and reproducing a scene

Keep the cache and scene in separate directories. Merged files include a
SHA-256 digest in their names so different inputs can share a scene ID
without overwriting earlier data. Downloads are validated before promotion.
Resuming a partial file requires a matching strong ETag and byte range.
Keep the original inputs to reproduce a run after the upstream data change.

Stop the server before rebuilding. The importer builds and checks the new
scene beside the destination, then switches directories and restores the
previous version if that switch fails. Allow space for both generations.
`--replace` requires an empty directory or an importer-owned tree with its
`.openairtwin-geojson.json` inventory and no unrelated files. Regenerate older
scenes into a fresh directory to get selection-aligned ground and courtyard
geometry. Existing scenes stay readable with their original meshes and
single-ring footprint indexes. Opening a saved scene does not regenerate it.
After an interrupted process, check for active writers and any sibling backup
before removing a stale import or download lock.

## Scene Use at Runtime

After generation, OpenAirTwin loads the scene at runtime using its existing
per-tile manifest and render-bundle pipeline. Only selected tiles are loaded
into the Three.js viewer and sent to Sionna RT; `.glb` bundles are built lazily.

The Explorer can prepare a new area while the current scene is open.
To start directly in a CLI-generated scene, set `OAT_SCENE_ROOT`.

Start the server against the generated scene:

```bash
if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python -m backend.server
```

or, with the production entry point:

```bash
if [ -f .oat-env ]; then set -a; . ./.oat-env; set +a; fi
OAT_SCENE_ROOT="$PWD/generated/gba-scene" ./.venv/bin/python tools/run_production_server.py
```

`install.py` creates `.venv/` and `.oat-env`; if you set up the Python
environment manually, substitute its interpreter for `./.venv/bin/python`.

The entry map uses the generated scene's `coverage.json` and
`scene_metadata.json`:

- the map is fitted to the selection;
- Explorer scenes initially select all generated tiles. The CLI selects the
  origin tile with ground enabled or the nearest nonempty tile with
  `--no-ground`.
- the place search follows the generated scene bounds and optional
  `--country-codes`;
- the 3D viewer adds a decorative OpenFreeMap basemap under the selected tiles.

New GBA scenes divide the WGS84 selection into rows and columns close to the
requested tile size. Each tile samples the same local east/north frame as
the buildings. Shared edges have identical ground vertices. Empty tiles
inside the selection still have ground unless you pass `--no-ground`.
An overhanging building keeps its full geometry without extending the
measurement surface. The camera frames the selected ground whether the
basemap is visible or hidden. Keep receiver grids within the loaded area.

### LoD1 footprint refinement and quality checks

Open **My scenes → Manage → Scene details → Geometry quality**. Expand
**Why overlaps remain** for retained pairs grouped by reason. **View
metrics** shows the number of buildings in layered groups, hidden roof
area, mesh checks and height flags. Scenes created before quality reporting
have no report.
The GBA command-line importer also enables refinement by default.
Pass `--no-refine` to retain the
existing projection, repair and extrusion pipeline with quality checks.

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
  the outer polygon count as open space. A taller tower stays in place.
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
  triangles below 5°. Otherwise both original solids are retained.
- For larger intersections, v3 processes each connected group together.
  Members must have reliable heights, unrepaired footprints and identical
  tile membership. The importer divides the footprint at all intersections
  and uses the tallest roof over each region. Because every prism starts
  at ground level, this preserves the occupied volume of a tower on a
  podium. Only exposed walls, the floor and visible roofs form the new
  solid. The building count still includes each member of a layered group.
  **Verified solids** counts the group once. **Hidden roof area** sums the
  source roof areas in these groups minus their footprint unions. A triple
  overlap can hide two roofs at the same location.
- At every height the occupied profile must keep its components and holes.
  Its boundary must stay within 2 mm and the symmetric difference within
  0.01% of the original profile area. The importer can subdivide long
  edges on both sides of a seam together to avoid thin triangles. A group
  stays unchanged if it crosses a courtyard, changes a neighbouring contact,
  has only one exposed height, adds roof triangles below 5° or fails
  validation. Groups over 32 members or 4,096 input coordinates also stay
  unchanged. Each retained pair contributes once to the reason counts.
- Existing wall contacts remain separate. Residual overlaps can affect
  ray paths. **Resolved overlaps** includes equal-height unions and counts
  pairs after exact deduplication. A removed solid can resolve several
  pairs. **Overlap area** measures the union of the remaining footprint
  intersections larger than 0.000001 m² in local ENU, counting multiple
  coverage once. It measures plan area, independent of building height.
- For convex roofs with a triangle angle under 5°, the importer compares
  the fan with constrained Delaunay triangulation and prefers fewer thin
  triangles, then the larger minimum angle. Every new GBA solid must pass
  edge pairing, Euler characteristic, orientation and volume checks before
  publication. Stepped shells also have independent roof, floor and wall
  area checks and must survive render triangle deduplication alongside
  their neighbours. The importer reads back each building PLY and its
  receiver index, checking vertices, triangles, rings and bounds. A mismatch
  stops publication. **Mesh and index checks** counts verified file pairs.
  A scene with over a million neighbouring candidate pairs needs a smaller
  selection.

The summary lives in `scene_metadata.json` under `lod1_quality`. The
companion `lod1_quality.json` records each adjustment, duplicate, union,
covered solid, wall alignment, snapped corner and layered group. Each
layered group records source positions, IDs when available, source heights,
exposed roof levels, hidden roof area, volume and resolved pair count.
The report also includes up to 100
examples each of retained overlaps and height flags.
Source pairs are one-based feature and polygon positions in the saved
merged GeoJSON. A low height is under 1 m after extrusion, so it can also
be clamped. Refinement leaves the existing height policy in place. The
reported maximum shift is the discrete boundary Hausdorff distance for
individual adjustments, including seam repairs. Union metrics compare the
rounded result with the exact union. Each scene's PLY meshes, receiver index and rendering
share the same geometry. Recompute simulations after changing modes.

### LoD1 display

GlobalBuildingAtlas scenes use flat face normals in both lightweight and
standard materials. Roofs are lighter than walls, and the base of each
wall darkens slightly near the ground. Existing indexed GLB files work
without a new import. The viewer leaves the PLY solids, footprint indexes,
radio materials and Sionna RT scene unchanged.

On WebGL 2, **Auto** and **Quality** reuse a single soft contact mask for
the selected buildings. This gives the buildings a short shadow on either
the ground or the basemap. The mask is an illustration of ground contact.
It cannot predict sunlight, visibility or radio coverage. It uses one
single-channel texture up to 2048 × 2048 pixels. On large selections it can
look softer. Hiding the building layer hides the shadows. **Fast** releases
the mask and keeps the flat shading.

The 3D Atlas map uses muted roads, parks and water. Labels, POIs and 2D
building outlines remain available in the tile selector. The original
Hong Kong scene and unrelated GeoJSON imports keep their existing styles.

### Basemap controls

Use **Basemap** beside the FPS indicator in the 3D toolbar to show or hide
the map and its attribution. On narrow screens, use the layers icon in the
same spot. The switch starts on. While hidden, new selections defer their 3D
snapshot until you turn the map back on. If the map fails to load, choose
**Retry** under the toolbar. This reloads only the map for the current tiles
and keeps the buildings and simulation in place. The **Map** button still
opens the 2D tile selector. The original Hong Kong terrain has no flat map
overlay or switch.

The browser remembers the setting per scene on this server, including after
a rename. Existing Explorer settings carry over. CLI imports can share a
scene ID, so their settings are now separate for each library entry and
generation. An older setting saved only by a shared ID is ignored. The first
time you open such an import after upgrading, the map starts on.

The basemap underlay lives in its own Three.js group. It is never ray-cast,
never included in scene bounds or performance estimates, and never sent to
Sionna RT. The underlay uses the tile corners and local bounds, including for
sparse selections. Missing or mismatched generated coverage prompts a reload.
Only Open3Dhk scenes can use the bundled Hong Kong coverage and tile downloads.

The bundled Hong Kong `scene/` directory is untouched by these commands.

### GPU compatibility

Generated GBA scenes use the same Sionna RT runtime as the Hong Kong scene. If
the server log shows an OptiX PTX compile error such as
`Instruction 'match' requires .target sm_70 or higher`, the installed GPU is
older than OptiX's compute-capability requirement. Force the CPU/LLVM backend
for that session:

```bash
CUDA_VISIBLE_DEVICES="" \
  OAT_SCENE_ROOT="$PWD/generated/gba-scene" \
  ./.venv/bin/python -m backend.server
```

`install.py --cpu` records the same setting in `.oat-env`. CPU ray tracing is
slower than GPU execution but supports the full Link, Mobility, Radio Map,
DeepMIMO, and Radar workflows.


## GeoJSON Conversion Notes

The shared importer can also convert another pre-projected building GeoJSON:

```bash
./.venv/bin/python -m backend.tools.import_geojson_buildings \
  --input /path/to/buildings.geojson \
  --scene-root generated/other-scene \
  --center-lon 51.389 --center-lat 35.6892 \
  --scene-id other_scene --label "Other Scene" --replace
```

Requirements:

- A `FeatureCollection` with `Polygon` or `MultiPolygon` geometry.
- Coordinates in **EPSG:3857** (Web Mercator).
- An optional numeric `height` property in metres. Missing, zero, negative, or
  invalid heights default to 3 m, capped at 500 m.

The importer converts EPSG:3857 footprints to WGS84 and projects their
ellipsoidal surface positions into the local east and north axes at the
scene origin. The scene uses metres with X east, Y north and Z up.
Ground is flat at Z = 0. Height is independent of horizontal projection.
Use city-scale extents. Local tangent coordinates are not geodesic distances.

Polygon and MultiPolygon interiors stay open. Constrained triangulation
excludes courtyards from the roof and base. Inner walls face into the
courtyard. A building spanning multiple tiles stays intact and loads once
for any intersecting selection. Each mesh has a companion `.npz` index.
The v2 index groups exterior and interior rings using the same float32
coordinates as the mesh. Stepped roofs use the ground boundary rings only.
Upper-storey vertices and internal seams are excluded from the index.
DeepMIMO keeps courtyard receivers unless they
fall on a wall or inside another building. Preserve the indexes with the scene.

The importer checks winding and triangle area before writing a mesh.
For valid source geometry, it can split a projection-induced crossing at
millimetre precision or separate a point contact between rings by trimming
up to 2 mm from a courtyard corner. A correction must retain the courtyard
count, remain valid at mesh precision and change area by at most 0.1%.
Unrecoverable polygons and footprints below 0.25 m² are skipped.
**My scenes → Manage → Scene details** shows nonzero repair and skip counts.

The GBA grid supports up to 4,096 tiles and 4,000,000 ground cells. Increase
`--ground-cell-size-m` or reduce the area if the estimate exceeds this
limit. Source files are streamed, but selected footprints and mesh buffers
still consume memory. Use `--max-buildings` for a smaller trial.

## Local checks

With the test dependencies installed, run the synthetic import and selection
tests from the repository root. The five GBA CPU cases in the real runtime
CI job also require the full runtime and LLVM.

```bash
./.venv/bin/python -m pytest tests/test_gba_source.py tests/test_geojson_buildings.py tests/test_gba_integration.py tests/test_gba_geometry.py tests/test_lod1_quality.py tests/test_scene_explorer.py tests/test_gba_parquet.py
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m pytest tests/test_gba_integration.py tests/test_gba_geometry.py -k "_cpu"
```

## Limitations

- GBA is LoD1: flat-roofed extrusions generated from machine-learning estimates.
  Heights can be wrong, and some buildings are missing.
- Only published 5° tiles can be used. The official index currently lists 922
  populated tiles out of the global grid; empty ocean or unpublished regions
  return a clear error.
- A 5° tile covers a large area. Downloading it to extract a city selection is
  I/O-heavy; cache it and reuse it.
- ODbL Part I and CC BY-NC Part II data have different terms. Mixing them can
  create additional obligations. Both parts are included by default. Review
  their terms before importing or use `--no-odbl` for Part II alone.
- Generated scenes are derivatives of third-party data. Do not commit them or
  redistribute them without checking the applicable license.
- Selections crossing the antimeridian are not supported; split them into two
  commands. Polar selections outside the Web Mercator range are also rejected.
- GBA is not a substitute for the Hong Kong LoD3 pipeline or for survey-grade
  local data.

## Verification Without the Tile Explorer

To confirm that OpenAirTwin does not depend on the external Tile Explorer:

```bash
# No Tile Explorer host, manifest, iframe, npm dependency, or submodule.
grep -Ei 'tile-explorer|github\.io|iframe' backend/scene/gba_source.py \
  backend/scene/gba_parquet.py backend/scene/explorer.py \
  backend/tools/import_gba_buildings.py backend/static/js/viewer/basemap.js

git submodule status
```

The CLI and **Full download** use the official tile index and dataset
files. **On demand** reads the hosted GeoParquet index and selected ranges
from Source Cooperative. Neither path depends on the external Tile Explorer.

## Attribution

When publishing work or screenshots that use GBA data, cite:

> Zhu, X. X., Chen, S., Zhang, F., Shi, Y., and Wang, Y. (2025).
> GlobalBuildingAtlas: an open global and complete dataset of building polygons,
> heights and LoD1 3D models. *Earth System Science Data*, 17, 6647–6668.
> <https://doi.org/10.5194/essd-17-6647-2025>

Also retain the dataset DOI (<https://doi.org/10.14459/2025mp1782307>), the
Hugging Face dataset pages, and the applicable CC BY-NC 4.0 / ODbL notices.
