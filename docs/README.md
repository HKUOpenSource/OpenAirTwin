# OpenAirTwin Documentation

Documentation is organized by audience so users, contributors, and maintainers
can jump straight to the right level of detail.

## User & Operator Guides (`guides/`)

- [GlobalBuildingAtlas & Global Scenes](guides/global-scenes.md) — Explore areas
  worldwide in the Global Scene Explorer, manage local scenes and cache, and
  automate GBA/GeoJSON CLI imports.
- [Configuration & Troubleshooting](guides/configuration.md) — Common `OAT_*`
  environment variables, security guidance, CUDA `sm_70` / CPU fallback, and
  environment diagnostics.
- [Scene Data and Third-Party Terms](guides/data-licenses.md) — Authoritative
  attribution and licensing for Open3Dhk/CSDI, GlobalBuildingAtlas (CC BY-NC 4.0
  / ODbL 1.0), OpenFreeMap, Terrain Tiles, and CC BY 4.0 drone models.

## Architecture & Developer Guides (`architecture/`, `adr/`)

- [Architecture & Development Guide](architecture/overview.md) — Modular-monolith
  data flow, extension points, adding a new Feature, CI scope, and test suites.
- [Interactive Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/) —
  Interactive module dependency graph across frontend, REST, backend services,
  Sionna RT, and Three.js Viewer.
- [Workbench UI & Interaction Contract](architecture/ui-workbench.md) — Astryx
  component rules, `CommandBus` commands, icon conventions, and imperative host
  boundaries (backed by [`component-manifest.json`](architecture/contracts/component-manifest.json)
  and [`imperative-ui-exceptions.json`](architecture/contracts/imperative-ui-exceptions.json)).
- [Rendering Pipeline & Sionna RT Cache](architecture/rendering-and-rt-cache.md) —
  Open3Dhk render bundles, Web Worker spatial LoD culling, Hong Kong daylight
  presets and backdrop, and Sionna RT standby cache reuse.
- Architecture Decision Records:
  [ADR 0001 (React, TypeScript & Vite)](adr/0001-react-typescript-vite-workbench.md),
  [ADR 0002 (Superseded internal UI)](adr/0002-internal-ui-components-without-styled-framework.md),
  [ADR 0003 (Astryx & Unidirectional State)](adr/0003-adopt-astryx-design-system.md).

## Technical References (`reference/`)

- [Global Scene Explorer HTTP API](reference/explorer-api.md) — `/api/explorer/*`
  endpoints, conflict semantics, and pipeline lifecycle.
- [LoD1 Pipeline, GeoParquet & Geometry Specification](reference/lod1-pipeline.md) —
  5° tile grid, Source Cooperative GeoParquet protocol, Shenzhen transfer
  benchmark, LoD1 footprint refinement tolerances, and GeoJSON conversion rules.

## Maintainers & Project Records (`maintainers/`, root)

- [Release Process & Checklist](maintainers/release-process.md) — Version
  metadata sync, CI gates, local cold-start verification, publication, and
  rollback.
- [Contributor Guide](../CONTRIBUTING.md), [Changelog](../CHANGELOG.md), and
  [Third-Party Notices](../THIRD_PARTY_NOTICES.md).
