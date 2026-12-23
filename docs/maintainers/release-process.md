# Release Process & Checklist

This checklist defines the release contract for OpenAirTwin `<version>`.
Automated release verification targets desktop Chromium or Google Chrome at
`1280x720` or larger (other modern desktop WebGL2 browsers such as Edge,
Firefox, and Safari are not part of the automated release gate, and mobile
layouts are outside this contract).

## 1. Release Identity & Hygiene

- [ ] Update version metadata consistently across:
  - `backend/__init__.py` (`__version__`)
  - `workbench/package.json` and `workbench/package-lock.json`
  - `website/package.json` and `website/package-lock.json`
  - `CITATION.cff` (`version`, `date-released`, `url`)
  - `README.md` (citation version and release tag URL)
  - `CHANGELOG.md` (promote `## [Unreleased]` to `## [<version>] - YYYY-MM-DD`)
  - `.github/workflows/ci.yml` (`OAT_RELEASE_VERSION`)
  - `docs/architecture/openairtwin-architecture.html` (`Reviewed for OpenAirTwin <version>`)
- [ ] Confirm `THIRD_PARTY_NOTICES.md` versions and licenses match
  `requirements.txt` and `tools/release_dependencies.py`.
- [ ] Confirm the Git working tree is clean and no caches, generated Workbench
  builds, scene data, or local development records are tracked.
- [ ] Confirm all release commits, documentation, HTML `lang` metadata, and
  user-facing media are English-only (`./.venv/bin/python tools/check_release_english.py`).

## 2. Automated CI Gates

Ensure the full **CI** workflow (`.github/workflows/ci.yml`) passes on the exact
release commit (`OAT_GIT_COMMIT = <40-char SHA>`). On pushes to `master` or
manual `workflow_dispatch`, CI automatically executes:

- **Workbench quality & build** (`Node 22.13.0` / `npm 11.9.0`): TypeScript,
  ESLint, Stylelint, Prettier, Vitest unit tests, production bundle verification,
  and deterministic size budgets.
- **Python 3.11 suite**: `compileall` and full `pytest tests/` (including API,
  feature isolation, UI contract, and metadata checks).
- **Real runtime CPU smoke**: `install.py --doctor`, `test_real_runtime.py`, and
  GBA courtyard/reflection/cross-tile CPU propagation tests.
- **Browser contracts**: Playwright E2E, Axe accessibility (zero Critical or
  Serious violations), Explorer workflows, and resource soak tests
  (`OAT_RUN_SOAK_TESTS=true`: zero growth in callbacks/timers/nodes/canvases/labels,
  median heap growth `<= 8 MiB` and `<= 20%`).
- **Security & license audit**: `pip-audit`, production
  `npm audit --package-lock-only --omit=dev --audit-level=high` (blocking) plus
  advisory dev-dependency audit reports across `workbench/`, `website/`, and
  `tests/browser/`, and `tools/audit_release_dependencies.py`. High or Critical
  runtime findings block release.
- **Deterministic archive & clean install**: Byte-for-byte identical
  `openairtwin-<version>.tar.gz` from two builds, `.sha256` checksum, CycloneDX
  SBOM (`.cdx.json`), English archive gate, and clean-install smoke test without
  Node.js on `PATH`.
- **Website**: `website` typecheck, contract validation, and build.

## 3. Local Maintainer Verification

Run locally in a consistent Chrome benchmark environment before tagging:

```bash
# Confirm local Python and Workbench tests
npm --prefix workbench test
./.venv/bin/python -m pytest -q tests/

# Run seven cold starts in a consistent local Chrome environment (production_build.spec.js)
# Budget: median UI Ready <= 250 ms, median FCP <= 1000 ms
(cd tests/browser && OAT_RUN_PERFORMANCE_GATES=1 npm run test:ci)
```

- [ ] Verify the generated Workbench Build ID equals
  `<version>+<first-12-chars-of-commit>` across `build-info.json`,
  `.vite/manifest.json`, `integrity.json`, and the `X-OpenAirTwin-Frontend-Build-ID`
  response header.
- [ ] Verify `/api/health` returns `200`, HTML sends `Cache-Control: no-store`,
  hashed assets send immutable cache headers, and a missing/corrupted Workbench
  returns the standard English `503` response.
- [ ] Review `THIRD_PARTY_NOTICES.md` and the CycloneDX SBOM against the exact
  packaged archive.

## 4. Publication

Perform only after reviewing the final commit and CI artifacts:

- [ ] Merge the release pull request without modifying the tested commit tree.
- [ ] Create and push an annotated `v<version>` tag.
- [ ] Publish English GitHub Release notes attaching
  `openairtwin-<version>.tar.gz`, `.sha256`, and `.cdx.json`.
- [ ] Confirm GitHub Pages publishes the updated website and `/architecture/`
  map.

## 5. Rollback

1. Stop the OpenAirTwin service while preserving `scene/`, `generated/`,
   `.oat-env`, and `.oat-env.ps1`.
2. Restore the previous complete application directory as an indivisible unit
   (never mix backend files from one release with a Workbench bundle from
   another).
3. Start the restored directory with its Python environment and verify
   `X-OpenAirTwin-Frontend-Build-ID`, `/api/health` (`200`), and scene loading
   before removing the failed release directory.
