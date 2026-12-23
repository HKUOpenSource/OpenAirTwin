# LoD1 Pipeline, GeoParquet & Geometry Specification

This reference documents the data sources, tile grid, on-demand GeoParquet
transfer protocol, LoD1 footprint refinement rules, mesh checks, and GeoJSON
conversion internals behind OpenAirTwin's generated city scenes. For user and
CLI workflows, see the [Global Scenes Guide](../guides/global-scenes.md).

## Official Data Sources & 5° Tile Grid

The CLI (`import_gba_buildings`) and Explorer **Full download** read official
GlobalBuildingAtlas files:

| Data | Official location | Format | License |
| --- | --- | --- | --- |
| Tile index | [`representative/lod1.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/blob/main/representative/lod1.geojson) | GeoJSON (~200 KB) | CC BY-NC 4.0 |
| `GBA.LoD1` heights (Part II) | [`LoD1/<continent>/<tile>.json`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | JSON keyed by `source + id + region` | CC BY-NC 4.0 |
| `GBA.Polygon` footprints (Part II) | [`Polygon/<continent>/<tile>.geojson`](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1) | GeoJSON, EPSG:3857 | CC BY-NC 4.0 |
| `GBA.ODbLPolygon` footprints (Part I) | [`zhu-xlab/GBA.ODbLPolygon`](https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon) | GeoJSON, EPSG:3857 | ODbL 1.0 |
| `GBA.Height` (optional) | [mediaTUM](https://mediatum.ub.tum.de/1782307) / [DOI](https://doi.org/10.14459/2025mp1782307) | GeoTIFF / ZIP | CC BY-NC 4.0 |

> The official GBA web viewer WFS service prohibits automated queries and bulk
> extraction; always import from published files.

GBA distributes data in **5° × 5° tiles** named `<west>_<north>_<east>_<south>`
(3-digit longitude with `e`/`w`, 2-digit latitude with `n`/`s`):

```text
e110_n50_e115_n45  ->  west=110°E, north=50°N, east=115°E, south=45°N
```

- Points on a 5° boundary belong to the tile to the east or north.
- `representative/lod1.geojson` lists 922 populated tiles mapped to continent
  directories (`africa`, `asiaeast`, `asiawest`, `europe`, `northamerica`,
  `oceania`, `southamerica`).
- The CLI accepts up to 9 intersecting 5° tiles per selection. Use the
  [Global Building Atlas Tile Explorer](https://dannyravi.github.io/Global-Building-Atlas-Tile-Explorer/)
  to inspect tile IDs interactively.
- Download sizes vary widely (for example, Tehran tile `e050_n40_e055_n35` is
  ~2.1 GB combined: ~87 MB Part II polygons, ~313 MB height JSON, ~1.7 GB Part
  I ODbL polygons).
- Partial downloads resume only when the strong ETag and byte range match.
  Merged GeoJSON cache filenames include a SHA-256 digest. `--replace` requires
  an empty directory or one matching `.openairtwin-geojson.json` and stages the
  replacement beside the target before swapping (allow disk space for two copies
  of the scene during rebuilds).

## On-Demand GeoParquet Protocol

Explorer **On demand** reads
[Taylor Geospatial's GeoParquet conversion on Source Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1)
(September 2025 combined Part I + Part II release):

- **Review area** fetches the GeoParquet trailer and footer per 5° tile and
  filters row groups by WGS84 bounding box. Adjacent row groups coalesce into
  requests up to 8 MiB. Selections fail fast if per-tile index metadata exceeds
  8 MiB or compressed transfer exceeds 256 MiB.
- Range reads verify HTTP 206 byte ranges, total size, and strong ETag against
  the estimate; upstream changes require a fresh estimate.
- Whole footprints whose bounding boxes intersect the area are projected from
  WKB lon/lat into EPSG:3857. A footprint hash disambiguates buildings sharing
  a source ID.
- Scene metadata records dataset source, tile versions, row groups, transfer
  bytes, and merged GeoJSON SHA-256. **Prepare from cache** verifies the merged
  GeoJSON SHA-256 before reuse.

### Shenzhen Transfer Benchmark

A 10 × 10 km square in Futian, Shenzhen (`22.543, 114.054`, radius 5,000 m,
tile `e110_n25_e115_n20`, ODbL included, Explorer 2 km scene tiles) compared
on-demand ETag `"eb4a33677c69a3d3dbce2606665b564c-70"` against the three official
Hugging Face files:

| Metric | On demand | Full download |
| --- | ---: | ---: |
| Source transfer | 698,896 B index + 10,835,154 B (3 ranges, 7 row groups) | 4,442,621,932 B |
| Matching footprints with heights | 28,721 | 28,721 |
| Buildings after geometry checks | 28,521 | 28,521 |
| Scene tiles (2 km) | 36 | 36 |

On-demand transferred **11.00 MiB (99.74% less)** while matching all 28,721
footprints within 1 mm with identical tile coverage, heights, and height
variances (21,514 source IDs differed between hosted `3dglobfp` ID `0` and
official `clsm`).

## LoD1 Footprint Refinement and Quality Checks

Footprint refinement runs in local ENU metres at float32 mesh precision (enabled
by default in Explorer and `import_gba_buildings`; pass `--no-refine` in
`import_gba_buildings` to run checks without shape adjustments). Results are
summarized in `scene_metadata.json` (`lod1_quality`) and detailed in
`lod1_quality.json` (up to 100 examples each of unresolved overlaps and height
flags; 1-based feature/polygon indices).

1. **Vertex cleanup**: Isolated shallow bends `<= 1°` or edges `< 20 cm` are
   removed if the vertex lies within `5 cm` of the replacement segment while
   preserving curved runs, sharp corners, and interior courtyard rings.
2. **Rectangular squaring**: Four-wall footprints with edges `>= 1 m` within
   `3°` of perpendicular may fit a rotated rectangle if tile membership,
   topology, and courtyards are preserved, boundary shift is `<= 15 cm`, and
   symmetric difference is `<= 0.5%` of original area. Skips repaired footprints
   and buildings within `31 cm` of a neighbor.
3. **Duplicate and covered-solid pruning**: Exact duplicates sharing a reliable
   height and tile set collapse into one solid. A second pass drops an inner
   solid only when no taller than the outer solid, fully covered in both source
   and mesh coordinates, hole-free, and both have reliable heights, identical
   tile sets, and unrepaired geometry (courtyard holes remain open space).
4. **Small seam alignment**: Intersections `<= 1 m²` and `<= 1%` of the smaller
   footprint (no holes, no third neighbor within `31 cm`, qualifying height/tile
   checks) are resolved by:
   - uniting equal-height pairs;
   - shifting a corner up to `5 cm` for intrusions `<= 20 cm` at differing
     heights, or trimming the lower prism back to the taller wall with matching
     float32 seam vertices.
   - Constraints: exterior preservation within `2 mm` and `0.001%` symmetric
     difference; individual `15 cm` / `0.5%` limits; preserved tile membership;
     no new roof triangles `< 5°`.
5. **Stepped roofs for larger intersections**: Connected groups (`<= 32`
   members, `<= 4,096` input coordinates, reliable heights, identical tile
   membership, unrepaired geometry, multiple exposed heights) split at
   intersections and retain the tallest roof per region to produce a single
   stepped solid (e.g., tower on podium). Constraints: preserved components and
   holes per height level, `2 mm` boundary tolerance, `0.01%` symmetric
   difference, no courtyard crossings, unchanged neighbor contacts, and no new
   roof triangles `< 5°`. Long seam edges may subdivide to avoid sliver
   triangles. **Hidden roof area** equals the sum of source roof areas minus the
   footprint union area.
6. **Triangulation and solid verification**: Convex roofs with angles `< 5°`
   compare fan vs. constrained Delaunay triangulation to minimize thin
   triangles and maximize minimum angle. Each solid is checked for paired edges,
   Euler characteristic, winding orientation, volume, and stepped roof/floor/wall
   areas after render deduplication.
7. **Post-write readback**: Every PLY mesh and companion `.npz` receiver index
   is read back to verify vertices, triangles, rings, and bounds; any mismatch
   aborts the import. **Overlap area** counts the plan-area union of remaining
   intersections `> 1e-6 m²`. Selections exceeding 1,000,000 candidate pairs are
   rejected.

- Maximum shift reports discrete Hausdorff distance for individual adjustments;
  union metrics compare rounded output against the exact union.
- Buildings under `1 m` after extrusion receive a `low` height flag (and
  `clamped` when applicable). Missing or nonpositive heights default to `3 m`
  and heights cap at `500 m`.
- PLY meshes, `.npz` receiver indexes, and Three.js render bundles share the
  exact same refined geometry. Rerun RF simulations after changing refinement.

## GeoJSON Conversion & Coordinate System

- **Input**: GeoJSON `FeatureCollection` (`Polygon` / `MultiPolygon`) in
  **EPSG:3857** with optional numeric `height` (metres; defaults to `3 m`,
  capped at `500 m`).
- **Projection**: Footprints convert from EPSG:3857 to WGS84 and project onto
  local east (`+X`), north (`+Y`), up (`+Z`) tangent-plane metres at the scene
  origin, with flat ground at `Z = 0`. Keep scenes city-scale to avoid tangent
  plane distortion.
- **Courtyards & cross-tile buildings**: Constrained triangulation keeps
  courtyards open with inward-facing walls. Multi-tile buildings load once in
  full for any intersecting selection.
- **Receiver index (`.npz` v2)**: Stores exterior and interior rings in float32
  mesh coordinates (ground boundary rings only for stepped roofs) so DeepMIMO
  accepts receivers inside courtyards while filtering out walls and interiors.
  Copy `.npz` indexes alongside `.ply` meshes when relocating scenes.
- **Geometry repair & limits**: Valid source polygons with projection-induced
  crossings or ring point-contacts are repaired at `<= 2 mm` (preserving
  courtyard count and `<= 0.1%` area change); unrecoverable polygons and
  footprints `< 0.25 m²` are skipped and counted in **Scene details**. Grids
  support up to 4,096 tiles and 4,000,000 ground cells. Use `--max-features`
  (`import_geojson_buildings`) or `--max-buildings` (`import_gba_buildings`) to
  bound memory during trials.

## LoD1 Viewer Display Internals

- **Lighting & shadows**: Equinox solar presets (**09:00**, **12:00**, **15:00**)
  compute approximate sun angles at scene latitude (clamped to `±65°`). On
  WebGL 2, **Auto** and **Quality** bake overhead and sun-facing height maps (up
  to `2048 × 2048` each); **Fast** releases both.
- **3D basemap & outer backdrop**: When **Basemap** and **Sky and city
  background** are enabled, a wider OpenFreeMap snapshot loads after the main
  tile map, rendering a teal perimeter around selected tiles and up to 3,600
  approximate vector blocks outside (skipped above 32 tiles, near the date line,
  or beyond `±85°` latitude). All basemap and backdrop meshes are excluded from
  ray casting, picking, bounds, and Sionna RT.

## Local Test Suite

```bash
# Geometry, parser, Explorer, and GeoParquet unit tests
./.venv/bin/python -m pytest \
  tests/test_gba_source.py \
  tests/test_geojson_buildings.py \
  tests/test_gba_integration.py \
  tests/test_gba_geometry.py \
  tests/test_lod1_quality.py \
  tests/test_scene_explorer.py \
  tests/test_gba_parquet.py

# Sionna RT CPU propagation tests (requires full runtime + LLVM)
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m pytest \
  tests/test_gba_integration.py tests/test_gba_geometry.py -k "_cpu"
```
