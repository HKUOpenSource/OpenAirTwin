# Global Scene Explorer HTTP API

The Global Scene Explorer prepares GlobalBuildingAtlas (GBA) LoD1 scenes in the
background and manages the server's local scene library.

## Pipeline Lifecycle

1. **Select and estimate** — [`SceneExplorer.tsx`](../../workbench/src/app-shell/SceneExplorer.tsx)
   renders the Explorer model snapshot and dispatches typed `explorer.*`
   commands through the app-shell `CommandBus`.
   [`explorer-model.ts`](../../workbench/src/app-shell/explorer-model.ts) owns
   the library, preparation job, estimate and storage state and calls
   [`explorer-api.ts`](../../workbench/src/app-shell/explorer-api.ts). The
   Explorer's Leaflet map is the registered `worldMap` host, created outside
   React by
   [`world-map-controller.ts`](../../workbench/src/app-shell/world-map-controller.ts).
   [`SceneExplorer`](../../backend/scene/explorer.py) checks for an existing
   prepared scene or reusable merged GeoJSON before querying remote sources.
2. **Acquire data** — [`gba_parquet.py`](../../backend/scene/gba_parquet.py)
   fetches GeoParquet metadata and matching byte ranges from Source Cooperative
   for on-demand access. [`gba_source.py`](../../backend/scene/gba_source.py)
   resolves official 5° tiles for full downloads and caches them under
   `gba-cache/`. Switching access modes requires a fresh estimate.
3. **Build and publish** — [`gba_import.py`](../../backend/scene/gba_import.py)
   passes footprints into [`geojson_buildings.py`](../../backend/scene/geojson_buildings.py),
   projecting EPSG:3857 coordinates into local ENU metres, running
   [LoD1 refinement and mesh verification](lod1-pipeline.md#lod1-footprint-refinement-and-quality-checks),
   and publishing the validated scene into `<OAT_GENERATED_ROOT>/world-scenes/`.
4. **Activate and load** — [`AppState`](../../backend/server.py) verifies the
   active workspace `version` and ensures no conflicting jobs are active under
   the scene lock. Switching invalidates the prior workspace across all clients;
   the reloaded entry map reads `/api/scene/manifest` and `/api/scene/coverage`.

## Endpoints

Every `POST` request must come from the same origin with
`Content-Type: application/json` and header `X-OAT-Explorer: 1`.

| Method | Path | Request & Response Contract |
| --- | --- | --- |
| `GET` | `/api/explorer` | Returns active scene `key`, workspace `version`, scene library, pending undoable removals, and active preparation `job`. Poll this endpoint during preparation. |
| `POST` | `/api/explorer/estimate` | Accepts `{lat, lon, radius_m}` (square half-width) or `{bbox: [W, S, E, N]}`, optional `access` (`"on_demand"` or `"full"`), `include_odbl`, and `refine`. Returns `{ready: true}` if already prepared, or an estimate with a 15-minute `token`. |
| `POST` | `/api/explorer/prepare` | Accepts `{token}` from `/api/explorer/estimate` and starts background preparation (`HTTP 202`). |
| `POST` | `/api/explorer/cancel` | Accepts `{id}` to cancel the active preparation job at the next checkpoint. |
| `POST` | `/api/explorer/activate` | Accepts `{key, version}` to switch the server's active scene. Clients should reload after success. |
| `POST` | `/api/explorer/rename` | Accepts `{key, generation, version, previous, label}`. |
| `POST` | `/api/explorer/delete` | Accepts `{key, generation, version}` to delete an Explorer-owned scene (30-second undo window). |
| `POST` | `/api/explorer/hide` | Accepts `{key, generation, version}` to hide a CLI import from the library without removing files on disk. |
| `POST` | `/api/explorer/restore` | Accepts `{token, version}` to undo a pending deletion or restore a hidden CLI import. |
| `GET` | `/api/explorer/storage` | Returns disk usage breakdown, reclaimable cache preview, and storage `revision`. |
| `POST` | `/api/explorer/clear-cache` | Accepts `{version, revision}` from `/api/explorer/storage` to permanently delete unused cache files. |

## Defaults and Conflict Semantics

- The UI defaults to `access: "on_demand"`; direct API requests that omit
  `access` default to `"full"`.
- Only `"full"` downloads accept `include_odbl: false`. Both modes default to
  `refine: true`.
- Request a fresh estimate whenever selection inputs change or the 15-minute
  estimate token expires.
- On `HTTP 409`, display the conflict reason and refresh `/api/explorer` or
  `/api/explorer/storage` before retrying or re-confirming.
