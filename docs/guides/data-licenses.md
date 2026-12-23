# Scene Data and Third-Party Terms

OpenAirTwin source code is licensed under Apache-2.0. Scene data, map downloads,
government spatial data, and third-party 3D models are governed by their
respective upstream licenses rather than OpenAirTwin's Apache-2.0 license.

## Entry Map Basemap

The entry map uses the OpenFreeMap Positron vector basemap without an API key.
Tiles, styles, sprites, and fonts are fetched directly from OpenFreeMap. Keep
the OpenMapTiles and OpenStreetMap attribution visible, including in
screenshots. The public service has no availability guarantee; the application
falls back to its local overview image if the online basemap fails to load.

- [OpenFreeMap attribution and service information](https://openfreemap.org/)
- [OpenStreetMap copyright and data license](https://www.openstreetmap.org/copyright)

## Bundled Sample Scene

The optional sample archive contains runtime source data for four Open3Dhk
tiles: `11_SW_7A`, `11_SW_7B`, `11_SW_7C`, and `11_SW_7D`. The installer
verifies the archive checksum before extracting `common/`, `tiles/`, and
`meshes/` into the local `scene/` directory; render caches are rebuilt locally.

The sample archive includes `THIRD_PARTY_DATA.md` with the attribution shipped
for that dataset. Retain that notice with any archived or redistributed copy.

## Open3Dhk and Government Spatial Data

OpenAirTwin can load scene data obtained or derived from Open3Dhk, the Common
Spatial Data Infrastructure (CSDI), and the Hong Kong Lands Department. Users
are responsible for complying with the applicable official terms when browsing,
downloading, using, reproducing, redistributing, publishing, or creating
derivatives—including acknowledging the Government, CSDI, Lands Department,
and/or Open3Dhk where required. OpenAirTwin makes no warranty regarding data
accuracy, completeness, availability, or fitness for a particular purpose.

- [CSDI 3D Visualisation Map API Terms](https://portal.csdi.gov.hk/csdi-webpage/apidoc/3d-visualisation-map-api)
- [Lands Department Open Data (Geospatial)](https://www.landsd.gov.hk/en/spatial-data/open-data.html)

## Hong Kong Display Caches

Local survey geometry comes from Open3Dhk / CSDI, © Lands Department, Government
of the Hong Kong SAR. Preserve official credits when using any derivative.

The optional simplified 10 km backdrop uses
[OpenFreeMap](https://openfreemap.org/), © [OpenMapTiles](https://openmaptiles.org/),
data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
under ODbL, together with
[Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) from Mapzen
(GMTED2010 and SRTM courtesy of the U.S. Geological Survey; ETOPO1 from NOAA;
see [Terrain Tiles attribution](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)).
Keep credits with screenshots and review source licenses before redistributing
derived data.

## Radar Drone Models

The Radar Sensing asset pipeline normalizes four third-party 3D drone models
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), attributed to
[aurumjuda747](https://sketchfab.com/aurumjuda747):

- [DJI Air 2S](https://sketchfab.com/3d-models/dji-air-2s-e310c02928bd42e3ba13d1160feb091a)
- [DJI Mavic 3 Cine](https://sketchfab.com/3d-models/mavic-3-cine-60d4a042a6eb4a1e944b1af2d4e9368b)
- [DJI Mini 3](https://sketchfab.com/3d-models/dji-mini-3-350fcf878fb9484580dce8c5ae2aa4c1)
- [DJI Mini 3 Pro](https://sketchfab.com/3d-models/dji-mini-3-pro-274f2ad2731e42b793b784c9f8453677)

The generated manifest retains source archive and GLB hashes, attribution,
normalization transforms, and derivative hashes. OpenAirTwin redistributes the
normalized visual GLB files and simplified Radar PLY derivatives under the same
CC BY 4.0 attribution terms.

## GlobalBuildingAtlas (GBA)

OpenAirTwin builds global LoD1 scenes from
[GlobalBuildingAtlas](https://github.com/zhu-xlab/GlobalBuildingAtlas)
footprints and heights. Each dataset component carries its own license:

| Dataset part | Contents | License |
| --- | --- | --- |
| `GBA.LoD1` (Part II) | LoD1 height index and building polygons from non-ODbL sources | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) |
| `GBA.ODbLPolygon` (Part I) | Building polygons derived from ODbL sources | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| `GBA.Height` | Raster height maps | CC BY-NC 4.0 |

CC BY-NC 4.0 permits non-commercial sharing and adaptation with attribution
(commercial use requires separate permission). ODbL 1.0 requires attribution and
share-alike treatment of derived databases. Combining both parts can create
additional obligations; review upstream licenses before publishing,
redistributing, or using data commercially.

### Attribution and Citation

> Zhu, X. X., Chen, S., Zhang, F., Shi, Y., and Wang, Y. (2025).
> GlobalBuildingAtlas: an open global and complete dataset of building polygons,
> heights and LoD1 3D models. *Earth System Science Data*, 17, 6647–6668.
> <https://doi.org/10.5194/essd-17-6647-2025>

Include the [dataset DOI](https://doi.org/10.14459/2025mp1782307), the
[GBA.LoD1 source page](https://huggingface.co/datasets/zhu-xlab/GBA.LoD1), and
applicable license notices with scenes, screenshots, publications, and
derivatives. When Part I is included, also cite the
[GBA.ODbLPolygon source page](https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon).

- **CLI & Full download** read the official Hugging Face distribution and
  include Part I by default (use `--no-odbl` or clear **Include ODbL
  footprints** for Part II alone).
- **On demand** reads
  [Taylor Geospatial's GeoParquet conversion on Source Cooperative](https://source.coop/tge-labs/globalbuildingatlas-lod1),
  which combines both parts. Cite both the hosted conversion and the original
  dataset with both license notices.

Downloads and generated scenes are stored locally under `generated/` by default.
See the [Global Scenes Guide](global-scenes.md) for acquisition and usage.

---

*Before redistributing any scene, mesh, screenshot, or dataset derivative, verify
upstream data permissions, retain all required notices, and record source dates
and tile identifiers for reproducibility. This document summarizes project-level
responsibilities and is not legal advice.*
